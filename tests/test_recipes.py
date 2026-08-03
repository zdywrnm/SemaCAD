from __future__ import annotations

import unittest

from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import compile_manifest
from semacad_core.protocol import SCHEMA_VERSION, SemaSnapshot, SnapshotObject
from semacad_core.recipes import expand_recipe, recipe_tool


def quantity(value: str, dimension: str = "length") -> dict[str, str]:
    return {"dimension": dimension, "siValue": value}


def point(x: str, y: str) -> dict[str, dict[str, str]]:
    return {"x": quantity(x), "y": quantity(y)}


class RecipeTests(unittest.TestCase):
    def test_rectangle_pad_recipe_expands_to_native_l2_manifest(self) -> None:
        plan = expand_recipe(
            "recipe_fully_constrained_rectangle_pad",
            {
                "schemaVersion": SCHEMA_VERSION,
                "taskId": "recipe-rectangle",
                "summary": "创建矩形凸台",
                "targetBody": "Body",
                "supportPlane": "XY_Plane",
                "origin": point("0", "0"),
                "width": quantity("0.04"),
                "height": quantity("0.02"),
                "length": quantity("0.01"),
            },
        )
        self.assertEqual(
            [item.kind for item in plan.proposed_operations],
            [
                "create_body",
                "create_sketch",
                "add_sketch_geometry",
                "add_sketch_constraints",
                "create_pad",
            ],
        )
        snapshot = SemaSnapshot(
            document_instance_id="recipe-document",
            base_revision=0,
            objects=(),
            selection=(),
            active_body=None,
            diagnostics=(),
            version_matrix={"freecad": "1.1.3"},
        )
        manifest = compile_manifest(snapshot, plan, disclosed_names=frozenset())
        self.assertEqual(len(manifest.operations), 5)
        self.assertTrue(
            all(not item.kind.startswith("recipe_") for item in manifest.operations)
        )

    def test_circle_pad_recipe_expands_to_native_l2_manifest(self) -> None:
        plan = expand_recipe(
            "recipe_fully_constrained_circle_pad",
            {
                "schemaVersion": SCHEMA_VERSION,
                "taskId": "recipe-circle",
                "summary": "创建圆形凸台",
                "targetBody": "Body",
                "supportPlane": "XY_Plane",
                "center": point("0", "0"),
                "radius": quantity("0.012"),
                "length": quantity("0.03"),
            },
        )
        self.assertEqual(
            [item.kind for item in plan.proposed_operations],
            [
                "create_body",
                "create_sketch",
                "add_sketch_geometry",
                "add_sketch_constraints",
                "create_pad",
            ],
        )
        geometry = plan.proposed_operations[2].arguments["geometry"]
        constraints = plan.proposed_operations[3].arguments["constraints"]
        self.assertEqual(geometry[0]["kind"], "circle")
        self.assertEqual(
            [item["constraintId"] for item in constraints],
            ["profileCenterX", "profileCenterY", "profileRadius"],
        )
        snapshot = SemaSnapshot(
            document_instance_id="recipe-circle-document",
            base_revision=0,
            objects=(),
            selection=(),
            active_body=None,
            diagnostics=(),
            version_matrix={"freecad": "1.1.3"},
        )
        manifest = compile_manifest(snapshot, plan, disclosed_names=frozenset())
        self.assertEqual(len(manifest.operations), 5)
        self.assertTrue(
            all(not item.kind.startswith("recipe_") for item in manifest.operations)
        )

    def test_rectangle_revolve_recipe_expands_to_native_l2_manifest(self) -> None:
        plan = expand_recipe(
            "recipe_fully_constrained_rectangle_revolve",
            {
                "schemaVersion": SCHEMA_VERSION,
                "taskId": "recipe-rectangle-revolve",
                "summary": "创建旋转实体",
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
        self.assertEqual(
            [item.kind for item in plan.proposed_operations],
            [
                "create_body",
                "create_sketch",
                "add_sketch_geometry",
                "add_sketch_constraints",
                "create_revolve",
            ],
        )
        revolve = plan.proposed_operations[-1]
        self.assertEqual(revolve.arguments["nameHint"], "Revolution")
        self.assertEqual(revolve.arguments["axis"], "Horizontal_Axis")
        self.assertFalse(revolve.arguments["reversed"])
        snapshot = SemaSnapshot(
            document_instance_id="recipe-rectangle-revolve-document",
            base_revision=0,
            objects=(),
            selection=(),
            active_body=None,
            diagnostics=(),
            version_matrix={"freecad": "1.1.3"},
        )
        manifest = compile_manifest(snapshot, plan, disclosed_names=frozenset())
        self.assertEqual(len(manifest.operations), 5)

    def test_base_pad_pocket_recipe_binds_same_manifest_pad_face(self) -> None:
        arguments = {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "recipe-base-pocket",
            "summary": "创建基础凸台和中心凹槽",
            "targetBody": "Body",
            "supportPlane": "XY_Plane",
            "baseCenter": point("0", "0"),
            "baseWidth": quantity("0.06"),
            "baseHeight": quantity("0.04"),
            "padLength": quantity("0.01"),
            "pocketCenter": point("0", "0"),
            "pocketRadius": quantity("0.006"),
            "pocketLength": quantity("0.005"),
        }
        plan = expand_recipe(
            "recipe_base_pad_pocket",
            arguments,
            document_instance_id="recipe-base-pocket-document",
            base_revision=7,
        )
        self.assertEqual(
            [item.kind for item in plan.proposed_operations],
            [
                "create_body",
                "create_sketch",
                "add_sketch_geometry",
                "add_sketch_constraints",
                "create_pad",
                "create_sketch",
                "add_sketch_geometry",
                "add_sketch_constraints",
                "create_pocket",
            ],
        )
        base_geometry = plan.proposed_operations[2].arguments["geometry"][0]
        self.assertEqual(base_geometry["origin"], point("-0.03", "-0.02"))
        support = plan.proposed_operations[5].arguments["supportPlane"]
        self.assertEqual(support["documentInstanceId"], "recipe-base-pocket-document")
        self.assertEqual(support["baseRevision"], 7)
        self.assertEqual(support["objectName"], "Pad")
        self.assertEqual(support["mappedElement"], "Face6")
        self.assertEqual(plan.proposed_operations[5].read_refs, ())
        snapshot = SemaSnapshot(
            document_instance_id="recipe-base-pocket-document",
            base_revision=7,
            objects=(),
            selection=(),
            active_body=None,
            diagnostics=(),
            version_matrix={"freecad": "1.1.3"},
        )
        manifest = compile_manifest(snapshot, plan, disclosed_names=frozenset())
        self.assertEqual(len(manifest.operations), 9)
        self.assertEqual(manifest.read_set, ())

        with self.assertRaises(SemaError) as caught:
            expand_recipe("recipe_base_pad_pocket", arguments)
        self.assertEqual(caught.exception.code, ErrorCode.INVALID_SCHEMA)

    def test_circular_flange_recipe_creates_through_hole_polar_pattern(self) -> None:
        plan = expand_recipe(
            "recipe_circular_flange_hole_pattern",
            {
                "schemaVersion": SCHEMA_VERSION,
                "taskId": "recipe-circular-flange",
                "summary": "创建六孔圆法兰",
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
            document_instance_id="recipe-circular-flange-document",
            base_revision=3,
        )
        self.assertEqual(
            [item.kind for item in plan.proposed_operations],
            [
                "create_body",
                "create_sketch",
                "add_sketch_geometry",
                "add_sketch_constraints",
                "create_pad",
                "create_sketch",
                "add_sketch_geometry",
                "add_sketch_constraints",
                "create_hole",
                "create_polar_pattern",
            ],
        )
        support = plan.proposed_operations[5].arguments["supportPlane"]
        self.assertEqual(support["documentInstanceId"], "recipe-circular-flange-document")
        self.assertEqual(support["baseRevision"], 3)
        self.assertEqual(support["objectName"], "Pad")
        self.assertEqual(support["mappedElement"], "Face3")
        self.assertEqual(plan.proposed_operations[5].read_refs, ())
        hole = plan.proposed_operations[8]
        self.assertEqual(hole.arguments["cutType"], "ThroughAll")
        pattern = plan.proposed_operations[9]
        self.assertEqual(pattern.arguments["axis"], "Z_Axis")
        self.assertEqual(pattern.arguments["occurrences"], 6)
        snapshot = SemaSnapshot(
            document_instance_id="recipe-circular-flange-document",
            base_revision=3,
            objects=(),
            selection=(),
            active_body=None,
            diagnostics=(),
            version_matrix={"freecad": "1.1.3"},
        )
        manifest = compile_manifest(snapshot, plan, disclosed_names=frozenset())
        self.assertEqual(len(manifest.operations), 10)
        self.assertEqual(manifest.read_set, ())

    def test_base_pad_datum_pad_recipe_keeps_connected_single_solid(self) -> None:
        arguments = {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "recipe-base-datum-top",
            "summary": "创建偏置基准面顶部凸台",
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
        }
        plan = expand_recipe("recipe_base_pad_datum_pad", arguments)
        self.assertEqual(
            [item.kind for item in plan.proposed_operations],
            [
                "create_body",
                "create_sketch",
                "add_sketch_geometry",
                "add_sketch_constraints",
                "create_pad",
                "create_datum_plane",
                "create_sketch",
                "add_sketch_geometry",
                "add_sketch_constraints",
                "create_pad",
            ],
        )
        self.assertEqual(
            plan.proposed_operations[6].arguments["supportPlane"],
            "DatumPlane",
        )
        snapshot = SemaSnapshot(
            document_instance_id="recipe-base-datum-top-document",
            base_revision=0,
            objects=(),
            selection=(),
            active_body=None,
            diagnostics=(),
            version_matrix={"freecad": "1.1.3"},
        )
        manifest = compile_manifest(snapshot, plan, disclosed_names=frozenset())
        self.assertEqual(len(manifest.operations), 10)

        invalid = dict(arguments)
        invalid["datumOffset"] = quantity("0.012")
        with self.assertRaises(SemaError) as caught:
            expand_recipe("recipe_base_pad_datum_pad", invalid)
        self.assertEqual(caught.exception.code, ErrorCode.VALIDATION_FAILED)

    def test_base_pad_through_pocket_mirror_recipe_uses_native_mirror(self) -> None:
        plan = expand_recipe(
            "recipe_base_pad_through_pocket_mirror",
            {
                "schemaVersion": SCHEMA_VERSION,
                "taskId": "recipe-pocket-mirror",
                "summary": "创建贯穿孔镜像",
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
            document_instance_id="recipe-pocket-mirror-document",
            base_revision=0,
        )
        self.assertEqual(len(plan.proposed_operations), 10)
        self.assertEqual(plan.proposed_operations[-2].kind, "create_pocket")
        self.assertTrue(plan.proposed_operations[-2].arguments["throughAll"])
        self.assertEqual(plan.proposed_operations[-1].kind, "create_mirror")
        self.assertEqual(plan.proposed_operations[-1].arguments["plane"], "YZ_Plane")
        snapshot = SemaSnapshot(
            document_instance_id="recipe-pocket-mirror-document",
            base_revision=0,
            objects=(),
            selection=(),
            active_body=None,
            diagnostics=(),
            version_matrix={"freecad": "1.1.3"},
        )
        manifest = compile_manifest(snapshot, plan, disclosed_names=frozenset())
        self.assertEqual(len(manifest.operations), 10)
        self.assertEqual(manifest.read_set, ())

    def test_base_pad_fin_linear_pattern_recipe_uses_native_pattern(self) -> None:
        plan = expand_recipe(
            "recipe_base_pad_fin_linear_pattern",
            {
                "schemaVersion": SCHEMA_VERSION,
                "taskId": "recipe-fin-pattern",
                "summary": "创建散热鳍片阵列",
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
            document_instance_id="recipe-fin-pattern-document",
            base_revision=0,
        )
        self.assertEqual(len(plan.proposed_operations), 10)
        self.assertEqual(plan.proposed_operations[5].arguments["supportPlane"]["mappedElement"], "Face6")
        self.assertEqual(plan.proposed_operations[-1].kind, "create_linear_pattern")
        self.assertEqual(plan.proposed_operations[-1].arguments["occurrences"], 3)
        snapshot = SemaSnapshot(
            document_instance_id="recipe-fin-pattern-document",
            base_revision=0,
            objects=(),
            selection=(),
            active_body=None,
            diagnostics=(),
            version_matrix={"freecad": "1.1.3"},
        )
        manifest = compile_manifest(snapshot, plan, disclosed_names=frozenset())
        self.assertEqual(len(manifest.operations), 10)

    def test_base_pad_edge_finish_recipe_covers_chamfer_and_fillet(self) -> None:
        for finish_kind, expected_kind, expected_name in (
            ("chamfer", "create_chamfer", "Chamfer"),
            ("fillet", "create_fillet", "Fillet"),
        ):
            with self.subTest(finish_kind=finish_kind):
                plan = expand_recipe(
                    "recipe_base_pad_edge_finish",
                    {
                        "schemaVersion": SCHEMA_VERSION,
                        "taskId": f"recipe-edge-{finish_kind}",
                        "summary": f"创建{finish_kind}",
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
                    document_instance_id=f"recipe-edge-{finish_kind}-document",
                    base_revision=0,
                )
                self.assertEqual(len(plan.proposed_operations), 6)
                finish = plan.proposed_operations[-1]
                self.assertEqual(finish.kind, expected_kind)
                self.assertEqual(finish.arguments["nameHint"], expected_name)
                self.assertEqual(finish.arguments["edges"][0]["mappedElement"], "Edge1")
                snapshot = SemaSnapshot(
                    document_instance_id=f"recipe-edge-{finish_kind}-document",
                    base_revision=0,
                    objects=(),
                    selection=(),
                    active_body=None,
                    diagnostics=(),
                    version_matrix={"freecad": "1.1.3"},
                )
                manifest = compile_manifest(snapshot, plan, disclosed_names=frozenset())
                self.assertEqual(len(manifest.operations), 6)

    def test_positioned_hole_pattern_recipe_uses_bound_native_face(self) -> None:
        support = {
            "kind": "identity",
            "documentInstanceId": "recipe-existing-document",
            "baseRevision": 2,
            "objectName": "Pad",
            "objectType": "PartDesign::Pad",
            "bodyName": "Body",
            "mappedElement": "Face6",
            "expectedCardinality": 1,
        }
        plan = expand_recipe(
            "recipe_positioned_hole_pattern",
            {
                "schemaVersion": SCHEMA_VERSION,
                "taskId": "recipe-hole-pattern",
                "summary": "创建定位孔阵列",
                "targetBody": "Body",
                "support": support,
                "center": point("0.02", "0"),
                "holeDiameter": quantity("0.006"),
                "holeDepth": quantity("0.01"),
                "cutType": "ThroughAll",
                "pattern": {
                    "kind": "polar",
                    "axis": "Z_Axis",
                    "occurrences": 4,
                    "angle": quantity("6.283185307179586", "angle"),
                },
            },
        )
        self.assertEqual(plan.proposed_operations[-1].kind, "create_polar_pattern")
        self.assertEqual(plan.proposed_operations[0].read_refs[0].mapped_element, "Face6")
        snapshot = SemaSnapshot(
            document_instance_id="recipe-existing-document",
            base_revision=2,
            objects=(
                SnapshotObject(
                    name="Body",
                    label="主体",
                    type_id="PartDesign::Body",
                    body_name=None,
                    dependencies=("Pad",),
                    properties={},
                    expressions={},
                    supported_for_write=True,
                ),
                SnapshotObject(
                    name="Pad",
                    label="凸台",
                    type_id="PartDesign::Pad",
                    body_name="Body",
                    dependencies=(),
                    properties={},
                    expressions={},
                    supported_for_write=True,
                ),
            ),
            selection=(),
            active_body="Body",
            diagnostics=(),
            version_matrix={"freecad": "1.1.3"},
        )
        manifest = compile_manifest(
            snapshot,
            plan,
            disclosed_names=frozenset({"Body", "Pad"}),
        )
        self.assertEqual(len(manifest.operations), 5)
        self.assertEqual(manifest.read_set[0].object_name, "Pad")

    def test_recipe_contract_and_arguments_are_strict(self) -> None:
        tool = recipe_tool("recipe_fully_constrained_rectangle_pad")
        self.assertFalse(tool["function"]["parameters"]["additionalProperties"])
        length_schema = tool["function"]["parameters"]["properties"]["length"]
        self.assertIn("Length uses metres", length_schema["description"])
        self.assertIn('15 mm', length_schema["properties"]["siValue"]["description"])
        pocket_tool = recipe_tool("recipe_base_pad_pocket")
        self.assertIn(
            "top Face6",
            pocket_tool["function"]["description"],
        )
        flange_tool = recipe_tool("recipe_circular_flange_hole_pattern")
        self.assertIn(
            "top Face3",
            flange_tool["function"]["description"],
        )
        with self.assertRaises(SemaError) as caught:
            expand_recipe(
                "recipe_fully_constrained_rectangle_pad",
                {
                    "schemaVersion": SCHEMA_VERSION,
                    "taskId": "bad",
                    "summary": "bad",
                    "targetBody": "Body",
                    "supportPlane": "XY_Plane",
                    "origin": point("0", "0"),
                    "width": quantity("0.04"),
                    "height": quantity("0.02"),
                    "length": quantity("0.01"),
                    "unexpected": True,
                },
            )
        self.assertEqual(caught.exception.code, ErrorCode.INVALID_SCHEMA)


if __name__ == "__main__":
    unittest.main()
