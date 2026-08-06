from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from semacad_core.protocol import SemaRef, SemaSnapshot, SnapshotObject

from .runtime import runtime_version_matrix
from .units import (
    cubic_millimetres_to_cubic_metres,
    derived_decimal,
    freecad_quantity_to_protocol,
    millimetres_to_metres,
    square_millimetres_to_square_metres,
)


PROPERTY_ALLOWLIST: dict[str, tuple[str, ...]] = {
    "PartDesign::Body": ("Tip", "Group"),
    "Sketcher::SketchObject": ("MapMode", "Support", "AttachmentSupport", "FullyConstrained"),
    "PartDesign::Pad": ("Profile", "Length", "Reversed", "SideType", "Type"),
    "PartDesign::Pocket": ("Profile", "Length", "Reversed", "SideType", "Type"),
    "PartDesign::Revolution": ("Profile", "Angle", "Reversed", "ReferenceAxis"),
    "PartDesign::Hole": ("Profile", "Diameter", "Depth", "DepthType", "HoleCutType"),
    "PartDesign::Fillet": ("Base", "Radius", "UseAllEdges"),
    "PartDesign::Chamfer": ("Base", "Size", "UseAllEdges"),
    "PartDesign::Mirrored": ("Originals", "MirrorPlane"),
    "PartDesign::LinearPattern": ("Originals", "Direction", "Length", "Occurrences"),
    "PartDesign::PolarPattern": ("Originals", "Axis", "Angle", "Occurrences"),
    "PartDesign::Plane": ("Support", "AttachmentSupport", "MapMode", "AttachmentOffset"),
}

SUPPORTED_TYPE_PREFIXES = (
    "App::Line",
    "App::Origin",
    "App::Plane",
    "App::Point",
    "PartDesign::",
    "Sketcher::SketchObject",
)

BENIGN_OBJECT_STATES = frozenset({"Up-to-date", "Expanded"})


def _diagnostic_states(obj: Any) -> tuple[str, ...]:
    return tuple(
        rendered
        for item in getattr(obj, "State", [])
        if (rendered := str(item)) not in BENIGN_OBJECT_STATES
    )


def _serialize_property(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    quantity = freecad_quantity_to_protocol(value)
    if quantity is not None:
        return quantity
    if hasattr(value, "Name") and hasattr(value, "TypeId"):
        return {"name": value.Name, "typeId": value.TypeId}
    if isinstance(value, tuple):
        return [_serialize_property(item) for item in value]
    if isinstance(value, list):
        return [_serialize_property(item) for item in value]
    if isinstance(value, float):
        return {
            "dimension": "dimensionless",
            "siValue": derived_decimal(value, "dimensionless"),
        }
    return str(value)


def _body_name(obj: Any) -> str | None:
    if obj.TypeId == "PartDesign::Body":
        return obj.Name
    try:
        body = obj.getParentGeoFeatureGroup()
    except Exception:
        body = None
    if body is not None and getattr(body, "TypeId", None) == "PartDesign::Body":
        return body.Name
    for parent in getattr(obj, "InList", []):
        if getattr(parent, "TypeId", None) == "PartDesign::Body":
            return parent.Name
    return None


def _shape_summary(obj: Any) -> dict[str, Any] | None:
    if obj.TypeId.startswith("App::") or obj.TypeId == "PartDesign::Plane":
        return None
    shape = getattr(obj, "Shape", None)
    if shape is None or getattr(shape, "isNull", lambda: True)():
        return None
    # Shape.BoundBox may reuse display triangulation cached by the GUI.  The
    # isolated Shadow process has no such cache, so identical B-Reps can yield
    # different loose boxes and therefore different safety fingerprints.
    # optimalBoundingBox(False) evaluates the geometry itself without reusing
    # GUI triangulation and is stable across GUI and headless runtimes.
    optimal_bounding_box = getattr(shape, "optimalBoundingBox", None)
    bound = optimal_bounding_box(False) if callable(optimal_bounding_box) else shape.BoundBox
    return {
        "area": {"dimension": "area", "siValue": square_millimetres_to_square_metres(shape.Area)},
        "bbox": {
            "xLength": {"dimension": "length", "siValue": millimetres_to_metres(bound.XLength)},
            "yLength": {"dimension": "length", "siValue": millimetres_to_metres(bound.YLength)},
            "zLength": {"dimension": "length", "siValue": millimetres_to_metres(bound.ZLength)},
        },
        "edgeCount": len(shape.Edges),
        "faceCount": len(shape.Faces),
        "solidCount": len(shape.Solids),
        "valid": bool(shape.isValid()),
        "volume": {"dimension": "volume", "siValue": cubic_millimetres_to_cubic_metres(shape.Volume)},
    }


def _expressions(obj: Any) -> dict[str, str]:
    result: dict[str, str] = {}
    for name in getattr(obj, "PropertiesList", []):
        try:
            expression = obj.getExpression(name)
        except Exception:
            continue
        if expression:
            if isinstance(expression, tuple):
                expression = expression[0]
            result[name] = str(expression)
    return result


def _properties(obj: Any) -> dict[str, Any]:
    allowed = PROPERTY_ALLOWLIST.get(obj.TypeId, ())
    result: dict[str, Any] = {}
    for name in allowed:
        if name not in getattr(obj, "PropertiesList", []):
            continue
        try:
            result[name] = _serialize_property(getattr(obj, name))
        except Exception:
            continue
    if obj.TypeId == "Sketcher::SketchObject":
        result["GeometryCount"] = int(obj.GeometryCount)
        result["ConstraintCount"] = int(obj.ConstraintCount)
        result["FullyConstrained"] = bool(obj.FullyConstrained)
        result["Geometry"] = [
            _sketch_geometry(obj, index, item) for index, item in enumerate(obj.Geometry)
        ]
        result["Constraints"] = [
            _sketch_constraint(obj, index, item) for index, item in enumerate(obj.Constraints)
        ]
    return result


def _vector(value: Any) -> dict[str, str]:
    return {
        "xMetres": millimetres_to_metres(value.x),
        "yMetres": millimetres_to_metres(value.y),
        "zMetres": millimetres_to_metres(value.z),
    }


def _sketch_geometry(sketch: Any, index: int, geometry: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "geometryId": f"GeometryId:{int(sketch.getGeometryId(index))}",
        "typeId": geometry.TypeId,
    }
    for name in ("StartPoint", "EndPoint", "Center"):
        if hasattr(geometry, name):
            result[name[0].lower() + name[1:]] = _vector(getattr(geometry, name))
    if hasattr(geometry, "Radius"):
        result["radiusMetres"] = millimetres_to_metres(geometry.Radius)
    for name in ("FirstParameter", "LastParameter"):
        if hasattr(geometry, name):
            result[name[0].lower() + name[1:] + "Radians"] = derived_decimal(
                getattr(geometry, name), "angle"
            )
    return result


def _sketch_constraint(sketch: Any, index: int, constraint: Any) -> dict[str, Any]:
    name = str(getattr(constraint, "Name", ""))
    result: dict[str, Any] = {
        "constraintId": name or f"ConstraintIndex:{index}",
        "named": bool(name),
        "type": constraint.Type,
    }
    references: list[dict[str, str]] = []
    for geometry_name, position_name in (
        ("First", "FirstPos"),
        ("Second", "SecondPos"),
        ("Third", "ThirdPos"),
    ):
        geometry_index = getattr(constraint, geometry_name, None)
        if not isinstance(geometry_index, int) or geometry_index < 0:
            continue
        position = {1: "start", 2: "end", 3: "center"}.get(
            getattr(constraint, position_name, None), "whole"
        )
        references.append(
            {
                "geometryId": f"GeometryId:{int(sketch.getGeometryId(geometry_index))}",
                "position": position,
            }
        )
    result["references"] = references
    value = getattr(constraint, "Value", None)
    if isinstance(value, (int, float)):
        if constraint.Type in {"Angle", "AngleViaPoint", "SnellsLaw"}:
            result["value"] = {
                "dimension": "angle",
                "siValue": derived_decimal(value, "angle"),
            }
        elif constraint.Type in {"Distance", "DistanceX", "DistanceY", "Radius", "Diameter"}:
            result["value"] = {"dimension": "length", "siValue": millimetres_to_metres(value)}
        else:
            result["internalValue"] = derived_decimal(value, "dimensionless")
    return result


def _source_digest(doc: Any) -> str | None:
    filename = getattr(doc, "FileName", "")
    if not filename:
        return None
    path = Path(filename)
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _has_external_links(doc: Any) -> bool:
    for obj in doc.Objects:
        for dependency in getattr(obj, "OutList", []):
            if getattr(dependency, "Document", doc) is not doc:
                return True
        for name in getattr(obj, "PropertiesList", []):
            try:
                property_type = obj.getTypeIdOfProperty(name)
            except Exception:
                continue
            if "XLink" in property_type:
                value = getattr(obj, name, None)
                if value:
                    return True
    return False


def _selection_refs(doc: Any, document_instance_id: str, base_revision: int) -> tuple[SemaRef, ...]:
    try:
        import FreeCADGui as Gui
    except ImportError:
        return ()
    result: list[SemaRef] = []
    try:
        selection = Gui.Selection.getSelectionEx(doc.Name)
    except Exception:
        return ()
    for selected in selection:
        obj = selected.Object
        subnames = list(getattr(selected, "SubElementNames", [])) or [None]
        for subname in subnames:
            result.append(
                SemaRef(
                    kind="identity",
                    document_instance_id=document_instance_id,
                    base_revision=base_revision,
                    object_name=obj.Name,
                    object_type=obj.TypeId,
                    body_name=_body_name(obj),
                    mapped_element=subname,
                )
            )
    return tuple(result)


def build_snapshot(
    doc: Any,
    *,
    document_instance_id: str,
    base_revision: int,
    include_source_digest: bool = False,
) -> SemaSnapshot:
    objects: list[SnapshotObject] = []
    diagnostics: list[str] = []
    for obj in doc.Objects:
        errors = _diagnostic_states(obj)
        if errors:
            diagnostics.extend(f"{obj.Name}: {item}" for item in errors)
        objects.append(
            SnapshotObject(
                name=obj.Name,
                label=obj.Label,
                type_id=obj.TypeId,
                body_name=_body_name(obj),
                dependencies=tuple(sorted(item.Name for item in getattr(obj, "OutList", []))),
                properties=_properties(obj),
                expressions=_expressions(obj),
                shape_summary=_shape_summary(obj),
                supported_for_write=obj.TypeId.startswith(SUPPORTED_TYPE_PREFIXES),
                diagnostics=errors,
            )
        )
    active_body = None
    try:
        active = doc.getObject(doc.ActiveObject.Name) if doc.ActiveObject else None
        if active and active.TypeId == "PartDesign::Body":
            active_body = active.Name
    except Exception:
        pass
    if active_body is None:
        bodies = [obj.Name for obj in doc.Objects if obj.TypeId == "PartDesign::Body"]
        if len(bodies) == 1:
            active_body = bodies[0]
    return SemaSnapshot(
        document_instance_id=document_instance_id,
        base_revision=base_revision,
        objects=tuple(objects),
        selection=_selection_refs(doc, document_instance_id, base_revision),
        active_body=active_body,
        diagnostics=tuple(diagnostics),
        version_matrix=runtime_version_matrix(),
        source_digest=_source_digest(doc) if include_source_digest else None,
        has_external_links=_has_external_links(doc),
    )
