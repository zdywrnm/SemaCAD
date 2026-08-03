from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Protocol

from .approval import ApprovalService
from .errors import ErrorCode, SemaError
from .protocol import CommitResult, OperationManifest, PreviewBundle
from .store import CompanionStore, OperationRecord


@dataclass(frozen=True, slots=True)
class ValidationReport:
    result_fingerprint: str
    checks: Mapping[str, bool]
    diagnostics: tuple[Mapping[str, object], ...] = ()

    @property
    def valid(self) -> bool:
        return bool(self.checks) and all(self.checks.values())


class FormalDocumentAdapter(Protocol):
    document_instance_id: str

    def write_lock(self) -> AbstractContextManager[None]: ...

    def base_fingerprint(self, manifest: OperationManifest) -> str: ...

    def create_checkpoint(self, manifest: OperationManifest, phase: str) -> Path: ...

    def begin_transaction(self, label: str) -> None: ...

    def apply_manifest(self, manifest: OperationManifest) -> None: ...

    def validate_result(self, manifest: OperationManifest) -> ValidationReport: ...

    def commit_transaction(self) -> None: ...

    def abort_transaction(self) -> None: ...

    def restore_checkpoint(self, checkpoint: Path) -> None: ...

    def mark_dirty(self) -> None: ...


class SafeCommitCoordinator:
    def __init__(
        self,
        store: CompanionStore,
        approval_service: ApprovalService,
        adapter: FormalDocumentAdapter,
    ) -> None:
        self._store = store
        self._approval = approval_service
        self._adapter = adapter

    def commit(
        self,
        manifest: OperationManifest,
        preview: PreviewBundle,
        approval_token: str,
    ) -> CommitResult:
        existing = self._store.get_operation(manifest.idempotency_key)
        if existing is not None:
            return self._existing_result(existing)
        self._validate_preview(manifest, preview)
        self._approval.verify_and_consume(approval_token, manifest, preview)

        if self._adapter.document_instance_id != manifest.document_instance_id:
            raise SemaError(ErrorCode.STALE_BASE, "adapter document does not match manifest")

        with self._adapter.write_lock():
            current_base = self._adapter.base_fingerprint(manifest)
            if current_base != manifest.base_fingerprint:
                raise SemaError(
                    ErrorCode.STALE_BASE,
                    "document changed after preview",
                    {"expected": manifest.base_fingerprint, "actual": current_base},
                )
            pre_checkpoint = self._adapter.create_checkpoint(manifest, "pre")
            record = self._store.begin_operation(manifest, str(pre_checkpoint))
            if record.status != "committing":
                return self._existing_result(record)

            transaction_open = False
            try:
                self._adapter.begin_transaction(f"semaCAD Agent · {manifest.operation_id}")
                transaction_open = True
                self._adapter.apply_manifest(manifest)
                report = self._adapter.validate_result(manifest)
                if not report.valid:
                    raise SemaError(
                        ErrorCode.VALIDATION_FAILED,
                        "formal document validation failed",
                        {"checks": dict(report.checks), "diagnostics": list(report.diagnostics)},
                    )
                if report.result_fingerprint != preview.preview_result_fingerprint:
                    raise SemaError(
                        ErrorCode.SHADOW_MISMATCH,
                        "formal result differs from approved shadow result",
                        {
                            "expected": preview.preview_result_fingerprint,
                            "actual": report.result_fingerprint,
                        },
                    )
                self._adapter.commit_transaction()
                transaction_open = False
                self._adapter.mark_dirty()
                post_checkpoint = self._adapter.create_checkpoint(manifest, "post")
                result = CommitResult(
                    status="committed",
                    operation_id=manifest.operation_id,
                    manifest_hash=manifest.manifest_hash,
                    result_fingerprint=report.result_fingerprint,
                    pre_checkpoint=str(pre_checkpoint),
                    post_checkpoint=str(post_checkpoint),
                )
                self._store.finish_operation(result)
                return result
            except SemaError as error:
                return self._finish_blocked(
                    manifest, pre_checkpoint, transaction_open, error
                )
            except Exception as error:
                sema_error = SemaError(
                    ErrorCode.TRANSACTION_FAILED,
                    "formal transaction failed",
                    {"exceptionType": type(error).__name__},
                )
                return self._finish_blocked(
                    manifest, pre_checkpoint, transaction_open, sema_error
                )

    def _finish_blocked(
        self,
        manifest: OperationManifest,
        checkpoint: Path,
        transaction_open: bool,
        error: SemaError,
    ) -> CommitResult:
        recovered = False
        result_error = error
        try:
            recovered = self._recover(manifest, checkpoint, transaction_open)
        except Exception as recovery_error:
            details: dict[str, object] = {
                "originalError": error.to_dict(),
                "exceptionType": type(recovery_error).__name__,
                "preCheckpoint": str(checkpoint),
            }
            if isinstance(recovery_error, SemaError):
                details["recoveryError"] = recovery_error.to_dict()
            result_error = SemaError(
                ErrorCode.RECOVERY_REQUIRED,
                "automatic recovery could not verify the pre-commit state",
                details,
            )
        result = CommitResult(
            status="blocked",
            operation_id=manifest.operation_id,
            manifest_hash=manifest.manifest_hash,
            pre_checkpoint=str(checkpoint),
            error=result_error.to_dict(),
            recovered=recovered,
        )
        self._store.finish_operation(result)
        return result

    def _recover(self, manifest: OperationManifest, checkpoint: Path, transaction_open: bool) -> bool:
        if transaction_open:
            try:
                self._adapter.abort_transaction()
            except Exception:
                pass
        try:
            if self._adapter.base_fingerprint(manifest) == manifest.base_fingerprint:
                return False
        except Exception:
            pass
        self._adapter.restore_checkpoint(checkpoint)
        actual = self._adapter.base_fingerprint(manifest)
        if actual != manifest.base_fingerprint:
            raise SemaError(
                ErrorCode.RECOVERY_REQUIRED,
                "checkpoint recovery did not reproduce the pre-commit state",
                {"expected": manifest.base_fingerprint, "actual": actual},
            )
        return True

    @staticmethod
    def _validate_preview(manifest: OperationManifest, preview: PreviewBundle) -> None:
        if preview.operation_id != manifest.operation_id:
            raise SemaError(ErrorCode.APPROVAL_MISMATCH, "preview operation does not match manifest")
        if preview.manifest_hash != manifest.manifest_hash:
            raise SemaError(ErrorCode.APPROVAL_MISMATCH, "preview manifest does not match manifest")
        if preview.base_fingerprint != manifest.base_fingerprint:
            raise SemaError(ErrorCode.STALE_BASE, "preview base does not match manifest")

    @staticmethod
    def _existing_result(record: OperationRecord) -> CommitResult:
        if record.result is not None:
            raw = record.result
            return CommitResult(
                status=str(raw["status"]),
                operation_id=str(raw["operationId"]),
                manifest_hash=str(raw["manifestHash"]),
                result_fingerprint=raw.get("resultFingerprint"),
                pre_checkpoint=raw.get("preCheckpoint"),
                post_checkpoint=raw.get("postCheckpoint"),
                error=raw.get("error"),
                recovered=bool(raw.get("recovered", False)),
            )
        raise SemaError(
            ErrorCode.RECOVERY_REQUIRED,
            "an earlier commit with this idempotency key did not finish",
            {"preCheckpoint": record.pre_checkpoint},
        )
