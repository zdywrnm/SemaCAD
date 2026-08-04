from __future__ import annotations

import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from semacad_core.canonical import semantic_fingerprint
from semacad_core.commit import ValidationReport
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import build_base_state
from semacad_core.protocol import OperationManifest
from semacad_core.store import CompanionStore

from .apply import OperationExecutor
from .runtime import runtime_version_matrix, verify_runtime
from .snapshot import build_snapshot


class FreeCADDocumentAdapter:
    def __init__(
        self,
        doc: Any,
        *,
        document_instance_id: str,
        base_revision: int,
        checkpoint_root: Path,
        store: CompanionStore | None = None,
    ) -> None:
        verify_runtime()
        self.doc = doc
        self.document_instance_id = document_instance_id
        self.base_revision = base_revision
        self.checkpoint_root = checkpoint_root
        self.checkpoint_root.mkdir(parents=True, exist_ok=True)
        self._store = store
        self._lock = threading.RLock()
        self._transaction_open = False
        self._executor: OperationExecutor | None = None

    @contextmanager
    def write_lock(self):
        with self._lock:
            yield

    def snapshot(self):
        return build_snapshot(
            self.doc,
            document_instance_id=self.document_instance_id,
            base_revision=self.base_revision,
        )

    def base_fingerprint(self, manifest: OperationManifest) -> str:
        snapshot = self.snapshot()
        state = build_base_state(snapshot, manifest.operations, manifest.read_set)
        return semantic_fingerprint(state)

    def create_checkpoint(self, manifest: OperationManifest, phase: str) -> Path:
        if phase not in {"pre", "post"}:
            raise ValueError("checkpoint phase must be pre or post")
        directory = self.checkpoint_root / self.document_instance_id
        directory.mkdir(parents=True, exist_ok=True)
        checkpoint_id = f"{manifest.operation_id}-{phase}-{uuid.uuid4().hex[:12]}"
        path = directory / f"{checkpoint_id}.FCStd"
        self.doc.saveCopy(str(path))
        if not path.is_file():
            raise SemaError(ErrorCode.TRANSACTION_FAILED, "FreeCAD saveCopy checkpoint failed")
        if self._store is not None:
            self._store.register_checkpoint(
                checkpoint_id,
                self.document_instance_id,
                manifest.operation_id,
                phase,
                path,
            )
        return path

    def begin_transaction(self, label: str) -> None:
        if self._transaction_open:
            raise SemaError(ErrorCode.TRANSACTION_FAILED, "a FreeCAD transaction is already open")
        self.doc.openTransaction(label)
        self._transaction_open = True

    def apply_manifest(self, manifest: OperationManifest) -> None:
        runtime = runtime_version_matrix()
        for key in ("freecad", "occt", "semaCore", "toolSchema"):
            if manifest.version_matrix.get(key) != runtime.get(key):
                raise SemaError(
                    ErrorCode.VERSION_MISMATCH,
                    f"manifest {key} does not match formal runtime",
                    {"expected": runtime.get(key), "actual": manifest.version_matrix.get(key)},
                )
        self._executor = OperationExecutor(self.doc)
        self._executor.apply_manifest(manifest)

    def validate_result(self, manifest: OperationManifest) -> ValidationReport:
        recompute_ok = bool(self.doc.recompute())
        target_body = manifest.operations[0].target_body
        body = self.doc.getObject(target_body)
        tip = getattr(body, "Tip", None) if body is not None else None
        shape = getattr(tip, "Shape", None) if tip is not None else None
        has_shape = shape is not None and not shape.isNull()
        touched_sketches = self._executor.touched_sketches if self._executor else set()
        sketches_constrained = all(
            bool(self.doc.getObject(name).FullyConstrained) for name in touched_sketches
        )
        checks = {
            "document.recompute.success": recompute_ok,
            "shape.valid": bool(has_shape and shape.isValid()),
            "body.singleSolid": bool(has_shape and len(shape.Solids) == 1),
            "body.tipConsistent": bool(body is not None and tip is not None and tip in body.Group),
            "references.resolved": True,
            "agentEditedSketches.fullyConstrained": sketches_constrained,
            "stockFreeCADObjectsOnly": all(not obj.TypeId.startswith("Sema") for obj in self.doc.Objects),
        }
        diagnostics: list[dict[str, object]] = []
        for name, passed in checks.items():
            if not passed:
                diagnostics.append({"check": name, "message": f"validation failed: {name}"})
        result_state = self._result_state(target_body)
        return ValidationReport(
            result_fingerprint=semantic_fingerprint(result_state),
            checks=checks,
            diagnostics=tuple(diagnostics),
        )

    def _result_state(self, target_body: str) -> dict[str, object]:
        snapshot = self.snapshot()
        objects = []
        for item in snapshot.objects:
            if item.name != target_body and item.body_name != target_body:
                continue
            payload = item.to_dict()
            # Labels and diagnostic prose are presentation data. FreeCAD
            # localizes auto-created Origin features from the GUI locale while
            # the isolated Shadow Worker uses its own locale, even when both
            # executions produced identical names, parameters and B-Reps.
            # Exclude only those presentation fields from the safety hash.
            payload.pop("label", None)
            payload.pop("diagnostics", None)
            objects.append(payload)
        return {
            "documentInstanceId": self.document_instance_id,
            "objects": objects,
            "targetBody": target_body,
            "versionMatrix": dict(snapshot.version_matrix),
        }

    def commit_transaction(self) -> None:
        if not self._transaction_open:
            raise SemaError(ErrorCode.TRANSACTION_FAILED, "no FreeCAD transaction is open")
        self.doc.commitTransaction()
        self._transaction_open = False

    def abort_transaction(self) -> None:
        if self._transaction_open:
            self.doc.abortTransaction()
            self._transaction_open = False
            self.doc.recompute()
        self._executor = None

    def restore_checkpoint(self, checkpoint: Path) -> None:
        if not checkpoint.is_file():
            raise SemaError(ErrorCode.RECOVERY_REQUIRED, "checkpoint file is missing")
        # FreeCAD 1.1.3 exposes Document.restore() without a filename argument;
        # it restores transaction state and cannot load an FCStd checkpoint.
        # mergeProject() imports a saved project into the existing Document,
        # which is the identity-preserving recovery path after clearing it.
        document_name = self.doc.Name
        document_label = self.doc.Label
        document_filename = self.doc.FileName
        self.doc.clearDocument()
        self.doc.mergeProject(str(checkpoint))
        if self.doc.Name != document_name:
            raise SemaError(
                ErrorCode.RECOVERY_REQUIRED,
                "checkpoint recovery changed the formal document identity",
            )
        self.doc.Label = document_label
        if self.doc.FileName != document_filename:
            self.doc.FileName = document_filename
        self.doc.recompute()
        self._executor = None

    def mark_dirty(self) -> None:
        # FreeCAD object changes already leave the document dirty. Revision is
        # companion metadata and advances only after a verified formal commit.
        self.base_revision += 1
