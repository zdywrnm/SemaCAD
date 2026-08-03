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
