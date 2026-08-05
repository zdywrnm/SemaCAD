from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .agent_state import (
    AgentMode,
    AgentPhase,
    AgentRunState,
    ReasoningEffort,
    SafeAgentEvent,
    sanitize_agent_message,
)
from .canonical import canonical_bytes
from .conversation import (
    AssistantReply,
    Clarification,
    ConversationPhase,
    ConversationTurnState,
    InteractionMode,
    ModelingIntent,
    sanitize_visible_message,
)
from .protocol import CandidatePlan, CommitResult, OperationManifest


STORE_SCHEMA_VERSION = 4
_SAFE_BUILD_ID = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


@dataclass(frozen=True, slots=True)
class OperationRecord:
    idempotency_key: str
    document_instance_id: str
    operation_id: str
    manifest_hash: str
    status: str
    pre_checkpoint: str | None
    post_checkpoint: str | None
    result: Mapping[str, Any] | None
    error: Mapping[str, Any] | None


@dataclass(frozen=True, slots=True)
class CheckpointRecord:
    checkpoint_id: str
    document_instance_id: str
    operation_id: str | None
    phase: str
    local_path: str
    pinned: bool
    created_at: int


@dataclass(frozen=True, slots=True)
class AgentRunRecord:
    task_id: str
    document_instance_id: str
    base_revision: int
    generation: int
    candidate_revision: int
    provider_revision: int
    harness_revision: int
    auto_replan_count: int
    mode: AgentMode
    reasoning_effort: ReasoningEffort
    phase: AgentPhase
    prompt: str
    plan: Mapping[str, Any] | None
    preview_summary: str | None
    preview_hash: str | None
    created_at: int
    updated_at: int


@dataclass(frozen=True, slots=True)
class AgentEventRecord:
    task_id: str
    sequence: int
    generation: int
    event_type: str
    message: str
    elapsed_ms: int | None
    created_at: int


@dataclass(frozen=True, slots=True)
class ConversationThreadRecord:
    conversation_id: str
    enabled: bool
    created_at: int
    updated_at: int


@dataclass(frozen=True, slots=True)
class ConversationTurnRecord:
    turn_id: str
    conversation_id: str
    generation: int
    mode: InteractionMode
    reasoning_effort: ReasoningEffort
    phase: ConversationPhase
    prompt: str
    document_instance_hint: str | None
    source_agent_task_id: str | None
    result_kind: str | None
    result_text: str | None
    created_at: int
    updated_at: int


@dataclass(frozen=True, slots=True)
class ConversationMessageRecord:
    conversation_id: str
    sequence: int
    turn_id: str | None
    role: str
    content: str
    created_at: int


@dataclass(frozen=True, slots=True)
class StorePreflightResult:
    source_schema: int
    target_schema: int
    build_id: str
    backup_path: Path | None
    manifest_path: Path | None
    database_sha256: str | None
    integrity_result: str | None


def _validate_build_id(build_id: str) -> str:
    if not _SAFE_BUILD_ID.fullmatch(build_id):
        raise ValueError("build_id must contain only letters, numbers, dot, underscore, or hyphen")
    return build_id


def _safe_json(value: Any) -> Any:
    if isinstance(value, str):
        return sanitize_agent_message(value)
    if isinstance(value, Mapping):
        return {str(key): _safe_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_json(item) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return sanitize_agent_message(value)


def _database_schema(database_path: Path) -> int:
    connection = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
    try:
        return int(connection.execute("PRAGMA user_version").fetchone()[0])
    finally:
        connection.close()


def _sqlite_backup(source: Path, destination: Path) -> str:
    temporary = destination.with_name(f".{destination.name}.{time.time_ns()}.tmp")
    source_connection = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    destination_connection = sqlite3.connect(temporary)
    try:
        source_connection.backup(destination_connection)
        integrity = str(destination_connection.execute("PRAGMA integrity_check").fetchone()[0])
        if integrity.lower() != "ok":
            raise RuntimeError(f"Companion Store integrity check failed: {integrity}")
        destination_connection.commit()
    except Exception:
        destination_connection.close()
        source_connection.close()
        temporary.unlink(missing_ok=True)
        raise
    else:
        destination_connection.close()
        source_connection.close()
    with temporary.open("rb") as handle:
        os.fsync(handle.fileno())
    os.chmod(temporary, 0o400)
    os.replace(temporary, destination)
    return integrity


def preflight_store(root: Path, *, build_id: str) -> StorePreflightResult:
    """Inspect, back up, integrity-check, and migrate before Store construction."""

    checked_build = _validate_build_id(build_id)
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    backup_root = root / "backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    os.chmod(backup_root, 0o700)
    database_path = root / "metadata.sqlite"
    if not database_path.exists():
        _migrate_database(database_path)
        return StorePreflightResult(
            0, STORE_SCHEMA_VERSION, checked_build, None, None, None, "ok"
        )

    source_schema = _database_schema(database_path)
    if source_schema > STORE_SCHEMA_VERSION:
        raise RuntimeError(
            f"Companion Store schema {source_schema} is newer than supported {STORE_SCHEMA_VERSION}"
        )
    if source_schema == STORE_SCHEMA_VERSION:
        validation = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
        try:
            integrity = str(validation.execute("PRAGMA integrity_check").fetchone()[0])
        finally:
            validation.close()
        if integrity.lower() != "ok":
            raise RuntimeError(f"Companion Store integrity check failed: {integrity}")
        return StorePreflightResult(
            source_schema, STORE_SCHEMA_VERSION, checked_build, None, None, None, integrity
        )

    backup_path = backup_root / f"metadata.{checked_build}.schema-{source_schema}.sqlite"
    manifest_path = backup_path.with_suffix(".manifest.json")
    if not backup_path.exists():
        integrity = _sqlite_backup(database_path, backup_path)
        digest = hashlib.sha256(backup_path.read_bytes()).hexdigest()
        manifest = canonical_bytes(
            {
                "backup": backup_path.name,
                "buildId": checked_build,
                "createdAt": int(time.time()),
                "databaseSha256": digest,
                "integrityResult": integrity,
                "sourceSchema": source_schema,
                "targetSchema": STORE_SCHEMA_VERSION,
            }
        )
        temporary_manifest = manifest_path.with_name(
            f".{manifest_path.name}.{time.time_ns()}.tmp"
        )
        temporary_manifest.write_bytes(manifest)
        with temporary_manifest.open("rb") as handle:
            os.fsync(handle.fileno())
        os.chmod(temporary_manifest, 0o400)
        os.replace(temporary_manifest, manifest_path)
        directory_fd = os.open(backup_root, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    else:
        integrity_connection = sqlite3.connect(f"file:{backup_path}?mode=ro", uri=True)
        try:
            integrity = str(integrity_connection.execute("PRAGMA integrity_check").fetchone()[0])
        finally:
            integrity_connection.close()
        digest = hashlib.sha256(backup_path.read_bytes()).hexdigest()
        if not manifest_path.exists():
            raise RuntimeError("Companion Store migration backup manifest is missing")
        manifest = json.loads(manifest_path.read_bytes())
        if (
            manifest.get("databaseSha256") != digest
            or manifest.get("sourceSchema") != source_schema
            or manifest.get("targetSchema") != STORE_SCHEMA_VERSION
            or manifest.get("buildId") != checked_build
            or integrity.lower() != "ok"
        ):
            raise RuntimeError("Companion Store migration backup verification failed")

    _migrate_database(database_path)
    return StorePreflightResult(
        source_schema,
        STORE_SCHEMA_VERSION,
        checked_build,
        backup_path,
        manifest_path,
        digest,
        integrity,
    )


def create_store_backup(root: Path, *, build_id: str) -> Path:
    """Create a user-requested WAL-consistent Store backup plus integrity manifest."""

    checked_build = _validate_build_id(build_id)
    database_path = root / "metadata.sqlite"
    if not database_path.is_file():
        raise FileNotFoundError("Companion Store database does not exist")
    backup_root = root / "backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    os.chmod(backup_root, 0o700)
    source_schema = _database_schema(database_path)
    timestamp = time.time_ns()
    destination = backup_root / (
        f"metadata.manual.{checked_build}.{timestamp}.schema-{source_schema}.sqlite"
    )
    integrity = _sqlite_backup(database_path, destination)
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    manifest_path = destination.with_suffix(".manifest.json")
    temporary = manifest_path.with_name(f".{manifest_path.name}.{timestamp}.tmp")
    temporary.write_bytes(
        canonical_bytes(
            {
                "backup": destination.name,
                "buildId": checked_build,
                "createdAt": int(time.time()),
                "databaseSha256": digest,
                "integrityResult": integrity,
                "sourceSchema": source_schema,
                "targetSchema": STORE_SCHEMA_VERSION,
                "type": "manual",
            }
        )
    )
    with temporary.open("rb") as handle:
        os.fsync(handle.fileno())
    os.chmod(temporary, 0o400)
    os.replace(temporary, manifest_path)
    directory_fd = os.open(backup_root, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
    return destination


def restore_store_backup(root: Path, backup_path: Path, *, build_id: str) -> Path:
    """Atomically restore a compatible backup after preserving the current database."""

    checked_build = _validate_build_id(build_id)
    database_path = root / "metadata.sqlite"
    backup_root = (root / "backups").resolve()
    candidate = backup_path.resolve()
    try:
        candidate.relative_to(backup_root)
    except ValueError as error:
        raise ValueError("restore source must be inside the Companion Store backups directory") from error
    if not candidate.is_file():
        raise FileNotFoundError(f"backup does not exist: {candidate}")
    candidate_schema = _database_schema(candidate)
    if candidate_schema > STORE_SCHEMA_VERSION:
        raise RuntimeError(
            f"Companion Store schema {candidate_schema} is newer than supported {STORE_SCHEMA_VERSION}"
        )
    validation = sqlite3.connect(f"file:{candidate}?mode=ro", uri=True)
    try:
        integrity = str(validation.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        validation.close()
    if integrity.lower() != "ok":
        raise RuntimeError(f"Companion Store restore integrity check failed: {integrity}")

    recovery_path: Path | None = None
    if database_path.exists():
        current_schema = _database_schema(database_path)
        recovery_path = backup_root / (
            f"metadata.before-restore.{checked_build}.{time.time_ns()}.schema-{current_schema}.sqlite"
        )
        _sqlite_backup(database_path, recovery_path)

    replacement = root / f".metadata.restore.{time.time_ns()}.sqlite"
    try:
        _sqlite_backup(candidate, replacement)
        os.chmod(replacement, 0o600)
        # Migrate and validate the replacement in isolation. The active database
        # remains byte-for-byte unchanged if compatibility migration fails.
        _migrate_database(replacement)
        replacement_validation = sqlite3.connect(
            f"file:{replacement}?mode=ro", uri=True
        )
        try:
            replacement_integrity = str(
                replacement_validation.execute("PRAGMA integrity_check").fetchone()[0]
            )
            replacement_schema = int(
                replacement_validation.execute("PRAGMA user_version").fetchone()[0]
            )
        finally:
            replacement_validation.close()
        if replacement_integrity.lower() != "ok" or replacement_schema != STORE_SCHEMA_VERSION:
            raise RuntimeError("Companion Store restored database validation failed")
        os.replace(replacement, database_path)
        for suffix in ("-wal", "-shm"):
            Path(f"{database_path}{suffix}").unlink(missing_ok=True)
        directory_fd = os.open(root, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except Exception:
        replacement.unlink(missing_ok=True)
        raise
    return recovery_path if recovery_path is not None else database_path


class CompanionStore:
    def __init__(
        self,
        root: Path,
        *,
        build_id: str = "dev",
        preflight: StorePreflightResult,
    ) -> None:
        self.root = root
        self.build_id = _validate_build_id(build_id)
        self.database_path = root / "metadata.sqlite"
        self.checkpoint_root = root / "checkpoints"
        self.preview_root = root / "previews"
        self.attachment_root = root / "attachments"
        self.backup_root = root / "backups"
        self.recovery_root = root / "recovery"
        self._prepare_directories()
        self.preflight = preflight
        if self.preflight.build_id != self.build_id:
            raise ValueError("Companion Store preflight build does not match the requested build")
        if self.preflight.target_schema != STORE_SCHEMA_VERSION:
            raise ValueError("Companion Store preflight target schema is incompatible")
        self._connection = sqlite3.connect(self.database_path, timeout=30, isolation_level=None)
        self._connection.row_factory = sqlite3.Row
        current = int(self._connection.execute("PRAGMA user_version").fetchone()[0])
        if current != STORE_SCHEMA_VERSION:
            self._connection.close()
            raise RuntimeError("Companion Store must be migrated by preflight before opening")
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")
        os.chmod(self.database_path, 0o600)

    def close(self) -> None:
        self._connection.close()

    def _prepare_directories(self) -> None:
        for path in (
            self.root,
            self.checkpoint_root,
            self.preview_root,
            self.attachment_root,
            self.backup_root,
            self.recovery_root,
        ):
            path.mkdir(parents=True, exist_ok=True)
            os.chmod(path, 0o700)

    @staticmethod
    def _migrate_connection(connection: sqlite3.Connection) -> None:
        current = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if current > STORE_SCHEMA_VERSION:
            raise RuntimeError(
                f"Companion Store schema {current} is newer than supported {STORE_SCHEMA_VERSION}"
            )
        connection.execute("BEGIN IMMEDIATE")
        try:
            if current < 2:
                CompanionStore._ensure_v2_schema(connection)
                current = 2
            if current < 3:
                CompanionStore._ensure_v3_schema(connection)
                CompanionStore._migrate_legacy_conversations(connection)
                current = 3
            if current < 4:
                CompanionStore._ensure_v4_schema(connection)
                current = 4
            connection.execute(f"PRAGMA user_version = {STORE_SCHEMA_VERSION}")
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise

    @staticmethod
    def _ensure_v2_schema(connection: sqlite3.Connection) -> None:
        statements = (
            """
            CREATE TABLE IF NOT EXISTS documents (
                document_instance_id TEXT PRIMARY KEY,
                resource_id TEXT,
                source_digest TEXT,
                local_path_hint TEXT,
                base_revision INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS operations (
                idempotency_key TEXT PRIMARY KEY,
                document_instance_id TEXT NOT NULL,
                operation_id TEXT NOT NULL,
                manifest_hash TEXT NOT NULL,
                status TEXT NOT NULL,
                pre_checkpoint TEXT,
                post_checkpoint TEXT,
                result_json BLOB,
                error_json BLOB,
                started_at INTEGER NOT NULL,
                finished_at INTEGER
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS checkpoints (
                checkpoint_id TEXT PRIMARY KEY,
                document_instance_id TEXT NOT NULL,
                operation_id TEXT,
                phase TEXT NOT NULL,
                local_path TEXT NOT NULL,
                pinned INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS conversations (
                document_instance_id TEXT PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 1,
                state_json BLOB NOT NULL,
                updated_at INTEGER NOT NULL
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS operations_document_status
            ON operations(document_instance_id, status, started_at DESC)
            """,
            """
            CREATE INDEX IF NOT EXISTS checkpoints_document_created
            ON checkpoints(document_instance_id, created_at DESC)
            """,
        )
        for statement in statements:
            connection.execute(statement)
        columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(documents)")
        }
        if "base_revision" not in columns:
            connection.execute(
                "ALTER TABLE documents ADD COLUMN base_revision INTEGER NOT NULL DEFAULT 0"
            )

    @staticmethod
    def _ensure_v3_schema(connection: sqlite3.Connection) -> None:
        # Running this for a fresh database also creates the v2 compatibility tables.
        CompanionStore._ensure_v2_schema(connection)
        statements = (
            """
            CREATE TABLE IF NOT EXISTS agent_runs (
                task_id TEXT PRIMARY KEY,
                document_instance_id TEXT NOT NULL,
                base_revision INTEGER NOT NULL,
                generation INTEGER NOT NULL,
                mode TEXT NOT NULL CHECK(mode IN ('plan', 'direct')),
                reasoning_effort TEXT NOT NULL CHECK(reasoning_effort IN ('low', 'high', 'max')),
                phase TEXT NOT NULL,
                prompt TEXT NOT NULL,
                plan_json BLOB,
                preview_summary TEXT,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS agent_events (
                task_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                generation INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                message TEXT NOT NULL,
                elapsed_ms INTEGER,
                created_at INTEGER NOT NULL,
                PRIMARY KEY(task_id, sequence),
                FOREIGN KEY(task_id) REFERENCES agent_runs(task_id) ON DELETE CASCADE
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS agent_runs_document_updated
            ON agent_runs(document_instance_id, updated_at DESC)
            """,
            """
            CREATE INDEX IF NOT EXISTS agent_events_task_sequence
            ON agent_events(task_id, sequence)
            """,
        )
        for statement in statements:
            connection.execute(statement)

    @staticmethod
    def _ensure_v4_schema(connection: sqlite3.Connection) -> None:
        CompanionStore._ensure_v3_schema(connection)
        agent_columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(agent_runs)")
        }
        additions = (
            ("candidate_revision", "INTEGER NOT NULL DEFAULT 0"),
            ("provider_revision", "INTEGER NOT NULL DEFAULT 0"),
            ("harness_revision", "INTEGER NOT NULL DEFAULT 0"),
            ("auto_replan_count", "INTEGER NOT NULL DEFAULT 0"),
            ("preview_hash", "TEXT"),
        )
        for name, declaration in additions:
            if name not in agent_columns:
                connection.execute(f"ALTER TABLE agent_runs ADD COLUMN {name} {declaration}")
        statements = (
            """
            CREATE TABLE IF NOT EXISTS conversation_threads (
                conversation_id TEXT PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0, 1)),
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS conversation_turns (
                turn_id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                generation INTEGER NOT NULL CHECK(generation >= 0),
                mode TEXT NOT NULL CHECK(mode IN ('normal', 'plan')),
                reasoning_effort TEXT NOT NULL CHECK(reasoning_effort IN ('low', 'high', 'max')),
                phase TEXT NOT NULL CHECK(phase IN (
                    'ROUTING', 'CLARIFICATION_REQUIRED', 'ANSWERED',
                    'PROMOTED', 'BLOCKED', 'CANCELLED'
                )),
                prompt TEXT NOT NULL CHECK(length(prompt) BETWEEN 1 AND 16384),
                document_instance_hint TEXT,
                source_agent_task_id TEXT,
                result_kind TEXT CHECK(result_kind IS NULL OR result_kind IN (
                    'assistant_reply', 'clarification', 'modeling_intent'
                )),
                result_text TEXT CHECK(result_text IS NULL OR length(result_text) BETWEEN 1 AND 16384),
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                FOREIGN KEY(conversation_id) REFERENCES conversation_threads(conversation_id)
                    ON DELETE CASCADE,
                FOREIGN KEY(source_agent_task_id) REFERENCES agent_runs(task_id)
                    ON DELETE SET NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS conversation_messages (
                conversation_id TEXT NOT NULL,
                sequence INTEGER NOT NULL CHECK(sequence >= 1),
                turn_id TEXT,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content TEXT NOT NULL CHECK(length(content) BETWEEN 1 AND 16384),
                created_at INTEGER NOT NULL,
                PRIMARY KEY(conversation_id, sequence),
                FOREIGN KEY(conversation_id) REFERENCES conversation_threads(conversation_id)
                    ON DELETE CASCADE,
                FOREIGN KEY(turn_id) REFERENCES conversation_turns(turn_id)
                    ON DELETE SET NULL
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS conversation_turns_thread_generation
            ON conversation_turns(conversation_id, generation, created_at)
            """,
            """
            CREATE INDEX IF NOT EXISTS conversation_turns_document_updated
            ON conversation_turns(document_instance_hint, updated_at DESC)
            """,
            """
            CREATE INDEX IF NOT EXISTS conversation_messages_thread_sequence
            ON conversation_messages(conversation_id, sequence)
            """,
        )
        for statement in statements:
            connection.execute(statement)

    @staticmethod
    def _migrate_legacy_conversations(connection: sqlite3.Connection) -> None:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'conversations'"
        ).fetchone()
        if table is None:
            return
        rows = connection.execute(
            "SELECT document_instance_id, state_json, updated_at FROM conversations"
        ).fetchall()
        for row in rows:
            document_id = str(row["document_instance_id"])
            try:
                state = json.loads(row["state_json"])
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            messages = state.get("messages", []) if isinstance(state, Mapping) else []
            if not isinstance(messages, list):
                continue
            safe_messages: list[tuple[str, str]] = []
            for item in messages:
                if not isinstance(item, Mapping):
                    continue
                role = str(item.get("role", "event"))
                if role not in {"user", "assistant", "system", "tool"}:
                    role = "event"
                raw_text = item.get("text", item.get("content"))
                if not isinstance(raw_text, str) or not raw_text.strip():
                    continue
                safe_messages.append((role, sanitize_agent_message(raw_text)))
            if not safe_messages:
                continue
            task_id = "legacy-" + hashlib.sha256(document_id.encode("utf-8")).hexdigest()[:24]
            updated_at = int(row["updated_at"])
            prompt = next(
                (message for role, message in safe_messages if role == "user"),
                "Legacy conversation",
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO agent_runs(
                    task_id, document_instance_id, base_revision, generation,
                    mode, reasoning_effort, phase, prompt, created_at, updated_at
                ) VALUES (?, ?, 0, 0, 'plan', 'high', 'IDLE', ?, ?, ?)
                """,
                (task_id, document_id, prompt, updated_at, updated_at),
            )
            for sequence, (role, message) in enumerate(safe_messages, start=1):
                connection.execute(
                    """
                    INSERT OR IGNORE INTO agent_events(
                        task_id, sequence, generation, event_type, message, created_at
                    ) VALUES (?, ?, 0, ?, ?, ?)
                    """,
                    (task_id, sequence, f"legacy_{role}", message, updated_at),
                )

    def upsert_document(
        self,
        document_instance_id: str,
        *,
        resource_id: str | None,
        source_digest: str | None,
        local_path_hint: str | None,
        base_revision: int = 0,
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO documents(
                document_instance_id, resource_id, source_digest, local_path_hint,
                base_revision, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(document_instance_id) DO UPDATE SET
                resource_id = excluded.resource_id,
                source_digest = excluded.source_digest,
                local_path_hint = excluded.local_path_hint,
                base_revision = excluded.base_revision,
                updated_at = excluded.updated_at
            """,
            (
                document_instance_id,
                resource_id,
                source_digest,
                local_path_hint,
                base_revision,
                int(time.time()),
            ),
        )

    def find_document_instance(
        self,
        *,
        resource_id: str | None,
        source_digest: str | None,
    ) -> tuple[str, int] | None:
        if resource_id:
            row = self._connection.execute(
                """
                SELECT document_instance_id, base_revision FROM documents
                WHERE resource_id = ? ORDER BY updated_at DESC LIMIT 1
                """,
                (resource_id,),
            ).fetchone()
        elif source_digest:
            row = self._connection.execute(
                """
                SELECT document_instance_id, base_revision FROM documents
                WHERE source_digest = ? ORDER BY updated_at DESC LIMIT 1
                """,
                (source_digest,),
            ).fetchone()
        else:
            return None
        if row is None:
            return None
        return str(row["document_instance_id"]), int(row["base_revision"])

    def get_operation(self, idempotency_key: str) -> OperationRecord | None:
        row = self._connection.execute(
            "SELECT * FROM operations WHERE idempotency_key = ?", (idempotency_key,)
        ).fetchone()
        if row is None:
            return None
        return self._row_to_operation(row)

    def begin_operation(self, manifest: OperationManifest, pre_checkpoint: str) -> OperationRecord:
        now = int(time.time())
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            existing = self._connection.execute(
                "SELECT * FROM operations WHERE idempotency_key = ?", (manifest.idempotency_key,)
            ).fetchone()
            if existing is None:
                self._connection.execute(
                    """
                    INSERT INTO operations(
                        idempotency_key, document_instance_id, operation_id, manifest_hash,
                        status, pre_checkpoint, started_at
                    ) VALUES (?, ?, ?, ?, 'committing', ?, ?)
                    """,
                    (
                        manifest.idempotency_key,
                        manifest.document_instance_id,
                        manifest.operation_id,
                        manifest.manifest_hash,
                        pre_checkpoint,
                        now,
                    ),
                )
                existing = self._connection.execute(
                    "SELECT * FROM operations WHERE idempotency_key = ?", (manifest.idempotency_key,)
                ).fetchone()
            self._connection.execute("COMMIT")
        except Exception:
            self._connection.execute("ROLLBACK")
            raise
        return self._row_to_operation(existing)

    def finish_operation(self, result: CommitResult) -> None:
        payload = canonical_bytes(result.to_dict())
        self._connection.execute(
            """
            UPDATE operations
            SET status = ?, post_checkpoint = ?, result_json = ?, error_json = ?, finished_at = ?
            WHERE idempotency_key = ?
            """,
            (
                result.status,
                result.post_checkpoint,
                payload,
                canonical_bytes(dict(result.error)) if result.error else None,
                int(time.time()),
                f"{result.operation_id}:{result.manifest_hash}",
            ),
        )
        if result.status == "committed":
            row = self._connection.execute(
                "SELECT document_instance_id FROM operations WHERE idempotency_key = ?",
                (f"{result.operation_id}:{result.manifest_hash}",),
            ).fetchone()
            if row is not None:
                self.prune_confirmed_checkpoints(str(row["document_instance_id"]))

    def list_incomplete_operations(self) -> tuple[OperationRecord, ...]:
        rows = self._connection.execute(
            "SELECT * FROM operations WHERE status = 'committing' ORDER BY started_at"
        ).fetchall()
        return tuple(self._row_to_operation(row) for row in rows)

    def register_checkpoint(
        self,
        checkpoint_id: str,
        document_instance_id: str,
        operation_id: str | None,
        phase: str,
        local_path: Path,
        *,
        pinned: bool = False,
    ) -> None:
        resolved = self._validated_managed_path(local_path, self.checkpoint_root)
        if not resolved.is_file():
            raise FileNotFoundError(f"checkpoint does not exist: {local_path}")
        os.chmod(resolved, 0o400)
        self._connection.execute(
            """
            INSERT INTO checkpoints(
                checkpoint_id, document_instance_id, operation_id, phase,
                local_path, pinned, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                checkpoint_id,
                document_instance_id,
                operation_id,
                phase,
                str(resolved),
                1 if pinned else 0,
                int(time.time()),
            ),
        )

    def list_checkpoints(
        self, document_instance_id: str | None = None
    ) -> tuple[CheckpointRecord, ...]:
        if document_instance_id is None:
            rows = self._connection.execute(
                "SELECT * FROM checkpoints ORDER BY created_at DESC, checkpoint_id DESC"
            ).fetchall()
        else:
            rows = self._connection.execute(
                """
                SELECT * FROM checkpoints WHERE document_instance_id = ?
                ORDER BY created_at DESC, checkpoint_id DESC
                """,
                (document_instance_id,),
            ).fetchall()
        return tuple(self._row_to_checkpoint(row) for row in rows)

    def set_checkpoint_pinned(self, checkpoint_id: str, pinned: bool) -> None:
        cursor = self._connection.execute(
            "UPDATE checkpoints SET pinned = ? WHERE checkpoint_id = ?",
            (1 if pinned else 0, checkpoint_id),
        )
        if cursor.rowcount != 1:
            raise KeyError(f"unknown checkpoint: {checkpoint_id}")

    def prune_confirmed_checkpoints(
        self,
        document_instance_id: str,
        *,
        keep_confirmed_commits: int = 20,
    ) -> tuple[Path, ...]:
        if keep_confirmed_commits < 1:
            raise ValueError("at least one confirmed commit must be retained")
        operations = self._connection.execute(
            """
            SELECT operation_id FROM operations
            WHERE document_instance_id = ? AND status = 'committed'
            ORDER BY finished_at DESC, started_at DESC, idempotency_key DESC
            """,
            (document_instance_id,),
        ).fetchall()
        stale_ids = tuple(str(row["operation_id"]) for row in operations[keep_confirmed_commits:])
        if not stale_ids:
            return ()
        placeholders = ",".join("?" for _ in stale_ids)
        rows = self._connection.execute(
            f"""
            SELECT * FROM checkpoints
            WHERE document_instance_id = ? AND pinned = 0
              AND operation_id IN ({placeholders})
            ORDER BY created_at, checkpoint_id
            """,
            (document_instance_id, *stale_ids),
        ).fetchall()
        removed: list[Path] = []
        for row in rows:
            path = self._validated_managed_path(
                Path(str(row["local_path"])), self.checkpoint_root
            )
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            self._connection.execute(
                "DELETE FROM checkpoints WHERE checkpoint_id = ? AND pinned = 0",
                (str(row["checkpoint_id"]),),
            )
            removed.append(path)
        return tuple(removed)

    def create_recovery_copy(self, record: OperationRecord) -> Path:
        current = self.get_operation(record.idempotency_key)
        if current is None or current.status != "committing":
            raise ValueError("operation is no longer awaiting crash recovery")
        if not current.pre_checkpoint:
            raise FileNotFoundError("incomplete operation has no pre-commit checkpoint")
        source = self._validated_managed_path(
            Path(current.pre_checkpoint), self.checkpoint_root
        )
        if not source.is_file():
            raise FileNotFoundError(f"pre-commit checkpoint is missing: {source}")
        digest = hashlib.sha256(current.idempotency_key.encode("utf-8")).hexdigest()[:12]
        destination = self.recovery_root / f"recovery-{digest}-{time.time_ns()}.FCStd"
        shutil.copy2(source, destination)
        os.chmod(destination, 0o600)
        return destination.resolve()

    def mark_incomplete_recovered(self, idempotency_key: str, recovery_copy: Path) -> None:
        record = self.get_operation(idempotency_key)
        if record is None or record.status != "committing":
            raise ValueError("operation is no longer awaiting crash recovery")
        resolved = self._validated_managed_path(recovery_copy, self.recovery_root)
        if not resolved.is_file():
            raise FileNotFoundError(f"recovery copy is missing: {resolved}")
        payload = canonical_bytes(
            {
                "manifestHash": record.manifest_hash,
                "operationId": record.operation_id,
                "preCheckpoint": record.pre_checkpoint,
                "recovered": True,
                "recoveryCopy": str(resolved),
                "schemaVersion": "semacad.protocol.v1",
                "status": "recovered",
            }
        )
        cursor = self._connection.execute(
            """
            UPDATE operations
            SET status = 'recovered', result_json = ?, finished_at = ?
            WHERE idempotency_key = ? AND status = 'committing'
            """,
            (payload, int(time.time()), idempotency_key),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("incomplete operation changed while recovery was opening")

    def storage_bytes(self) -> int:
        total = 0
        for root, _, files in os.walk(self.root):
            for name in files:
                try:
                    total += (Path(root) / name).stat().st_size
                except FileNotFoundError:
                    continue
        return total

    def save_agent_run(self, state: AgentRunState) -> None:
        """Persist only the safe run projection and its already-sanitized timeline."""

        now = int(time.time())
        plan_payload = (
            canonical_bytes(_safe_json(state.candidate_plan.to_dict()))
            if state.candidate_plan is not None
            else None
        )
        # A modeling request is visible conversation text, not a short timeline
        # diagnostic. Preserve its complete safe projection so a restarted plan
        # revision retains every explicit dimension.
        prompt = sanitize_visible_message(state.prompt)
        preview_summary = (
            sanitize_agent_message(state.preview_summary)
            if state.preview_summary is not None
            else None
        )
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            self._connection.execute(
                """
                INSERT INTO agent_runs(
                    task_id, document_instance_id, base_revision, generation,
                    candidate_revision, provider_revision, harness_revision,
                    auto_replan_count,
                    mode, reasoning_effort, phase, prompt, plan_json,
                    preview_summary, preview_hash, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    document_instance_id = excluded.document_instance_id,
                    base_revision = excluded.base_revision,
                    generation = excluded.generation,
                    candidate_revision = excluded.candidate_revision,
                    provider_revision = excluded.provider_revision,
                    harness_revision = excluded.harness_revision,
                    auto_replan_count = excluded.auto_replan_count,
                    mode = excluded.mode,
                    reasoning_effort = excluded.reasoning_effort,
                    phase = excluded.phase,
                    prompt = excluded.prompt,
                    plan_json = excluded.plan_json,
                    preview_summary = excluded.preview_summary,
                    preview_hash = excluded.preview_hash,
                    updated_at = excluded.updated_at
                """,
                (
                    state.task_id,
                    state.document_instance_id,
                    state.base_revision,
                    state.generation,
                    state.candidate_revision,
                    state.provider_revision,
                    state.harness_revision,
                    state.auto_replan_count,
                    state.mode.value,
                    state.reasoning_effort.value,
                    state.phase.value,
                    prompt,
                    plan_payload,
                    preview_summary,
                    state.preview_hash,
                    now,
                    now,
                ),
            )
            for event in state.events:
                self._insert_agent_event(state.task_id, event, now)
            self._connection.execute("COMMIT")
        except Exception:
            self._connection.execute("ROLLBACK")
            raise

    def _insert_agent_event(self, task_id: str, event: SafeAgentEvent, created_at: int) -> None:
        self._connection.execute(
            """
            INSERT OR IGNORE INTO agent_events(
                task_id, sequence, generation, event_type, message, elapsed_ms, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                event.sequence,
                event.generation,
                event.event_type,
                event.message,
                event.elapsed_ms,
                created_at,
            ),
        )

    def get_agent_run(self, task_id: str) -> AgentRunRecord | None:
        row = self._connection.execute(
            "SELECT * FROM agent_runs WHERE task_id = ?", (task_id,)
        ).fetchone()
        return self._row_to_agent_run(row) if row is not None else None

    def load_agent_run_state(self, task_id: str) -> AgentRunState | None:
        record = self.get_agent_run(task_id)
        if record is None:
            return None
        events = tuple(
            SafeAgentEvent(
                sequence=item.sequence,
                generation=item.generation,
                event_type=item.event_type,
                message=item.message,
                elapsed_ms=item.elapsed_ms,
            )
            for item in self.list_agent_events(task_id)
        )
        return AgentRunState(
            task_id=record.task_id,
            document_instance_id=record.document_instance_id,
            base_revision=record.base_revision,
            prompt=record.prompt,
            mode=record.mode,
            reasoning_effort=record.reasoning_effort,
            phase=record.phase,
            generation=record.generation,
            candidate_revision=record.candidate_revision,
            provider_revision=record.provider_revision,
            harness_revision=record.harness_revision,
            auto_replan_count=record.auto_replan_count,
            candidate_plan=(
                CandidatePlan.from_dict(record.plan) if record.plan is not None else None
            ),
            preview_hash=record.preview_hash,
            preview_summary=record.preview_summary,
            events=events,
        )

    def list_agent_runs(self, document_instance_id: str) -> tuple[AgentRunRecord, ...]:
        rows = self._connection.execute(
            """
            SELECT * FROM agent_runs WHERE document_instance_id = ?
            ORDER BY updated_at DESC, task_id DESC
            """,
            (document_instance_id,),
        ).fetchall()
        return tuple(self._row_to_agent_run(row) for row in rows)

    def list_agent_events(self, task_id: str) -> tuple[AgentEventRecord, ...]:
        rows = self._connection.execute(
            "SELECT * FROM agent_events WHERE task_id = ? ORDER BY sequence",
            (task_id,),
        ).fetchall()
        return tuple(
            AgentEventRecord(
                task_id=str(row["task_id"]),
                sequence=int(row["sequence"]),
                generation=int(row["generation"]),
                event_type=str(row["event_type"]),
                message=str(row["message"]),
                elapsed_ms=(int(row["elapsed_ms"]) if row["elapsed_ms"] is not None else None),
                created_at=int(row["created_at"]),
            )
            for row in rows
        )

    def ensure_conversation_thread(
        self,
        conversation_id: str,
        *,
        enabled: bool = True,
    ) -> ConversationThreadRecord:
        if not conversation_id:
            raise ValueError("conversation_id must not be empty")
        now = int(time.time())
        self._connection.execute(
            """
            INSERT INTO conversation_threads(
                conversation_id, enabled, created_at, updated_at
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT(conversation_id) DO UPDATE SET
                enabled = excluded.enabled,
                updated_at = excluded.updated_at
            """,
            (conversation_id, 1 if enabled else 0, now, now),
        )
        row = self._connection.execute(
            "SELECT * FROM conversation_threads WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()
        return self._row_to_conversation_thread(row)

    def latest_conversation_thread(self) -> ConversationThreadRecord | None:
        row = self._connection.execute(
            """
            SELECT * FROM conversation_threads
            WHERE enabled = 1
            ORDER BY updated_at DESC, created_at DESC, conversation_id DESC
            LIMIT 1
            """
        ).fetchone()
        return self._row_to_conversation_thread(row) if row is not None else None

    def save_conversation_turn(self, state: ConversationTurnState) -> None:
        prompt = sanitize_visible_message(state.prompt)
        if not prompt:
            raise ValueError("conversation prompt must not be empty")
        result_kind: str | None = None
        result_text: str | None = None
        if isinstance(state.result, AssistantReply):
            result_kind, result_text = "assistant_reply", state.result.message
        elif isinstance(state.result, Clarification):
            result_kind, result_text = "clarification", state.result.question
        elif isinstance(state.result, ModelingIntent):
            result_kind, result_text = "modeling_intent", state.result.normalized_prompt
        if result_text is not None:
            result_text = sanitize_visible_message(result_text)
        now = int(time.time())
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            self._connection.execute(
                """
                INSERT INTO conversation_threads(
                    conversation_id, enabled, created_at, updated_at
                ) VALUES (?, 1, ?, ?)
                ON CONFLICT(conversation_id) DO UPDATE SET updated_at = excluded.updated_at
                """,
                (state.conversation_id, now, now),
            )
            self._connection.execute(
                """
                INSERT INTO conversation_turns(
                    turn_id, conversation_id, generation, mode, reasoning_effort,
                    phase, prompt, document_instance_hint, source_agent_task_id,
                    result_kind, result_text, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(turn_id) DO UPDATE SET
                    generation = excluded.generation,
                    mode = excluded.mode,
                    reasoning_effort = excluded.reasoning_effort,
                    phase = excluded.phase,
                    prompt = excluded.prompt,
                    document_instance_hint = excluded.document_instance_hint,
                    source_agent_task_id = excluded.source_agent_task_id,
                    result_kind = excluded.result_kind,
                    result_text = excluded.result_text,
                    updated_at = excluded.updated_at
                """,
                (
                    state.turn_id,
                    state.conversation_id,
                    state.generation,
                    state.mode.value,
                    state.reasoning_effort.value,
                    state.phase.value,
                    prompt,
                    state.document_instance_hint,
                    state.source_agent_task_id,
                    result_kind,
                    result_text,
                    now,
                    now,
                ),
            )
            self._connection.execute("COMMIT")
        except Exception:
            self._connection.execute("ROLLBACK")
            raise

    def append_conversation_message(
        self,
        conversation_id: str,
        *,
        turn_id: str | None,
        role: str,
        content: str,
    ) -> ConversationMessageRecord:
        if role not in {"user", "assistant"}:
            raise ValueError("conversation message role must be user or assistant")
        safe_content = sanitize_visible_message(content.strip())
        if not safe_content:
            raise ValueError("conversation message must not be empty")
        now = int(time.time())
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            self._connection.execute(
                """
                INSERT INTO conversation_threads(
                    conversation_id, enabled, created_at, updated_at
                ) VALUES (?, 1, ?, ?)
                ON CONFLICT(conversation_id) DO UPDATE SET updated_at = excluded.updated_at
                """,
                (conversation_id, now, now),
            )
            sequence = int(
                self._connection.execute(
                    """
                    SELECT COALESCE(MAX(sequence), 0) + 1
                    FROM conversation_messages WHERE conversation_id = ?
                    """,
                    (conversation_id,),
                ).fetchone()[0]
            )
            self._connection.execute(
                """
                INSERT INTO conversation_messages(
                    conversation_id, sequence, turn_id, role, content, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (conversation_id, sequence, turn_id, role, safe_content, now),
            )
            self._connection.execute("COMMIT")
        except Exception:
            self._connection.execute("ROLLBACK")
            raise
        return ConversationMessageRecord(
            conversation_id,
            sequence,
            turn_id,
            role,
            safe_content,
            now,
        )

    def list_conversation_messages(
        self,
        conversation_id: str,
    ) -> tuple[ConversationMessageRecord, ...]:
        rows = self._connection.execute(
            """
            SELECT * FROM conversation_messages
            WHERE conversation_id = ? ORDER BY sequence
            """,
            (conversation_id,),
        ).fetchall()
        return tuple(
            ConversationMessageRecord(
                conversation_id=str(row["conversation_id"]),
                sequence=int(row["sequence"]),
                turn_id=(str(row["turn_id"]) if row["turn_id"] else None),
                role=str(row["role"]),
                content=str(row["content"]),
                created_at=int(row["created_at"]),
            )
            for row in rows
        )

    def list_conversation_turns(
        self,
        conversation_id: str,
    ) -> tuple[ConversationTurnRecord, ...]:
        rows = self._connection.execute(
            """
            SELECT * FROM conversation_turns
            WHERE conversation_id = ?
            ORDER BY generation, created_at, turn_id
            """,
            (conversation_id,),
        ).fetchall()
        return tuple(self._row_to_conversation_turn(row) for row in rows)

    def load_conversation_turn_states(
        self,
        conversation_id: str,
    ) -> tuple[ConversationTurnState, ...]:
        states: list[ConversationTurnState] = []
        for record in self.list_conversation_turns(conversation_id):
            result = None
            if record.result_kind == "assistant_reply" and record.result_text:
                result = AssistantReply(record.result_text)
            elif record.result_kind == "clarification" and record.result_text:
                result = Clarification(record.result_text)
            elif record.result_kind == "modeling_intent" and record.result_text:
                result = ModelingIntent(record.result_text)
            states.append(
                ConversationTurnState(
                    turn_id=record.turn_id,
                    conversation_id=record.conversation_id,
                    generation=record.generation,
                    prompt=record.prompt,
                    mode=record.mode,
                    reasoning_effort=record.reasoning_effort,
                    phase=record.phase,
                    document_instance_hint=record.document_instance_hint,
                    source_agent_task_id=record.source_agent_task_id,
                    result=result,
                )
            )
        return tuple(states)

    def cancel_stale_routing_turns(self, conversation_id: str | None = None) -> int:
        if conversation_id is None:
            cursor = self._connection.execute(
                """
                UPDATE conversation_turns SET phase = 'CANCELLED', updated_at = ?
                WHERE phase = 'ROUTING'
                """,
                (int(time.time()),),
            )
        else:
            cursor = self._connection.execute(
                """
                UPDATE conversation_turns SET phase = 'CANCELLED', updated_at = ?
                WHERE conversation_id = ? AND phase = 'ROUTING'
                """,
                (int(time.time()), conversation_id),
            )
        return int(cursor.rowcount)

    def save_conversation(
        self,
        document_instance_id: str,
        state: Mapping[str, Any],
        *,
        enabled: bool = True,
    ) -> None:
        """Legacy v2 audit table writer; new chat code must use the v4 APIs above."""
        payload = canonical_bytes(dict(state))
        self._connection.execute(
            """
            INSERT INTO conversations(document_instance_id, enabled, state_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(document_instance_id) DO UPDATE SET
                enabled = excluded.enabled,
                state_json = excluded.state_json,
                updated_at = excluded.updated_at
            """,
            (document_instance_id, 1 if enabled else 0, payload, int(time.time())),
        )

    def load_conversation(self, document_instance_id: str) -> tuple[bool, Mapping[str, Any]] | None:
        row = self._connection.execute(
            "SELECT enabled, state_json FROM conversations WHERE document_instance_id = ?",
            (document_instance_id,),
        ).fetchone()
        if row is None:
            return None
        return bool(row["enabled"]), json.loads(row["state_json"])

    def clear_conversation(self, document_instance_id: str) -> None:
        self._connection.execute(
            "DELETE FROM conversations WHERE document_instance_id = ?",
            (document_instance_id,),
        )

    @staticmethod
    def _validated_managed_path(path: Path, managed_root: Path) -> Path:
        resolved = path.resolve()
        root = managed_root.resolve()
        try:
            resolved.relative_to(root)
        except ValueError as error:
            raise ValueError(f"path is outside managed storage: {path}") from error
        return resolved

    @staticmethod
    def _row_to_operation(row: sqlite3.Row) -> OperationRecord:
        result = json.loads(row["result_json"]) if row["result_json"] else None
        error = json.loads(row["error_json"]) if row["error_json"] else None
        return OperationRecord(
            idempotency_key=row["idempotency_key"],
            document_instance_id=row["document_instance_id"],
            operation_id=row["operation_id"],
            manifest_hash=row["manifest_hash"],
            status=row["status"],
            pre_checkpoint=row["pre_checkpoint"],
            post_checkpoint=row["post_checkpoint"],
            result=result,
            error=error,
        )

    @staticmethod
    def _row_to_checkpoint(row: sqlite3.Row) -> CheckpointRecord:
        return CheckpointRecord(
            checkpoint_id=str(row["checkpoint_id"]),
            document_instance_id=str(row["document_instance_id"]),
            operation_id=(str(row["operation_id"]) if row["operation_id"] else None),
            phase=str(row["phase"]),
            local_path=str(row["local_path"]),
            pinned=bool(row["pinned"]),
            created_at=int(row["created_at"]),
        )

    @staticmethod
    def _row_to_agent_run(row: sqlite3.Row) -> AgentRunRecord:
        return AgentRunRecord(
            task_id=str(row["task_id"]),
            document_instance_id=str(row["document_instance_id"]),
            base_revision=int(row["base_revision"]),
            generation=int(row["generation"]),
            candidate_revision=int(row["candidate_revision"]),
            provider_revision=int(row["provider_revision"]),
            harness_revision=int(row["harness_revision"]),
            auto_replan_count=int(row["auto_replan_count"]),
            mode=AgentMode(str(row["mode"])),
            reasoning_effort=ReasoningEffort(str(row["reasoning_effort"])),
            phase=AgentPhase(str(row["phase"])),
            prompt=str(row["prompt"]),
            plan=(json.loads(row["plan_json"]) if row["plan_json"] else None),
            preview_summary=(str(row["preview_summary"]) if row["preview_summary"] else None),
            preview_hash=(str(row["preview_hash"]) if row["preview_hash"] else None),
            created_at=int(row["created_at"]),
            updated_at=int(row["updated_at"]),
        )

    @staticmethod
    def _row_to_conversation_thread(row: sqlite3.Row) -> ConversationThreadRecord:
        return ConversationThreadRecord(
            conversation_id=str(row["conversation_id"]),
            enabled=bool(row["enabled"]),
            created_at=int(row["created_at"]),
            updated_at=int(row["updated_at"]),
        )

    @staticmethod
    def _row_to_conversation_turn(row: sqlite3.Row) -> ConversationTurnRecord:
        return ConversationTurnRecord(
            turn_id=str(row["turn_id"]),
            conversation_id=str(row["conversation_id"]),
            generation=int(row["generation"]),
            mode=InteractionMode(str(row["mode"])),
            reasoning_effort=ReasoningEffort(str(row["reasoning_effort"])),
            phase=ConversationPhase(str(row["phase"])),
            prompt=str(row["prompt"]),
            document_instance_hint=(
                str(row["document_instance_hint"])
                if row["document_instance_hint"]
                else None
            ),
            source_agent_task_id=(
                str(row["source_agent_task_id"])
                if row["source_agent_task_id"]
                else None
            ),
            result_kind=(str(row["result_kind"]) if row["result_kind"] else None),
            result_text=(str(row["result_text"]) if row["result_text"] else None),
            created_at=int(row["created_at"]),
            updated_at=int(row["updated_at"]),
        )


def _migrate_database(database_path: Path) -> None:
    """Apply the transactional schema migration during preflight only."""

    connection = sqlite3.connect(database_path, timeout=30, isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        CompanionStore._migrate_connection(connection)
    finally:
        connection.close()
    os.chmod(database_path, 0o600)
