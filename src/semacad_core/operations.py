from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from .canonical import normalize_quantity, semantic_fingerprint
from .errors import ErrorCode, SemaError
from .protocol import CandidatePlan, Operation, OperationManifest, SemaRef, SemaSnapshot


MANDATORY_INVARIANTS = (
    "document.recompute.success",
    "shape.valid",
    "body.singleSolid",
    "body.tipConsistent",
    "references.resolved",
    "agentEditedSketches.fullyConstrained",
    "stockFreeCADObjectsOnly",
)


_ARGUMENT_RULES: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "create_body": (frozenset({"nameHint", "label"}), frozenset({"nameHint", "label"})),
    "create_datum_plane": (
        frozenset({"nameHint", "label", "support", "offset", "mapMode"}),
        frozenset({"nameHint", "label", "support"}),
    ),
    "create_sketch": (
        frozenset({"nameHint", "label", "supportPlane", "mapMode"}),
        frozenset({"nameHint", "label", "supportPlane"}),
    ),
    "add_sketch_geometry": (frozenset({"sketch", "geometry"}), frozenset({"sketch", "geometry"})),
    "add_sketch_constraints": (
        frozenset({"sketch", "constraints"}),
        frozenset({"sketch", "constraints"}),
    ),
    "edit_sketch": (
        frozenset({"sketch", "geometryEdits", "constraintEdits"}),
        frozenset({"sketch"}),
    ),
    "create_pad": (
        frozenset({"nameHint", "label", "sketch", "length", "reversed", "midplane"}),
        frozenset({"nameHint", "label", "sketch", "length"}),
    ),
    "create_pocket": (
        frozenset({"nameHint", "label", "sketch", "length", "reversed", "midplane", "throughAll"}),
        frozenset({"nameHint", "label", "sketch"}),
    ),
    "create_revolve": (
        frozenset({"nameHint", "label", "sketch", "angle", "axis", "reversed"}),
        frozenset({"nameHint", "label", "sketch", "angle", "axis"}),
    ),
    "create_hole": (
        frozenset({"nameHint", "label", "sketch", "diameter", "depth", "cutType"}),
        frozenset({"nameHint", "label", "sketch", "diameter", "depth"}),
    ),
    "create_fillet": (
        frozenset({"nameHint", "label", "base", "edges", "radius"}),
        frozenset({"nameHint", "label", "base", "edges", "radius"}),
    ),
    "create_chamfer": (
        frozenset({"nameHint", "label", "base", "edges", "size"}),
        frozenset({"nameHint", "label", "base", "edges", "size"}),
    ),
    "create_mirror": (
        frozenset({"nameHint", "label", "features", "plane"}),
        frozenset({"nameHint", "label", "features", "plane"}),
    ),
    "create_linear_pattern": (
        frozenset({"nameHint", "label", "features", "direction", "occurrences", "spacing"}),
        frozenset({"nameHint", "label", "features", "direction", "occurrences", "spacing"}),
    ),
    "create_polar_pattern": (
        frozenset({"nameHint", "label", "features", "axis", "occurrences", "angle"}),
        frozenset({"nameHint", "label", "features", "axis", "occurrences", "angle"}),
    ),
    "set_parameter": (
        frozenset({"object", "property", "value"}),
        frozenset({"object", "property", "value"}),
    ),
    "set_expression": (
        frozenset({"object", "property", "expression"}),
        frozenset({"object", "property", "expression"}),
    ),
    "delete_leaf_feature": (frozenset({"object"}), frozenset({"object"})),
}


def _validate_quantity(raw: Any, name: str) -> None:
    if not isinstance(raw, Mapping) or set(raw) != {"siValue", "dimension"}:
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{name} must be a canonical quantity")
    normalized = normalize_quantity(raw["siValue"], raw["dimension"])
    if dict(raw) != normalized:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            f"{name} is not normalized",
            {"expected": normalized},
        )


def validate_operation(operation: Operation) -> None:
    allowed, required = _ARGUMENT_RULES[operation.kind]
    actual = set(operation.arguments)
    unknown = actual.difference(allowed)
    missing = required.difference(actual)
    if unknown or missing:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            f"invalid arguments for {operation.kind}",
            {"unknown": sorted(unknown), "missing": sorted(missing)},
        )
    quantity_fields = {
        "offset",
        "length",
        "angle",
        "diameter",
        "depth",
        "radius",
        "size",
        "spacing",
        "value",
    }
    for name in quantity_fields.intersection(actual):
        _validate_quantity(operation.arguments[name], f"{operation.kind}.{name}")
    if "occurrences" in actual:
        occurrences = operation.arguments["occurrences"]
        if not isinstance(occurrences, int) or isinstance(occurrences, bool) or occurrences < 2:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "pattern occurrences must be an integer >= 2")
    if operation.kind in {"add_sketch_geometry", "add_sketch_constraints"}:
        key = "geometry" if operation.kind == "add_sketch_geometry" else "constraints"
        if not isinstance(operation.arguments[key], list) or not operation.arguments[key]:
            raise SemaError(ErrorCode.INVALID_SCHEMA, f"{operation.kind}.{key} must be a non-empty array")


def build_base_state(
    snapshot: SemaSnapshot,
    operations: tuple[Operation, ...],
    read_set: tuple[SemaRef, ...],
) -> dict[str, Any]:
    target_body = operations[0].target_body
    names = {reference.object_name for reference in read_set if reference.object_name}
    names.update(item.name for item in snapshot.objects if item.body_name == target_body or item.name == target_body)
    by_name = {item.name: item for item in snapshot.objects}
    queue = list(names)
    while queue:
        item = by_name.get(queue.pop())
        if item is None:
            continue
        for dependency in item.dependencies:
            if dependency not in names:
                names.add(dependency)
                queue.append(dependency)
    objects = [by_name[name].to_dict() for name in sorted(names) if name in by_name]
    return {
        "baseRevision": snapshot.base_revision,
        "boundSelection": [reference.to_dict() for reference in read_set],
        "documentInstanceId": snapshot.document_instance_id,
        "objects": objects,
        "targetBody": target_body,
        "versionMatrix": dict(snapshot.version_matrix),
    }


def _operation_object_names(operation: Operation, snapshot_names: frozenset[str]) -> set[str]:
    args = operation.arguments
    names = {reference.object_name for reference in operation.read_refs if reference.object_name}
    for key in ("object", "sketch", "base"):
        value = args.get(key)
        if isinstance(value, str):
            names.add(value)
    for key in ("features",):
        value = args.get(key)
        if isinstance(value, list):
            names.update(item for item in value if isinstance(item, str))
    for key in ("support", "supportPlane", "axis", "plane", "direction"):
        value = args.get(key)
        if isinstance(value, Mapping):
            object_name = value.get("objectName")
            if isinstance(object_name, str):
                names.add(object_name)
        elif isinstance(value, str) and value in snapshot_names:
            names.add(value)
    edges = args.get("edges")
    if isinstance(edges, list):
        for raw in edges:
            if isinstance(raw, Mapping) and isinstance(raw.get("objectName"), str):
                names.add(raw["objectName"])
    return {name for name in names if name}


def _expected_write_names(operation: Operation) -> set[str]:
    args = operation.arguments
    if "nameHint" in args and isinstance(args["nameHint"], str):
        return {args["nameHint"]}
    if operation.kind in {
        "add_sketch_geometry",
        "add_sketch_constraints",
        "edit_sketch",
    }:
        return {str(args["sketch"])}
    if operation.kind in {"set_parameter", "set_expression", "delete_leaf_feature"}:
        return {str(args["object"])}
    return set()


def validate_plan_scope(
    snapshot: SemaSnapshot,
    plan: CandidatePlan,
    disclosed_names: frozenset[str] | None,
) -> None:
    by_name = {item.name: item for item in snapshot.objects}
    snapshot_names = frozenset(by_name)
    known = set(disclosed_names if disclosed_names is not None else snapshot_names)
    known.update(reference.object_name for reference in snapshot.selection if reference.object_name)
    produced: set[str] = set()
    target_body = plan.proposed_operations[0].target_body
    existing_body = by_name.get(target_body)
    if existing_body is not None:
        if existing_body.type_id != "PartDesign::Body":
            raise SemaError(ErrorCode.UNSUPPORTED_OBJECT, "targetBody is not a Part Design Body")
        if target_body not in known:
            raise SemaError(
                ErrorCode.PERMISSION_DENIED,
                "target Body is outside disclosed task context",
            )
    elif plan.proposed_operations[0].kind != "create_body":
        raise SemaError(
            ErrorCode.REF_NOT_FOUND,
            "a new target Body must be created by the first operation",
        )
    for operation in plan.proposed_operations:
        referenced = _operation_object_names(operation, snapshot_names)
        unavailable = referenced.difference(known).difference(produced)
        if unavailable:
            raise SemaError(
                ErrorCode.PERMISSION_DENIED,
                "candidate plan references objects outside disclosed task context",
                {"objects": sorted(unavailable)},
            )
        for name in referenced:
            item = by_name.get(name)
            if item is None:
                continue
            if item.name != target_body and item.body_name != target_body:
                raise SemaError(
                    ErrorCode.VALIDATION_FAILED,
                    "candidate plan crosses the target Body boundary",
                    {"object": name, "targetBody": target_body},
                )
        expected_writes = _expected_write_names(operation)
        declared = set(operation.write_names)
        if not expected_writes.issubset(declared):
            raise SemaError(
                ErrorCode.INVALID_SCHEMA,
                "operation writeNames does not cover its actual write target",
                {"missing": sorted(expected_writes.difference(declared))},
            )
        unknown_writes = declared.difference(known).difference(produced).difference(expected_writes)
        if unknown_writes:
            raise SemaError(
                ErrorCode.PERMISSION_DENIED,
                "operation declares undisclosed write targets",
                {"objects": sorted(unknown_writes)},
            )
        produced.update(expected_writes)
        known.update(expected_writes)


def compile_manifest(
    snapshot: SemaSnapshot,
    plan: CandidatePlan,
    *,
    disclosed_names: frozenset[str] | None = None,
) -> OperationManifest:
    if plan.clarification_questions:
        raise SemaError(
            ErrorCode.NEEDS_CLARIFICATION,
            "candidate plan still contains clarification questions",
            {"questions": list(plan.clarification_questions)},
        )
    if not plan.proposed_operations:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "candidate plan has no operations")
    for operation in plan.proposed_operations:
        validate_operation(operation)
    bodies = {operation.target_body for operation in plan.proposed_operations}
    if len(bodies) != 1:
        raise SemaError(ErrorCode.VALIDATION_FAILED, "one plan may target exactly one Body")
    validate_plan_scope(snapshot, plan, disclosed_names)

    refs: list[SemaRef] = []
    seen_refs: set[str] = set()
    for operation in plan.proposed_operations:
        for reference in operation.read_refs:
            key = canonical_key = semantic_fingerprint(reference.to_dict())
            if canonical_key not in seen_refs:
                seen_refs.add(key)
                refs.append(reference)
    read_set = tuple(refs)
    base_state = build_base_state(snapshot, plan.proposed_operations, read_set)

    target_body = next(iter(bodies))
    for item in snapshot.objects:
        if (item.body_name == target_body or item.name == target_body) and not item.supported_for_write:
            raise SemaError(
                ErrorCode.UNSUPPORTED_OBJECT,
                f"unsupported object is inside the write dependency closure: {item.name}",
            )
    if snapshot.has_external_links:
        raise SemaError(ErrorCode.UNSUPPORTED_OBJECT, "external document links are read-only in V1")

    write_set = tuple(
        sorted({target_body, *(name for operation in plan.proposed_operations for name in operation.write_names)})
    )
    return OperationManifest(
        operation_id=str(uuid.uuid4()),
        document_instance_id=snapshot.document_instance_id,
        base_revision=snapshot.base_revision,
        base_fingerprint=semantic_fingerprint(base_state),
        read_set=read_set,
        write_set=write_set,
        operations=plan.proposed_operations,
        invariants=MANDATORY_INVARIANTS,
        version_matrix=dict(snapshot.version_matrix),
    )
