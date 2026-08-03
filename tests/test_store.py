from __future__ import annotations

from pathlib import Path
import os
import sqlite3
import tempfile
import unittest

from semacad_core.store import CompanionStore


class StoreTests(unittest.TestCase):
    def test_conversation_can_be_saved_disabled_and_cleared(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = CompanionStore(Path(directory))
            try:
                store.save_conversation("doc-1", {"messages": [{"role": "user", "text": "高度 20 mm"}]})
                enabled, state = store.load_conversation("doc-1")
                self.assertTrue(enabled)
                self.assertEqual(state["messages"][0]["text"], "高度 20 mm")
                store.save_conversation("doc-1", state, enabled=False)
                self.assertFalse(store.load_conversation("doc-1")[0])
                store.clear_conversation("doc-1")
                self.assertIsNone(store.load_conversation("doc-1"))
            finally:
                store.close()

    def test_v1_database_is_backed_up_before_revision_migration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "metadata.sqlite"
            connection = sqlite3.connect(database)
            connection.executescript(
                """
                CREATE TABLE documents (
                    document_instance_id TEXT PRIMARY KEY,
                    resource_id TEXT,
                    source_digest TEXT,
                    local_path_hint TEXT,
                    updated_at INTEGER NOT NULL
                );
                PRAGMA user_version = 1;
                """
            )
            connection.close()
            store = CompanionStore(root, build_id="migration-test")
            try:
                columns = {
                    row[1] for row in store._connection.execute("PRAGMA table_info(documents)")
                }
                self.assertIn("base_revision", columns)
                self.assertTrue(
                    (root / "backups/metadata.migration-test.schema-1.sqlite").is_file()
                )
            finally:
                store.close()

    def test_retention_keeps_twenty_confirmed_commits_and_all_pinned_checkpoints(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = CompanionStore(root)
            try:
                for index in range(22):
                    operation_id = f"operation-{index:02d}"
                    store._connection.execute(
                        """
                        INSERT INTO operations(
                            idempotency_key, document_instance_id, operation_id,
                            manifest_hash, status, started_at, finished_at
                        ) VALUES (?, 'doc-retention', ?, ?, 'committed', ?, ?)
                        """,
                        (
                            f"{operation_id}:hash-{index:02d}",
                            operation_id,
                            f"hash-{index:02d}",
                            index,
                            index,
                        ),
                    )
                    for phase in ("pre", "post"):
                        checkpoint = store.checkpoint_root / f"{operation_id}-{phase}.FCStd"
                        checkpoint.write_bytes(f"{operation_id}-{phase}".encode("ascii"))
                        store.register_checkpoint(
                            f"{operation_id}-{phase}",
                            "doc-retention",
                            operation_id,
                            phase,
                            checkpoint,
                            pinned=index == 0 and phase == "pre",
                        )

                removed = store.prune_confirmed_checkpoints("doc-retention")
                self.assertEqual(len(removed), 3)
                remaining = store.list_checkpoints("doc-retention")
                self.assertEqual(len(remaining), 41)
                self.assertTrue(any(item.checkpoint_id == "operation-00-pre" and item.pinned for item in remaining))
                self.assertFalse(any(item.checkpoint_id == "operation-00-post" for item in remaining))
                self.assertFalse(any(item.checkpoint_id.startswith("operation-01-") for item in remaining))
                self.assertTrue(all(Path(item.local_path).is_file() for item in remaining))
            finally:
                store.close()

    def test_incomplete_operation_opens_a_writable_recovery_copy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = CompanionStore(root)
            try:
                checkpoint = store.checkpoint_root / "pre.FCStd"
                checkpoint.write_bytes(b"checkpoint")
                store.register_checkpoint(
                    "pre", "doc-recovery", "operation-recovery", "pre", checkpoint
                )
                idempotency_key = "operation-recovery:manifest"
                store._connection.execute(
                    """
                    INSERT INTO operations(
                        idempotency_key, document_instance_id, operation_id,
                        manifest_hash, status, pre_checkpoint, started_at
                    ) VALUES (?, 'doc-recovery', 'operation-recovery',
                              'manifest', 'committing', ?, 1)
                    """,
                    (idempotency_key, str(checkpoint.resolve())),
                )
                record = store.get_operation(idempotency_key)
                self.assertIsNotNone(record)
                recovery_copy = store.create_recovery_copy(record)
                self.assertEqual(recovery_copy.read_bytes(), b"checkpoint")
                self.assertEqual(os.stat(checkpoint).st_mode & 0o777, 0o400)
                self.assertEqual(os.stat(recovery_copy).st_mode & 0o777, 0o600)
                store.mark_incomplete_recovered(idempotency_key, recovery_copy)
                recovered = store.get_operation(idempotency_key)
                self.assertEqual(recovered.status, "recovered")
                self.assertTrue(recovered.result["recovered"])
                self.assertEqual(recovered.result["recoveryCopy"], str(recovery_copy))
                self.assertEqual(store.list_incomplete_operations(), ())
            finally:
                store.close()

    def test_newer_schema_is_rejected_without_rewriting_database(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "metadata.sqlite"
            connection = sqlite3.connect(database)
            connection.execute("PRAGMA user_version = 99")
            connection.close()
            before = database.read_bytes()
            with self.assertRaisesRegex(RuntimeError, "newer than supported"):
                CompanionStore(root)
            self.assertEqual(database.read_bytes(), before)
