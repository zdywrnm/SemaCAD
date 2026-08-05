from __future__ import annotations

from pathlib import Path
import shlex
import sys
import tempfile
import unittest

from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import compile_manifest
from semacad_core.protocol import CandidatePlan, Operation, SemaSnapshot
from semacad_freecad.worker_runner import ShadowWorkerRunner


def manifest():
    snapshot = SemaSnapshot(
        document_instance_id="worker-negative",
        base_revision=0,
        objects=(),
        selection=(),
        active_body=None,
        diagnostics=(),
        version_matrix={"freecad": "1.1.3"},
    )
    return compile_manifest(
        snapshot,
        CandidatePlan(
            task_id="worker-negative",
            summary="create",
            proposed_operations=(Operation(
                kind="create_body",
                target_body="Body",
                arguments={"nameHint": "Body", "label": "Body"},
                write_names=("Body",),
            ),),
        ),
    )


class WorkerRunnerNegativeTests(unittest.TestCase):
    def test_worker_source_reserves_crash_for_no_response(self) -> None:
        source = (
            Path(__file__).resolve().parents[1] / "src/semacad_freecad/shadow.py"
        ).read_text(encoding="utf-8")
        fd_source = source[source.index("def run_fd_request"):]
        self.assertNotIn("ErrorCode.WORKER_CRASHED.value", fd_source)
        self.assertIn('stage = "copy_preview"', fd_source)

    def _executable(self, root: Path, body: str) -> Path:
        path = root / "fake-worker"
        path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        path.chmod(0o700)
        return path

    def test_worker_without_response_is_crash(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = root / "base.FCStd"
            base.write_bytes(b"not-opened-by-fake")
            runner = ShadowWorkerRunner(
                executable=self._executable(root, "exit 3"),
                module_root=Path(__file__).resolve().parents[1] / "src",
                require_release_helper=False,
                # Process scheduling can exceed one second while the signed
                # FreeCAD benchmark suite is active. This fixture exits
                # immediately; use a generous ceiling so it tests the crash
                # classification rather than host load.
                timeout_seconds=5,
            )
            with self.assertRaises(SemaError) as caught:
                runner.simulate(base, manifest(), root / "output")
            self.assertEqual(caught.exception.code, ErrorCode.WORKER_CRASHED)

    def test_worker_wall_clock_timeout_is_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = root / "base.FCStd"
            base.write_bytes(b"not-opened-by-fake")
            runner = ShadowWorkerRunner(
                executable=self._executable(root, "exec /bin/sleep 2"),
                module_root=Path(__file__).resolve().parents[1] / "src",
                require_release_helper=False,
                timeout_seconds=0.05,
            )
            with self.assertRaises(SemaError) as caught:
                runner.simulate(base, manifest(), root / "output")
            self.assertEqual(caught.exception.code, ErrorCode.WORKER_TIMEOUT)

    def test_worker_error_code_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = root / "base.FCStd"
            base.write_bytes(b"not-opened-by-fake")
            # A real response must echo the generated request id, so use a
            # tiny Python worker that parses the FreeCAD stdin bootstrap and
            # reads the inherited request descriptor.
            worker_script = root / "response_worker.py"
            worker_script.write_text(
                """from __future__ import annotations
import ast
import json
import os
import re
import sys

bootstrap = sys.stdin.read()
match = re.search(r"sys\\.argv=(\\[.*?\\]);runpy\\.run_path", bootstrap)
if match is None:
    raise RuntimeError("missing worker arguments")
arguments = ast.literal_eval(match.group(1))
values = dict(zip(arguments[1::2], arguments[2::2]))
raw = json.loads(os.read(int(values["--request-fd"]), 4 * 1024 * 1024))
response = {
    "schemaVersion": "semacad.shadow.v1",
    "requestId": raw["requestId"],
    "ok": False,
    "error": {
        "code": "VALIDATION_FAILED",
        "message": "Shadow CAD evaluation rejected the manifest",
        "details": {
            "stage": "apply_manifest",
            "exceptionType": "RuntimeError",
            "localPath": "/private/tmp/must-not-cross-the-boundary",
            "checks": {
                "shape.valid": True,
                "operations.effectful": False,
                "untrusted.worker.detail": False,
            },
        },
    },
}
os.write(
    int(values["--response-fd"]),
    json.dumps(response, separators=(",", ":")).encode("utf-8"),
)
raise SystemExit(3)
""",
                encoding="utf-8",
            )
            executable = self._executable(
                root,
                f"exec {shlex.quote(sys.executable)} {shlex.quote(str(worker_script))}",
            )
            runner = ShadowWorkerRunner(
                executable=executable,
                module_root=Path(__file__).resolve().parents[1] / "src",
                require_release_helper=False,
                timeout_seconds=5,
            )
            with self.assertRaises(SemaError) as caught:
                runner.simulate(base, manifest(), root / "output")
            self.assertEqual(caught.exception.code, ErrorCode.VALIDATION_FAILED)
            self.assertEqual(
                caught.exception.details,
                {
                    "stage": "apply_manifest",
                    "exceptionType": "RuntimeError",
                    "failedChecks": ("operations.effectful",),
                },
            )
