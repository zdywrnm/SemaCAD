from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import os
from pathlib import Path
import tempfile
import traceback

import FreeCAD as App


REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from semacad_core.canonical import normalize_quantity
from semacad_core.operations import compile_manifest
from semacad_core.protocol import CandidatePlan, Operation
from semacad_freecad.adapter import FreeCADDocumentAdapter
from semacad_freecad.snapshot import build_snapshot
from semacad_freecad.worker_runner import ShadowWorkerRunner


def quantity(value: str, dimension: str = "length") -> dict[str, str]:
    return normalize_quantity(value, dimension)


def point(x: str, y: str) -> dict[str, dict[str, str]]:
    return {"x": quantity(x), "y": quantity(y)}


def ref(geometry_id: str, position: str = "whole") -> dict[str, str]:
    return {"geometryId": geometry_id, "position": position}


def circle_pad_operations() -> tuple[Operation, ...]:
    return (
        Operation(
            kind="create_body",
            target_body="Body",
            arguments={"nameHint": "Body", "label": "主体"},
            write_names=("Body",),
        ),
        Operation(
            kind="create_sketch",
            target_body="Body",
            arguments={
                "nameHint": "Sketch",
                "label": "可编辑全约束圆",
                "supportPlane": "XY_Plane",
                "mapMode": "FlatFace",
            },
            write_names=("Sketch",),
        ),
        Operation(
            kind="add_sketch_geometry",
            target_body="Body",
            arguments={
                "sketch": "Sketch",
                "geometry": [{
                    "kind": "circle",
                    "geometryId": "profile",
                    "center": point("0", "0"),
                    "radius": quantity("0.01"),
                }],
            },
            write_names=("Sketch",),
        ),
        Operation(
            kind="add_sketch_constraints",
            target_body="Body",
            arguments={
                "sketch": "Sketch",
                "constraints": [
                    {
                        "kind": "distanceX",
                        "constraintId": "centerX",
                        "references": [ref("profile", "center")],
                        "value": quantity("0"),
                    },
                    {
                        "kind": "distanceY",
                        "constraintId": "centerY",
                        "references": [ref("profile", "center")],
                        "value": quantity("0"),
                    },
                    {
                        "kind": "radius",
                        "constraintId": "radius",
                        "references": [ref("profile")],
                        "value": quantity("0.01"),
                    },
                ],
            },
            write_names=("Sketch",),
        ),
        Operation(
            kind="create_pad",
            target_body="Body",
            arguments={
                "nameHint": "Pad",
                "label": "圆柱凸台",
                "sketch": "Sketch",
                "length": quantity("0.02"),
                "reversed": False,
                "midplane": False,
            },
            write_names=("Pad",),
        ),
    )


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="semacad-edit-sketch-") as directory:
        root = Path(directory)
        document_id = "edit-sketch-native-id"
        doc = App.newDocument("EditSketchFixture")
        snapshot = build_snapshot(doc, document_instance_id=document_id, base_revision=0)
        create_manifest = compile_manifest(
            snapshot,
            CandidatePlan(
                task_id="create-edit-fixture",
                summary="创建可编辑圆柱",
                proposed_operations=circle_pad_operations(),
            ),
        )
        adapter = FreeCADDocumentAdapter(
            doc,
            document_instance_id=document_id,
            base_revision=0,
            checkpoint_root=root / "checkpoints",
        )
        adapter.begin_transaction("Create editable circle")
        adapter.apply_manifest(create_manifest)
        report = adapter.validate_result(create_manifest)
        assert report.valid, report.diagnostics
        adapter.commit_transaction()
        base_path = root / "editable.FCStd"
        doc.saveAs(str(base_path))
        App.closeDocument(doc.Name)

        doc = App.openDocument(str(base_path))
        snapshot = build_snapshot(doc, document_instance_id=document_id, base_revision=0)
        sketch_object = next(item for item in snapshot.objects if item.name == "Sketch")
        geometry_id = sketch_object.properties["Geometry"][0]["geometryId"]
        assert geometry_id == "GeometryId:1", geometry_id
        constraint_names = {
            item["constraintId"] for item in sketch_object.properties["Constraints"]
        }
        assert {"centerX", "centerY", "radius"}.issubset(constraint_names)

        edit_operation = Operation(
            kind="edit_sketch",
            target_body="Body",
            arguments={
                "sketch": "Sketch",
                "constraintEdits": [{
                    "operation": "replace",
                    "constraintId": "radius",
                    "constraint": {
                        "kind": "radius",
                        "constraintId": "radius",
                        "references": [ref(geometry_id)],
                        "value": quantity("0.015"),
                    },
                }],
            },
            write_names=("Sketch",),
        )
        edit_manifest = compile_manifest(
            snapshot,
            CandidatePlan(
                task_id="edit-native-radius",
                summary="将圆半径改为 15 mm",
                proposed_operations=(edit_operation,),
            ),
        )
        release_worker = os.environ.get("SEMACAD_SHADOW_EXECUTABLE")
        release_module_root = os.environ.get("SEMACAD_SHADOW_MODULE_ROOT")
        worker = ShadowWorkerRunner(
            executable=(
                Path(release_worker)
                if release_worker
                else Path(App.getHomePath()) / "bin" / "freecadcmd"
            ),
            module_root=(
                Path(release_module_root) if release_module_root else REPO_ROOT / "src"
            ),
            require_release_helper=bool(release_worker),
            timeout_seconds=30,
        )
        preview = worker.simulate(base_path, edit_manifest, root / "shadow")
        assert preview.preview_artifact and Path(preview.preview_artifact).is_file()

        adapter = FreeCADDocumentAdapter(
            doc,
            document_instance_id=document_id,
            base_revision=0,
            checkpoint_root=root / "formal-checkpoints",
        )
        adapter.begin_transaction("Edit native radius")
        adapter.apply_manifest(edit_manifest)
        formal_report = adapter.validate_result(edit_manifest)
        assert formal_report.valid, formal_report.diagnostics
        assert formal_report.result_fingerprint == preview.preview_result_fingerprint
        adapter.commit_transaction()
        assert doc.getObject("Sketch").FullyConstrained
        assert abs(doc.getObject("Sketch").Constraints[-1].Value - 15.0) < 1e-9
        result_path = root / "edited.FCStd"
        doc.saveCopy(str(result_path))
        App.closeDocument(doc.Name)

        reopened = App.openDocument(str(result_path))
        assert reopened.getObject("Sketch").FullyConstrained
        assert reopened.getObject("Sketch").Constraints[-1].Name == "radius"
        assert int(reopened.getObject("Sketch").getGeometryId(0)) == 1
        reopened.recompute()
        assert all(str(state) == "Up-to-date" for obj in reopened.Objects for state in obj.State)
        assert len(reopened.getObject("Pad").Shape.Solids) == 1
        App.closeDocument(reopened.Name)
        print("SEMACAD_EDIT_SKETCH_OK")


try:
    main()
except Exception:
    traceback.print_exc()
    print("SEMACAD_EDIT_SKETCH_FAILED")
    raise
