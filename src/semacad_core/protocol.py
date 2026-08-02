from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from .canonical import canonical_hash
from .errors import ErrorCode, SemaError
from .strict import (
    reject_unknown,
    require_fields,
    require_mapping,
    require_sha256,
    require_string,
    require_string_list,
)


SCHEMA_VERSION = "semacad.protocol.v1"

SUPPORTED_OPERATION_KINDS = frozenset(
    {
        "create_body",
        "create_datum_plane",
        "create_sketch",
        "add_sketch_geometry",
        "add_sketch_constraints",
        "edit_sketch",
        "create_pad",
        "create_pocket",
        "create_revolve",
        "create_hole",
        "create_fillet",
        "create_chamfer",
        "create_mirror",
        "create_linear_pattern",
        "create_polar_pattern",
        "set_parameter",
        "set_expression",
        "delete_leaf_feature",
    }
)


def _require_schema(value: Mapping[str, Any], expected: str = SCHEMA_VERSION) -> None:
    if value.get("schemaVersion") != expected:
        raise SemaError(
            ErrorCode.VERSION_MISMATCH,
            "unsupported schema version",
            {"expected": expected, "received": value.get("schemaVersion")},
        )


def _canonical_mapping(value: Any, name: str) -> dict[str, Any]:
    result = dict(require_mapping(value, name))
    canonical_hash(result)
    return result


@dataclass(frozen=True, slots=True)
class SemaRef:
    kind: str
    document_instance_id: str
    base_revision: int
    object_name: str | None = None
    object_type: str | None = None
    body_name: str | None = None
    mapped_element: str | None = None
    source_feature: str | None = None
    selector: Mapping[str, Any] | None = None
    expected_cardinality: int = 1
    geometry_signature: Mapping[str, Any] | None = None
    adjacency_signature: Mapping[str, Any] | None = None
    tolerance: Mapping[str, str] | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "SemaRef":
        value = require_mapping(raw, "SemaRef")
        allowed = {
            "kind",
            "documentInstanceId",
            "baseRevision",
            "objectName",
            "objectType",
            "bodyName",
            "mappedElement",
            "sourceFeature",
            "selector",
            "expectedCardinality",
            "geometrySignature",
            "adjacencySignature",
            "tolerance",
        }
        reject_unknown(value, allowed, "SemaRef")
        require_fields(value, {"kind", "documentInstanceId", "baseRevision"}, "SemaRef")
        kind = require_string(value["kind"], "SemaRef.kind")
        if kind not in {"identity", "selector"}:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "SemaRef.kind must be identity or selector")
        base_revision = value["baseRevision"]
        if not isinstance(base_revision, int) or isinstance(base_revision, bool) or base_revision < 0:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "SemaRef.baseRevision must be a non-negative integer")
        expected = value.get("expectedCardinality", 1)
        if not isinstance(expected, int) or isinstance(expected, bool) or expected < 1:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "expectedCardinality must be a positive integer")
        selector = value.get("selector")
        if kind == "selector" and selector is None:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "selector reference requires selector")
        if kind == "identity" and not value.get("objectName"):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "identity reference requires objectName")
        return cls(
            kind=kind,
            document_instance_id=require_string(value["documentInstanceId"], "SemaRef.documentInstanceId"),
            base_revision=base_revision,
            object_name=value.get("objectName"),
            object_type=value.get("objectType"),
            body_name=value.get("bodyName"),
            mapped_element=value.get("mappedElement"),
            source_feature=value.get("sourceFeature"),
            selector=_canonical_mapping(selector, "SemaRef.selector") if selector is not None else None,
            expected_cardinality=expected,
            geometry_signature=(
                _canonical_mapping(value["geometrySignature"], "SemaRef.geometrySignature")
                if "geometrySignature" in value
                else None
            ),
            adjacency_signature=(
                _canonical_mapping(value["adjacencySignature"], "SemaRef.adjacencySignature")
                if "adjacencySignature" in value
                else None
            ),
            tolerance=(
                {str(key): require_string(item, f"SemaRef.tolerance.{key}") for key, item in require_mapping(value["tolerance"], "SemaRef.tolerance").items()}
                if "tolerance" in value
                else None
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "baseRevision": self.base_revision,
            "documentInstanceId": self.document_instance_id,
            "expectedCardinality": self.expected_cardinality,
            "kind": self.kind,
        }
        optional = {
            "objectName": self.object_name,
            "objectType": self.object_type,
            "bodyName": self.body_name,
            "mappedElement": self.mapped_element,
            "sourceFeature": self.source_feature,
            "selector": dict(self.selector) if self.selector is not None else None,
            "geometrySignature": dict(self.geometry_signature) if self.geometry_signature is not None else None,
            "adjacencySignature": dict(self.adjacency_signature) if self.adjacency_signature is not None else None,
            "tolerance": dict(self.tolerance) if self.tolerance is not None else None,
        }
        result.update({key: value for key, value in optional.items() if value is not None})
        return result


@dataclass(frozen=True, slots=True)
class SnapshotObject:
    name: str
    label: str
    type_id: str
    body_name: str | None
    dependencies: tuple[str, ...]
    properties: Mapping[str, Any]
    expressions: Mapping[str, str]
    shape_summary: Mapping[str, Any] | None = None
    supported_for_write: bool = False
    diagnostics: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "dependencies": list(self.dependencies),
            "diagnostics": list(self.diagnostics),
            "expressions": dict(self.expressions),
            "label": self.label,
            "name": self.name,
            "properties": dict(self.properties),
            "supportedForWrite": self.supported_for_write,
            "typeId": self.type_id,
        }
        if self.body_name is not None:
            result["bodyName"] = self.body_name
        if self.shape_summary is not None:
            result["shapeSummary"] = dict(self.shape_summary)
        canonical_hash(result)
        return result


@dataclass(frozen=True, slots=True)
class SemaSnapshot:
    document_instance_id: str
    base_revision: int
    objects: tuple[SnapshotObject, ...]
    selection: tuple[SemaRef, ...]
    active_body: str | None
    diagnostics: tuple[str, ...]
    version_matrix: Mapping[str, str]
    source_digest: str | None = None
    has_external_links: bool = False
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "activeBody": self.active_body,
            "baseRevision": self.base_revision,
            "diagnostics": list(self.diagnostics),
            "documentInstanceId": self.document_instance_id,
            "hasExternalLinks": self.has_external_links,
            "objects": [item.to_dict() for item in self.objects],
            "schemaVersion": self.schema_version,
            "selection": [item.to_dict() for item in self.selection],
            "versionMatrix": dict(self.version_matrix),
        }
        if self.source_digest is not None:
            result["sourceDigest"] = self.source_digest
        canonical_hash(result)
        return result


@dataclass(frozen=True, slots=True)
class ProviderContext:
    task_id: str
    document_instance_id: str
    base_revision: int
    objects: tuple[Mapping[str, Any], ...]
    bound_refs: tuple[SemaRef, ...]
    capabilities: tuple[str, ...]
    disclosure_categories: tuple[str, ...]
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        result = {
            "baseRevision": self.base_revision,
            "boundRefs": [item.to_dict() for item in self.bound_refs],
            "capabilities": list(self.capabilities),
            "disclosureCategories": list(self.disclosure_categories),
            "documentInstanceId": self.document_instance_id,
            "objects": [dict(item) for item in self.objects],
            "schemaVersion": self.schema_version,
            "taskId": self.task_id,
        }
        canonical_hash(result)
        return result


@dataclass(frozen=True, slots=True)
class Operation:
    kind: str
    target_body: str
    arguments: Mapping[str, Any]
    read_refs: tuple[SemaRef, ...] = ()
    write_names: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Operation":
        value = require_mapping(raw, "Operation")
        reject_unknown(value, {"kind", "targetBody", "arguments", "readRefs", "writeNames"}, "Operation")
        require_fields(value, {"kind", "targetBody", "arguments"}, "Operation")
        kind = require_string(value["kind"], "Operation.kind")
        if kind not in SUPPORTED_OPERATION_KINDS:
            raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, f"unsupported operation: {kind}")
        read_refs_raw = value.get("readRefs", [])
        if not isinstance(read_refs_raw, list):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Operation.readRefs must be an array")
        return cls(
            kind=kind,
            target_body=require_string(value["targetBody"], "Operation.targetBody"),
            arguments=_canonical_mapping(value["arguments"], "Operation.arguments"),
            read_refs=tuple(SemaRef.from_dict(item) for item in read_refs_raw),
            write_names=require_string_list(value.get("writeNames", []), "Operation.writeNames"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "arguments": dict(self.arguments),
            "kind": self.kind,
            "readRefs": [item.to_dict() for item in self.read_refs],
            "targetBody": self.target_body,
            "writeNames": list(self.write_names),
        }


@dataclass(frozen=True, slots=True)
class CandidatePlan:
    task_id: str
    summary: str
    proposed_operations: tuple[Operation, ...]
    clarification_questions: tuple[str, ...] = ()
    schema_version: str = SCHEMA_VERSION

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "CandidatePlan":
        value = require_mapping(raw, "CandidatePlan")
        allowed = {
            "schemaVersion",
            "taskId",
            "summary",
            "proposedOperations",
            "clarificationQuestions",
        }
        reject_unknown(value, allowed, "CandidatePlan")
        require_fields(value, allowed, "CandidatePlan")
        _require_schema(value)
        operations = value["proposedOperations"]
        if not isinstance(operations, list):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "CandidatePlan.proposedOperations must be an array")
        return cls(
            task_id=require_string(value["taskId"], "CandidatePlan.taskId"),
            summary=require_string(value["summary"], "CandidatePlan.summary", nonempty=False),
            proposed_operations=tuple(Operation.from_dict(item) for item in operations),
            clarification_questions=require_string_list(
                value["clarificationQuestions"], "CandidatePlan.clarificationQuestions"
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "clarificationQuestions": list(self.clarification_questions),
            "proposedOperations": [item.to_dict() for item in self.proposed_operations],
            "schemaVersion": self.schema_version,
            "summary": self.summary,
            "taskId": self.task_id,
        }


@dataclass(frozen=True, slots=True)
class OperationManifest:
    operation_id: str
    document_instance_id: str
    base_revision: int
    base_fingerprint: str
    read_set: tuple[SemaRef, ...]
    write_set: tuple[str, ...]
    operations: tuple[Operation, ...]
    invariants: tuple[str, ...]
    version_matrix: Mapping[str, str]
    assistant_conditions: tuple[str, ...] = ()
    schema_version: str = SCHEMA_VERSION

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "OperationManifest":
        value = require_mapping(raw, "OperationManifest")
        allowed = {
            "schemaVersion",
            "operationId",
            "documentInstanceId",
            "baseRevision",
            "baseFingerprint",
            "readSet",
            "writeSet",
            "operations",
            "invariants",
            "versionMatrix",
            "assistantConditions",
        }
        reject_unknown(value, allowed, "OperationManifest")
        require_fields(value, allowed, "OperationManifest")
        _require_schema(value)
        base_revision = value["baseRevision"]
        if not isinstance(base_revision, int) or isinstance(base_revision, bool) or base_revision < 0:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "OperationManifest.baseRevision must be non-negative")
        read_set = value["readSet"]
        operations = value["operations"]
        if not isinstance(read_set, list) or not isinstance(operations, list):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "manifest readSet and operations must be arrays")
        version_matrix = require_mapping(value["versionMatrix"], "OperationManifest.versionMatrix")
        return cls(
            operation_id=require_string(value["operationId"], "OperationManifest.operationId"),
            document_instance_id=require_string(
                value["documentInstanceId"], "OperationManifest.documentInstanceId"
            ),
            base_revision=base_revision,
            base_fingerprint=require_sha256(value["baseFingerprint"], "OperationManifest.baseFingerprint"),
            read_set=tuple(SemaRef.from_dict(item) for item in read_set),
            write_set=require_string_list(value["writeSet"], "OperationManifest.writeSet"),
            operations=tuple(Operation.from_dict(item) for item in operations),
            invariants=require_string_list(value["invariants"], "OperationManifest.invariants"),
            version_matrix={
                str(key): require_string(item, f"OperationManifest.versionMatrix.{key}")
                for key, item in version_matrix.items()
            },
            assistant_conditions=require_string_list(
                value["assistantConditions"], "OperationManifest.assistantConditions"
            ),
        )

    def __post_init__(self) -> None:
        require_sha256(self.base_fingerprint, "OperationManifest.baseFingerprint")
        if not self.operations:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "OperationManifest.operations must not be empty")
        bodies = {operation.target_body for operation in self.operations}
        if len(bodies) != 1:
            raise SemaError(ErrorCode.VALIDATION_FAILED, "one manifest may write exactly one Body")

    def to_dict(self) -> dict[str, Any]:
        return {
            "assistantConditions": list(self.assistant_conditions),
            "baseFingerprint": self.base_fingerprint,
            "baseRevision": self.base_revision,
            "documentInstanceId": self.document_instance_id,
            "invariants": list(self.invariants),
            "operationId": self.operation_id,
            "operations": [item.to_dict() for item in self.operations],
            "readSet": [item.to_dict() for item in self.read_set],
            "schemaVersion": self.schema_version,
            "versionMatrix": dict(self.version_matrix),
            "writeSet": list(self.write_set),
        }

    @property
    def manifest_hash(self) -> str:
        return canonical_hash(self.to_dict())

    @property
    def idempotency_key(self) -> str:
        return f"{self.operation_id}:{self.manifest_hash}"


@dataclass(frozen=True, slots=True)
class PreviewBundle:
    operation_id: str
    manifest_hash: str
    base_fingerprint: str
    preview_result_fingerprint: str
    feature_diff: tuple[Mapping[str, Any], ...]
    parameter_diff: tuple[Mapping[str, Any], ...]
    diagnostics: tuple[Mapping[str, Any], ...]
    postconditions: tuple[Mapping[str, Any], ...]
    preview_artifact: str | None = None
    schema_version: str = SCHEMA_VERSION

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "PreviewBundle":
        value = require_mapping(raw, "PreviewBundle")
        allowed = {
            "schemaVersion",
            "operationId",
            "manifestHash",
            "baseFingerprint",
            "previewResultFingerprint",
            "featureDiff",
            "parameterDiff",
            "diagnostics",
            "postconditions",
            "previewArtifact",
        }
        reject_unknown(value, allowed, "PreviewBundle")
        required = allowed.difference({"previewArtifact"})
        require_fields(value, required, "PreviewBundle")
        _require_schema(value)

        def mappings(name: str) -> tuple[Mapping[str, Any], ...]:
            raw_items = value[name]
            if not isinstance(raw_items, list):
                raise SemaError(ErrorCode.INVALID_SCHEMA, f"PreviewBundle.{name} must be an array")
            return tuple(_canonical_mapping(item, f"PreviewBundle.{name}") for item in raw_items)

        return cls(
            operation_id=require_string(value["operationId"], "PreviewBundle.operationId"),
            manifest_hash=require_sha256(value["manifestHash"], "PreviewBundle.manifestHash"),
            base_fingerprint=require_sha256(value["baseFingerprint"], "PreviewBundle.baseFingerprint"),
            preview_result_fingerprint=require_sha256(
                value["previewResultFingerprint"], "PreviewBundle.previewResultFingerprint"
            ),
            feature_diff=mappings("featureDiff"),
            parameter_diff=mappings("parameterDiff"),
            diagnostics=mappings("diagnostics"),
            postconditions=mappings("postconditions"),
            preview_artifact=value.get("previewArtifact"),
        )

    def __post_init__(self) -> None:
        require_sha256(self.manifest_hash, "PreviewBundle.manifestHash")
        require_sha256(self.base_fingerprint, "PreviewBundle.baseFingerprint")
        require_sha256(self.preview_result_fingerprint, "PreviewBundle.previewResultFingerprint")

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "baseFingerprint": self.base_fingerprint,
            "diagnostics": [dict(item) for item in self.diagnostics],
            "featureDiff": [dict(item) for item in self.feature_diff],
            "manifestHash": self.manifest_hash,
            "operationId": self.operation_id,
            "parameterDiff": [dict(item) for item in self.parameter_diff],
            "postconditions": [dict(item) for item in self.postconditions],
            "previewResultFingerprint": self.preview_result_fingerprint,
            "schemaVersion": self.schema_version,
        }
        if self.preview_artifact is not None:
            result["previewArtifact"] = self.preview_artifact
        return result


@dataclass(frozen=True, slots=True)
class ApprovalClaims:
    document_instance_id: str
    operation_id: str
    base_fingerprint: str
    manifest_hash: str
    preview_result_fingerprint: str
    nonce: str
    issued_at: int
    expires_at: int
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseFingerprint": self.base_fingerprint,
            "documentInstanceId": self.document_instance_id,
            "expiresAt": self.expires_at,
            "issuedAt": self.issued_at,
            "manifestHash": self.manifest_hash,
            "nonce": self.nonce,
            "operationId": self.operation_id,
            "previewResultFingerprint": self.preview_result_fingerprint,
            "schemaVersion": self.schema_version,
        }


@dataclass(frozen=True, slots=True)
class CommitResult:
    status: str
    operation_id: str
    manifest_hash: str
    result_fingerprint: str | None = None
    pre_checkpoint: str | None = None
    post_checkpoint: str | None = None
    error: Mapping[str, Any] | None = None
    recovered: bool = False
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "manifestHash": self.manifest_hash,
            "operationId": self.operation_id,
            "recovered": self.recovered,
            "schemaVersion": self.schema_version,
            "status": self.status,
        }
        optional = {
            "resultFingerprint": self.result_fingerprint,
            "preCheckpoint": self.pre_checkpoint,
            "postCheckpoint": self.post_checkpoint,
            "error": dict(self.error) if self.error is not None else None,
        }
        result.update({key: value for key, value in optional.items() if value is not None})
        return result
