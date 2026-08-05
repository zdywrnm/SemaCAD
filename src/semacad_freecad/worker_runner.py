from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import uuid

from semacad_core.canonical import canonical_bytes
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import MANDATORY_INVARIANTS
from semacad_core.protocol import OperationManifest, PreviewBundle


_SAFE_DIAGNOSTIC_STAGES = {
    "open_checkpoint",
    "adapter_init",
    "base_fingerprint",
    "snapshot_before",
    "begin_transaction",
    "apply_manifest",
    "validate_result",
    "commit_transaction",
    "snapshot_after",
    "save_preview",
    "read_request",
    "parse_manifest",
    "copy_checkpoint",
    "run_simulation",
    "copy_preview",
    "serialize_preview",
}
_SAFE_EXCEPTION_TYPE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,127}$")


def _safe_worker_message(raw: object) -> str:
    if not isinstance(raw, str):
        return "Shadow Worker rejected the manifest"
    message = raw.strip()
    if (
        not message
        or len(message) > 512
        or "\n" in message
        or "\r" in message
        or "/" in message
        or "\\" in message
    ):
        return "Shadow Worker rejected the manifest"
    return message


def _safe_worker_details(raw: object) -> dict[str, object] | None:
    if not isinstance(raw, dict):
        return None
    result: dict[str, object] = {}
    stage = raw.get("stage")
    if isinstance(stage, str) and stage in _SAFE_DIAGNOSTIC_STAGES:
        result["stage"] = stage
    exception_type = raw.get("exceptionType")
    if isinstance(exception_type, str) and _SAFE_EXCEPTION_TYPE.fullmatch(exception_type):
        result["exceptionType"] = exception_type
    checks = raw.get("checks")
    if isinstance(checks, dict):
        failed_checks = tuple(
            name
            for name in MANDATORY_INVARIANTS
            if type(checks.get(name)) is bool and checks[name] is False
        )
        if failed_checks:
            result["failedChecks"] = failed_checks
    return result or None


class ShadowWorkerRunner:
    def __init__(
        self,
        *,
        executable: Path,
        module_root: Path,
        require_release_helper: bool = True,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.executable = executable.resolve()
        self.module_root = Path(os.path.abspath(module_root))
        self.timeout_seconds = timeout_seconds
        if require_release_helper and self.executable.name != "semacad-shadow-worker":
            raise SemaError(
                ErrorCode.PERMISSION_DENIED,
                "release shadow execution requires semacad-shadow-worker",
            )
        if require_release_helper:
            helper_bundle = self.executable.parents[2]
            expected_module_root = (
                helper_bundle / "Contents" / "Mod" / "SemaCAD" / "vendor"
            )
            if self.module_root != expected_module_root:
                raise SemaError(
                    ErrorCode.PERMISSION_DENIED,
                    "release Shadow Worker requires its signed bundle module root",
                )
            verification = subprocess.run(
                ["/usr/bin/codesign", "--verify", "--strict", str(helper_bundle)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            entitlement_probe = subprocess.run(
                ["/usr/bin/codesign", "-d", "--entitlements", ":-", str(self.executable)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            entitlements = entitlement_probe.stdout + entitlement_probe.stderr
            if verification.returncode != 0 or entitlement_probe.returncode != 0:
                raise SemaError(ErrorCode.PERMISSION_DENIED, "Shadow Worker code signature is invalid")
            if b"com.apple.security.app-sandbox" not in entitlements:
                raise SemaError(ErrorCode.PERMISSION_DENIED, "Shadow Worker is not App Sandbox restricted")
            if b"com.apple.security.network.client" in entitlements or b"com.apple.security.network.server" in entitlements:
                raise SemaError(ErrorCode.PERMISSION_DENIED, "Shadow Worker has forbidden network entitlement")

    def simulate(
        self,
        base_checkpoint: Path,
        manifest: OperationManifest,
        output_directory: Path,
    ) -> PreviewBundle:
        if not self.executable.is_file():
            raise SemaError(ErrorCode.REF_NOT_FOUND, "Shadow Worker executable is missing")
        worker_script = self.module_root / "semacad_freecad" / "shadow_worker.py"
        if not worker_script.is_file():
            raise SemaError(ErrorCode.REF_NOT_FOUND, "Shadow Worker module is missing")
        output_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        request_id = str(uuid.uuid4())
        request_path = output_directory / f"{request_id}.request.json"
        response_path = output_directory / f"{request_id}.response.json"
        preview_path = output_directory / f"{manifest.operation_id}-preview.FCStd"
        request_path.write_bytes(canonical_bytes({
            "schemaVersion": "semacad.shadow.v1",
            "requestId": request_id,
            "manifest": manifest.to_dict(),
        }))
        environment = {
            key: value
            for key, value in os.environ.items()
            if key in {"LANG", "LC_ALL"}
        }
        environment.update({"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        command = [
            str(self.executable),
            "--safe-mode",
            "-c",
            "-P",
            str(self.module_root),
        ]
        descriptors: list[int] = []
        try:
            request_fd = os.open(request_path, os.O_RDONLY)
            base_fd = os.open(base_checkpoint, os.O_RDONLY)
            preview_fd = os.open(preview_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            response_fd = os.open(response_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            descriptors = [request_fd, base_fd, preview_fd, response_fd]
            worker_arguments = [
                str(worker_script),
                "--request-fd", str(request_fd),
                "--base-fd", str(base_fd),
                "--preview-fd", str(preview_fd),
                "--response-fd", str(response_fd),
                "--cpu-seconds", "30",
                "--memory-mb", "4096",
                "--file-mb", "512",
            ]
            bootstrap = (
                "import runpy,sys;"
                f"sys.argv={worker_arguments!r};"
                f"runpy.run_path({str(worker_script)!r},run_name='__main__')\n"
            ).encode("utf-8")
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=environment,
                cwd=self.module_root,
                pass_fds=tuple(descriptors),
                close_fds=True,
            )
            try:
                stdout, stderr = process.communicate(bootstrap, timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired as error:
                process.kill()
                process.communicate()
                raise error
            return_code = process.returncode
        except subprocess.TimeoutExpired as error:
            raise SemaError(ErrorCode.WORKER_TIMEOUT, "Shadow Worker exceeded wall-clock timeout") from error
        finally:
            for descriptor in descriptors:
                os.close(descriptor)
        if not response_path.is_file() or response_path.stat().st_size == 0:
            diagnostic = ""
            if os.environ.get("SEMACAD_TEST_DIAGNOSTICS") == "1":
                diagnostic_text = stderr.decode("utf-8", errors="replace").strip()
                diagnostic = f": {diagnostic_text[-1200:]}" if diagnostic_text else ""
            termination = (
                "terminated by signal"
                if isinstance(return_code, int) and return_code < 0
                else "exited without response"
            )
            raise SemaError(
                ErrorCode.WORKER_CRASHED,
                f"Shadow Worker {termination}" + diagnostic,
                {"exitCode": return_code},
            )
        try:
            response = json.loads(response_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Shadow Worker response is not JSON") from error
        allowed = {"schemaVersion", "requestId", "ok", "preview", "error"}
        if not isinstance(response, dict) or set(response).difference(allowed):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Shadow Worker response has unknown fields")
        if response.get("schemaVersion") != "semacad.shadow.v1" or response.get("requestId") != request_id:
            raise SemaError(ErrorCode.VERSION_MISMATCH, "Shadow Worker response does not match request")
        if response.get("ok") is not True:
            error = response.get("error") if isinstance(response.get("error"), dict) else {}
            try:
                worker_code = ErrorCode(str(error.get("code")))
            except ValueError as parse_error:
                raise SemaError(
                    ErrorCode.INVALID_SCHEMA,
                    "Shadow Worker error code is invalid",
                ) from parse_error
            raise SemaError(
                worker_code,
                _safe_worker_message(error.get("message")),
                _safe_worker_details(error.get("details")),
            )
        if return_code != 0 or set(response) != {"schemaVersion", "requestId", "ok", "preview"}:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Shadow Worker success envelope is invalid")
        preview = dict(response["preview"])
        preview["previewArtifact"] = str(preview_path)
        return PreviewBundle.from_dict(preview)
