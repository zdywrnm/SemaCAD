from __future__ import annotations

import sys

sys.dont_write_bytecode = True

from pathlib import Path
import os
import tempfile
import traceback

import FreeCAD as App


REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from semacad_core.canonical import normalize_quantity
from semacad_core.operations import compile_manifest
from semacad_core.protocol import CandidatePlan, Operation, SCHEMA_VERSION
from semacad_core.recipes import expand_recipe
from semacad_freecad.adapter import FreeCADDocumentAdapter
from semacad_freecad.snapshot import build_snapshot


def quantity(value: str, dimension: str = "length") -> dict[str, str]:
    return normalize_quantity(value, dimension)


def point(x: str, y: str) -> dict[str, dict[str, str]]:
    return {"x": quantity(x), "y": quantity(y)}


def geometry_ref(geometry_id: str, position: str = "whole") -> dict[str, str]:
    return {"geometryId": geometry_id, "position": position}


def object_ref(document_id: str, object_name: str, mapped_element: str) -> dict[str, object]:
    return {
        "kind": "identity",
        "documentInstanceId": document_id,
        "baseRevision": 0,
        "objectName": object_name,
        "bodyName": "Body",
        "mappedElement": mapped_element,
        "expectedCardinality": 1,
    }


def rectangle_sketch(
    *,
    sketch: str,
    support: str | dict[str, object],
    width: str,
    height: str,
    origin_x: str,
    origin_y: str,
    prefix: str,
) -> tuple[Operation, ...]:
    profile = f"{prefix}Profile"
    return (
        Operation(
            kind="create_sketch",
            target_body="Body",
            arguments={
                "nameHint": sketch,
                "label": f"{prefix}全约束矩形",
                "supportPlane": support,
                "mapMode": "FlatFace",
            },
            write_names=(sketch,),
        ),
        Operation(
            kind="add_sketch_geometry",
            target_body="Body",
            arguments={
                "sketch": sketch,
                "geometry": [{
                    "kind": "rectangle",
                    "geometryId": profile,
                    "origin": point(origin_x, origin_y),
                    "width": quantity(width),
                    "height": quantity(height),
                }],
            },
            write_names=(sketch,),
        ),
        Operation(
            kind="add_sketch_constraints",
            target_body="Body",
            arguments={
                "sketch": sketch,
                "constraints": [
                    {"kind": "horizontal", "constraintId": f"{prefix}H0", "references": [geometry_ref(f"{profile}.edge0")]},
                    {"kind": "vertical", "constraintId": f"{prefix}V1", "references": [geometry_ref(f"{profile}.edge1")]},
                    {"kind": "horizontal", "constraintId": f"{prefix}H2", "references": [geometry_ref(f"{profile}.edge2")]},
                    {"kind": "vertical", "constraintId": f"{prefix}V3", "references": [geometry_ref(f"{profile}.edge3")]},
                    {"kind": "coincidence", "constraintId": f"{prefix}C01", "references": [geometry_ref(f"{profile}.edge0", "end"), geometry_ref(f"{profile}.edge1", "start")]},
                    {"kind": "coincidence", "constraintId": f"{prefix}C12", "references": [geometry_ref(f"{profile}.edge1", "end"), geometry_ref(f"{profile}.edge2", "start")]},
                    {"kind": "coincidence", "constraintId": f"{prefix}C23", "references": [geometry_ref(f"{profile}.edge2", "end"), geometry_ref(f"{profile}.edge3", "start")]},
                    {"kind": "coincidence", "constraintId": f"{prefix}C30", "references": [geometry_ref(f"{profile}.edge3", "end"), geometry_ref(f"{profile}.edge0", "start")]},
                    {"kind": "distanceX", "constraintId": f"{prefix}OriginX", "references": [geometry_ref(f"{profile}.edge0", "start")], "value": quantity(origin_x)},
                    {"kind": "distanceY", "constraintId": f"{prefix}OriginY", "references": [geometry_ref(f"{profile}.edge0", "start")], "value": quantity(origin_y)},
                    {"kind": "distance", "constraintId": f"{prefix}Width", "references": [geometry_ref(f"{profile}.edge0")], "value": quantity(width)},
                    {"kind": "distance", "constraintId": f"{prefix}Height", "references": [geometry_ref(f"{profile}.edge1")], "value": quantity(height)},
                ],
            },
            write_names=(sketch,),
        ),
    )


def circle_sketch(
    *,
    sketch: str,
    support: str | dict[str, object],
    center_x: str,
    center_y: str,
    radius: str,
    prefix: str,
) -> tuple[Operation, ...]:
    profile = f"{prefix}Circle"
    return (
        Operation(
            kind="create_sketch",
            target_body="Body",
            arguments={
                "nameHint": sketch,
                "label": f"{prefix}全约束圆",
                "supportPlane": support,
                "mapMode": "FlatFace",
            },
            write_names=(sketch,),
        ),
        Operation(
            kind="add_sketch_geometry",
            target_body="Body",
            arguments={
                "sketch": sketch,
                "geometry": [{
                    "kind": "circle",
                    "geometryId": profile,
                    "center": point(center_x, center_y),
                    "radius": quantity(radius),
                }],
            },
            write_names=(sketch,),
        ),
        Operation(
            kind="add_sketch_constraints",
            target_body="Body",
            arguments={
                "sketch": sketch,
                "constraints": [
                    {"kind": "distanceX", "constraintId": f"{prefix}CenterX", "references": [geometry_ref(profile, "center")], "value": quantity(center_x)},
                    {"kind": "distanceY", "constraintId": f"{prefix}CenterY", "references": [geometry_ref(profile, "center")], "value": quantity(center_y)},
                    {"kind": "radius", "constraintId": f"{prefix}Radius", "references": [geometry_ref(profile)], "value": quantity(radius)},
                ],
            },
            write_names=(sketch,),
        ),
    )


def base_pad(document_id: str, *, width: str = "0.06", height: str = "0.04") -> tuple[Operation, ...]:
    return (
        Operation(
            kind="create_body",
            target_body="Body",
            arguments={"nameHint": "Body", "label": "主体"},
            write_names=("Body",),
        ),
        *rectangle_sketch(
            sketch="BaseSketch",
            support="XY_Plane",
            width=width,
            height=height,
            origin_x=str(-float(width) / 2),
            origin_y=str(-float(height) / 2),
            prefix="Base",
        ),
        Operation(
            kind="create_pad",
            target_body="Body",
            arguments={
                "nameHint": "Pad",
                "label": "基础凸台",
                "sketch": "BaseSketch",
                "length": quantity("0.01"),
                "reversed": False,
                "midplane": False,
            },
            write_names=("Pad",),
        ),
    )


def edge_feature_ref(document_id: str, edge: str = "Edge1") -> dict[str, object]:
    return object_ref(document_id, "Pad", edge)


def apply_new_case(case_id: str, operations: tuple[Operation, ...], root: Path) -> Path:
    doc = App.newDocument(case_id.replace("-", ""))
    document_id = f"l2-{case_id}"
    try:
        snapshot = build_snapshot(doc, document_instance_id=document_id, base_revision=0)
        manifest = compile_manifest(
            snapshot,
            CandidatePlan(task_id=case_id, summary=case_id, proposed_operations=operations),
        )
        adapter = FreeCADDocumentAdapter(
            doc,
            document_instance_id=document_id,
            base_revision=0,
            checkpoint_root=root / case_id / "checkpoints",
        )
        adapter.begin_transaction(case_id)
        adapter.apply_manifest(manifest)
        report = adapter.validate_result(manifest)
        assert report.valid, (case_id, report.diagnostics)
        adapter.commit_transaction()
        result_path = root / case_id / "result.FCStd"
        result_path.parent.mkdir(parents=True, exist_ok=True)
        doc.saveCopy(str(result_path))
    finally:
        App.closeDocument(doc.Name)
    reopened = App.openDocument(str(result_path))
    try:
        reopened.recompute()
        body = reopened.getObject("Body")
        assert body is not None and body.Tip is not None
        assert body.Tip in body.Group
        feature_kinds = {
            "create_pad",
            "create_pocket",
            "create_revolve",
            "create_hole",
            "create_fillet",
            "create_chamfer",
            "create_mirror",
            "create_linear_pattern",
            "create_polar_pattern",
        }
        expected_tip = next(
            operation.arguments["nameHint"]
            for operation in reversed(operations)
            if operation.kind in feature_kinds
        )
        assert body.Tip.Name == expected_tip, (case_id, body.Tip.Name, expected_tip)
        assert body.Tip.Shape.isValid()
        assert len(body.Tip.Shape.Solids) == 1
        assert all(not obj.TypeId.startswith("Sema") for obj in reopened.Objects)
        if case_id == "l3-circular-flange":
            pad = reopened.getObject("Pad")
            hole = reopened.getObject("Hole")
            pattern = reopened.getObject("PolarPattern")
            assert pad is not None and hole is not None and pattern is not None
            assert body.Tip is pattern
            assert int(pattern.Occurrences) == 6
            assert pad.Shape.Volume > hole.Shape.Volume > pattern.Shape.Volume > 0
            assert len(hole.Shape.Faces) > len(pad.Shape.Faces)
            assert len(pattern.Shape.Faces) > len(hole.Shape.Faces)
            assert len(pattern.Shape.Faces) >= 9
    finally:
        App.closeDocument(reopened.Name)
    return result_path


def assert_noop_subtractive_pattern_is_rejected(root: Path) -> None:
    doc = App.newDocument("noopsubtractivepattern")
    document_id = "noop-subtractive-pattern"
    operations = (
        *circle_recipe_case(),
        *circle_sketch(
            sketch="NoOpHoleSketch",
            support="XY_Plane",
            center_x="0.025",
            center_y="0",
            radius="0.003",
            prefix="NoOpHole",
        ),
        Operation(
            kind="create_pocket",
            target_body="Body",
            arguments={
                "nameHint": "NoOpPocket",
                "label": "错误方向通孔",
                "sketch": "NoOpHoleSketch",
                "throughAll": True,
                "reversed": False,
                "midplane": False,
            },
            write_names=("NoOpPocket",),
        ),
        Operation(
            kind="create_polar_pattern",
            target_body="Body",
            arguments={
                "nameHint": "NoOpPattern",
                "label": "无效孔阵列",
                "features": ["NoOpPocket"],
                "axis": "Z_Axis",
                "occurrences": 6,
                "angle": quantity("6.283185307179586", "angle"),
            },
            write_names=("NoOpPattern",),
        ),
    )
    try:
        snapshot = build_snapshot(doc, document_instance_id=document_id, base_revision=0)
        manifest = compile_manifest(
            snapshot,
            CandidatePlan(
                task_id=document_id,
                summary="错误方向减料必须失败",
                proposed_operations=operations,
            ),
        )
        adapter = FreeCADDocumentAdapter(
            doc,
            document_instance_id=document_id,
            base_revision=0,
            checkpoint_root=root / document_id / "checkpoints",
        )
        adapter.begin_transaction(document_id)
        adapter.apply_manifest(manifest)
        report = adapter.validate_result(manifest)
        assert not report.valid
        assert report.checks["operations.effectful"] is False
        adapter.abort_transaction()
    finally:
        App.closeDocument(doc.Name)


def rectangle_recipe_case() -> tuple[Operation, ...]:
    plan = expand_recipe(
        "recipe_fully_constrained_rectangle_pad",
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "l3-rectangle-pad",
            "summary": "L3 全约束矩形凸台",
            "targetBody": "Body",
            "supportPlane": "XY_Plane",
            "origin": point("0", "0"),
            "width": quantity("0.04"),
            "height": quantity("0.02"),
            "length": quantity("0.01"),
        },
    )
    return plan.proposed_operations


def circle_recipe_case() -> tuple[Operation, ...]:
    plan = expand_recipe(
        "recipe_fully_constrained_circle_pad",
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "l3-circle-pad",
            "summary": "L3 全约束圆形凸台",
            "targetBody": "Body",
            "supportPlane": "XY_Plane",
            "center": point("0", "0"),
            "radius": quantity("0.015"),
            "length": quantity("0.02"),
        },
    )
    return plan.proposed_operations


def base_pad_pocket_recipe_case(document_id: str) -> tuple[Operation, ...]:
    plan = expand_recipe(
        "recipe_base_pad_pocket",
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "l3-base-pad-pocket",
            "summary": "L3 基础凸台和中心凹槽",
            "targetBody": "Body",
            "supportPlane": "XY_Plane",
            "baseCenter": point("0", "0"),
            "baseWidth": quantity("0.06"),
            "baseHeight": quantity("0.04"),
            "padLength": quantity("0.01"),
            "pocketCenter": point("0", "0"),
            "pocketRadius": quantity("0.006"),
            "pocketLength": quantity("0.005"),
        },
        document_instance_id=document_id,
        base_revision=0,
    )
    return plan.proposed_operations


def circular_flange_recipe_case(document_id: str) -> tuple[Operation, ...]:
    plan = expand_recipe(
        "recipe_circular_flange_hole_pattern",
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "l3-circular-flange",
            "summary": "L3 六孔圆法兰",
            "targetBody": "Body",
            "supportPlane": "XY_Plane",
            "baseCenter": point("0", "0"),
            "baseRadius": quantity("0.04"),
            "padLength": quantity("0.01"),
            "holeCenter": point("0.025", "0"),
            "holeDiameter": quantity("0.006"),
            "patternAxis": "Z_Axis",
            "occurrences": 6,
            "totalAngle": quantity("6.283185307179586", "angle"),
        },
        document_instance_id=document_id,
        base_revision=0,
    )
    return plan.proposed_operations


def rectangle_revolve_recipe_case() -> tuple[Operation, ...]:
    plan = expand_recipe(
        "recipe_fully_constrained_rectangle_revolve",
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "l3-rectangle-revolve",
            "summary": "L3 全约束矩形旋转",
            "targetBody": "Body",
            "supportPlane": "XZ_Plane",
            "origin": point("0", "0.005"),
            "width": quantity("0.03"),
            "height": quantity("0.006"),
            "angle": quantity("6.283185307179586", "angle"),
            "axis": "Horizontal_Axis",
            "reversed": False,
        },
    )
    return plan.proposed_operations


def base_pad_datum_pad_recipe_case() -> tuple[Operation, ...]:
    plan = expand_recipe(
        "recipe_base_pad_datum_pad",
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "l3-base-pad-datum-pad",
            "summary": "L3 偏置基准面顶部凸台",
            "targetBody": "Body",
            "supportPlane": "XY_Plane",
            "baseCenter": point("0", "0"),
            "baseWidth": quantity("0.06"),
            "baseHeight": quantity("0.04"),
            "padLength": quantity("0.01"),
            "datumOffset": quantity("0.01"),
            "topOrigin": point("-0.01", "-0.006"),
            "topWidth": quantity("0.02"),
            "topHeight": quantity("0.012"),
            "topPadLength": quantity("0.005"),
        },
    )
    return plan.proposed_operations


def base_pad_through_pocket_mirror_recipe_case(document_id: str) -> tuple[Operation, ...]:
    plan = expand_recipe(
        "recipe_base_pad_through_pocket_mirror",
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "l3-pocket-mirror",
            "summary": "L3 贯穿孔镜像",
            "targetBody": "Body",
            "supportPlane": "XY_Plane",
            "baseCenter": point("0", "0"),
            "baseWidth": quantity("0.06"),
            "baseHeight": quantity("0.04"),
            "padLength": quantity("0.01"),
            "pocketCenter": point("0.015", "0"),
            "pocketRadius": quantity("0.003"),
            "mirrorPlane": "YZ_Plane",
        },
        document_instance_id=document_id,
        base_revision=0,
    )
    return plan.proposed_operations


def base_pad_fin_linear_pattern_recipe_case(document_id: str) -> tuple[Operation, ...]:
    plan = expand_recipe(
        "recipe_base_pad_fin_linear_pattern",
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "l3-fin-pattern",
            "summary": "L3 散热鳍片阵列",
            "targetBody": "Body",
            "supportPlane": "XY_Plane",
            "baseCenter": point("0", "0"),
            "baseWidth": quantity("0.08"),
            "baseHeight": quantity("0.04"),
            "padLength": quantity("0.01"),
            "finOrigin": point("-0.03", "-0.015"),
            "finWidth": quantity("0.01"),
            "finHeight": quantity("0.03"),
            "finLength": quantity("0.008"),
            "direction": "X_Axis",
            "occurrences": 3,
            "spacing": quantity("0.03"),
        },
        document_instance_id=document_id,
        base_revision=0,
    )
    return plan.proposed_operations


def base_pad_edge_finish_recipe_case(document_id: str, finish_kind: str) -> tuple[Operation, ...]:
    plan = expand_recipe(
        "recipe_base_pad_edge_finish",
        {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": f"l3-edge-{finish_kind}",
            "summary": f"L3 {finish_kind}",
            "targetBody": "Body",
            "supportPlane": "XY_Plane",
            "baseCenter": point("0", "0"),
            "baseWidth": quantity("0.06"),
            "baseHeight": quantity("0.04"),
            "padLength": quantity("0.01"),
            "finishKind": finish_kind,
            "edge": "Edge1",
            "size": quantity("0.002"),
        },
        document_instance_id=document_id,
        base_revision=0,
    )
    return plan.proposed_operations


def pocket_case(document_id: str) -> tuple[Operation, ...]:
    support = object_ref(document_id, "Pad", "Face6")
    return (
        *base_pad(document_id),
        *circle_sketch(
            sketch="PocketSketch",
            support=support,
            center_x="0",
            center_y="0",
            radius="0.006",
            prefix="Pocket",
        ),
        Operation(
            kind="create_pocket",
            target_body="Body",
            arguments={
                "nameHint": "Pocket",
                "label": "中心凹槽",
                "sketch": "PocketSketch",
                "length": quantity("0.005"),
                "reversed": False,
                "midplane": False,
                "throughAll": False,
            },
            write_names=("Pocket",),
        ),
    )


def hole_pattern_case(document_id: str) -> tuple[Operation, ...]:
    support = object_ref(document_id, "Pad", "Face6")
    return (
        *base_pad(document_id, width="0.08", height="0.08"),
        *circle_sketch(
            sketch="HoleSketch",
            support=support,
            center_x="0.02",
            center_y="0",
            radius="0.003",
            prefix="Hole",
        ),
        Operation(
            kind="create_hole",
            target_body="Body",
            arguments={
                "nameHint": "Hole",
                "label": "定位孔",
                "sketch": "HoleSketch",
                "diameter": quantity("0.006"),
                "depth": quantity("0.01"),
                "cutType": "ThroughAll",
            },
            write_names=("Hole",),
        ),
        Operation(
            kind="create_polar_pattern",
            target_body="Body",
            arguments={
                "nameHint": "PolarPattern",
                "label": "圆周孔阵列",
                "features": ["Hole"],
                "axis": "Z_Axis",
                "occurrences": 4,
                "angle": quantity("6.283185307179586", "angle"),
            },
            write_names=("PolarPattern",),
        ),
    )


def revolve_case() -> tuple[Operation, ...]:
    return (
        Operation(
            kind="create_body",
            target_body="Body",
            arguments={"nameHint": "Body", "label": "主体"},
            write_names=("Body",),
        ),
        *rectangle_sketch(
            sketch="RevolveSketch",
            support="XZ_Plane",
            width="0.03",
            height="0.006",
            origin_x="0",
            origin_y="0.005",
            prefix="Revolve",
        ),
        Operation(
            kind="create_revolve",
            target_body="Body",
            arguments={
                "nameHint": "Revolution",
                "label": "旋转轴套",
                "sketch": "RevolveSketch",
                "angle": quantity("6.283185307179586", "angle"),
                "axis": "Horizontal_Axis",
                "reversed": False,
            },
            write_names=("Revolution",),
        ),
    )


def fillet_case(document_id: str) -> tuple[Operation, ...]:
    return (
        *base_pad(document_id),
        Operation(
            kind="create_fillet",
            target_body="Body",
            arguments={
                "nameHint": "Fillet",
                "label": "圆角",
                "base": "Pad",
                "edges": [edge_feature_ref(document_id)],
                "radius": quantity("0.002"),
            },
            write_names=("Fillet",),
        ),
    )


def chamfer_case(document_id: str) -> tuple[Operation, ...]:
    return (
        *base_pad(document_id),
        Operation(
            kind="create_chamfer",
            target_body="Body",
            arguments={
                "nameHint": "Chamfer",
                "label": "倒角",
                "base": "Pad",
                "edges": [edge_feature_ref(document_id)],
                "size": quantity("0.002"),
            },
            write_names=("Chamfer",),
        ),
    )


def linear_pattern_case(document_id: str) -> tuple[Operation, ...]:
    support = object_ref(document_id, "Pad", "Face6")
    return (
        *base_pad(document_id, width="0.08", height="0.04"),
        *circle_sketch(
            sketch="LinearPocketSketch",
            support=support,
            center_x="-0.02",
            center_y="0",
            radius="0.003",
            prefix="Linear",
        ),
        Operation(
            kind="create_pocket",
            target_body="Body",
            arguments={
                "nameHint": "Pocket",
                "label": "阵列基孔",
                "sketch": "LinearPocketSketch",
                "length": quantity("0.01"),
                "throughAll": True,
            },
            write_names=("Pocket",),
        ),
        Operation(
            kind="create_linear_pattern",
            target_body="Body",
            arguments={
                "nameHint": "LinearPattern",
                "label": "直线孔阵列",
                "features": ["Pocket"],
                "direction": "X_Axis",
                "occurrences": 3,
                "spacing": quantity("0.02"),
            },
            write_names=("LinearPattern",),
        ),
    )


def mirror_case(document_id: str) -> tuple[Operation, ...]:
    support = object_ref(document_id, "Pad", "Face6")
    return (
        *base_pad(document_id),
        *circle_sketch(
            sketch="MirrorPocketSketch",
            support=support,
            center_x="0.015",
            center_y="0",
            radius="0.003",
            prefix="Mirror",
        ),
        Operation(
            kind="create_pocket",
            target_body="Body",
            arguments={
                "nameHint": "Pocket",
                "label": "镜像基孔",
                "sketch": "MirrorPocketSketch",
                "length": quantity("0.01"),
                "throughAll": True,
            },
            write_names=("Pocket",),
        ),
        Operation(
            kind="create_mirror",
            target_body="Body",
            arguments={
                "nameHint": "Mirrored",
                "label": "镜像孔",
                "features": ["Pocket"],
                "plane": "YZ_Plane",
            },
            write_names=("Mirrored",),
        ),
    )


def datum_plane_case(document_id: str) -> tuple[Operation, ...]:
    return (
        *base_pad(document_id),
        Operation(
            kind="create_datum_plane",
            target_body="Body",
            arguments={
                "nameHint": "DatumPlane",
                "label": "顶部偏置基准面",
                "support": "XY_Plane",
                "offset": quantity("0.01"),
                "mapMode": "ObjectXY",
            },
            write_names=("DatumPlane",),
        ),
        *rectangle_sketch(
            sketch="TopSketch",
            support="DatumPlane",
            width="0.02",
            height="0.012",
            origin_x="-0.01",
            origin_y="-0.006",
            prefix="Top",
        ),
        Operation(
            kind="create_pad",
            target_body="Body",
            arguments={
                "nameHint": "TopPad",
                "label": "顶部凸台",
                "sketch": "TopSketch",
                "length": quantity("0.005"),
                "reversed": False,
                "midplane": False,
            },
            write_names=("TopPad",),
        ),
    )


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="semacad-l2-capabilities-") as directory:
        root = Path(directory)
        cases = (
            ("l3-rectangle-pad", rectangle_recipe_case()),
            ("l3-circle-pad", circle_recipe_case()),
            ("l3-base-pad-pocket", base_pad_pocket_recipe_case("l2-l3-base-pad-pocket")),
            ("l3-circular-flange", circular_flange_recipe_case("l2-l3-circular-flange")),
            ("l3-rectangle-revolve", rectangle_revolve_recipe_case()),
            ("l3-base-pad-datum-pad", base_pad_datum_pad_recipe_case()),
            (
                "l3-pocket-mirror",
                base_pad_through_pocket_mirror_recipe_case("l2-l3-pocket-mirror"),
            ),
            ("l3-fin-pattern", base_pad_fin_linear_pattern_recipe_case("l2-l3-fin-pattern")),
            ("l3-chamfer", base_pad_edge_finish_recipe_case("l2-l3-chamfer", "chamfer")),
            ("l3-fillet", base_pad_edge_finish_recipe_case("l2-l3-fillet", "fillet")),
            ("pocket", pocket_case("l2-pocket")),
            ("hole-polar", hole_pattern_case("l2-hole-polar")),
            ("revolve", revolve_case()),
            ("fillet", fillet_case("l2-fillet")),
            ("chamfer", chamfer_case("l2-chamfer")),
            ("linear-pattern", linear_pattern_case("l2-linear-pattern")),
            ("mirror", mirror_case("l2-mirror")),
            ("datum-plane", datum_plane_case("l2-datum-plane")),
        )
        for case_id, operations in cases:
            apply_new_case(case_id, operations, root)
            print(f"L2_CASE_OK={case_id}")
        assert_noop_subtractive_pattern_is_rejected(root)
        print("L2_NOOP_SUBTRACTIVE_REJECTED")
    print("SEMACAD_L2_CAPABILITIES_OK")


if os.environ.get("SEMACAD_IMPORT_FIXTURE_LIBRARY") != "1":
    try:
        main()
    except Exception:
        traceback.print_exc()
        print("SEMACAD_L2_CAPABILITIES_FAILED")
        raise
