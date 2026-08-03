from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from .canonical import normalize_quantity
from .errors import ErrorCode, SemaError
from .protocol import CandidatePlan, Operation, SCHEMA_VERSION, SemaRef


RECIPE_NAMES = frozenset(
    {
        "recipe_fully_constrained_rectangle_pad",
        "recipe_positioned_hole_pattern",
    }
)


def _quantity_schema(dimension: str) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["dimension", "siValue"],
        "properties": {
            "dimension": {"const": dimension},
            "siValue": {"type": "string", "pattern": "^-?(0|[1-9][0-9]*)(\\.[0-9]+)?$"},
        },
    }


def _point_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["x", "y"],
        "properties": {
            "x": _quantity_schema("length"),
            "y": _quantity_schema("length"),
        },
    }


def _identity_ref_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "kind",
            "documentInstanceId",
            "baseRevision",
            "objectName",
            "objectType",
            "bodyName",
            "mappedElement",
        ],
        "properties": {
            "kind": {"const": "identity"},
            "documentInstanceId": {"type": "string"},
            "baseRevision": {"type": "integer", "minimum": 0},
            "objectName": {"type": "string"},
            "objectType": {"type": "string"},
            "bodyName": {"type": "string"},
            "mappedElement": {"type": "string"},
            "sourceFeature": {"type": "string"},
            "expectedCardinality": {"const": 1},
            "geometrySignature": {"type": "object"},
            "adjacencySignature": {"type": "object"},
            "tolerance": {"type": "object"},
        },
    }


def recipe_tool(name: str) -> dict[str, Any]:
    common = {
        "schemaVersion": {"type": "string", "const": SCHEMA_VERSION},
        "taskId": {"type": "string"},
        "summary": {"type": "string"},
        "targetBody": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
    }
    if name == "recipe_fully_constrained_rectangle_pad":
        parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "schemaVersion",
                "taskId",
                "summary",
                "targetBody",
                "supportPlane",
                "origin",
                "width",
                "height",
                "length",
            ],
            "properties": {
                **common,
                "bodyLabel": {"type": "string"},
                "sketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "sketchLabel": {"type": "string"},
                "padName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "padLabel": {"type": "string"},
                "supportPlane": {"enum": ["XY_Plane", "XZ_Plane", "YZ_Plane"]},
                "origin": _point_schema(),
                "width": _quantity_schema("length"),
                "height": _quantity_schema("length"),
                "length": _quantity_schema("length"),
            },
        }
        description = (
            "Create one new Body containing a fully constrained rectangle sketch and Pad. "
            "The local Harness deterministically expands this recipe into five native L2 operations."
        )
    elif name == "recipe_positioned_hole_pattern":
        pattern_schema = {
            "oneOf": [
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["kind", "axis", "occurrences", "angle"],
                    "properties": {
                        "kind": {"const": "polar"},
                        "axis": {"enum": ["X_Axis", "Y_Axis", "Z_Axis"]},
                        "occurrences": {"type": "integer", "minimum": 2},
                        "angle": _quantity_schema("angle"),
                    },
                },
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["kind", "direction", "occurrences", "spacing"],
                    "properties": {
                        "kind": {"const": "linear"},
                        "direction": {
                            "enum": [
                                "X_Axis",
                                "Y_Axis",
                                "Z_Axis",
                                "Horizontal_Axis",
                                "Vertical_Axis",
                            ]
                        },
                        "occurrences": {"type": "integer", "minimum": 2},
                        "spacing": _quantity_schema("length"),
                    },
                },
            ]
        }
        parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "schemaVersion",
                "taskId",
                "summary",
                "targetBody",
                "support",
                "center",
                "holeDiameter",
                "holeDepth",
                "pattern",
            ],
            "properties": {
                **common,
                "sketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "holeName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "patternName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "support": _identity_ref_schema(),
                "center": _point_schema(),
                "holeDiameter": _quantity_schema("length"),
                "holeDepth": _quantity_schema("length"),
                "cutType": {"enum": ["Dimension", "ThroughAll"]},
                "pattern": pattern_schema,
            },
        }
        description = (
            "Create a fully constrained positioned hole on one selected face, then a linear or polar "
            "Part Design pattern. The local Harness expands only to native L2 operations."
        )
    else:
        raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, f"unsupported recipe: {name}")
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": parameters,
        },
    }


def _mapping(raw: Any, name: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{name} must be an object")
    return dict(raw)


def _exact(raw: Any, name: str, required: set[str], optional: set[str]) -> dict[str, Any]:
    value = _mapping(raw, name)
    unknown = set(value).difference(required).difference(optional)
    missing = required.difference(value)
    if unknown or missing:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            f"{name} has invalid fields",
            {"unknown": sorted(unknown), "missing": sorted(missing)},
        )
    return value


def _quantity(raw: Any, name: str, dimension: str, *, positive: bool = False) -> dict[str, str]:
    value = _exact(raw, name, {"dimension", "siValue"}, set())
    if value["dimension"] != dimension or not isinstance(value["siValue"], str):
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{name} must be a {dimension} quantity")
    normalized = normalize_quantity(value["siValue"], dimension)
    if normalized != value:
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{name} is not canonical")
    try:
        decimal_value = Decimal(value["siValue"])
    except InvalidOperation as error:
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{name} is not decimal") from error
    if positive and decimal_value <= 0:
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{name} must be positive")
    return normalized


def _point(raw: Any, name: str) -> dict[str, dict[str, str]]:
    value = _exact(raw, name, {"x", "y"}, set())
    return {
        "x": _quantity(value["x"], f"{name}.x", "length"),
        "y": _quantity(value["y"], f"{name}.y", "length"),
    }


def _reference(geometry_id: str, position: str = "whole") -> dict[str, str]:
    return {"geometryId": geometry_id, "position": position}


def _constraint(
    kind: str,
    constraint_id: str,
    references: list[dict[str, str]],
    value: dict[str, str] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "kind": kind,
        "constraintId": constraint_id,
        "references": references,
    }
    if value is not None:
        result["value"] = value
    return result


def _base_fields(raw: Mapping[str, Any], recipe: str) -> tuple[str, str, str]:
    if raw.get("schemaVersion") != SCHEMA_VERSION:
        raise SemaError(ErrorCode.VERSION_MISMATCH, f"{recipe} schemaVersion mismatch")
    task_id = raw.get("taskId")
    summary = raw.get("summary")
    target_body = raw.get("targetBody")
    if not all(isinstance(item, str) and item for item in (task_id, target_body)):
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{recipe} taskId and targetBody are required")
    if not isinstance(summary, str):
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{recipe} summary must be text")
    return task_id, summary, target_body


def _rectangle_pad(raw: Any) -> CandidatePlan:
    required = {
        "schemaVersion",
        "taskId",
        "summary",
        "targetBody",
        "supportPlane",
        "origin",
        "width",
        "height",
        "length",
    }
    optional = {"bodyLabel", "sketchName", "sketchLabel", "padName", "padLabel"}
    value = _exact(raw, "rectangle-pad recipe", required, optional)
    task_id, summary, body = _base_fields(value, "rectangle-pad recipe")
    plane = value["supportPlane"]
    if plane not in {"XY_Plane", "XZ_Plane", "YZ_Plane"}:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "rectangle-pad supportPlane is invalid")
    origin = _point(value["origin"], "rectangle-pad origin")
    width = _quantity(value["width"], "rectangle-pad width", "length", positive=True)
    height = _quantity(value["height"], "rectangle-pad height", "length", positive=True)
    length = _quantity(value["length"], "rectangle-pad length", "length", positive=True)
    sketch = value.get("sketchName", "Sketch")
    pad = value.get("padName", "Pad")
    body_label = value.get("bodyLabel", "主体")
    sketch_label = value.get("sketchLabel", "全约束矩形")
    pad_label = value.get("padLabel", "矩形凸台")
    if not all(isinstance(item, str) and item for item in (sketch, pad, body_label, sketch_label, pad_label)):
        raise SemaError(ErrorCode.INVALID_SCHEMA, "rectangle-pad names and labels must be text")
    edge = lambda index, position="whole": _reference(f"profile.edge{index}", position)
    constraints = [
        _constraint("horizontal", "profileHorizontal0", [edge(0)]),
        _constraint("vertical", "profileVertical1", [edge(1)]),
        _constraint("horizontal", "profileHorizontal2", [edge(2)]),
        _constraint("vertical", "profileVertical3", [edge(3)]),
        _constraint("coincidence", "profileCoincident01", [edge(0, "end"), edge(1, "start")]),
        _constraint("coincidence", "profileCoincident12", [edge(1, "end"), edge(2, "start")]),
        _constraint("coincidence", "profileCoincident23", [edge(2, "end"), edge(3, "start")]),
        _constraint("coincidence", "profileCoincident30", [edge(3, "end"), edge(0, "start")]),
        _constraint("distanceX", "profileOriginX", [edge(0, "start")], origin["x"]),
        _constraint("distanceY", "profileOriginY", [edge(0, "start")], origin["y"]),
        _constraint("distance", "profileWidth", [edge(0)], width),
        _constraint("distance", "profileHeight", [edge(1)], height),
    ]
    operations = (
        Operation("create_body", body, {"nameHint": body, "label": body_label}, (), (body,)),
        Operation(
            "create_sketch",
            body,
            {"nameHint": sketch, "label": sketch_label, "supportPlane": plane, "mapMode": "FlatFace"},
            (),
            (sketch,),
        ),
        Operation(
            "add_sketch_geometry",
            body,
            {
                "sketch": sketch,
                "geometry": [{
                    "kind": "rectangle",
                    "geometryId": "profile",
                    "origin": origin,
                    "width": width,
                    "height": height,
                }],
            },
            (),
            (sketch,),
        ),
        Operation(
            "add_sketch_constraints",
            body,
            {"sketch": sketch, "constraints": constraints},
            (),
            (sketch,),
        ),
        Operation(
            "create_pad",
            body,
            {
                "nameHint": pad,
                "label": pad_label,
                "sketch": sketch,
                "length": length,
                "reversed": False,
                "midplane": False,
            },
            (),
            (pad,),
        ),
    )
    return CandidatePlan(task_id=task_id, summary=summary, proposed_operations=operations)


def _hole_pattern(raw: Any) -> CandidatePlan:
    required = {
        "schemaVersion",
        "taskId",
        "summary",
        "targetBody",
        "support",
        "center",
        "holeDiameter",
        "holeDepth",
        "pattern",
    }
    optional = {"sketchName", "holeName", "patternName", "cutType"}
    value = _exact(raw, "hole-pattern recipe", required, optional)
    task_id, summary, body = _base_fields(value, "hole-pattern recipe")
    support = SemaRef.from_dict(_mapping(value["support"], "hole-pattern support"))
    if support.kind != "identity" or not support.mapped_element:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "hole-pattern support must bind one selected face")
    if support.body_name != body:
        raise SemaError(ErrorCode.VALIDATION_FAILED, "hole-pattern support must belong to targetBody")
    center = _point(value["center"], "hole-pattern center")
    diameter = _quantity(value["holeDiameter"], "hole-pattern diameter", "length", positive=True)
    depth = _quantity(value["holeDepth"], "hole-pattern depth", "length", positive=True)
    radius = normalize_quantity(str(Decimal(diameter["siValue"]) / Decimal(2)), "length")
    sketch = value.get("sketchName", "HoleSketch")
    hole = value.get("holeName", "Hole")
    pattern_name = value.get("patternName", "HolePattern")
    cut_type = value.get("cutType", "ThroughAll")
    if cut_type not in {"Dimension", "ThroughAll"}:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "hole-pattern cutType is invalid")
    if not all(isinstance(item, str) and item for item in (sketch, hole, pattern_name)):
        raise SemaError(ErrorCode.INVALID_SCHEMA, "hole-pattern names must be text")
    pattern = _mapping(value["pattern"], "hole-pattern pattern")
    pattern_kind = pattern.get("kind")
    if pattern_kind == "polar":
        pattern = _exact(pattern, "polar pattern", {"kind", "axis", "occurrences", "angle"}, set())
        if pattern["axis"] not in {"X_Axis", "Y_Axis", "Z_Axis"}:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "polar pattern axis is invalid")
        angle = _quantity(pattern["angle"], "polar pattern angle", "angle", positive=True)
        pattern_operation = Operation(
            "create_polar_pattern",
            body,
            {
                "nameHint": pattern_name,
                "label": "孔圆周阵列",
                "features": [hole],
                "axis": pattern["axis"],
                "occurrences": pattern["occurrences"],
                "angle": angle,
            },
            (),
            (pattern_name,),
        )
    elif pattern_kind == "linear":
        pattern = _exact(
            pattern,
            "linear pattern",
            {"kind", "direction", "occurrences", "spacing"},
            set(),
        )
        allowed_directions = {
            "X_Axis",
            "Y_Axis",
            "Z_Axis",
            "Horizontal_Axis",
            "Vertical_Axis",
        }
        if pattern["direction"] not in allowed_directions:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "linear pattern direction is invalid")
        spacing = _quantity(pattern["spacing"], "linear pattern spacing", "length", positive=True)
        pattern_operation = Operation(
            "create_linear_pattern",
            body,
            {
                "nameHint": pattern_name,
                "label": "孔线性阵列",
                "features": [hole],
                "direction": pattern["direction"],
                "occurrences": pattern["occurrences"],
                "spacing": spacing,
            },
            (),
            (pattern_name,),
        )
    else:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "hole-pattern pattern kind is invalid")
    occurrences = pattern.get("occurrences")
    if not isinstance(occurrences, int) or isinstance(occurrences, bool) or occurrences < 2:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "hole-pattern occurrences must be >= 2")
    circle_ref = _reference("holeProfile", "center")
    operations = (
        Operation(
            "create_sketch",
            body,
            {
                "nameHint": sketch,
                "label": "定位孔草图",
                "supportPlane": support.to_dict(),
                "mapMode": "FlatFace",
            },
            (support,),
            (sketch,),
        ),
        Operation(
            "add_sketch_geometry",
            body,
            {
                "sketch": sketch,
                "geometry": [{
                    "kind": "circle",
                    "geometryId": "holeProfile",
                    "center": center,
                    "radius": radius,
                }],
            },
            (),
            (sketch,),
        ),
        Operation(
            "add_sketch_constraints",
            body,
            {
                "sketch": sketch,
                "constraints": [
                    _constraint("distanceX", "holeCenterX", [circle_ref], center["x"]),
                    _constraint("distanceY", "holeCenterY", [circle_ref], center["y"]),
                    _constraint("diameter", "holeDiameter", [_reference("holeProfile")], diameter),
                ],
            },
            (),
            (sketch,),
        ),
        Operation(
            "create_hole",
            body,
            {
                "nameHint": hole,
                "label": "定位孔",
                "sketch": sketch,
                "diameter": diameter,
                "depth": depth,
                "cutType": cut_type,
            },
            (),
            (hole,),
        ),
        pattern_operation,
    )
    return CandidatePlan(task_id=task_id, summary=summary, proposed_operations=operations)


def expand_recipe(name: str, arguments: Any) -> CandidatePlan:
    if name == "recipe_fully_constrained_rectangle_pad":
        return _rectangle_pad(arguments)
    if name == "recipe_positioned_hole_pattern":
        return _hole_pattern(arguments)
    raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, f"unsupported recipe: {name}")
