from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

import FreeCAD as App
import Part
import Sketcher

from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import SHAPE_PRODUCING_OPERATION_KINDS
from semacad_core.protocol import Operation, OperationManifest, SemaRef

from .units import quantity_to_freecad_number


SAFE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
SAFE_EXPRESSION = re.compile(r"^[A-Za-z0-9_\.\[\]\(\)\+\-\*/<>= :,']{1,512}$")


class OperationExecutor:
    def __init__(self, doc: Any) -> None:
        self.doc = doc
        self.touched_sketches: set[str] = set()
        self._geometry_ids: dict[str, dict[str, int]] = {}

    def apply_manifest(self, manifest: OperationManifest) -> None:
        for operation in manifest.operations:
            method = getattr(self, f"_op_{operation.kind}", None)
            if method is None:
                raise SemaError(
                    ErrorCode.UNSUPPORTED_OPERATION,
                    f"FreeCAD adapter does not implement {operation.kind}",
                )
            method(operation)
            if operation.kind in SHAPE_PRODUCING_OPERATION_KINDS:
                body = self._body(operation.target_body)
                feature = self._object(operation.arguments["nameHint"])
                if feature not in body.Group:
                    raise SemaError(
                        ErrorCode.VALIDATION_FAILED,
                        "shape-producing feature is outside its target Body",
                    )
                # FreeCAD does not consistently advance Body.Tip when a
                # transform feature receives its Originals after creation.
                # The manifest order is authoritative, so make the final
                # feature explicit instead of leaving a stale seed as Tip.
                body.Tip = feature

    def _new_object(self, body: Any | None, type_id: str, name: str, label: str) -> Any:
        if not SAFE_NAME.fullmatch(name):
            raise SemaError(ErrorCode.INVALID_SCHEMA, f"invalid FreeCAD internal name: {name}")
        if self.doc.getObject(name) is not None:
            raise SemaError(ErrorCode.VALIDATION_FAILED, f"object already exists: {name}")
        obj = self.doc.addObject(type_id, name)
        if obj.Name != name:
            raise SemaError(
                ErrorCode.VALIDATION_FAILED,
                "FreeCAD changed the requested internal name",
                {"requested": name, "actual": obj.Name},
            )
        obj.Label = label
        if body is not None:
            body.addObject(obj)
        return obj

    def _body(self, name: str) -> Any:
        body = self.doc.getObject(name)
        if body is None or body.TypeId != "PartDesign::Body":
            raise SemaError(ErrorCode.REF_NOT_FOUND, f"Part Design Body not found: {name}")
        return body

    def _object(self, name: str, expected_type: str | None = None) -> Any:
        obj = self.doc.getObject(name)
        if obj is None:
            raise SemaError(ErrorCode.REF_NOT_FOUND, f"FreeCAD object not found: {name}")
        if expected_type and obj.TypeId != expected_type:
            raise SemaError(
                ErrorCode.UNSUPPORTED_OBJECT,
                f"object {name} has type {obj.TypeId}, expected {expected_type}",
            )
        return obj

    def _standard_reference(self, raw: Any) -> tuple[Any, list[str]]:
        if isinstance(raw, str):
            obj = self._object(raw)
            return obj, [""]
        if isinstance(raw, Mapping):
            reference = SemaRef.from_dict(raw)
            obj = self._object(reference.object_name or "")
            sub = reference.mapped_element or ""
            # A downstream attachment can be created in the same manifest as
            # its upstream feature.  FreeCAD cannot resolve Face/Edge support
            # until the upstream topology has been recomputed at least once.
            if sub:
                self.doc.recompute()
            return obj, [sub]
        raise SemaError(ErrorCode.INVALID_SCHEMA, "invalid plane or axis reference")

    def _op_create_body(self, operation: Operation) -> None:
        args = operation.arguments
        if args["nameHint"] != operation.target_body:
            raise SemaError(ErrorCode.VALIDATION_FAILED, "create_body name must equal targetBody")
        self._new_object(None, "PartDesign::Body", args["nameHint"], args["label"])

    def _op_create_datum_plane(self, operation: Operation) -> None:
        args = operation.arguments
        body = self._body(operation.target_body)
        plane = self._new_object(body, "PartDesign::Plane", args["nameHint"], args["label"])
        plane.AttachmentSupport = self._standard_reference(args["support"])
        plane.MapMode = args.get("mapMode", "FlatFace")
        if "offset" in args:
            offset = plane.AttachmentOffset
            offset.Base.z = quantity_to_freecad_number(args["offset"])
            plane.AttachmentOffset = offset

    def _op_create_sketch(self, operation: Operation) -> None:
        args = operation.arguments
        body = self._body(operation.target_body)
        sketch = self._new_object(body, "Sketcher::SketchObject", args["nameHint"], args["label"])
        sketch.AttachmentSupport = self._standard_reference(args["supportPlane"])
        sketch.MapMode = args.get("mapMode", "FlatFace")
        self._geometry_ids[sketch.Name] = {"__root__": -1}
        self.touched_sketches.add(sketch.Name)

    @staticmethod
    def _point(raw: Mapping[str, Any]) -> App.Vector:
        return App.Vector(
            quantity_to_freecad_number(raw["x"]),
            quantity_to_freecad_number(raw["y"]),
            0,
        )

    def _register_geometry(self, sketch_name: str, logical_id: str, index: int) -> None:
        mapping = self._geometry_ids.setdefault(sketch_name, {"__root__": -1})
        if logical_id in mapping:
            raise SemaError(ErrorCode.VALIDATION_FAILED, f"duplicate sketch geometry id: {logical_id}")
        mapping[logical_id] = index

    def _op_add_sketch_geometry(self, operation: Operation) -> None:
        args = operation.arguments
        sketch = self._object(args["sketch"], "Sketcher::SketchObject")
        for item in args["geometry"]:
            self._add_geometry_item(sketch, item, register_aliases=True)
        self.touched_sketches.add(sketch.Name)

    def _add_geometry_item(
        self,
        sketch: Any,
        item: Mapping[str, Any],
        *,
        register_aliases: bool,
    ) -> list[int]:
        kind = item["kind"]
        logical_id = item["geometryId"]
        indexed_geometry: list[tuple[str, Any]] = []
        if kind == "line":
            indexed_geometry.append(
                (logical_id, Part.LineSegment(self._point(item["start"]), self._point(item["end"])))
            )
        elif kind == "polyline":
            points = [self._point(point) for point in item["points"]]
            pairs = list(zip(points, points[1:]))
            if item["closed"]:
                pairs.append((points[-1], points[0]))
            indexed_geometry.extend(
                (f"{logical_id}.edge{edge_index}", Part.LineSegment(start, end))
                for edge_index, (start, end) in enumerate(pairs)
            )
        elif kind == "rectangle":
            origin = self._point(item["origin"])
            width = quantity_to_freecad_number(item["width"])
            height = quantity_to_freecad_number(item["height"])
            points = (
                origin,
                App.Vector(origin.x + width, origin.y, 0),
                App.Vector(origin.x + width, origin.y + height, 0),
                App.Vector(origin.x, origin.y + height, 0),
            )
            indexed_geometry.extend(
                (
                    f"{logical_id}.edge{edge_index}",
                    Part.LineSegment(points[edge_index], points[(edge_index + 1) % 4]),
                )
                for edge_index in range(4)
            )
        elif kind == "circle":
            center = self._point(item["center"])
            radius = quantity_to_freecad_number(item["radius"])
            indexed_geometry.append((logical_id, Part.Circle(center, App.Vector(0, 0, 1), radius)))
        elif kind == "arc":
            center = self._point(item["center"])
            radius = quantity_to_freecad_number(item["radius"])
            start = quantity_to_freecad_number(item["startAngle"]) * math.pi / 180
            end = quantity_to_freecad_number(item["endAngle"]) * math.pi / 180
            indexed_geometry.append(
                (
                    logical_id,
                    Part.ArcOfCircle(
                        Part.Circle(center, App.Vector(0, 0, 1), radius), start, end
                    ),
                )
            )
        else:
            raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, f"unsupported sketch geometry: {kind}")
        indexes: list[int] = []
        for alias, geometry in indexed_geometry:
            index = sketch.addGeometry(geometry, False)
            indexes.append(index)
            if register_aliases:
                self._register_geometry(sketch.Name, alias, index)
                if len(indexed_geometry) > 1 and index == indexes[0]:
                    self._register_geometry(sketch.Name, logical_id, index)
        return indexes

    @staticmethod
    def _geometry_index_from_native_id(sketch: Any, native_id: int) -> int:
        matches = [
            index
            for index in range(sketch.GeometryCount)
            if int(sketch.getGeometryId(index)) == native_id
        ]
        if not matches:
            raise SemaError(ErrorCode.REF_NOT_FOUND, f"native sketch GeometryId not found: {native_id}")
        if len(matches) != 1:
            raise SemaError(ErrorCode.AMBIGUOUS_REF, f"native sketch GeometryId is ambiguous: {native_id}")
        return matches[0]

    def _geometry_ref(self, sketch: Any, raw: Mapping[str, Any]) -> tuple[int, int | None]:
        logical_id = raw["geometryId"]
        mapping = self._geometry_ids.get(sketch.Name, {})
        if logical_id not in mapping:
            native_match = re.fullmatch(r"GeometryId:([1-9][0-9]*)", logical_id)
            index_match = re.fullmatch(r"Geometry([1-9][0-9]*)", logical_id)
            if native_match:
                index = self._geometry_index_from_native_id(sketch, int(native_match.group(1)))
            elif index_match:
                # Legacy read-only fallback. New writable references use the
                # FreeCAD-native persistent GeometryId form above.
                index = int(index_match.group(1)) - 1
                if index < 0 or index >= sketch.GeometryCount:
                    raise SemaError(ErrorCode.REF_NOT_FOUND, f"sketch geometry index not found: {logical_id}")
            else:
                raise SemaError(ErrorCode.REF_NOT_FOUND, f"sketch geometry id not found: {logical_id}")
        else:
            index = mapping[logical_id]
        position = {"start": 1, "end": 2, "center": 3, "whole": None}.get(raw.get("position", "whole"))
        return index, position

    def _constraint(self, sketch: Any, raw: Mapping[str, Any]) -> Any:
        kind = raw["kind"]
        refs = [self._geometry_ref(sketch, item) for item in raw["references"]]
        value = quantity_to_freecad_number(raw["value"]) if "value" in raw else None
        if kind in {"horizontal", "vertical"}:
            return Sketcher.Constraint(kind.capitalize(), refs[0][0])
        if kind in {"parallel", "perpendicular", "tangent", "equal"}:
            names = {
                "parallel": "Parallel",
                "perpendicular": "Perpendicular",
                "tangent": "Tangent",
                "equal": "Equal",
            }
            return Sketcher.Constraint(names[kind], refs[0][0], refs[1][0])
        if kind == "coincidence":
            return Sketcher.Constraint("Coincident", refs[0][0], refs[0][1], refs[1][0], refs[1][1])
        if kind == "symmetric":
            return Sketcher.Constraint(
                "Symmetric", refs[0][0], refs[0][1], refs[1][0], refs[1][1], refs[2][0]
            )
        if kind == "distance":
            if len(refs) == 1 and refs[0][1] is None:
                return Sketcher.Constraint("Distance", refs[0][0], value)
            if len(refs) == 1:
                return Sketcher.Constraint("Distance", refs[0][0], refs[0][1], value)
            return Sketcher.Constraint("Distance", refs[0][0], refs[0][1], refs[1][0], refs[1][1], value)
        if kind in {"distanceX", "distanceY"}:
            constraint_name = "DistanceX" if kind == "distanceX" else "DistanceY"
            if len(refs) == 1:
                return Sketcher.Constraint(constraint_name, refs[0][0], refs[0][1], value)
            return Sketcher.Constraint(
                constraint_name, refs[0][0], refs[0][1], refs[1][0], refs[1][1], value
            )
        if kind in {"radius", "diameter", "angle"}:
            name = {"radius": "Radius", "diameter": "Diameter", "angle": "Angle"}[kind]
            return Sketcher.Constraint(name, refs[0][0], value)
        raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, f"unsupported sketch constraint: {kind}")

    def _op_add_sketch_constraints(self, operation: Operation) -> None:
        args = operation.arguments
        sketch = self._object(args["sketch"], "Sketcher::SketchObject")
        existing_names = {constraint.Name for constraint in sketch.Constraints if constraint.Name}
        for item in args["constraints"]:
            constraint_id = item["constraintId"]
            if constraint_id in existing_names:
                raise SemaError(
                    ErrorCode.VALIDATION_FAILED,
                    f"duplicate named sketch constraint: {constraint_id}",
                )
            index = sketch.addConstraint(self._constraint(sketch, item))
            sketch.renameConstraint(index, constraint_id)
            existing_names.add(constraint_id)
        self.touched_sketches.add(sketch.Name)

    def _op_edit_sketch(self, operation: Operation) -> None:
        args = operation.arguments
        sketch = self._object(args["sketch"], "Sketcher::SketchObject")
        for edit in args.get("geometryEdits", []):
            target_index, _ = self._geometry_ref(
                sketch, {"geometryId": edit["geometryId"], "position": "whole"}
            )
            native_id = int(sketch.getGeometryId(target_index))
            sketch.delGeometry(target_index)
            if edit["operation"] == "replace":
                indexes = self._add_geometry_item(
                    sketch, edit["geometry"], register_aliases=False
                )
                if len(indexes) != 1:
                    raise SemaError(
                        ErrorCode.UNSUPPORTED_OPERATION,
                        "geometry replacement must produce exactly one primitive",
                    )
                sketch.setGeometryId(indexes[0], native_id)

        for edit in args.get("constraintEdits", []):
            constraint_id = edit["constraintId"]
            matches = [
                index
                for index, constraint in enumerate(sketch.Constraints)
                if constraint.Name == constraint_id
            ]
            if len(matches) > 1:
                raise SemaError(
                    ErrorCode.AMBIGUOUS_REF,
                    f"named sketch constraint is ambiguous: {constraint_id}",
                )
            if edit["operation"] == "delete":
                if not matches:
                    raise SemaError(
                        ErrorCode.REF_NOT_FOUND,
                        f"named sketch constraint not found: {constraint_id}",
                    )
                sketch.delConstraint(matches[0])
                continue
            if matches:
                sketch.delConstraint(matches[0])
            replacement = edit["constraint"]
            index = sketch.addConstraint(self._constraint(sketch, replacement))
            sketch.renameConstraint(index, constraint_id)
        self.touched_sketches.add(sketch.Name)

    def _feature(self, operation: Operation, type_id: str) -> Any:
        args = operation.arguments
        body = self._body(operation.target_body)
        # Materialise the profile and the preceding Body tip before adding a
        # dependent Part Design feature.  The manifest remains one formal
        # transaction; this is only an in-transaction dependency barrier.
        self.doc.recompute()
        return self._new_object(body, type_id, args["nameHint"], args["label"])

    def _op_create_pad(self, operation: Operation) -> None:
        args = operation.arguments
        feature = self._feature(operation, "PartDesign::Pad")
        feature.Profile = self._object(args["sketch"], "Sketcher::SketchObject")
        feature.Length = quantity_to_freecad_number(args["length"])
        feature.Reversed = bool(args.get("reversed", False))
        if "SideType" in feature.PropertiesList:
            feature.SideType = "Symmetric to plane" if args.get("midplane") else "One side"
        else:
            feature.Midplane = bool(args.get("midplane", False))

    def _op_create_pocket(self, operation: Operation) -> None:
        args = operation.arguments
        feature = self._feature(operation, "PartDesign::Pocket")
        feature.Profile = self._object(args["sketch"], "Sketcher::SketchObject")
        if args.get("throughAll"):
            feature.Type = 1
        else:
            feature.Length = quantity_to_freecad_number(args["length"])
        feature.Reversed = bool(args.get("reversed", False))
        if "SideType" in feature.PropertiesList:
            feature.SideType = "Symmetric to plane" if args.get("midplane") else "One side"
        else:
            feature.Midplane = bool(args.get("midplane", False))

    def _op_create_revolve(self, operation: Operation) -> None:
        args = operation.arguments
        feature = self._feature(operation, "PartDesign::Revolution")
        profile = self._object(args["sketch"], "Sketcher::SketchObject")
        feature.Profile = profile
        if args["axis"] == "Horizontal_Axis":
            feature.ReferenceAxis = (profile, ["H_Axis"])
        elif args["axis"] == "Vertical_Axis":
            feature.ReferenceAxis = (profile, ["V_Axis"])
        else:
            feature.ReferenceAxis = self._standard_reference(args["axis"])
        feature.Angle = quantity_to_freecad_number(args["angle"])
        feature.Reversed = bool(args.get("reversed", False))

    def _op_create_hole(self, operation: Operation) -> None:
        args = operation.arguments
        feature = self._feature(operation, "PartDesign::Hole")
        feature.Profile = self._object(args["sketch"], "Sketcher::SketchObject")
        feature.Diameter = quantity_to_freecad_number(args["diameter"])
        feature.Depth = quantity_to_freecad_number(args["depth"])
        feature.DepthType = 1 if args.get("cutType") == "ThroughAll" else 0
        feature.HoleCutType = 0
        feature.ThreadType = 0

    def _edge_feature(self, operation: Operation, type_id: str, value_property: str, value_key: str) -> None:
        args = operation.arguments
        feature = self._feature(operation, type_id)
        base = self._object(args["base"])
        elements: list[str] = []
        for raw_reference in args["edges"]:
            reference = SemaRef.from_dict(raw_reference)
            if reference.object_name != base.Name or not reference.mapped_element:
                raise SemaError(ErrorCode.AMBIGUOUS_REF, "edge reference is not bound to the selected base")
            elements.append(reference.mapped_element)
        feature.Base = (base, elements)
        setattr(feature, value_property, quantity_to_freecad_number(args[value_key]))

    def _op_create_fillet(self, operation: Operation) -> None:
        self._edge_feature(operation, "PartDesign::Fillet", "Radius", "radius")

    def _op_create_chamfer(self, operation: Operation) -> None:
        self._edge_feature(operation, "PartDesign::Chamfer", "Size", "size")

    def _op_create_mirror(self, operation: Operation) -> None:
        args = operation.arguments
        feature = self._feature(operation, "PartDesign::Mirrored")
        feature.Originals = [self._object(name) for name in args["features"]]
        feature.MirrorPlane = self._standard_reference(args["plane"])

    def _op_create_linear_pattern(self, operation: Operation) -> None:
        args = operation.arguments
        feature = self._feature(operation, "PartDesign::LinearPattern")
        feature.Originals = [self._object(name) for name in args["features"]]
        feature.Direction = self._standard_reference(args["direction"])
        feature.Occurrences = args["occurrences"]
        feature.Length = quantity_to_freecad_number(args["spacing"]) * (args["occurrences"] - 1)
        feature.Refine = True

    def _op_create_polar_pattern(self, operation: Operation) -> None:
        args = operation.arguments
        feature = self._feature(operation, "PartDesign::PolarPattern")
        feature.Originals = [self._object(name) for name in args["features"]]
        feature.Axis = self._standard_reference(args["axis"])
        feature.Occurrences = args["occurrences"]
        feature.Angle = quantity_to_freecad_number(args["angle"])
        feature.Refine = True

    def _op_set_parameter(self, operation: Operation) -> None:
        args = operation.arguments
        obj = self._object(args["object"])
        property_name = args["property"]
        if property_name not in obj.PropertiesList:
            raise SemaError(ErrorCode.REF_NOT_FOUND, f"property not found: {obj.Name}.{property_name}")
        raw_value = args["value"]
        property_type = obj.getTypeIdOfProperty(property_name)
        if isinstance(raw_value, Mapping):
            value: Any = quantity_to_freecad_number(raw_value)
        elif isinstance(raw_value, bool):
            if property_type != "App::PropertyBool":
                raise SemaError(
                    ErrorCode.INVALID_SCHEMA,
                    f"boolean value cannot be assigned to {property_type}",
                )
            value = raw_value
        elif isinstance(raw_value, int):
            if property_type not in {"App::PropertyInteger", "App::PropertyIntegerConstraint"}:
                raise SemaError(
                    ErrorCode.INVALID_SCHEMA,
                    f"integer value cannot be assigned to {property_type}",
                )
            value = raw_value
        elif isinstance(raw_value, str):
            if property_name != "Label" or property_type != "App::PropertyString":
                raise SemaError(
                    ErrorCode.PERMISSION_DENIED,
                    "text parameters are restricted to the native Label property",
                )
            value = raw_value
        else:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "unsupported parameter value")
        setattr(obj, property_name, value)

    def _op_set_expression(self, operation: Operation) -> None:
        args = operation.arguments
        obj = self._object(args["object"])
        expression = args["expression"]
        if not SAFE_EXPRESSION.fullmatch(expression) or any(
            forbidden in expression.lower() for forbidden in ("import", "exec", "eval", "__")
        ):
            raise SemaError(ErrorCode.PERMISSION_DENIED, "expression contains unsupported syntax")
        if args["property"] not in obj.PropertiesList:
            raise SemaError(ErrorCode.REF_NOT_FOUND, "expression target property does not exist")
        obj.setExpression(args["property"], expression)

    def _op_delete_leaf_feature(self, operation: Operation) -> None:
        args = operation.arguments
        obj = self._object(args["object"])
        body = self._body(operation.target_body)
        dependents = [item for item in obj.InList if item is not body]
        if dependents:
            raise SemaError(
                ErrorCode.VALIDATION_FAILED,
                "only dependency-free leaf features may be deleted",
                {"dependents": [item.Name for item in dependents]},
            )
        replacement_tip = None
        if body.Tip is obj:
            for candidate in reversed(body.Group):
                if candidate is obj:
                    continue
                shape = getattr(candidate, "Shape", None)
                if shape is not None and not shape.isNull() and len(shape.Solids) == 1:
                    replacement_tip = candidate
                    break
        self.doc.removeObject(obj.Name)
        if replacement_tip is not None:
            body.Tip = replacement_tip
