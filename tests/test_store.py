from __future__ import annotations

from pathlib import Path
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
