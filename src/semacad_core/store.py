from __future__ import annotations

import json
import hashlib
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .canonical import canonical_bytes
from .protocol import CommitResult, OperationManifest


STORE_SCHEMA_VERSION = 2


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


class CompanionStore:
    def __init__(self, root: Path, *, build_id: str = "dev") -> None:
        self.root = root
        self.build_id = build_id
        self.database_path = root / "metadata.sqlite"
        self.checkpoint_root = root / "checkpoints"
        self.preview_root = root / "previews"
        self.attachment_root = root / "attachments"
        self.backup_root = root / "backups"
        self.recovery_root = root / "recovery"
        self._prepare_directories()
        self._reject_newer_schema()
        self._backup_before_migration()
        self._connection = sqlite3.connect(self.database_path, timeout=30, isolation_level=None)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._migrate()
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

    def _backup_before_migration(self) -> None:
        if not self.database_path.exists():
            return
        connection = sqlite3.connect(self.database_path)
        try:
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        finally:
            connection.close()
        if version >= STORE_SCHEMA_VERSION:
            return
        destination = self.backup_root / f"metadata.{self.build_id}.schema-{version}.sqlite"
        if not destination.exists():
            shutil.copy2(self.database_path, destination)
            os.chmod(destination, 0o400)

    def _reject_newer_schema(self) -> None:
        if not self.database_path.exists():
            return
        connection = sqlite3.connect(f"file:{self.database_path}?mode=ro", uri=True)
        try:
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        finally:
            connection.close()
        if version > STORE_SCHEMA_VERSION:
            raise RuntimeError(
                f"Companion Store schema {version} is newer than supported {STORE_SCHEMA_VERSION}"
            )

    def _migrate(self) -> None:
        current = int(self._connection.execute("PRAGMA user_version").fetchone()[0])
        if current > STORE_SCHEMA_VERSION:
            raise RuntimeError(
                f"Companion Store schema {current} is newer than supported {STORE_SCHEMA_VERSION}"
            )
        if current == 0:
            self._connection.executescript(
                """
                BEGIN IMMEDIATE;
                CREATE TABLE documents (
                    document_instance_id TEXT PRIMARY KEY,
                    resource_id TEXT,
                    source_digest TEXT,
                    local_path_hint TEXT,
                    base_revision INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE operations (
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
                );
                CREATE INDEX operations_document_status
                    ON operations(document_instance_id, status, started_at DESC);
                CREATE TABLE checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    document_instance_id TEXT NOT NULL,
                    operation_id TEXT,
                    phase TEXT NOT NULL,
                    local_path TEXT NOT NULL,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX checkpoints_document_created
                    ON checkpoints(document_instance_id, created_at DESC);
                CREATE TABLE conversations (
                    document_instance_id TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    state_json BLOB NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                PRAGMA user_version = 2;
                COMMIT;
                """
            )
            current = 2
        if current == 1:
            self._connection.executescript(
                """
                BEGIN IMMEDIATE;
                ALTER TABLE documents ADD COLUMN base_revision INTEGER NOT NULL DEFAULT 0;
                PRAGMA user_version = 2;
                COMMIT;
                """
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

    def save_conversation(
        self,
        document_instance_id: str,
        state: Mapping[str, Any],
        *,
        enabled: bool = True,
    ) -> None:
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
