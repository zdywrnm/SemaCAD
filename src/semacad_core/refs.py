from __future__ import annotations

from .errors import ErrorCode, SemaError
from .protocol import SemaRef, SemaSnapshot, SnapshotObject


def resolve_object_ref(snapshot: SemaSnapshot, reference: SemaRef) -> SnapshotObject:
    if reference.document_instance_id != snapshot.document_instance_id:
        raise SemaError(ErrorCode.STALE_BASE, "reference belongs to another document")
    if reference.base_revision != snapshot.base_revision:
        raise SemaError(ErrorCode.STALE_BASE, "reference belongs to another revision")

    candidates = list(snapshot.objects)
    if reference.kind == "identity":
        candidates = [item for item in candidates if item.name == reference.object_name]
        if reference.object_type:
            candidates = [item for item in candidates if item.type_id == reference.object_type]
        if reference.body_name:
            candidates = [item for item in candidates if item.body_name == reference.body_name]
    else:
        selector = dict(reference.selector or {})
        supported = {"name", "label", "typeId", "bodyName", "supportedForWrite"}
        unknown = set(selector).difference(supported)
        if unknown:
            raise SemaError(
                ErrorCode.INVALID_SCHEMA,
                "unsupported object selector fields",
                {"unknown": sorted(unknown)},
            )
        if "name" in selector:
            candidates = [item for item in candidates if item.name == selector["name"]]
        if "label" in selector:
            candidates = [item for item in candidates if item.label == selector["label"]]
        if "typeId" in selector:
            candidates = [item for item in candidates if item.type_id == selector["typeId"]]
        if "bodyName" in selector:
            candidates = [item for item in candidates if item.body_name == selector["bodyName"]]
        if "supportedForWrite" in selector:
            candidates = [
                item for item in candidates if item.supported_for_write is selector["supportedForWrite"]
            ]

    if len(candidates) == 0:
        raise SemaError(ErrorCode.REF_NOT_FOUND, "reference resolved to zero objects")
    if len(candidates) != reference.expected_cardinality:
        raise SemaError(
            ErrorCode.AMBIGUOUS_REF,
            "reference cardinality does not match",
            {"expected": reference.expected_cardinality, "actual": len(candidates)},
        )
    if reference.expected_cardinality != 1:
        raise SemaError(ErrorCode.AMBIGUOUS_REF, "single-object operation requires cardinality one")
    return candidates[0]
