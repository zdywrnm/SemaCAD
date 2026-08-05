from __future__ import annotations

import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from semacad_core.canonical import semantic_fingerprint
from semacad_core.commit import ValidationReport
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import SHAPE_PRODUCING_OPERATION_KINDS, build_base_state
from semacad_core.protocol import OperationManifest, SemaRef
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
        expected_tip = self._expected_tip(manifest)
        checks = {
            "document.recompute.success": recompute_ok,
            "shape.valid": bool(has_shape and shape.isValid()),
            "body.singleSolid": bool(has_shape and len(shape.Solids) == 1),
            "body.tipConsistent": bool(
                body is not None
                and tip is not None
                and tip in body.Group
                and (expected_tip is None or tip is expected_tip)
            ),
            "references.resolved": self._references_resolved(manifest),
            "operations.effectful": self._operations_effectful(manifest, body),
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

    def _expected_tip(self, manifest: OperationManifest) -> Any | None:
        for operation in reversed(manifest.operations):
            if operation.kind in SHAPE_PRODUCING_OPERATION_KINDS:
                return self.doc.getObject(str(operation.arguments["nameHint"]))
        return None

    @staticmethod
    def _has_error_state(obj: Any) -> bool:
        return any("error" in str(state).lower() or "invalid" in str(state).lower() for state in obj.State)

    @staticmethod
    def _shape_metrics(obj: Any) -> tuple[float, float, int, int, int, float, float, float] | None:
        shape = getattr(obj, "Shape", None)
        if (
            shape is None
            or shape.isNull()
            or not shape.isValid()
            or len(shape.Solids) != 1
        ):
            return None
        bounds = shape.BoundBox
        return (
            float(shape.Volume),
            float(shape.Area),
            len(shape.Faces),
            len(shape.Edges),
            len(shape.Vertexes),
            float(bounds.XLength),
            float(bounds.YLength),
            float(bounds.ZLength),
        )

    @staticmethod
    def _materially_different(
        before: tuple[float, float, int, int, int, float, float, float],
        after: tuple[float, float, int, int, int, float, float, float],
    ) -> bool:
        if before[2:5] != after[2:5]:
            return True
        for previous, current in zip((*before[:2], *before[5:]), (*after[:2], *after[5:])):
            tolerance = max(1e-7, max(abs(previous), abs(current), 1.0) * 1e-10)
            if abs(current - previous) > tolerance:
                return True
        return False

    def _operations_effectful(self, manifest: OperationManifest, body: Any | None) -> bool:
        if body is None:
            return False
        group = list(body.Group)
        for operation in manifest.operations:
            if operation.kind not in SHAPE_PRODUCING_OPERATION_KINDS:
                continue
            feature = self.doc.getObject(str(operation.arguments["nameHint"]))
            if feature is None or feature not in group or self._has_error_state(feature):
                return False
            current = self._shape_metrics(feature)
            if current is None:
                return False
            index = group.index(feature)
            previous = None
            for candidate in reversed(group[:index]):
                previous = self._shape_metrics(candidate)
                if previous is not None:
                    break
            if operation.kind in {"create_pad", "create_revolve"}:
                if previous is None:
                    if current[0] <= 1e-7:
                        return False
                else:
                    tolerance = max(1e-7, max(abs(previous[0]), abs(current[0]), 1.0) * 1e-10)
                    if current[0] <= previous[0] + tolerance:
                        return False
            elif operation.kind in {"create_pocket", "create_hole"}:
                if previous is None:
                    return False
                tolerance = max(1e-7, max(abs(previous[0]), abs(current[0]), 1.0) * 1e-10)
                if current[0] >= previous[0] - tolerance:
                    return False
            elif previous is None or not self._materially_different(previous, current):
                return False
        return True

    def _references_resolved(self, manifest: OperationManifest) -> bool:
        references = [*manifest.read_set]
        for operation in manifest.operations:
            references.extend(operation.read_refs)
            arguments = operation.arguments
            for key in ("support", "supportPlane", "axis", "plane", "direction"):
                raw = arguments.get(key)
                if isinstance(raw, dict):
                    try:
                        references.append(SemaRef.from_dict(raw))
                    except SemaError:
                        return False
            for raw in arguments.get("edges", []):
                if isinstance(raw, dict):
                    try:
                        references.append(SemaRef.from_dict(raw))
                    except SemaError:
                        return False
            for key in ("object", "sketch", "base"):
                name = arguments.get(key)
                deleted_target = operation.kind == "delete_leaf_feature" and key == "object"
                if (
                    isinstance(name, str)
                    and self.doc.getObject(name) is None
                    and not deleted_target
                ):
                    return False
            for name in arguments.get("features", []):
                if not isinstance(name, str) or self.doc.getObject(name) is None:
                    return False
        for reference in references:
            if reference.document_instance_id != self.document_instance_id:
                return False
            obj = self.doc.getObject(reference.object_name or "")
            if obj is None:
                return False
            if reference.object_type and obj.TypeId != reference.object_type:
                return False
            if reference.mapped_element:
                shape = getattr(obj, "Shape", None)
                if shape is None or shape.isNull():
                    return False
                try:
                    shape.getElement(reference.mapped_element)
                except Exception:
                    return False
        return True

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
