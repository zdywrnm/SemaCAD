from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import difflib
import os
from pathlib import Path
import statistics
import tempfile
import time
import traceback

import FreeCAD as App


REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "tests" / "freecad"))

from semacad_core.operations import build_base_state, compile_manifest
from semacad_core.canonical import normalize_quantity
from semacad_core.protocol import CandidatePlan, Operation
from semacad_freecad.adapter import FreeCADDocumentAdapter
from semacad_freecad.snapshot import build_snapshot
from semacad_freecad.worker_runner import ShadowWorkerRunner

os.environ["SEMACAD_IMPORT_FIXTURE_LIBRARY"] = "1"
from test_l2_capabilities import (
    base_pad,
    chamfer_case,
    circle_sketch,
    datum_plane_case,
    fillet_case,
    hole_pattern_case,
    linear_pattern_case,
    mirror_case,
    object_ref,
    pocket_case,
    rectangle_sketch,
    revolve_case,
)
os.environ.pop("SEMACAD_IMPORT_FIXTURE_LIBRARY", None)


def quantity(value: str, dimension: str = "length") -> dict[str, str]:
    return normalize_quantity(value, dimension)


def point(x: str, y: str) -> dict[str, dict[str, str]]:
    return {"x": quantity(x), "y": quantity(y)}


def geometry_ref(geometry_id: str, position: str = "whole") -> dict[str, str]:
    return {"geometryId": geometry_id, "position": position}


def constraint(kind, constraint_id, references, value=None):
    result = {"kind": kind, "constraintId": constraint_id, "references": references}
    if value is not None:
        result["value"] = value
    return result


def rectangle_pad_operations(width: str, height: str, length: str) -> tuple[Operation, ...]:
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
                "label": "全约束矩形",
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
                    "kind": "rectangle",
                    "geometryId": "profile",
                    "origin": point("0", "0"),
                    "width": quantity(width),
                    "height": quantity(height),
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
                    constraint("horizontal", "h0", [geometry_ref("profile.edge0")]),
                    constraint("vertical", "v1", [geometry_ref("profile.edge1")]),
                    constraint("horizontal", "h2", [geometry_ref("profile.edge2")]),
                    constraint("vertical", "v3", [geometry_ref("profile.edge3")]),
                    constraint("coincidence", "c01", [geometry_ref("profile.edge0", "end"), geometry_ref("profile.edge1", "start")]),
                    constraint("coincidence", "c12", [geometry_ref("profile.edge1", "end"), geometry_ref("profile.edge2", "start")]),
                    constraint("coincidence", "c23", [geometry_ref("profile.edge2", "end"), geometry_ref("profile.edge3", "start")]),
                    constraint("coincidence", "c30", [geometry_ref("profile.edge3", "end"), geometry_ref("profile.edge0", "start")]),
                    constraint("distanceX", "originX", [geometry_ref("profile.edge0", "start")], quantity("0")),
                    constraint("distanceY", "originY", [geometry_ref("profile.edge0", "start")], quantity("0")),
                    constraint("distance", "width", [geometry_ref("profile.edge0")], quantity(width)),
                    constraint("distance", "height", [geometry_ref("profile.edge1")], quantity(height)),
                ],
            },
            write_names=("Sketch",),
        ),
        Operation(
            kind="create_pad",
            target_body="Body",
            arguments={
                "nameHint": "Pad",
                "label": "凸台",
                "sketch": "Sketch",
                "length": quantity(length),
                "reversed": False,
                "midplane": False,
            },
            write_names=("Pad",),
        ),
    )


def circle_pad_operations(radius: str, length: str) -> tuple[Operation, ...]:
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
                "label": "全约束圆",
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
                    "radius": quantity(radius),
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
                    constraint("distanceX", "centerX", [geometry_ref("profile", "center")], quantity("0")),
                    constraint("distanceY", "centerY", [geometry_ref("profile", "center")], quantity("0")),
                    constraint("radius", "radius", [geometry_ref("profile")], quantity(radius)),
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
                "length": quantity(length),
                "reversed": False,
                "midplane": False,
            },
            write_names=("Pad",),
        ),
    )


def worker() -> ShadowWorkerRunner:
    if os.environ.get("SEMACAD_BENCHMARK_INLINE_SHADOW") == "1":
        from semacad_freecad.shadow import simulate

        class InlineRunner:
            @staticmethod
            def simulate(base_path, manifest, output_root):
                return simulate(base_path, manifest, output_root)

        return InlineRunner()
    release_worker = os.environ.get("SEMACAD_SHADOW_EXECUTABLE")
    release_module_root = os.environ.get("SEMACAD_SHADOW_MODULE_ROOT")
    return ShadowWorkerRunner(
        executable=(Path(release_worker) if release_worker else Path(App.getHomePath()) / "bin" / "freecadcmd"),
        module_root=(Path(release_module_root) if release_module_root else REPO_ROOT / "src"),
        require_release_helper=bool(release_worker),
        timeout_seconds=30,
    )


def replay_three_times(runner, base_path, manifest, case_root, runs):
    fingerprints = []
    durations = []
    last_preview_path = None
    for run in range(runs):
        started = time.monotonic()
        preview = runner.simulate(base_path, manifest, case_root / f"run-{run + 1}")
        durations.append(time.monotonic() - started)
        fingerprints.append(preview.preview_result_fingerprint)
        assert preview.preview_artifact and Path(preview.preview_artifact).is_file()
        last_preview_path = Path(preview.preview_artifact)
    assert len(set(fingerprints)) == 1, "repeated Shadow runs produced different fingerprints"
    assert last_preview_path is not None
    return durations, fingerprints[0], last_preview_path


def validate_stock_result(result_path: Path) -> None:
    reopened = App.openDocument(str(result_path))
    try:
        reopened.recompute()
        body = reopened.getObject("Body")
        assert body is not None and body.Tip is not None
        assert body.Tip in body.Group
        assert body.Tip.Shape.isValid()
        assert len(body.Tip.Shape.Solids) == 1
        assert all(not obj.TypeId.startswith("Sema") for obj in reopened.Objects)
    finally:
        App.closeDocument(reopened.Name)


def apply_formally(
    adapter,
    manifest,
    expected_fingerprint: str,
    preview_path: Path,
    result_path: Path,
) -> None:
    adapter.begin_transaction(manifest.operation_id)
    adapter.apply_manifest(manifest)
    report = adapter.validate_result(manifest)
    assert report.valid, report.diagnostics
    if report.result_fingerprint != expected_fingerprint:
        preview_doc = App.openDocument(str(preview_path))
        try:
            preview_adapter = FreeCADDocumentAdapter(
                preview_doc,
                document_instance_id=manifest.document_instance_id,
                base_revision=manifest.base_revision,
                checkpoint_root=preview_path.parent / "fingerprint-diagnostics",
            )
            expected_state = preview_adapter._result_state(
                manifest.operations[0].target_body
            )
            actual_state = adapter._result_state(manifest.operations[0].target_body)
            before = json.dumps(
                expected_state, ensure_ascii=False, indent=2, sort_keys=True
            ).splitlines()
            after = json.dumps(
                actual_state, ensure_ascii=False, indent=2, sort_keys=True
            ).splitlines()
            difference = "\n".join(
                difflib.unified_diff(before, after, fromfile="shadow", tofile="formal")
            )
        finally:
            App.closeDocument(preview_doc.Name)
        raise AssertionError(
            "formal result fingerprint differs from Shadow:\n" + difference
        )
    adapter.commit_transaction()
    result_path.parent.mkdir(parents=True, exist_ok=True)
    adapter.doc.saveCopy(str(result_path))


def assert_saved_base_matches(snapshot, manifest, base_path: Path) -> None:
    saved = App.openDocument(str(base_path))
    try:
        reopened = build_snapshot(
            saved,
            document_instance_id=manifest.document_instance_id,
            base_revision=manifest.base_revision,
        )
        expected = build_base_state(snapshot, manifest.operations, manifest.read_set)
        actual = build_base_state(reopened, manifest.operations, manifest.read_set)
        if expected != actual:
            before = json.dumps(expected, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
            after = json.dumps(actual, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
            difference = "\n".join(
                difflib.unified_diff(before, after, fromfile="live", tofile="saveCopy")
            )
            raise AssertionError(f"saveCopy canonical base mismatch:\n{difference}")
    finally:
        App.closeDocument(saved.Name)


def new_part_case(case_id, operations, root, runner, runs):
    doc = App.newDocument(f"Benchmark{case_id.replace('-', '')}")
    try:
        document_id = f"benchmark-{case_id}"
        snapshot = build_snapshot(doc, document_instance_id=document_id, base_revision=0)
        manifest = compile_manifest(
            snapshot,
            CandidatePlan(task_id=case_id, summary="新建参数化零件", proposed_operations=operations),
        )
        base_path = root / case_id / "base.FCStd"
        base_path.parent.mkdir(parents=True)
        doc.saveCopy(str(base_path))
        durations, fingerprint, preview_path = replay_three_times(
            runner, base_path, manifest, root / case_id, runs
        )
        adapter = FreeCADDocumentAdapter(
            doc,
            document_instance_id=document_id,
            base_revision=0,
            checkpoint_root=root / case_id / "formal-checkpoints",
        )
        result_path = root / case_id / "result.FCStd"
        apply_formally(adapter, manifest, fingerprint, preview_path, result_path)
    finally:
        App.closeDocument(doc.Name)
    validate_stock_result(result_path)
    return durations


def existing_part_case(case_id, fixture_operations, modify_operations, root, runner, runs):
    doc = App.newDocument(f"Benchmark{case_id.replace('-', '')}")
    try:
        document_id = f"benchmark-{case_id}"
        snapshot = build_snapshot(doc, document_instance_id=document_id, base_revision=0)
        create_manifest = compile_manifest(
            snapshot,
            CandidatePlan(
                task_id=f"{case_id}-fixture",
                summary="生成既有 FCStd 基态",
                proposed_operations=fixture_operations,
            ),
        )
        adapter = FreeCADDocumentAdapter(
            doc,
            document_instance_id=document_id,
            base_revision=0,
            checkpoint_root=root / case_id / "fixture-checkpoints",
        )
        adapter.begin_transaction("Create benchmark fixture")
        adapter.apply_manifest(create_manifest)
        report = adapter.validate_result(create_manifest)
        assert report.valid, report.diagnostics
        adapter.commit_transaction()
        adapter.mark_dirty()
        snapshot = adapter.snapshot()
        operations = modify_operations(snapshot) if callable(modify_operations) else modify_operations
        modify_manifest = compile_manifest(
            snapshot,
            CandidatePlan(
                task_id=case_id,
                summary="修改既有 FCStd 参数化零件",
                proposed_operations=tuple(operations),
            ),
        )
        base_path = root / case_id / "base.FCStd"
        doc.saveCopy(str(base_path))
        assert_saved_base_matches(snapshot, modify_manifest, base_path)
        durations, fingerprint, preview_path = replay_three_times(
            runner, base_path, modify_manifest, root / case_id, runs
        )
        result_path = root / case_id / "result.FCStd"
        apply_formally(
            adapter,
            modify_manifest,
            fingerprint,
            preview_path,
            result_path,
        )
    finally:
        App.closeDocument(doc.Name)
    validate_stock_result(result_path)
    return durations


def percentile(values, percent):
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * percent)))
    return ordered[index]


def set_parameter(object_name: str, property_name: str, value) -> Operation:
    return Operation(
        kind="set_parameter",
        target_body="Body",
        arguments={"object": object_name, "property": property_name, "value": value},
        write_names=(object_name,),
    )


def edit_constraint(sketch: str, constraint_id: str, geometry_id: str, value) -> Operation:
    return Operation(
        kind="edit_sketch",
        target_body="Body",
        arguments={
            "sketch": sketch,
            "constraintEdits": [{
                "operation": "replace",
                "constraintId": constraint_id,
                "constraint": {
                    "kind": "distance" if constraint_id.endswith("Width") else "radius",
                    "constraintId": constraint_id,
                    "references": [geometry_ref(geometry_id)],
                    "value": value,
                },
            }],
        },
        write_names=(sketch,),
    )


def dimensioned_hole_case(document_id: str) -> tuple[Operation, ...]:
    support = object_ref(document_id, "Pad", "Face6")
    return (
        *base_pad(document_id),
        *circle_sketch(
            sketch="HoleSketch",
            support=support,
            center_x="0",
            center_y="0",
            radius="0.003",
            prefix="Hole",
        ),
        Operation(
            kind="create_hole",
            target_body="Body",
            arguments={
                "nameHint": "Hole",
                "label": "定深孔",
                "sketch": "HoleSketch",
                "diameter": quantity("0.006"),
                "depth": quantity("0.007"),
                "cutType": "Dimension",
            },
            write_names=("Hole",),
        ),
    )


def flange_hole_pattern_case(document_id: str) -> tuple[Operation, ...]:
    return (
        *circle_pad_operations("0.04", "0.01"),
        *circle_sketch(
            sketch="BoltSketch",
            support=object_ref(document_id, "Pad", "Face3"),
            center_x="0.025",
            center_y="0",
            radius="0.003",
            prefix="Bolt",
        ),
        Operation(
            kind="create_hole",
            target_body="Body",
            arguments={
                "nameHint": "Hole",
                "label": "法兰螺栓孔",
                "sketch": "BoltSketch",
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
                "label": "法兰孔阵列",
                "features": ["Hole"],
                "axis": "Z_Axis",
                "occurrences": 6,
                "angle": quantity("6.283185307179586", "angle"),
            },
            write_names=("PolarPattern",),
        ),
    )


def fin_pattern_case(document_id: str) -> tuple[Operation, ...]:
    return (
        *base_pad(document_id, width="0.08", height="0.04"),
        *rectangle_sketch(
            sketch="FinSketch",
            support=object_ref(document_id, "Pad", "Face6"),
            width="0.01",
            height="0.03",
            origin_x="-0.03",
            origin_y="-0.015",
            prefix="Fin",
        ),
        Operation(
            kind="create_pad",
            target_body="Body",
            arguments={
                "nameHint": "Fin",
                "label": "散热鳍片",
                "sketch": "FinSketch",
                "length": quantity("0.008"),
                "reversed": False,
                "midplane": False,
            },
            write_names=("Fin",),
        ),
        Operation(
            kind="create_linear_pattern",
            target_body="Body",
            arguments={
                "nameHint": "LinearPattern",
                "label": "鳍片阵列",
                "features": ["Fin"],
                "direction": "X_Axis",
                "occurrences": 3,
                "spacing": quantity("0.03"),
            },
            write_names=("LinearPattern",),
        ),
    )


def tail_after_base(operations: tuple[Operation, ...], document_id: str, **base_kwargs) -> tuple[Operation, ...]:
    return operations[len(base_pad(document_id, **base_kwargs)):]


def new_cases() -> tuple[tuple[str, tuple[Operation, ...]], ...]:
    return (
        ("new-01", rectangle_pad_operations("0.04", "0.02", "0.01")),
        ("new-02", circle_pad_operations("0.015", "0.02")),
        ("new-03", pocket_case("benchmark-new-03")),
        ("new-04", flange_hole_pattern_case("benchmark-new-04")),
        ("new-05", revolve_case()),
        ("new-06", datum_plane_case("benchmark-new-06")),
        ("new-07", mirror_case("benchmark-new-07")),
        ("new-08", fin_pattern_case("benchmark-new-08")),
        ("new-09", chamfer_case("benchmark-new-09")),
        ("new-10", fillet_case("benchmark-new-10")),
    )


def existing_cases() -> tuple[tuple[str, tuple[Operation, ...], tuple[Operation, ...]], ...]:
    cases: list[tuple[str, tuple[Operation, ...], tuple[Operation, ...]]] = []

    def add(case_id: str, fixture: tuple[Operation, ...], *operations: Operation) -> None:
        cases.append((case_id, fixture, tuple(operations)))

    add("existing-01", base_pad("benchmark-existing-01"), set_parameter("Pad", "Length", quantity("0.018")))
    add("existing-02", pocket_case("benchmark-existing-02"), set_parameter("Pocket", "Length", quantity("0.007")))
    add("existing-03", dimensioned_hole_case("benchmark-existing-03"), set_parameter("Hole", "Diameter", quantity("0.008")))
    add("existing-04", dimensioned_hole_case("benchmark-existing-04"), set_parameter("Hole", "Depth", quantity("0.009")))
    add("existing-05", fillet_case("benchmark-existing-05"), set_parameter("Fillet", "Radius", quantity("0.003")))
    add("existing-06", chamfer_case("benchmark-existing-06"), set_parameter("Chamfer", "Size", quantity("0.003")))
    add("existing-07", linear_pattern_case("benchmark-existing-07"), set_parameter("LinearPattern", "Occurrences", 4))
    add("existing-08", linear_pattern_case("benchmark-existing-08"), set_parameter("LinearPattern", "Length", quantity("0.06")))
    add("existing-09", hole_pattern_case("benchmark-existing-09"), set_parameter("PolarPattern", "Occurrences", 6))
    add("existing-10", revolve_case(), set_parameter("Revolution", "Angle", quantity("3.141592653589793", "angle")))
    add("existing-11", base_pad("benchmark-existing-11"), set_parameter("Pad", "Reversed", True))

    document_id = "benchmark-existing-12"
    add(
        "existing-12",
        base_pad(document_id),
        *tail_after_base(pocket_case(document_id), document_id),
    )
    document_id = "benchmark-existing-13"
    add(
        "existing-13",
        base_pad(document_id, width="0.08", height="0.08"),
        *tail_after_base(hole_pattern_case(document_id), document_id, width="0.08", height="0.08"),
    )
    document_id = "benchmark-existing-14"
    add(
        "existing-14",
        base_pad(document_id),
        *tail_after_base(mirror_case(document_id), document_id),
    )
    add(
        "existing-15",
        base_pad("benchmark-existing-15"),
        Operation(
            kind="set_expression",
            target_body="Body",
            arguments={"object": "Pad", "property": "Length", "expression": "20 mm"},
            write_names=("Pad",),
        ),
    )
    add(
        "existing-16",
        fillet_case("benchmark-existing-16"),
        Operation(
            kind="delete_leaf_feature",
            target_body="Body",
            arguments={"object": "Fillet"},
            write_names=("Fillet",),
        ),
    )
    document_id = "benchmark-existing-17"
    add(
        "existing-17",
        base_pad(document_id),
        *tail_after_base(datum_plane_case(document_id), document_id),
    )
    add(
        "existing-18",
        base_pad("benchmark-existing-18"),
        edit_constraint("BaseSketch", "BaseWidth", "GeometryId:1", quantity("0.07")),
    )
    add(
        "existing-19",
        circle_pad_operations("0.015", "0.02"),
        edit_constraint("Sketch", "radius", "GeometryId:1", quantity("0.018")),
    )
    add(
        "existing-20",
        base_pad("benchmark-existing-20"),
        set_parameter("Pad", "Label", "改名后的基础凸台"),
        set_parameter("Pad", "Length", quantity("0.016")),
    )
    return tuple(cases)


def main() -> None:
    runs = int(os.environ.get("SEMACAD_BENCHMARK_RUNS", "3"))
    selected_case = os.environ.get("SEMACAD_BENCHMARK_CASE")
    if runs < 1:
        raise ValueError("SEMACAD_BENCHMARK_RUNS must be positive")
    runner = worker()
    all_durations = []
    results = []
    with tempfile.TemporaryDirectory(prefix="semacad-positive-benchmark-") as directory:
        root = Path(directory)
        for case_id, operations in new_cases():
            if selected_case and case_id != selected_case:
                continue
            print(f"BENCHMARK_CASE_START={case_id}", flush=True)
            durations = new_part_case(case_id, operations, root, runner, runs)
            all_durations.extend(durations)
            results.append({"id": case_id, "runs": runs, "status": "passed"})
            print(f"BENCHMARK_CASE_OK={case_id}", flush=True)
        for case_id, fixture_operations, modify_operations in existing_cases():
            if selected_case and case_id != selected_case:
                continue
            print(f"BENCHMARK_CASE_START={case_id}", flush=True)
            durations = existing_part_case(
                case_id,
                fixture_operations,
                modify_operations,
                root,
                runner,
                runs,
            )
            all_durations.extend(durations)
            results.append({"id": case_id, "runs": runs, "status": "passed"})
            print(f"BENCHMARK_CASE_OK={case_id}", flush=True)
    summary = {
        "caseCount": len(results),
        "coldProcessP50Seconds": round(statistics.median(all_durations), 4),
        "coldProcessP95Seconds": round(percentile(all_durations, 0.95), 4),
        "results": results,
        "runCount": len(all_durations),
        "schemaVersion": "semacad.benchmark-result.v1",
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    expected_cases = 1 if selected_case else 30
    assert len(results) == expected_cases
    assert len(all_durations) == expected_cases * runs
    print("SEMACAD_BENCHMARK_POSITIVE_OK")


if os.environ.get("SEMACAD_IMPORT_BENCHMARK_LIBRARY") != "1":
    try:
        main()
    except Exception:
        traceback.print_exc()
        print("SEMACAD_BENCHMARK_POSITIVE_FAILED")
        raise
