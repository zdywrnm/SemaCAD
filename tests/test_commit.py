from __future__ import annotations

import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from semacad_core.approval import ApprovalService
from semacad_core.commit import SafeCommitCoordinator, ValidationReport
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import compile_manifest
from semacad_core.protocol import CandidatePlan, Operation, PreviewBundle, SemaSnapshot
from semacad_core.store import CompanionStore, preflight_store


def open_store(root: Path) -> CompanionStore:
    preflight = preflight_store(root, build_id="dev")
    return CompanionStore(root, preflight=preflight)


class FakeAdapter:
    def __init__(self, root: Path, document_instance_id: str, base: str, result: str) -> None:
        self.root = root
        self.document_instance_id = document_instance_id
        self.current_base = base
        self.result = result
        self.apply_count = 0
        self.commit_count = 0
        self.abort_count = 0
        self.dirty = False
        self.valid = True
        self.transaction_open = False

    @contextmanager
    def write_lock(self):
        yield

    def base_fingerprint(self, manifest):
        return self.current_base

    def create_checkpoint(self, manifest, phase):
        path = self.root / f"{manifest.operation_id}-{phase}.FCStd"
        path.write_bytes(phase.encode("ascii"))
        return path

    def begin_transaction(self, label):
        self.transaction_open = True

    def apply_manifest(self, manifest):
        self.apply_count += 1

    def validate_result(self, manifest):
        return ValidationReport(
            result_fingerprint=self.result,
            checks={"shape.valid": self.valid, "body.singleSolid": self.valid},
        )

    def commit_transaction(self):
        self.commit_count += 1
        self.transaction_open = False

    def abort_transaction(self):
        self.abort_count += 1
        self.transaction_open = False

    def restore_checkpoint(self, checkpoint):
        self.current_base = self.expected_base

    def mark_dirty(self):
        self.dirty = True


def fixture():
    snapshot = SemaSnapshot(
        document_instance_id="doc-commit",
        base_revision=0,
        objects=(),
        selection=(),
        active_body=None,
        diagnostics=(),
        version_matrix={"freecad": "1.1.3"},
    )
    manifest = compile_manifest(
        snapshot,
        CandidatePlan(
            task_id="task",
            summary="创建主体",
            proposed_operations=(
                Operation(
                    kind="create_body",
                    target_body="Body",
                    arguments={"nameHint": "Body", "label": "主体"},
                    write_names=("Body",),
                ),
            ),
        ),
    )
    preview = PreviewBundle(
        operation_id=manifest.operation_id,
        manifest_hash=manifest.manifest_hash,
        base_fingerprint=manifest.base_fingerprint,
        preview_result_fingerprint="c" * 64,
        feature_diff=(),
        parameter_diff=(),
        diagnostics=(),
        postconditions=(),
    )
    return manifest, preview


class CommitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_commit_is_exactly_once(self) -> None:
        manifest, preview = fixture()
        store = open_store(self.root / "store")
        approval = ApprovalService(secret=b"d" * 32)
        adapter = FakeAdapter(self.root, manifest.document_instance_id, manifest.base_fingerprint, "c" * 64)
        adapter.expected_base = manifest.base_fingerprint
        coordinator = SafeCommitCoordinator(store, approval, adapter)
        token = approval.mint(manifest, preview)

        first = coordinator.commit(manifest, preview, token)
        second = coordinator.commit(manifest, preview, token)

        self.assertEqual(first.status, "committed")
        self.assertEqual(second.status, "committed")
        self.assertEqual(adapter.apply_count, 1)
        self.assertEqual(adapter.commit_count, 1)
        self.assertTrue(adapter.dirty)
        store.close()

    def test_stale_document_is_blocked_before_checkpoint(self) -> None:
        manifest, preview = fixture()
        store = open_store(self.root / "store")
        approval = ApprovalService(secret=b"d" * 32)
        adapter = FakeAdapter(self.root, manifest.document_instance_id, "f" * 64, "c" * 64)
        adapter.expected_base = manifest.base_fingerprint
        coordinator = SafeCommitCoordinator(store, approval, adapter)
        with self.assertRaises(SemaError) as caught:
            coordinator.commit(manifest, preview, approval.mint(manifest, preview))
        self.assertEqual(caught.exception.code, ErrorCode.STALE_BASE)
        self.assertEqual(adapter.apply_count, 0)
        store.close()

    def test_shadow_mismatch_aborts_transaction(self) -> None:
        manifest, preview = fixture()
        store = open_store(self.root / "store")
        approval = ApprovalService(secret=b"d" * 32)
        adapter = FakeAdapter(self.root, manifest.document_instance_id, manifest.base_fingerprint, "e" * 64)
        adapter.expected_base = manifest.base_fingerprint
        coordinator = SafeCommitCoordinator(store, approval, adapter)
        result = coordinator.commit(manifest, preview, approval.mint(manifest, preview))
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.error["code"], ErrorCode.SHADOW_MISMATCH.value)
        self.assertEqual(adapter.abort_count, 1)
        self.assertEqual(adapter.commit_count, 0)
        store.close()

    def test_unconfirmed_commit_performs_zero_writes(self) -> None:
        manifest, preview = fixture()
        store = open_store(self.root / "store")
        approval = ApprovalService(secret=b"d" * 32)
        adapter = FakeAdapter(self.root, manifest.document_instance_id, manifest.base_fingerprint, "c" * 64)
        coordinator = SafeCommitCoordinator(store, approval, adapter)
        with self.assertRaises(SemaError) as caught:
            coordinator.commit(manifest, preview, "not-a-local-approval-token")
        self.assertEqual(caught.exception.code, ErrorCode.PERMISSION_DENIED)
        self.assertEqual(adapter.apply_count, 0)
        self.assertEqual(adapter.commit_count, 0)
        self.assertEqual(list(self.root.glob("*.FCStd")), [])
        store.close()

    def test_failed_automatic_recovery_is_recorded_and_never_left_committing(self) -> None:
        manifest, preview = fixture()
        store = open_store(self.root / "store")
        approval = ApprovalService(secret=b"d" * 32)

        class RecoveryFailAdapter(FakeAdapter):
            def apply_manifest(self, candidate):
                super().apply_manifest(candidate)
                self.current_base = "a" * 64

            def restore_checkpoint(self, checkpoint):
                raise RuntimeError("restore failed")

        adapter = RecoveryFailAdapter(
            self.root,
            manifest.document_instance_id,
            manifest.base_fingerprint,
            "e" * 64,
        )
        coordinator = SafeCommitCoordinator(store, approval, adapter)
        result = coordinator.commit(manifest, preview, approval.mint(manifest, preview))
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.error["code"], ErrorCode.RECOVERY_REQUIRED.value)
        self.assertFalse(result.recovered)
        self.assertEqual(store.list_incomplete_operations(), ())
        record = store.get_operation(manifest.idempotency_key)
        self.assertEqual(record.status, "blocked")
        store.close()


if __name__ == "__main__":
    unittest.main()
