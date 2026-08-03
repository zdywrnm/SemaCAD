from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from .canonical import normalize_quantity
from .errors import ErrorCode, SemaError
from .protocol import CandidatePlan, Operation, SCHEMA_VERSION, SemaRef


RECIPE_NAMES = frozenset(
    {
        "recipe_fully_constrained_rectangle_pad",
        "recipe_fully_constrained_rectangle_revolve",
        "recipe_fully_constrained_circle_pad",
        "recipe_base_pad_pocket",
        "recipe_base_pad_through_pocket_mirror",
        "recipe_base_pad_datum_pad",
        "recipe_base_pad_fin_linear_pattern",
        "recipe_base_pad_edge_finish",
        "recipe_circular_flange_hole_pattern",
        "recipe_positioned_hole_pattern",
    }
)


def _quantity_schema(dimension: str) -> dict[str, Any]:
    if dimension == "length":
        unit_rule = 'Length uses metres; for example 15 mm is the decimal string "0.015".'
    elif dimension == "angle":
        unit_rule = 'Angle uses radians; for example 180 degrees is approximately "3.141592653589793".'
    else:
        unit_rule = "Use the SI base unit for this physical dimension."
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["dimension", "siValue"],
        "description": (
            "A physical quantity encoded as an exact decimal string in SI base units. "
            + unit_rule
        ),
        "properties": {
            "dimension": {"const": dimension},
            "siValue": {
                "type": "string",
                "pattern": "^-?(0|[1-9][0-9]*)(\\.[0-9]+)?$",
                "description": unit_rule,
            },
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
    elif name == "recipe_fully_constrained_rectangle_revolve":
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
                "angle",
                "axis",
                "reversed",
            ],
            "properties": {
                **common,
                "bodyLabel": {"type": "string"},
                "sketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "sketchLabel": {"type": "string"},
                "revolveName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "revolveLabel": {"type": "string"},
                "supportPlane": {"enum": ["XY_Plane", "XZ_Plane", "YZ_Plane"]},
                "origin": _point_schema(),
                "width": _quantity_schema("length"),
                "height": _quantity_schema("length"),
                "angle": _quantity_schema("angle"),
                "axis": {
                    "enum": [
                        "X_Axis",
                        "Y_Axis",
                        "Z_Axis",
                        "Horizontal_Axis",
                        "Vertical_Axis",
                    ]
                },
                "reversed": {"type": "boolean"},
            },
        }
        description = (
            "Create one new Body containing a fully constrained rectangle sketch and a native "
            "Part Design Revolution. The local Harness deterministically expands this recipe "
            "into five native L2 operations."
        )
    elif name == "recipe_fully_constrained_circle_pad":
        parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "schemaVersion",
                "taskId",
                "summary",
                "targetBody",
                "supportPlane",
                "center",
                "radius",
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
                "center": _point_schema(),
                "radius": _quantity_schema("length"),
                "length": _quantity_schema("length"),
            },
        }
        description = (
            "Create one new Body containing a fully constrained circle sketch and Pad. "
            "The local Harness deterministically expands this recipe into five native L2 operations."
        )
    elif name == "recipe_base_pad_pocket":
        parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "schemaVersion",
                "taskId",
                "summary",
                "targetBody",
                "supportPlane",
                "baseCenter",
                "baseWidth",
                "baseHeight",
                "padLength",
                "pocketCenter",
                "pocketRadius",
                "pocketLength",
            ],
            "properties": {
                **common,
                "bodyLabel": {"type": "string"},
                "baseSketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "baseSketchLabel": {"type": "string"},
                "padName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "padLabel": {"type": "string"},
                "pocketSketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "pocketSketchLabel": {"type": "string"},
                "pocketName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "pocketLabel": {"type": "string"},
                "supportPlane": {"enum": ["XY_Plane", "XZ_Plane", "YZ_Plane"]},
                "baseCenter": _point_schema(),
                "baseWidth": _quantity_schema("length"),
                "baseHeight": _quantity_schema("length"),
                "padLength": _quantity_schema("length"),
                "pocketCenter": _point_schema(),
                "pocketRadius": _quantity_schema("length"),
                "pocketLength": _quantity_schema("length"),
            },
        }
        description = (
            "Create one new Body containing a fully constrained rectangular base Pad, then a "
            "fully constrained circular non-through Pocket on the new Pad's top Face6. The local "
            "Harness binds the same-manifest native face reference and deterministically expands "
            "this recipe into nine native L2 operations."
        )
    elif name == "recipe_base_pad_through_pocket_mirror":
        parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "schemaVersion",
                "taskId",
                "summary",
                "targetBody",
                "supportPlane",
                "baseCenter",
                "baseWidth",
                "baseHeight",
                "padLength",
                "pocketCenter",
                "pocketRadius",
                "mirrorPlane",
            ],
            "properties": {
                **common,
                "baseSketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "padName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "pocketSketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "pocketName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "mirrorName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "supportPlane": {"enum": ["XY_Plane", "XZ_Plane", "YZ_Plane"]},
                "baseCenter": _point_schema(),
                "baseWidth": _quantity_schema("length"),
                "baseHeight": _quantity_schema("length"),
                "padLength": _quantity_schema("length"),
                "pocketCenter": _point_schema(),
                "pocketRadius": _quantity_schema("length"),
                "mirrorPlane": {"enum": ["XY_Plane", "XZ_Plane", "YZ_Plane"]},
            },
        }
        description = (
            "Create a rectangular base Pad, a fully constrained circular through Pocket on the "
            "new Pad's top Face6, and a Part Design mirror of that Pocket. The local Harness "
            "binds the same-manifest face and expands this recipe into ten native L2 operations."
        )
    elif name == "recipe_base_pad_datum_pad":
        parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "schemaVersion",
                "taskId",
                "summary",
                "targetBody",
                "supportPlane",
                "baseCenter",
                "baseWidth",
                "baseHeight",
                "padLength",
                "datumOffset",
                "topOrigin",
                "topWidth",
                "topHeight",
                "topPadLength",
            ],
            "properties": {
                **common,
                "bodyLabel": {"type": "string"},
                "baseSketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "padName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "datumName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "topSketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "topPadName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "supportPlane": {"enum": ["XY_Plane", "XZ_Plane", "YZ_Plane"]},
                "baseCenter": _point_schema(),
                "baseWidth": _quantity_schema("length"),
                "baseHeight": _quantity_schema("length"),
                "padLength": _quantity_schema("length"),
                "datumOffset": _quantity_schema("length"),
                "topOrigin": _point_schema(),
                "topWidth": _quantity_schema("length"),
                "topHeight": _quantity_schema("length"),
                "topPadLength": _quantity_schema("length"),
            },
        }
        description = (
            "Create a fully constrained rectangular base Pad, an ObjectXY datum plane at the "
            "Pad height, and a second fully constrained rectangular Pad on that datum. The local "
            "Harness deterministically expands this recipe into ten native L2 operations and "
            "requires the datum offset to equal the base Pad length so the result stays one solid."
        )
    elif name == "recipe_base_pad_fin_linear_pattern":
        parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "schemaVersion",
                "taskId",
                "summary",
                "targetBody",
                "supportPlane",
                "baseCenter",
                "baseWidth",
                "baseHeight",
                "padLength",
                "finOrigin",
                "finWidth",
                "finHeight",
                "finLength",
                "direction",
                "occurrences",
                "spacing",
            ],
            "properties": {
                **common,
                "baseSketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "padName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "finSketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "finName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "patternName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "supportPlane": {"enum": ["XY_Plane", "XZ_Plane", "YZ_Plane"]},
                "baseCenter": _point_schema(),
                "baseWidth": _quantity_schema("length"),
                "baseHeight": _quantity_schema("length"),
                "padLength": _quantity_schema("length"),
                "finOrigin": _point_schema(),
                "finWidth": _quantity_schema("length"),
                "finHeight": _quantity_schema("length"),
                "finLength": _quantity_schema("length"),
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
        }
        description = (
            "Create a rectangular base Pad, one fully constrained rectangular fin Pad on the "
            "new Pad's top Face6, and a linear pattern of that fin. The local Harness binds the "
            "same-manifest face and expands this recipe into ten native L2 operations."
        )
    elif name == "recipe_base_pad_edge_finish":
        parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "schemaVersion",
                "taskId",
                "summary",
                "targetBody",
                "supportPlane",
                "baseCenter",
                "baseWidth",
                "baseHeight",
                "padLength",
                "finishKind",
                "edge",
                "size",
            ],
            "properties": {
                **common,
                "baseSketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "padName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "finishName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "supportPlane": {"enum": ["XY_Plane", "XZ_Plane", "YZ_Plane"]},
                "baseCenter": _point_schema(),
                "baseWidth": _quantity_schema("length"),
                "baseHeight": _quantity_schema("length"),
                "padLength": _quantity_schema("length"),
                "finishKind": {"enum": ["chamfer", "fillet"]},
                "edge": {"type": "string", "pattern": "^Edge[1-9][0-9]*$"},
                "size": _quantity_schema("length"),
            },
        }
        description = (
            "Create a rectangular base Pad and apply one native Part Design chamfer or fillet "
            "to an explicitly named edge of that new Pad. The local Harness binds the "
            "same-manifest edge and expands this recipe into six native L2 operations."
        )
    elif name == "recipe_circular_flange_hole_pattern":
        parameters = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "schemaVersion",
                "taskId",
                "summary",
                "targetBody",
                "supportPlane",
                "baseCenter",
                "baseRadius",
                "padLength",
                "holeCenter",
                "holeDiameter",
                "patternAxis",
                "occurrences",
                "totalAngle",
            ],
            "properties": {
                **common,
                "bodyLabel": {"type": "string"},
                "baseSketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "baseSketchLabel": {"type": "string"},
                "padName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "padLabel": {"type": "string"},
                "holeSketchName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "holeName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "patternName": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_]*$"},
                "supportPlane": {"enum": ["XY_Plane", "XZ_Plane", "YZ_Plane"]},
                "baseCenter": _point_schema(),
                "baseRadius": _quantity_schema("length"),
                "padLength": _quantity_schema("length"),
                "holeCenter": _point_schema(),
                "holeDiameter": _quantity_schema("length"),
                "patternAxis": {"enum": ["X_Axis", "Y_Axis", "Z_Axis"]},
                "occurrences": {"type": "integer", "minimum": 2},
                "totalAngle": _quantity_schema("angle"),
            },
        }
        description = (
            "Create a circular flange Pad, one fully constrained through hole on the new Pad's "
            "top Face3, and a polar pattern of that Hole. The local Harness binds the "
            "same-manifest native face reference and deterministically expands this recipe into "
            "ten native L2 operations."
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


def _circle_pad(raw: Any) -> CandidatePlan:
    required = {
        "schemaVersion",
        "taskId",
        "summary",
        "targetBody",
        "supportPlane",
        "center",
        "radius",
        "length",
    }
    optional = {"bodyLabel", "sketchName", "sketchLabel", "padName", "padLabel"}
    value = _exact(raw, "circle-pad recipe", required, optional)
    task_id, summary, body = _base_fields(value, "circle-pad recipe")
    plane = value["supportPlane"]
    if plane not in {"XY_Plane", "XZ_Plane", "YZ_Plane"}:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "circle-pad supportPlane is invalid")
    center = _point(value["center"], "circle-pad center")
    radius = _quantity(value["radius"], "circle-pad radius", "length", positive=True)
    length = _quantity(value["length"], "circle-pad length", "length", positive=True)
    sketch = value.get("sketchName", "Sketch")
    pad = value.get("padName", "Pad")
    body_label = value.get("bodyLabel", "主体")
    sketch_label = value.get("sketchLabel", "全约束圆")
    pad_label = value.get("padLabel", "圆柱凸台")
    if not all(isinstance(item, str) and item for item in (sketch, pad, body_label, sketch_label, pad_label)):
        raise SemaError(ErrorCode.INVALID_SCHEMA, "circle-pad names and labels must be text")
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
                    "kind": "circle",
                    "geometryId": "profile",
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
                    _constraint(
                        "distanceX",
                        "profileCenterX",
                        [_reference("profile", "center")],
                        center["x"],
                    ),
                    _constraint(
                        "distanceY",
                        "profileCenterY",
                        [_reference("profile", "center")],
                        center["y"],
                    ),
                    _constraint("radius", "profileRadius", [_reference("profile")], radius),
                ],
            },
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


def _rectangle_revolve(raw: Any) -> CandidatePlan:
    required = {
        "schemaVersion",
        "taskId",
        "summary",
        "targetBody",
        "supportPlane",
        "origin",
        "width",
        "height",
        "angle",
        "axis",
        "reversed",
    }
    optional = {
        "bodyLabel",
        "sketchName",
        "sketchLabel",
        "revolveName",
        "revolveLabel",
    }
    value = _exact(raw, "rectangle-revolve recipe", required, optional)
    task_id, summary, body = _base_fields(value, "rectangle-revolve recipe")
    plane = value["supportPlane"]
    if plane not in {"XY_Plane", "XZ_Plane", "YZ_Plane"}:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "rectangle-revolve supportPlane is invalid")
    origin = _point(value["origin"], "rectangle-revolve origin")
    width = _quantity(value["width"], "rectangle-revolve width", "length", positive=True)
    height = _quantity(value["height"], "rectangle-revolve height", "length", positive=True)
    angle = _quantity(value["angle"], "rectangle-revolve angle", "angle", positive=True)
    axis = value["axis"]
    if axis not in {
        "X_Axis",
        "Y_Axis",
        "Z_Axis",
        "Horizontal_Axis",
        "Vertical_Axis",
    }:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "rectangle-revolve axis is invalid")
    reversed_value = value["reversed"]
    if not isinstance(reversed_value, bool):
        raise SemaError(ErrorCode.INVALID_SCHEMA, "rectangle-revolve reversed must be boolean")
    sketch = value.get("sketchName", "RevolveSketch")
    revolve = value.get("revolveName", "Revolution")

    rectangle_plan = _rectangle_pad(
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": task_id,
            "summary": summary,
            "targetBody": body,
            "bodyLabel": value.get("bodyLabel", "主体"),
            "sketchName": sketch,
            "sketchLabel": value.get("sketchLabel", "旋转全约束矩形"),
            "padName": "UnusedPad",
            "padLabel": "未使用凸台",
            "supportPlane": plane,
            "origin": origin,
            "width": width,
            "height": height,
            "length": width,
        }
    )
    revolve_operation = Operation(
        "create_revolve",
        body,
        {
            "nameHint": revolve,
            "label": value.get("revolveLabel", "旋转实体"),
            "sketch": sketch,
            "angle": angle,
            "axis": axis,
            "reversed": reversed_value,
        },
        (),
        (revolve,),
    )
    return CandidatePlan(
        task_id=task_id,
        summary=summary,
        proposed_operations=(*rectangle_plan.proposed_operations[:4], revolve_operation),
    )


def _base_pad_pocket(
    raw: Any,
    *,
    document_instance_id: str | None,
    base_revision: int | None,
) -> CandidatePlan:
    required = {
        "schemaVersion",
        "taskId",
        "summary",
        "targetBody",
        "supportPlane",
        "baseCenter",
        "baseWidth",
        "baseHeight",
        "padLength",
        "pocketCenter",
        "pocketRadius",
        "pocketLength",
    }
    optional = {
        "bodyLabel",
        "baseSketchName",
        "baseSketchLabel",
        "padName",
        "padLabel",
        "pocketSketchName",
        "pocketSketchLabel",
        "pocketName",
        "pocketLabel",
    }
    value = _exact(raw, "base-pad-pocket recipe", required, optional)
    task_id, summary, body = _base_fields(value, "base-pad-pocket recipe")
    if not isinstance(document_instance_id, str) or not document_instance_id:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "base-pad-pocket recipe requires the local document instance context",
        )
    if not isinstance(base_revision, int) or isinstance(base_revision, bool) or base_revision < 0:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "base-pad-pocket recipe requires the local base revision context",
        )
    plane = value["supportPlane"]
    if plane not in {"XY_Plane", "XZ_Plane", "YZ_Plane"}:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "base-pad-pocket supportPlane is invalid")

    base_center = _point(value["baseCenter"], "base-pad-pocket baseCenter")
    base_width = _quantity(value["baseWidth"], "base-pad-pocket baseWidth", "length", positive=True)
    base_height = _quantity(value["baseHeight"], "base-pad-pocket baseHeight", "length", positive=True)
    pad_length = _quantity(value["padLength"], "base-pad-pocket padLength", "length", positive=True)
    pocket_center = _point(value["pocketCenter"], "base-pad-pocket pocketCenter")
    pocket_radius = _quantity(value["pocketRadius"], "base-pad-pocket pocketRadius", "length", positive=True)
    pocket_length = _quantity(value["pocketLength"], "base-pad-pocket pocketLength", "length", positive=True)

    base_origin = {
        axis: normalize_quantity(
            str(
                Decimal(base_center[axis]["siValue"])
                - Decimal(size["siValue"]) / Decimal(2)
            ),
            "length",
        )
        for axis, size in (("x", base_width), ("y", base_height))
    }
    base_sketch = value.get("baseSketchName", "BaseSketch")
    pad = value.get("padName", "Pad")
    pocket_sketch = value.get("pocketSketchName", "PocketSketch")
    pocket = value.get("pocketName", "Pocket")
    labels = (
        value.get("bodyLabel", "主体"),
        value.get("baseSketchLabel", "基础全约束矩形"),
        value.get("padLabel", "基础凸台"),
        value.get("pocketSketchLabel", "凹槽全约束圆"),
        value.get("pocketLabel", "中心凹槽"),
    )
    if not all(
        isinstance(item, str) and item
        for item in (base_sketch, pad, pocket_sketch, pocket, *labels)
    ):
        raise SemaError(ErrorCode.INVALID_SCHEMA, "base-pad-pocket names and labels must be text")

    base_plan = _rectangle_pad(
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": task_id,
            "summary": summary,
            "targetBody": body,
            "bodyLabel": labels[0],
            "sketchName": base_sketch,
            "sketchLabel": labels[1],
            "padName": pad,
            "padLabel": labels[2],
            "supportPlane": plane,
            "origin": base_origin,
            "width": base_width,
            "height": base_height,
            "length": pad_length,
        }
    )
    support = SemaRef(
        kind="identity",
        document_instance_id=document_instance_id,
        base_revision=base_revision,
        object_name=pad,
        object_type="PartDesign::Pad",
        body_name=body,
        mapped_element="Face6",
        source_feature=pad,
        expected_cardinality=1,
    )
    pocket_profile = "pocketProfile"
    pocket_operations = (
        Operation(
            "create_sketch",
            body,
            {
                "nameHint": pocket_sketch,
                "label": labels[3],
                "supportPlane": support.to_dict(),
                "mapMode": "FlatFace",
            },
            (),
            (pocket_sketch,),
        ),
        Operation(
            "add_sketch_geometry",
            body,
            {
                "sketch": pocket_sketch,
                "geometry": [{
                    "kind": "circle",
                    "geometryId": pocket_profile,
                    "center": pocket_center,
                    "radius": pocket_radius,
                }],
            },
            (),
            (pocket_sketch,),
        ),
        Operation(
            "add_sketch_constraints",
            body,
            {
                "sketch": pocket_sketch,
                "constraints": [
                    _constraint(
                        "distanceX",
                        "pocketCenterX",
                        [_reference(pocket_profile, "center")],
                        pocket_center["x"],
                    ),
                    _constraint(
                        "distanceY",
                        "pocketCenterY",
                        [_reference(pocket_profile, "center")],
                        pocket_center["y"],
                    ),
                    _constraint(
                        "radius",
                        "pocketRadius",
                        [_reference(pocket_profile)],
                        pocket_radius,
                    ),
                ],
            },
            (),
            (pocket_sketch,),
        ),
        Operation(
            "create_pocket",
            body,
            {
                "nameHint": pocket,
                "label": labels[4],
                "sketch": pocket_sketch,
                "length": pocket_length,
                "reversed": False,
                "midplane": False,
                "throughAll": False,
            },
            (),
            (pocket,),
        ),
    )
    return CandidatePlan(
        task_id=task_id,
        summary=summary,
        proposed_operations=(*base_plan.proposed_operations, *pocket_operations),
    )


def _base_pad_through_pocket_mirror(
    raw: Any,
    *,
    document_instance_id: str | None,
    base_revision: int | None,
) -> CandidatePlan:
    required = {
        "schemaVersion",
        "taskId",
        "summary",
        "targetBody",
        "supportPlane",
        "baseCenter",
        "baseWidth",
        "baseHeight",
        "padLength",
        "pocketCenter",
        "pocketRadius",
        "mirrorPlane",
    }
    optional = {
        "baseSketchName",
        "padName",
        "pocketSketchName",
        "pocketName",
        "mirrorName",
    }
    value = _exact(raw, "base-pad-through-pocket-mirror recipe", required, optional)
    mirror_plane = value["mirrorPlane"]
    if mirror_plane not in {"XY_Plane", "XZ_Plane", "YZ_Plane"}:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "base-pad-through-pocket-mirror mirrorPlane is invalid",
        )
    pocket_name = value.get("pocketName", "Pocket")
    mirror_name = value.get("mirrorName", "Mirrored")
    base_plan = _base_pad_pocket(
        {
            "schemaVersion": value["schemaVersion"],
            "taskId": value["taskId"],
            "summary": value["summary"],
            "targetBody": value["targetBody"],
            "supportPlane": value["supportPlane"],
            "baseCenter": value["baseCenter"],
            "baseWidth": value["baseWidth"],
            "baseHeight": value["baseHeight"],
            "padLength": value["padLength"],
            "pocketCenter": value["pocketCenter"],
            "pocketRadius": value["pocketRadius"],
            "pocketLength": value["padLength"],
            "baseSketchName": value.get("baseSketchName", "BaseSketch"),
            "padName": value.get("padName", "Pad"),
            "pocketSketchName": value.get("pocketSketchName", "MirrorPocketSketch"),
            "pocketName": pocket_name,
            "pocketLabel": "镜像基孔",
        },
        document_instance_id=document_instance_id,
        base_revision=base_revision,
    )
    pocket_operation = base_plan.proposed_operations[-1]
    pocket_arguments = dict(pocket_operation.arguments)
    pocket_arguments["throughAll"] = True
    through_pocket = Operation(
        pocket_operation.kind,
        pocket_operation.target_body,
        pocket_arguments,
        pocket_operation.read_refs,
        pocket_operation.write_names,
    )
    mirror_operation = Operation(
        "create_mirror",
        value["targetBody"],
        {
            "nameHint": mirror_name,
            "label": "镜像孔",
            "features": [pocket_name],
            "plane": mirror_plane,
        },
        (),
        (mirror_name,),
    )
    return CandidatePlan(
        task_id=base_plan.task_id,
        summary=base_plan.summary,
        proposed_operations=(
            *base_plan.proposed_operations[:-1],
            through_pocket,
            mirror_operation,
        ),
    )


def _circular_flange_hole_pattern(
    raw: Any,
    *,
    document_instance_id: str | None,
    base_revision: int | None,
) -> CandidatePlan:
    required = {
        "schemaVersion",
        "taskId",
        "summary",
        "targetBody",
        "supportPlane",
        "baseCenter",
        "baseRadius",
        "padLength",
        "holeCenter",
        "holeDiameter",
        "patternAxis",
        "occurrences",
        "totalAngle",
    }
    optional = {
        "bodyLabel",
        "baseSketchName",
        "baseSketchLabel",
        "padName",
        "padLabel",
        "holeSketchName",
        "holeName",
        "patternName",
    }
    value = _exact(raw, "circular-flange-hole-pattern recipe", required, optional)
    task_id, summary, body = _base_fields(value, "circular-flange-hole-pattern recipe")
    if not isinstance(document_instance_id, str) or not document_instance_id:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "circular-flange-hole-pattern recipe requires the local document instance context",
        )
    if not isinstance(base_revision, int) or isinstance(base_revision, bool) or base_revision < 0:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "circular-flange-hole-pattern recipe requires the local base revision context",
        )
    plane = value["supportPlane"]
    if plane not in {"XY_Plane", "XZ_Plane", "YZ_Plane"}:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "circular-flange-hole-pattern supportPlane is invalid",
        )
    base_center = _point(value["baseCenter"], "circular-flange-hole-pattern baseCenter")
    base_radius = _quantity(
        value["baseRadius"],
        "circular-flange-hole-pattern baseRadius",
        "length",
        positive=True,
    )
    pad_length = _quantity(
        value["padLength"],
        "circular-flange-hole-pattern padLength",
        "length",
        positive=True,
    )
    hole_center = _point(value["holeCenter"], "circular-flange-hole-pattern holeCenter")
    hole_diameter = _quantity(
        value["holeDiameter"],
        "circular-flange-hole-pattern holeDiameter",
        "length",
        positive=True,
    )
    total_angle = _quantity(
        value["totalAngle"],
        "circular-flange-hole-pattern totalAngle",
        "angle",
        positive=True,
    )
    axis = value["patternAxis"]
    occurrences = value["occurrences"]
    base_sketch = value.get("baseSketchName", "Sketch")
    pad = value.get("padName", "Pad")
    hole_sketch = value.get("holeSketchName", "BoltSketch")
    hole = value.get("holeName", "Hole")
    pattern_name = value.get("patternName", "PolarPattern")

    base_plan = _circle_pad(
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": task_id,
            "summary": summary,
            "targetBody": body,
            "bodyLabel": value.get("bodyLabel", "主体"),
            "sketchName": base_sketch,
            "sketchLabel": value.get("baseSketchLabel", "法兰全约束圆"),
            "padName": pad,
            "padLabel": value.get("padLabel", "法兰基础凸台"),
            "supportPlane": plane,
            "center": base_center,
            "radius": base_radius,
            "length": pad_length,
        }
    )
    support = SemaRef(
        kind="identity",
        document_instance_id=document_instance_id,
        base_revision=base_revision,
        object_name=pad,
        object_type="PartDesign::Pad",
        body_name=body,
        mapped_element="Face3",
        source_feature=pad,
        expected_cardinality=1,
    )
    hole_plan = _hole_pattern(
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": task_id,
            "summary": summary,
            "targetBody": body,
            "support": support.to_dict(),
            "center": hole_center,
            "holeDiameter": hole_diameter,
            "holeDepth": pad_length,
            "cutType": "ThroughAll",
            "sketchName": hole_sketch,
            "holeName": hole,
            "patternName": pattern_name,
            "pattern": {
                "kind": "polar",
                "axis": axis,
                "occurrences": occurrences,
                "angle": total_angle,
            },
        }
    )
    first_hole_operation = hole_plan.proposed_operations[0]
    same_manifest_hole_operations = (
        Operation(
            first_hole_operation.kind,
            first_hole_operation.target_body,
            first_hole_operation.arguments,
            (),
            first_hole_operation.write_names,
        ),
        *hole_plan.proposed_operations[1:],
    )
    return CandidatePlan(
        task_id=task_id,
        summary=summary,
        proposed_operations=(
            *base_plan.proposed_operations,
            *same_manifest_hole_operations,
        ),
    )


def _base_pad_datum_pad(raw: Any) -> CandidatePlan:
    required = {
        "schemaVersion",
        "taskId",
        "summary",
        "targetBody",
        "supportPlane",
        "baseCenter",
        "baseWidth",
        "baseHeight",
        "padLength",
        "datumOffset",
        "topOrigin",
        "topWidth",
        "topHeight",
        "topPadLength",
    }
    optional = {
        "bodyLabel",
        "baseSketchName",
        "padName",
        "datumName",
        "topSketchName",
        "topPadName",
    }
    value = _exact(raw, "base-pad-datum-pad recipe", required, optional)
    task_id, summary, body = _base_fields(value, "base-pad-datum-pad recipe")
    plane = value["supportPlane"]
    if plane not in {"XY_Plane", "XZ_Plane", "YZ_Plane"}:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "base-pad-datum-pad supportPlane is invalid")
    base_center = _point(value["baseCenter"], "base-pad-datum-pad baseCenter")
    base_width = _quantity(value["baseWidth"], "base-pad-datum-pad baseWidth", "length", positive=True)
    base_height = _quantity(value["baseHeight"], "base-pad-datum-pad baseHeight", "length", positive=True)
    pad_length = _quantity(value["padLength"], "base-pad-datum-pad padLength", "length", positive=True)
    datum_offset = _quantity(value["datumOffset"], "base-pad-datum-pad datumOffset", "length", positive=True)
    if datum_offset != pad_length:
        raise SemaError(
            ErrorCode.VALIDATION_FAILED,
            "base-pad-datum-pad datumOffset must equal padLength for a connected single solid",
        )
    top_origin = _point(value["topOrigin"], "base-pad-datum-pad topOrigin")
    top_width = _quantity(value["topWidth"], "base-pad-datum-pad topWidth", "length", positive=True)
    top_height = _quantity(value["topHeight"], "base-pad-datum-pad topHeight", "length", positive=True)
    top_pad_length = _quantity(
        value["topPadLength"],
        "base-pad-datum-pad topPadLength",
        "length",
        positive=True,
    )
    base_origin = {
        axis: normalize_quantity(
            str(
                Decimal(base_center[axis]["siValue"])
                - Decimal(size["siValue"]) / Decimal(2)
            ),
            "length",
        )
        for axis, size in (("x", base_width), ("y", base_height))
    }
    base_sketch = value.get("baseSketchName", "BaseSketch")
    pad = value.get("padName", "Pad")
    datum = value.get("datumName", "DatumPlane")
    top_sketch = value.get("topSketchName", "TopSketch")
    top_pad = value.get("topPadName", "TopPad")
    base_plan = _rectangle_pad(
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": task_id,
            "summary": summary,
            "targetBody": body,
            "bodyLabel": value.get("bodyLabel", "主体"),
            "sketchName": base_sketch,
            "sketchLabel": "基础全约束矩形",
            "padName": pad,
            "padLabel": "基础凸台",
            "supportPlane": plane,
            "origin": base_origin,
            "width": base_width,
            "height": base_height,
            "length": pad_length,
        }
    )
    top_plan = _rectangle_pad(
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": task_id,
            "summary": summary,
            "targetBody": body,
            "bodyLabel": value.get("bodyLabel", "主体"),
            "sketchName": top_sketch,
            "sketchLabel": "顶部全约束矩形",
            "padName": top_pad,
            "padLabel": "顶部凸台",
            "supportPlane": plane,
            "origin": top_origin,
            "width": top_width,
            "height": top_height,
            "length": top_pad_length,
        }
    )
    top_sketch_operation = top_plan.proposed_operations[1]
    top_sketch_arguments = dict(top_sketch_operation.arguments)
    top_sketch_arguments["supportPlane"] = datum
    top_operations = (
        Operation(
            top_sketch_operation.kind,
            top_sketch_operation.target_body,
            top_sketch_arguments,
            (),
            top_sketch_operation.write_names,
        ),
        *top_plan.proposed_operations[2:],
    )
    datum_operation = Operation(
        "create_datum_plane",
        body,
        {
            "nameHint": datum,
            "label": "顶部偏置基准面",
            "support": plane,
            "offset": datum_offset,
            "mapMode": "ObjectXY",
        },
        (),
        (datum,),
    )
    return CandidatePlan(
        task_id=task_id,
        summary=summary,
        proposed_operations=(
            *base_plan.proposed_operations,
            datum_operation,
            *top_operations,
        ),
    )


def _centered_rectangle_base_plan(
    value: Mapping[str, Any],
    *,
    recipe_name: str,
    base_sketch: str,
    pad: str,
) -> CandidatePlan:
    task_id, summary, body = _base_fields(value, recipe_name)
    plane = value["supportPlane"]
    if plane not in {"XY_Plane", "XZ_Plane", "YZ_Plane"}:
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{recipe_name} supportPlane is invalid")
    center = _point(value["baseCenter"], f"{recipe_name} baseCenter")
    width = _quantity(value["baseWidth"], f"{recipe_name} baseWidth", "length", positive=True)
    height = _quantity(value["baseHeight"], f"{recipe_name} baseHeight", "length", positive=True)
    length = _quantity(value["padLength"], f"{recipe_name} padLength", "length", positive=True)
    origin = {
        axis: normalize_quantity(
            str(Decimal(center[axis]["siValue"]) - Decimal(size["siValue"]) / Decimal(2)),
            "length",
        )
        for axis, size in (("x", width), ("y", height))
    }
    return _rectangle_pad(
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": task_id,
            "summary": summary,
            "targetBody": body,
            "bodyLabel": "主体",
            "sketchName": base_sketch,
            "sketchLabel": "基础全约束矩形",
            "padName": pad,
            "padLabel": "基础凸台",
            "supportPlane": plane,
            "origin": origin,
            "width": width,
            "height": height,
            "length": length,
        }
    )


def _base_pad_fin_linear_pattern(
    raw: Any,
    *,
    document_instance_id: str | None,
    base_revision: int | None,
) -> CandidatePlan:
    required = {
        "schemaVersion", "taskId", "summary", "targetBody", "supportPlane",
        "baseCenter", "baseWidth", "baseHeight", "padLength", "finOrigin",
        "finWidth", "finHeight", "finLength", "direction", "occurrences", "spacing",
    }
    optional = {"baseSketchName", "padName", "finSketchName", "finName", "patternName"}
    value = _exact(raw, "base-pad-fin-linear-pattern recipe", required, optional)
    if not isinstance(document_instance_id, str) or not document_instance_id:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "base-pad-fin-linear-pattern recipe requires the local document instance context",
        )
    if not isinstance(base_revision, int) or isinstance(base_revision, bool) or base_revision < 0:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "base-pad-fin-linear-pattern recipe requires the local base revision context",
        )
    body = value["targetBody"]
    base_sketch = value.get("baseSketchName", "BaseSketch")
    pad = value.get("padName", "Pad")
    fin_sketch = value.get("finSketchName", "FinSketch")
    fin = value.get("finName", "Fin")
    pattern_name = value.get("patternName", "LinearPattern")
    base_plan = _centered_rectangle_base_plan(
        value,
        recipe_name="base-pad-fin-linear-pattern recipe",
        base_sketch=base_sketch,
        pad=pad,
    )
    fin_origin = _point(value["finOrigin"], "base-pad-fin-linear-pattern finOrigin")
    fin_width = _quantity(value["finWidth"], "base-pad-fin-linear-pattern finWidth", "length", positive=True)
    fin_height = _quantity(value["finHeight"], "base-pad-fin-linear-pattern finHeight", "length", positive=True)
    fin_length = _quantity(value["finLength"], "base-pad-fin-linear-pattern finLength", "length", positive=True)
    spacing = _quantity(value["spacing"], "base-pad-fin-linear-pattern spacing", "length", positive=True)
    direction = value["direction"]
    occurrences = value["occurrences"]
    if direction not in {
        "X_Axis", "Y_Axis", "Z_Axis", "Horizontal_Axis", "Vertical_Axis",
    }:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "base-pad-fin-linear-pattern direction is invalid",
        )
    if not isinstance(occurrences, int) or isinstance(occurrences, bool) or occurrences < 2:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "base-pad-fin-linear-pattern occurrences must be >= 2",
        )
    support = SemaRef(
        kind="identity",
        document_instance_id=document_instance_id,
        base_revision=base_revision,
        object_name=pad,
        object_type="PartDesign::Pad",
        body_name=body,
        mapped_element="Face6",
        source_feature=pad,
        expected_cardinality=1,
    )
    fin_plan = _rectangle_pad(
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": base_plan.task_id,
            "summary": base_plan.summary,
            "targetBody": body,
            "bodyLabel": "主体",
            "sketchName": fin_sketch,
            "sketchLabel": "鳍片全约束矩形",
            "padName": fin,
            "padLabel": "散热鳍片",
            "supportPlane": value["supportPlane"],
            "origin": fin_origin,
            "width": fin_width,
            "height": fin_height,
            "length": fin_length,
        }
    )
    fin_sketch_operation = fin_plan.proposed_operations[1]
    fin_sketch_arguments = dict(fin_sketch_operation.arguments)
    fin_sketch_arguments["supportPlane"] = support.to_dict()
    fin_operations = (
        Operation(
            fin_sketch_operation.kind,
            fin_sketch_operation.target_body,
            fin_sketch_arguments,
            (),
            fin_sketch_operation.write_names,
        ),
        *fin_plan.proposed_operations[2:],
    )
    pattern_operation = Operation(
        "create_linear_pattern",
        body,
        {
            "nameHint": pattern_name,
            "label": "鳍片阵列",
            "features": [fin],
            "direction": direction,
            "occurrences": occurrences,
            "spacing": spacing,
        },
        (),
        (pattern_name,),
    )
    return CandidatePlan(
        task_id=base_plan.task_id,
        summary=base_plan.summary,
        proposed_operations=(*base_plan.proposed_operations, *fin_operations, pattern_operation),
    )


def _base_pad_edge_finish(
    raw: Any,
    *,
    document_instance_id: str | None,
    base_revision: int | None,
) -> CandidatePlan:
    required = {
        "schemaVersion", "taskId", "summary", "targetBody", "supportPlane",
        "baseCenter", "baseWidth", "baseHeight", "padLength", "finishKind", "edge", "size",
    }
    optional = {"baseSketchName", "padName", "finishName"}
    value = _exact(raw, "base-pad-edge-finish recipe", required, optional)
    if not isinstance(document_instance_id, str) or not document_instance_id:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "base-pad-edge-finish recipe requires the local document instance context",
        )
    if not isinstance(base_revision, int) or isinstance(base_revision, bool) or base_revision < 0:
        raise SemaError(
            ErrorCode.INVALID_SCHEMA,
            "base-pad-edge-finish recipe requires the local base revision context",
        )
    finish_kind = value["finishKind"]
    if finish_kind not in {"chamfer", "fillet"}:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "base-pad-edge-finish finishKind is invalid")
    edge = value["edge"]
    if (
        not isinstance(edge, str)
        or not edge.startswith("Edge")
        or not edge[4:].isdigit()
        or int(edge[4:]) < 1
    ):
        raise SemaError(ErrorCode.INVALID_SCHEMA, "base-pad-edge-finish edge is invalid")
    size = _quantity(value["size"], "base-pad-edge-finish size", "length", positive=True)
    pad = value.get("padName", "Pad")
    base_plan = _centered_rectangle_base_plan(
        value,
        recipe_name="base-pad-edge-finish recipe",
        base_sketch=value.get("baseSketchName", "BaseSketch"),
        pad=pad,
    )
    reference = SemaRef(
        kind="identity",
        document_instance_id=document_instance_id,
        base_revision=base_revision,
        object_name=pad,
        object_type="PartDesign::Pad",
        body_name=value["targetBody"],
        mapped_element=edge,
        source_feature=pad,
        expected_cardinality=1,
    )
    operation_kind = "create_chamfer" if finish_kind == "chamfer" else "create_fillet"
    finish_name = value.get("finishName", "Chamfer" if finish_kind == "chamfer" else "Fillet")
    finish_arguments = {
        "nameHint": finish_name,
        "label": "倒角" if finish_kind == "chamfer" else "圆角",
        "base": pad,
        "edges": [reference.to_dict()],
        "size" if finish_kind == "chamfer" else "radius": size,
    }
    finish_operation = Operation(
        operation_kind,
        value["targetBody"],
        finish_arguments,
        (),
        (finish_name,),
    )
    return CandidatePlan(
        task_id=base_plan.task_id,
        summary=base_plan.summary,
        proposed_operations=(*base_plan.proposed_operations, finish_operation),
    )


def expand_recipe(
    name: str,
    arguments: Any,
    *,
    document_instance_id: str | None = None,
    base_revision: int | None = None,
) -> CandidatePlan:
    if name == "recipe_fully_constrained_rectangle_pad":
        return _rectangle_pad(arguments)
    if name == "recipe_fully_constrained_rectangle_revolve":
        return _rectangle_revolve(arguments)
    if name == "recipe_fully_constrained_circle_pad":
        return _circle_pad(arguments)
    if name == "recipe_base_pad_pocket":
        return _base_pad_pocket(
            arguments,
            document_instance_id=document_instance_id,
            base_revision=base_revision,
        )
    if name == "recipe_base_pad_through_pocket_mirror":
        return _base_pad_through_pocket_mirror(
            arguments,
            document_instance_id=document_instance_id,
            base_revision=base_revision,
        )
    if name == "recipe_base_pad_datum_pad":
        return _base_pad_datum_pad(arguments)
    if name == "recipe_base_pad_fin_linear_pattern":
        return _base_pad_fin_linear_pattern(
            arguments,
            document_instance_id=document_instance_id,
            base_revision=base_revision,
        )
    if name == "recipe_base_pad_edge_finish":
        return _base_pad_edge_finish(
            arguments,
            document_instance_id=document_instance_id,
            base_revision=base_revision,
        )
    if name == "recipe_circular_flange_hole_pattern":
        return _circular_flange_hole_pattern(
            arguments,
            document_instance_id=document_instance_id,
            base_revision=base_revision,
        )
    if name == "recipe_positioned_hole_pattern":
        return _hole_pattern(arguments)
    raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, f"unsupported recipe: {name}")
