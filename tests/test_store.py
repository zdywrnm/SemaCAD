from __future__ import annotations

from pathlib import Path
import json
import os
import sqlite3
import tempfile
import unittest

from semacad_core.agent_state import AgentMode, AgentRunState, ReasoningEffort
from semacad_core.conversation import (
    AssistantReply,
    ConversationPhase,
    ConversationTurnState,
    ModelingIntent,
)
from semacad_core.store import (
    STORE_SCHEMA_VERSION,
    CompanionStore,
    StorePreflightResult,
    create_store_backup,
    preflight_store,
    restore_store_backup,
)


def open_store(root: Path, *, build_id: str = "dev") -> CompanionStore:
    preflight = preflight_store(root, build_id=build_id)
    return CompanionStore(root, build_id=build_id, preflight=preflight)


class StoreTests(unittest.TestCase):
    def test_v4_global_conversation_round_trips_with_monotonic_messages(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = open_store(root)
            try:
                turn = ConversationTurnState.start(
                    turn_id="turn-1",
                    conversation_id="global",
                    generation=0,
                    prompt="你好 api_key=secret /Users/alice/private.FCStd",
                    mode="normal",
                    reasoning_effort="high",
                )
                store.save_conversation_turn(turn)
                first = store.append_conversation_message(
                    "global", turn_id=turn.turn_id, role="user", content=turn.prompt
                )
                answered = turn.accept_result(AssistantReply("你好，我可以讲解 CAD。"))
                store.save_conversation_turn(answered)
                second = store.append_conversation_message(
                    "global",
                    turn_id=turn.turn_id,
                    role="assistant",
                    content=answered.result.message,
                )
                self.assertEqual((first.sequence, second.sequence), (1, 2))
                self.assertEqual(store.latest_conversation_thread().conversation_id, "global")
                messages = store.list_conversation_messages("global")
                self.assertEqual([item.role for item in messages], ["user", "assistant"])
                self.assertNotIn("secret", messages[0].content)
                self.assertNotIn("/Users/alice", messages[0].content)
                restored = store.load_conversation_turn_states("global")
                self.assertEqual(restored, (answered,))
                encoded = (root / "metadata.sqlite").read_bytes()
                self.assertNotIn(b"reasoning_content", encoded)
                self.assertNotIn(b"approval_token", encoded)
            finally:
                store.close()

    def test_stale_routing_turn_is_cancelled_without_promotion_on_restart(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = open_store(Path(directory))
            try:
                turn = ConversationTurnState.start(
                    turn_id="routing",
                    conversation_id="global",
                    generation=8,
                    prompt="创建一个零件",
                    mode="plan",
                    reasoning_effort="max",
                ).accept_result(ModelingIntent("创建一个零件"))
                store.save_conversation_turn(turn)
                self.assertEqual(store.cancel_stale_routing_turns("global"), 1)
                restored = store.load_conversation_turn_states("global")[0]
                self.assertEqual(restored.phase, ConversationPhase.CANCELLED)
                self.assertIsNone(restored.source_agent_task_id)
            finally:
                store.close()

    def test_manual_backup_is_wal_consistent_and_has_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = open_store(root, build_id="manual-test")
            store.ensure_conversation_thread("global")
            backup = create_store_backup(root, build_id="manual-test")
            try:
                self.assertTrue(backup.is_file())
                self.assertEqual(backup.stat().st_mode & 0o777, 0o400)
                manifest = json.loads(backup.with_suffix(".manifest.json").read_bytes())
                self.assertEqual(manifest["type"], "manual")
                copy = sqlite3.connect(backup)
                self.assertEqual(
                    copy.execute("SELECT conversation_id FROM conversation_threads").fetchone()[0],
                    "global",
                )
                copy.close()
            finally:
                store.close()

    def test_v3_database_is_backed_up_before_v4_migration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "metadata.sqlite"
            connection = sqlite3.connect(database)
            connection.row_factory = sqlite3.Row
            CompanionStore._ensure_v3_schema(connection)
            connection.execute("PRAGMA user_version = 3")
            connection.commit()
            connection.close()
            preflight = preflight_store(root, build_id="v3-to-v4")
            self.assertEqual(preflight.source_schema, 3)
            self.assertTrue(preflight.backup_path.is_file())
            migrated = sqlite3.connect(database)
            tables = {
                row[0]
                for row in migrated.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            self.assertTrue(
                {"conversation_threads", "conversation_turns", "conversation_messages"}
                <= tables
            )
            self.assertEqual(migrated.execute("PRAGMA user_version").fetchone()[0], 4)
            migrated.close()

    def test_conversation_can_be_saved_disabled_and_cleared(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = open_store(Path(directory))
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
            store = open_store(root, build_id="migration-test")
            try:
                columns = {
                    row[1] for row in store._connection.execute("PRAGMA table_info(documents)")
                }
                self.assertIn("base_revision", columns)
                self.assertTrue(
                    (root / "backups/metadata.migration-test.schema-1.sqlite").is_file()
                )
                manifest_path = root / "backups/metadata.migration-test.schema-1.manifest.json"
                manifest = json.loads(manifest_path.read_bytes())
                self.assertEqual(manifest["sourceSchema"], 1)
                self.assertEqual(manifest["targetSchema"], STORE_SCHEMA_VERSION)
                self.assertEqual(manifest["buildId"], "migration-test")
                self.assertEqual(manifest["integrityResult"], "ok")
            finally:
                store.close()

    def test_preflight_backup_includes_uncheckpointed_wal_data(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "metadata.sqlite"
            connection = sqlite3.connect(database)
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA wal_autocheckpoint = 0")
            connection.executescript(
                """
                CREATE TABLE conversations (
                    document_instance_id TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL,
                    state_json BLOB NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                PRAGMA user_version = 2;
                """
            )
            connection.execute(
                "INSERT INTO conversations VALUES ('wal-doc', 1, ?, 1)",
                (b'{"messages":[{"role":"user","text":"WAL only"}]}',),
            )
            connection.commit()
            self.assertTrue(Path(f"{database}-wal").is_file())
            result = preflight_store(root, build_id="wal-test")
            try:
                backup = sqlite3.connect(result.backup_path)
                self.assertEqual(
                    backup.execute(
                        "SELECT document_instance_id FROM conversations"
                    ).fetchone()[0],
                    "wal-doc",
                )
                self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                backup.close()
            finally:
                connection.close()

    def test_v2_conversations_migrate_to_redacted_legacy_events_without_dropping_table(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "metadata.sqlite"
            connection = sqlite3.connect(database)
            connection.executescript(
                """
                CREATE TABLE conversations (
                    document_instance_id TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL,
                    state_json BLOB NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                PRAGMA user_version = 2;
                """
            )
            payload = {
                "messages": [
                    {"role": "user", "text": "创建法兰 token=secret-value"},
                    {"role": "assistant", "text": "计划完成"},
                    {"role": "assistant", "reasoning_content": "raw chain"},
                ]
            }
            connection.execute(
                "INSERT INTO conversations VALUES ('legacy-doc', 1, ?, 123)",
                (json.dumps(payload).encode("utf-8"),),
            )
            connection.commit()
            connection.close()

            store = open_store(root, build_id="legacy-test")
            try:
                runs = store.list_agent_runs("legacy-doc")
                self.assertEqual(len(runs), 1)
                events = store.list_agent_events(runs[0].task_id)
                self.assertEqual([event.event_type for event in events], ["legacy_user", "legacy_assistant"])
                self.assertNotIn("secret-value", events[0].message)
                self.assertNotIn("raw chain", " ".join(event.message for event in events))
                self.assertIsNotNone(store.load_conversation("legacy-doc"))
            finally:
                store.close()

    def test_agent_run_persists_only_safe_projection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = open_store(Path(directory))
            try:
                state = AgentRunState.start(
                    task_id="task-safe",
                    document_instance_id="doc-safe",
                    base_revision=7,
                    prompt="创建法兰 Authorization: Bearer private-token",
                    mode=AgentMode.DIRECT,
                    reasoning_effort=ReasoningEffort.MAX,
                )
                store.save_agent_run(state)
                record = store.get_agent_run("task-safe")
                self.assertIsNotNone(record)
                self.assertEqual(record.mode, AgentMode.DIRECT)
                self.assertEqual(record.reasoning_effort, ReasoningEffort.MAX)
                self.assertNotIn("private-token", record.prompt)
                events = store.list_agent_events("task-safe")
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0].message, "正在生成计划")
                columns = {
                    row[1] for row in store._connection.execute("PRAGMA table_info(agent_events)")
                }
                self.assertNotIn("reasoning_content", columns)
                self.assertNotIn("approval_token", columns)
            finally:
                store.close()

    def test_agent_run_preserves_long_visible_prompt_for_restart_revision(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = open_store(Path(directory))
            try:
                prompt = (
                    "创建六孔法兰；外径80毫米、厚10毫米、节圆半径25毫米、孔径6毫米。"
                    + ("保留完整参数说明。" * 100)
                    + " api_key=private-token /Users/alice/private.FCStd"
                )
                state = AgentRunState.start(
                    task_id="task-long-prompt",
                    document_instance_id="doc-safe",
                    base_revision=7,
                    prompt=prompt,
                    mode=AgentMode.PLAN,
                    reasoning_effort=ReasoningEffort.HIGH,
                )
                store.save_agent_run(state)

                restored = store.load_agent_run_state("task-long-prompt")
                self.assertIsNotNone(restored)
                self.assertGreater(len(restored.prompt), 512)
                self.assertIn("节圆半径25毫米", restored.prompt)
                self.assertIn("保留完整参数说明", restored.prompt)
                self.assertNotIn("private-token", restored.prompt)
                self.assertNotIn("/Users/alice", restored.prompt)
                self.assertLessEqual(len(restored.prompt), 16_384)
            finally:
                store.close()

    def test_restore_preserves_current_database_before_compatible_restore(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_database = root / "metadata.sqlite"
            connection = sqlite3.connect(old_database)
            connection.execute("CREATE TABLE marker(value TEXT)")
            connection.execute("INSERT INTO marker VALUES ('old')")
            connection.execute("PRAGMA user_version = 1")
            connection.commit()
            connection.close()
            preflight = preflight_store(root, build_id="restore-source")
            backup_path = preflight.backup_path

            store = CompanionStore(root, build_id="restore-source", preflight=preflight)
            store._connection.execute("CREATE TABLE current_marker(value TEXT)")
            store._connection.execute("INSERT INTO current_marker VALUES ('current')")
            store.close()

            recovery = restore_store_backup(root, backup_path, build_id="restore-test")
            self.assertTrue(recovery.is_file())
            preserved = sqlite3.connect(recovery)
            self.assertEqual(
                preserved.execute("SELECT value FROM current_marker").fetchone()[0], "current"
            )
            preserved.close()
            restored = sqlite3.connect(root / "metadata.sqlite")
            self.assertEqual(restored.execute("SELECT value FROM marker").fetchone()[0], "old")
            self.assertEqual(
                restored.execute("PRAGMA user_version").fetchone()[0],
                STORE_SCHEMA_VERSION,
            )
            restored.close()

    def test_retention_keeps_twenty_confirmed_commits_and_all_pinned_checkpoints(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = open_store(root)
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
            store = open_store(root)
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
                preflight_store(root, build_id="newer-test")
            self.assertEqual(database.read_bytes(), before)

    def test_constructor_never_performs_a_missing_preflight_migration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "metadata.sqlite"
            connection = sqlite3.connect(database)
            connection.execute("PRAGMA user_version = 2")
            connection.close()
            before = database.read_bytes()
            claimed = StorePreflightResult(
                2, STORE_SCHEMA_VERSION, "dev", None, None, None, "ok"
            )
            with self.assertRaisesRegex(RuntimeError, "migrated by preflight"):
                CompanionStore(root, preflight=claimed)
            self.assertEqual(database.read_bytes(), before)
