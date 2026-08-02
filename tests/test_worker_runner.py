from __future__ import annotations

from pathlib import Path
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
                timeout_seconds=1,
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
