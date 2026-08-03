from __future__ import annotations

import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
import traceback

import FreeCAD as App


REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from semacad_core.operations import compile_manifest
from semacad_core.canonical import normalize_quantity
from semacad_core.protocol import CandidatePlan, Operation
from semacad_freecad.adapter import FreeCADDocumentAdapter
from semacad_freecad.snapshot import build_snapshot
from semacad_freecad.worker_runner import ShadowWorkerRunner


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
    for run in range(runs):
        started = time.monotonic()
        preview = runner.simulate(base_path, manifest, case_root / f"run-{run + 1}")
        durations.append(time.monotonic() - started)
        fingerprints.append(preview.preview_result_fingerprint)
        assert preview.preview_artifact and Path(preview.preview_artifact).is_file()
    assert len(set(fingerprints)) == 1, "repeated Shadow runs produced different fingerprints"
    return durations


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
        return replay_three_times(runner, base_path, manifest, root / case_id, runs)
    finally:
        App.closeDocument(doc.Name)


def existing_part_case(case_id, new_length, root, runner, runs):
    doc = App.newDocument(f"Benchmark{case_id.replace('-', '')}")
    try:
        document_id = f"benchmark-{case_id}"
        snapshot = build_snapshot(doc, document_instance_id=document_id, base_revision=0)
        create_manifest = compile_manifest(
            snapshot,
            CandidatePlan(
                task_id=f"{case_id}-fixture",
                summary="生成既有 FCStd 基态",
                proposed_operations=rectangle_pad_operations("0.04", "0.02", "0.01"),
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
        modify_manifest = compile_manifest(
            snapshot,
            CandidatePlan(
                task_id=case_id,
                summary="修改既有 FCStd 的 Pad 高度",
                proposed_operations=(Operation(
                    kind="set_parameter",
                    target_body="Body",
                    arguments={
                        "object": "Pad",
                        "property": "Length",
                        "value": quantity(new_length),
                    },
                    write_names=("Pad",),
                ),),
            ),
        )
        base_path = root / case_id / "base.FCStd"
        doc.saveCopy(str(base_path))
        return replay_three_times(runner, base_path, modify_manifest, root / case_id, runs)
    finally:
        App.closeDocument(doc.Name)


def percentile(values, percent):
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * percent)))
    return ordered[index]


def main() -> None:
    runs = int(os.environ.get("SEMACAD_BENCHMARK_RUNS", "3"))
    if runs < 1:
        raise ValueError("SEMACAD_BENCHMARK_RUNS must be positive")
    runner = worker()
    all_durations = []
    results = []
    with tempfile.TemporaryDirectory(prefix="semacad-positive-benchmark-") as directory:
        root = Path(directory)
        rectangle_cases = [
            ("smoke-new-01", "0.04", "0.02", "0.01"),
            ("smoke-new-02", "0.06", "0.03", "0.012"),
            ("smoke-new-03", "0.025", "0.025", "0.008"),
            ("smoke-new-04", "0.08", "0.015", "0.006"),
            ("smoke-new-05", "0.05", "0.04", "0.02"),
            ("smoke-new-06", "0.03", "0.018", "0.014"),
        ]
        circle_cases = [
            ("smoke-new-07", "0.01", "0.02"),
            ("smoke-new-08", "0.015", "0.008"),
            ("smoke-new-09", "0.022", "0.012"),
            ("smoke-new-10", "0.0075", "0.03"),
        ]
        for case_id, width, height, length in rectangle_cases:
            durations = new_part_case(case_id, rectangle_pad_operations(width, height, length), root, runner, runs)
            all_durations.extend(durations)
            results.append({"id": case_id, "runs": runs, "status": "passed"})
        for case_id, radius, length in circle_cases:
            durations = new_part_case(case_id, circle_pad_operations(radius, length), root, runner, runs)
            all_durations.extend(durations)
            results.append({"id": case_id, "runs": runs, "status": "passed"})
        for index in range(1, 21):
            case_id = f"smoke-existing-{index:02d}"
            new_length = f"0.{10 + index:03d}"
            durations = existing_part_case(case_id, new_length, root, runner, runs)
            all_durations.extend(durations)
            results.append({"id": case_id, "runs": runs, "status": "passed"})
    summary = {
        "caseCount": len(results),
        "coldProcessP50Seconds": round(statistics.median(all_durations), 4),
        "coldProcessP95Seconds": round(percentile(all_durations, 0.95), 4),
        "results": results,
        "runCount": len(all_durations),
        "schemaVersion": "semacad.benchmark-result.v1",
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    assert len(results) == 30
    assert len(all_durations) == 30 * runs
    print("SEMACAD_BENCHMARK_POSITIVE_OK")


try:
    main()
except Exception:
    traceback.print_exc()
    print("SEMACAD_BENCHMARK_POSITIVE_FAILED")
    raise
