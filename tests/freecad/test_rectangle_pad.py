from __future__ import annotations

import sys

sys.dont_write_bytecode = True

from dataclasses import replace
import json
import tempfile
import os
import traceback
from pathlib import Path

import FreeCAD as App

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from semacad_core.operations import compile_manifest
from semacad_core.approval import ApprovalService
from semacad_core.canonical import canonical_bytes
from semacad_core.commit import SafeCommitCoordinator
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.protocol import CandidatePlan, Operation
from semacad_core.store import CompanionStore, preflight_store
from semacad_freecad.adapter import FreeCADDocumentAdapter
from semacad_freecad.apply import OperationExecutor
from semacad_freecad import shadow as shadow_module
from semacad_freecad.snapshot import build_snapshot
from semacad_freecad.worker_runner import ShadowWorkerRunner


def quantity(value: str, dimension: str = "length") -> dict[str, str]:
    return {"dimension": dimension, "siValue": value}


def point(x: str, y: str) -> dict[str, dict[str, str]]:
    return {"x": quantity(x), "y": quantity(y)}


def constraint(kind, constraint_id, references, value=None):
    result = {"kind": kind, "constraintId": constraint_id, "references": references}
    if value is not None:
        result["value"] = value
    return result


def ref(geometry_id, position="whole"):
    return {"geometryId": geometry_id, "position": position}


def assert_unexpected_cad_error_is_safe(base_path, manifest, output_root) -> None:
    original = OperationExecutor.apply_manifest

    def fail_with_private_detail(self, candidate):
        raise RuntimeError("sensitive local failure at /private/tmp/semacad-secret")

    OperationExecutor.apply_manifest = fail_with_private_detail
    try:
        try:
            shadow_module.simulate(base_path, manifest, output_root)
        except SemaError as error:
            assert error.code == ErrorCode.VALIDATION_FAILED, error
            assert error.message == "Shadow CAD evaluation rejected the manifest"
            assert error.details == {
                "stage": "apply_manifest",
                "exceptionType": "RuntimeError",
            }
            assert "/private/" not in str(error)
        else:
            raise AssertionError("unexpected CAD error escaped Shadow classification")
    finally:
        OperationExecutor.apply_manifest = original


def assert_unexpected_worker_io_error_is_safe(base_path, manifest, output_root) -> None:
    output_root.mkdir(parents=True, exist_ok=True)
    request_path = output_root / "request.json"
    preview_path = output_root / "preview.FCStd"
    response_path = output_root / "response.json"
    request_path.write_bytes(canonical_bytes({
        "schemaVersion": "semacad.shadow.v1",
        "requestId": "safe-worker-io-error",
        "manifest": manifest.to_dict(),
    }))
    original = shadow_module._copy_path_to_fd

    def fail_with_private_detail(source, destination_fd):
        raise RuntimeError("sensitive local failure at /private/tmp/semacad-secret")

    shadow_module._copy_path_to_fd = fail_with_private_detail
    descriptors = []
    try:
        descriptors = [
            os.open(request_path, os.O_RDONLY),
            os.open(base_path, os.O_RDONLY),
            os.open(preview_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
            os.open(response_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
        ]
        assert shadow_module.run_fd_request(*descriptors) == 2
    finally:
        for descriptor in descriptors:
            os.close(descriptor)
        shadow_module._copy_path_to_fd = original
    response = json.loads(response_path.read_text(encoding="utf-8"))
    assert response["ok"] is False
    assert response["error"] == {
        "code": ErrorCode.TRANSACTION_FAILED.value,
        "message": "Shadow transaction failed",
        "details": {
            "stage": "copy_preview",
            "exceptionType": "RuntimeError",
        },
    }
    assert "WORKER_CRASHED" not in response_path.read_text(encoding="utf-8")
    assert "/private/" not in response_path.read_text(encoding="utf-8")


def main() -> None:
    temp = tempfile.TemporaryDirectory()
    root = Path(temp.name)
    document_id = "freecad-integration-rectangle-pad"
    doc = App.newDocument("SemaIntegration")
    snapshot = build_snapshot(doc, document_instance_id=document_id, base_revision=0)
    operations = (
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
                "label": "底座草图",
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
                "geometry": [
                    {
                        "kind": "rectangle",
                        "geometryId": "base",
                        "origin": point("0", "0"),
                        "width": quantity("0.04"),
                        "height": quantity("0.02"),
                    }
                ],
            },
            write_names=("Sketch",),
        ),
        Operation(
            kind="add_sketch_constraints",
            target_body="Body",
            arguments={
                "sketch": "Sketch",
                "constraints": [
                    constraint("horizontal", "h0", [ref("base.edge0")]),
                    constraint("vertical", "v1", [ref("base.edge1")]),
                    constraint("horizontal", "h2", [ref("base.edge2")]),
                    constraint("vertical", "v3", [ref("base.edge3")]),
                    constraint("coincidence", "c01", [ref("base.edge0", "end"), ref("base.edge1", "start")]),
                    constraint("coincidence", "c12", [ref("base.edge1", "end"), ref("base.edge2", "start")]),
                    constraint("coincidence", "c23", [ref("base.edge2", "end"), ref("base.edge3", "start")]),
                    constraint("coincidence", "c30", [ref("base.edge3", "end"), ref("base.edge0", "start")]),
                    constraint("distanceX", "originX", [ref("base.edge0", "start")], quantity("0")),
                    constraint("distanceY", "originY", [ref("base.edge0", "start")], quantity("0")),
                    constraint("distance", "width", [ref("base.edge0")], quantity("0.04")),
                    constraint("distance", "height", [ref("base.edge1")], quantity("0.02")),
                ],
            },
            write_names=("Sketch",),
        ),
        Operation(
            kind="create_pad",
            target_body="Body",
            arguments={
                "nameHint": "Pad",
                "label": "底座凸台",
                "sketch": "Sketch",
                "length": quantity("0.01"),
                "reversed": False,
                "midplane": False,
            },
            write_names=("Pad",),
        ),
    )
    manifest = compile_manifest(
        snapshot,
        CandidatePlan(task_id="rectangle-pad", summary="创建全约束矩形底座", proposed_operations=operations),
    )
    adapter = FreeCADDocumentAdapter(
        doc,
        document_instance_id=document_id,
        base_revision=0,
        checkpoint_root=root / "formal-checkpoints",
    )
    assert adapter.base_fingerprint(manifest) == manifest.base_fingerprint
    base_path = root / "base.FCStd"
    doc.saveCopy(str(base_path))
    assert base_path.is_file()
    assert_unexpected_cad_error_is_safe(
        base_path,
        manifest,
        root / "shadow-safe-error-classification",
    )
    assert_unexpected_worker_io_error_is_safe(
        base_path,
        manifest,
        root / "worker-io-safe-error-classification",
    )

    release_worker = os.environ.get("SEMACAD_SHADOW_EXECUTABLE")
    release_module_root = os.environ.get("SEMACAD_SHADOW_MODULE_ROOT")
    worker = ShadowWorkerRunner(
        executable=(
            Path(release_worker)
            if release_worker
            else Path(App.getHomePath()) / "bin" / "freecadcmd"
        ),
        module_root=(Path(release_module_root) if release_module_root else REPO_ROOT / "src"),
        require_release_helper=bool(release_worker),
        timeout_seconds=30,
    )
    preview = worker.simulate(base_path, manifest, root / "shadow")
    assert preview.preview_result_fingerprint
    assert any(item["name"] == "Pad" for item in preview.feature_diff)

    store_root = root / "companion"
    store = CompanionStore(
        store_root,
        preflight=preflight_store(store_root, build_id="dev"),
    )
    approval = ApprovalService(secret=b"x" * 32)
    coordinator = SafeCommitCoordinator(store, approval, adapter)
    token = approval.mint(manifest, preview)
    first = coordinator.commit(manifest, preview, token)
    second = coordinator.commit(manifest, preview, token)
    assert first.status == "committed", first
    assert second.status == "committed", second
    assert first.result_fingerprint == preview.preview_result_fingerprint
    assert len(list((root / "formal-checkpoints" / document_id).glob("*.FCStd"))) == 2

    # Hero workflow: modify an existing native Part Design feature.
    modify_snapshot = adapter.snapshot()
    modify_manifest = compile_manifest(
        modify_snapshot,
        CandidatePlan(
            task_id="modify-existing-pad",
            summary="将既有凸台高度改为 20 mm",
            proposed_operations=(
                Operation(
                    kind="set_parameter",
                    target_body="Body",
                    arguments={
                        "object": "Pad",
                        "property": "Length",
                        "value": quantity("0.02"),
                    },
                    write_names=("Pad",),
                ),
            ),
        ),
    )
    modify_base = root / "modify-base.FCStd"
    doc.saveCopy(str(modify_base))
    assert modify_base.is_file()
    modify_preview = worker.simulate(modify_base, modify_manifest, root / "modify-shadow")
    modify_token = approval.mint(modify_manifest, modify_preview)
    modify_result = coordinator.commit(modify_manifest, modify_preview, modify_token)
    assert modify_result.status == "committed", modify_result
    assert abs(doc.getObject("Pad").Length.Value - 20.0) < 1e-9
    assert abs(doc.getObject("Pad").Shape.Volume - 16000.0) < 1e-6

    # A real FreeCAD formal replay whose result fingerprint does not match the
    # approved Shadow result must abort without leaving a half-applied feature.
    rollback_snapshot = adapter.snapshot()
    rollback_manifest = compile_manifest(
        rollback_snapshot,
        CandidatePlan(
            task_id="rollback-on-shadow-mismatch",
            summary="验证正式事务回滚",
            proposed_operations=(Operation(
                kind="set_parameter",
                target_body="Body",
                arguments={
                    "object": "Pad",
                    "property": "Length",
                    "value": quantity("0.025"),
                },
                write_names=("Pad",),
            ),),
        ),
    )
    rollback_base = root / "rollback-base.FCStd"
    doc.saveCopy(str(rollback_base))
    rollback_preview = worker.simulate(
        rollback_base, rollback_manifest, root / "rollback-shadow"
    )
    mismatched_preview = replace(
        rollback_preview,
        preview_result_fingerprint="f" * 64,
    )
    rollback_result = coordinator.commit(
        rollback_manifest,
        mismatched_preview,
        approval.mint(rollback_manifest, mismatched_preview),
    )
    assert rollback_result.status == "blocked"
    assert rollback_result.error["code"] == "SHADOW_MISMATCH"
    assert rollback_result.recovered
    assert rollback_result.pre_checkpoint and Path(rollback_result.pre_checkpoint).is_file()
    assert abs(doc.getObject("Pad").Length.Value - 20.0) < 1e-9
    assert abs(doc.getObject("Pad").Shape.Volume - 16000.0) < 1e-6

    result_path = root / "result.FCStd"
    doc.saveCopy(str(result_path))
    assert result_path.is_file()
    reopened = App.openDocument(str(result_path))
    assert reopened.getObject("Body").TypeId == "PartDesign::Body"
    assert reopened.getObject("Sketch").TypeId == "Sketcher::SketchObject"
    assert reopened.getObject("Sketch").FullyConstrained
    assert reopened.getObject("Pad").TypeId == "PartDesign::Pad"
    assert abs(reopened.getObject("Pad").Length.Value - 20.0) < 1e-9
    assert abs(reopened.getObject("Pad").Shape.Volume - 16000.0) < 1e-6
    print("FREECAD_INTEGRATION_OK")


try:
    main()
except Exception:
    traceback.print_exc()
    print("FREECAD_INTEGRATION_FAILED")
