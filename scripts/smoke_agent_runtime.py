#!/usr/bin/env python3
from __future__ import annotations

import base64
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import uuid


REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPO_ROOT / "src"
sys.path.insert(0, str(SOURCE_ROOT))

from semacad_core.ipc import receive_frame, send_frame
from semacad_core.protocol import SCHEMA_VERSION


def main() -> int:
    secret = secrets.token_bytes(32)
    session_key = base64.urlsafe_b64encode(secret).decode("ascii").rstrip("=")
    read_fd, write_fd = os.pipe()
    with tempfile.TemporaryDirectory(prefix="semacad-agent-smoke-") as directory:
        socket_path = Path(directory) / "agent.sock"
        bootstrap = (
            "import runpy,sys;"
            "sys.dont_write_bytecode=True;"
            f"sys.path.insert(0,{str(SOURCE_ROOT)!r});"
            "runpy.run_module('semacad_agent.runtime_server',run_name='__main__')"
        )
        process = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-c",
                bootstrap,
                "--socket",
                str(socket_path),
                "--secret-fd",
                str(read_fd),
                "--parent-pid",
                str(os.getpid()),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            pass_fds=(read_fd,),
            close_fds=True,
        )
        os.close(read_fd)
        try:
            os.write(write_fd, secret)
        finally:
            os.close(write_fd)
        try:
            deadline = time.monotonic() + 5
            while not socket_path.exists():
                if process.poll() is not None:
                    _, stderr = process.communicate()
                    raise RuntimeError(stderr.decode("utf-8", errors="replace"))
                if time.monotonic() >= deadline:
                    raise TimeoutError("Agent Runtime socket startup timed out")
                time.sleep(0.02)
            request_id = str(uuid.uuid4())
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connection.settimeout(3)
            try:
                connection.connect(str(socket_path))
                send_frame(
                    connection,
                    {
                        "schemaVersion": SCHEMA_VERSION,
                        "requestId": request_id,
                        "sessionKey": session_key,
                        "method": "hello",
                        "params": {
                            "clientVersion": "smoke",
                            "protocolVersion": SCHEMA_VERSION,
                        },
                    },
                )
                response = receive_frame(connection)
            finally:
                connection.close()
            assert response["ok"] is True
            assert response["requestId"] == request_id
            assert response["result"]["protocolVersion"] == SCHEMA_VERSION
            print("AGENT_RUNTIME_IPC_OK")
        finally:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
