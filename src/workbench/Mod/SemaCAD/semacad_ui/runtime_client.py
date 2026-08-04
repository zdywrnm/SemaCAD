from __future__ import annotations

import base64
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time
import uuid

import FreeCAD as App

from semacad_core.errors import ErrorCode, SemaError
from semacad_core.ipc import receive_frame, send_frame
from semacad_core.protocol import SCHEMA_VERSION


class AgentRuntimeClient:
    def __init__(self, module_dir: Path) -> None:
        self.module_dir = module_dir
        self.vendor_dir = module_dir / "vendor"
        self.process: subprocess.Popen[bytes] | None = None
        self.socket_path: Path | None = None
        self.session_key: str | None = None

    def _runtime_root(self) -> Path:
        root = Path.home() / "Library" / "Application Support" / "semaCAD" / "runtime"
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(root, 0o700)
        return root

    def start(self) -> None:
        if self.process is not None and self.process.poll() is None:
            return
        secret = secrets.token_bytes(32)
        self.session_key = base64.urlsafe_b64encode(secret).decode("ascii").rstrip("=")
        run_dir = self._runtime_root() / f"session-{os.getpid()}-{secrets.token_hex(4)}"
        run_dir.mkdir(mode=0o700)
        self.socket_path = run_dir / "agent.sock"
        read_fd, write_fd = os.pipe()
        python = Path(App.getHomePath()) / "bin" / "python"
        if not python.is_file():
            raise RuntimeError(f"bundled Python is missing: {python}")
        bootstrap = (
            "import runpy,sys;"
            "sys.dont_write_bytecode=True;"
            f"sys.path.insert(0,{str(self.vendor_dir)!r});"
            "runpy.run_module('semacad_agent.runtime_server',run_name='__main__')"
        )
        environment = {
            key: value
            for key, value in os.environ.items()
            if key in {"HOME", "TMPDIR", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR"}
        }
        environment.update({"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        try:
            self.process = subprocess.Popen(
                [
                    str(python),
                    "-I",
                    "-c",
                    bootstrap,
                    "--socket",
                    str(self.socket_path),
                    "--secret-fd",
                    str(read_fd),
                    "--parent-pid",
                    str(os.getpid()),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=run_dir,
                env=environment,
                pass_fds=(read_fd,),
                close_fds=True,
            )
        finally:
            os.close(read_fd)
        try:
            os.write(write_fd, secret)
        finally:
            os.close(write_fd)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if self.socket_path.exists():
                break
            if self.process.poll() is not None:
                raise RuntimeError("Agent Runtime exited during startup")
            time.sleep(0.025)
        else:
            self.stop()
            raise TimeoutError("Agent Runtime socket did not become ready")
        self.request(
            "hello",
            {"clientVersion": "0.2.0", "protocolVersion": SCHEMA_VERSION},
            timeout_seconds=3.0,
        )

    def request(self, method: str, params: dict[str, object], *, timeout_seconds: float = 50.0) -> dict:
        self.start()
        if self.socket_path is None or self.session_key is None:
            raise RuntimeError("Agent Runtime is not initialized")
        request_id = str(uuid.uuid4())
        envelope = {
            "schemaVersion": SCHEMA_VERSION,
            "requestId": request_id,
            "sessionKey": self.session_key,
            "method": method,
            "params": params,
        }
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.settimeout(timeout_seconds)
        try:
            connection.connect(str(self.socket_path))
            send_frame(connection, envelope)
            response = receive_frame(connection)
        except (TimeoutError, socket.timeout):
            # The helper is single-request and may still be blocked in a
            # provider transport after the local control plane deadline. Kill
            # it so a retry starts in a clean process instead of waiting behind
            # the abandoned request.
            self.stop()
            raise TimeoutError("Agent Runtime request timed out") from None
        finally:
            connection.close()
        if response.get("schemaVersion") != SCHEMA_VERSION or response.get("requestId") != request_id:
            raise SemaError(ErrorCode.VERSION_MISMATCH, "Agent Runtime response does not match request")
        if response.get("ok") is not True:
            if set(response) != {"schemaVersion", "requestId", "ok", "error"}:
                raise SemaError(ErrorCode.INVALID_SCHEMA, "Agent Runtime error envelope is invalid")
            error = response.get("error") if isinstance(response.get("error"), dict) else {}
            raise RuntimeError(str(error.get("message", "Agent Runtime request failed")))
        if set(response) != {"schemaVersion", "requestId", "ok", "result"}:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Agent Runtime success envelope is invalid")
        result = response.get("result")
        if not isinstance(result, dict):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Agent Runtime result must be an object")
        return result

    def stop(self) -> None:
        process = self.process
        self.process = None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        if self.socket_path is not None:
            try:
                self.socket_path.unlink()
            except FileNotFoundError:
                pass
            try:
                self.socket_path.parent.rmdir()
            except OSError:
                pass
        self.socket_path = None
        self.session_key = None
