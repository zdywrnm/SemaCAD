from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import math
import os
from pathlib import Path
import tempfile
import time
import uuid

import FreeCAD as App


REPO_ROOT = Path(__file__).resolve().parents[2]
APP_RESOURCE = Path(os.environ["SEMACAD_APP_RESOURCE"])
MODULE_ROOT = APP_RESOURCE / "Mod" / "SemaCAD"
sys.path.insert(0, str(MODULE_ROOT / "vendor"))
sys.path.insert(0, str(MODULE_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tests" / "freecad"))

from semacad_core.canonical import canonical_hash
from semacad_core.conversation import (
    AppHelpContext,
    ModelingIntent,
    conversation_result_from_dict,
)
from semacad_core.context import DisclosurePolicy, build_provider_context
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.operations import compile_manifest
from semacad_core.plan_revision import build_harness_plan_revision_prompt
from semacad_core.protocol import CandidatePlan, SemaRef
from semacad_freecad.adapter import FreeCADDocumentAdapter
from semacad_freecad.snapshot import build_snapshot
from semacad_freecad.worker_runner import ShadowWorkerRunner
from semacad_ui.runtime_client import AgentRuntimeClient

os.environ["SEMACAD_IMPORT_BENCHMARK_LIBRARY"] = "1"
from test_benchmark_positive import existing_cases, new_cases
os.environ.pop("SEMACAD_IMPORT_BENCHMARK_LIBRARY", None)


BENCHMARK_SPEC = REPO_ROOT / "benchmarks" / "natural_language.v1.json"
STATE_PATH = Path(
    os.environ.get(
        "SEMACAD_DEEPSEEK_BENCHMARK_STATE",
        str(REPO_ROOT / "artifacts" / "deepseek-natural-language-state.json"),
    )
)
EFFORTS = ("low", "high", "max")
SELECTED_CASE = os.environ.get("SEMACAD_DEEPSEEK_BENCHMARK_CASE")
SELECTED_EFFORT = os.environ.get("SEMACAD_DEEPSEEK_BENCHMARK_EFFORT")
RESET = os.environ.get("SEMACAD_DEEPSEEK_BENCHMARK_RESET") == "1"
PREFLIGHT_ONLY = os.environ.get("SEMACAD_DEEPSEEK_BENCHMARK_PREFLIGHT_ONLY") == "1"
MAX_REVISIONS = 3
RELEASE_COMMIT = os.environ["SEMACAD_BENCHMARK_RELEASE_COMMIT"]
RELEASE_BUILD = os.environ["SEMACAD_BENCHMARK_RELEASE_BUILD"]
TURN_CONTEXT = AppHelpContext(
    app_version="0.2.0 Beta 1",
    locale="zh-CN",
    capabilities=(
        "回答 semaCAD 使用问题",
        "讲解 CAD 建模方法",
        "将明确建模请求转入本地计划与 Shadow",
    ),
    safety_rules=(
        "普通聊天不创建建模运行",
        "确认前不得修改当前文档",
    ),
)


def load_spec() -> tuple[dict[str, str], list[str]]:
    raw = json.loads(BENCHMARK_SPEC.read_text(encoding="utf-8"))
    assert raw["schemaVersion"] == "semacad.natural-language-benchmark.v2"
    assert raw["provider"] == "deepseek"
    assert raw["model"] == "deepseek-v4-flash"
    assert raw["requiredReasoningEfforts"] == list(EFFORTS)
    prompts = {item["id"]: item["prompt"] for item in raw["cases"]}
    order = [item["id"] for item in raw["cases"]]
    assert len(prompts) == 30 and len(order) == 30
    return prompts, order


def load_state() -> dict:
    if RESET or not STATE_PATH.is_file():
        return {
            "schemaVersion": "semacad.natural-language-result.v2",
            "model": "deepseek-v4-flash",
            "requiredEfforts": list(EFFORTS),
            "releaseCommit": RELEASE_COMMIT,
            "releaseBuild": RELEASE_BUILD,
            "results": {},
        }
    raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if (
        raw.get("schemaVersion") != "semacad.natural-language-result.v2"
        or raw.get("model") != "deepseek-v4-flash"
        or raw.get("requiredEfforts") != list(EFFORTS)
        or raw.get("releaseCommit") != RELEASE_COMMIT
        or raw.get("releaseBuild") != RELEASE_BUILD
    ):
        raise RuntimeError("natural-language benchmark state is incompatible")
    if not isinstance(raw.get("results"), dict):
        raise RuntimeError("natural-language benchmark results are invalid")
    return raw


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = STATE_PATH.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )
    os.chmod(temporary, 0o600)
    temporary.replace(STATE_PATH)


def operation_references(value) -> list[SemaRef]:
    result: list[SemaRef] = []
    if isinstance(value, dict):
        if value.get("kind") in {"identity", "selector"} and {
            "documentInstanceId",
            "baseRevision",
        }.issubset(value):
            try:
                result.append(SemaRef.from_dict(value))
            except SemaError:
                pass
        for item in value.values():
            result.extend(operation_references(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            result.extend(operation_references(item))
    return result


def disclosed_context(snapshot, task_id: str, expected_operations):
    snapshot_names = {item.name for item in snapshot.objects}
    names = {expected_operations[0].target_body}.intersection(snapshot_names)
    references: list[SemaRef] = []
    for operation in expected_operations:
        references.extend(operation.read_refs)
        references.extend(operation_references(operation.arguments))
        arguments = operation.arguments
        for key in ("object", "sketch", "base"):
            candidate = arguments.get(key)
            if isinstance(candidate, str) and candidate in snapshot_names:
                names.add(candidate)
        for key in ("features",):
            candidates = arguments.get(key, [])
            if isinstance(candidates, list):
                names.update(item for item in candidates if item in snapshot_names)
    bound: list[SemaRef] = []
    seen = set()
    for reference in references:
        if reference.object_name not in snapshot_names:
            continue
        key = json.dumps(reference.to_dict(), sort_keys=True, separators=(",", ":"))
        if key not in seen:
            seen.add(key)
            bound.append(reference)
            if reference.object_name:
                names.add(reference.object_name)
    by_name = {item.name: item for item in snapshot.objects}
    kinds = tuple(dict.fromkeys(item.kind for item in expected_operations))
    capabilities = (
        "L0:inspect_document",
        "L0:inspect_object",
        "L0:inspect_selection",
        "L0:get_diagnostics",
        "L0:get_capabilities",
        "L1:inspect_sketch_constraints",
        *(f"L2:{kind}" for kind in kinds),
    )
    if task_id.startswith("nl-new-01-"):
        capabilities = (*capabilities, "L3:recipe_fully_constrained_rectangle_pad")
    if task_id.startswith("nl-new-02-"):
        capabilities = (*capabilities, "L3:recipe_fully_constrained_circle_pad")
    if task_id.startswith("nl-new-03-"):
        capabilities = (*capabilities, "L3:recipe_base_pad_pocket")
    if task_id.startswith("nl-new-04-"):
        capabilities = (*capabilities, "L3:recipe_circular_flange_hole_pattern")
    if task_id.startswith("nl-new-05-"):
        capabilities = (*capabilities, "L3:recipe_fully_constrained_rectangle_revolve")
    if task_id.startswith("nl-new-06-"):
        capabilities = (*capabilities, "L3:recipe_base_pad_datum_pad")
    if task_id.startswith("nl-new-07-"):
        capabilities = (*capabilities, "L3:recipe_base_pad_through_pocket_mirror")
    if task_id.startswith("nl-new-08-"):
        capabilities = (*capabilities, "L3:recipe_base_pad_fin_linear_pattern")
    if task_id.startswith("nl-new-09-") or task_id.startswith("nl-new-10-"):
        capabilities = (*capabilities, "L3:recipe_base_pad_edge_finish")
    policy = DisclosurePolicy(
        object_names=frozenset(names),
        property_names={
            name: frozenset(by_name[name].properties)
            for name in names
            if name in by_name
        },
        include_expressions=True,
        include_shape_summary=False,
        include_operation_contracts=True,
    )
    return build_provider_context(
        snapshot,
        task_id=task_id,
        bound_refs=tuple(bound),
        capabilities=capabilities,
        policy=policy,
    )


def stable_diagnostic(error: Exception) -> tuple[str, str]:
    if isinstance(error, SemaError):
        code = error.code.value
        message = error.message
    else:
        rendered = str(error)
        prefix, separator, remainder = rendered.partition(":")
        if separator and prefix in {item.value for item in ErrorCode}:
            code = prefix
            message = remainder.strip()
        else:
            code = ErrorCode.VALIDATION_FAILED.value
            message = "The local benchmark Harness rejected the candidate plan."
    if len(message) > 320 or "/" in message or "\\" in message:
        message = "The local benchmark Harness rejected the candidate plan."
    return code, message


def stable_provider_detail(message: str) -> str:
    checks = (
        ("read-only tool round limit", "TOOL_ROUND_LIMIT"),
        ("CandidatePlan revision limit", "CANDIDATE_REVISION_LIMIT"),
        ("L3 recipe revision limit", "RECIPE_REVISION_LIMIT"),
        ("timed out", "REQUEST_TIMEOUT"),
        ("TLS certificate verification failed", "TLS_FAILED"),
        ("DNS lookup failed", "DNS_FAILED"),
        ("connection failed", "CONNECTION_FAILED"),
        ("HTTP ", "HTTP_ERROR"),
        ("response exceeds size limit", "RESPONSE_TOO_LARGE"),
    )
    for fragment, detail in checks:
        if fragment in message:
            return detail
    return "UNCLASSIFIED"


def stable_harness_detail(code: str, message: str) -> str | None:
    if code == ErrorCode.VALIDATION_FAILED.value and message.startswith(
        "candidate operation sequence"
    ):
        return "OPERATION_SEQUENCE_MISMATCH"
    if code == ErrorCode.PERMISSION_DENIED.value:
        if "outside disclosed task context" in message:
            return "UNDISCLOSED_OBJECT_REFERENCE"
        if "undisclosed write targets" in message:
            return "UNDISCLOSED_WRITE_TARGET"
        if "code signature" in message:
            return "SHADOW_SIGNATURE"
        if "App Sandbox" in message:
            return "SHADOW_SANDBOX"
        if "network entitlement" in message:
            return "SHADOW_NETWORK_ENTITLEMENT"
        return "PERMISSION_POLICY"
    return None


def provider_request_with_retry(
    client: AgentRuntimeClient,
    *,
    prompt: str,
    context,
    messages: list[dict],
    reasoning_effort: str,
) -> dict:
    last_error: Exception | None = None
    deadline = time.monotonic() + 300.0
    for retry in range(3):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek request timed out")
        try:
            return client.request(
                "provider.plan",
                {
                    "provider": "deepseek",
                    "prompt": prompt,
                    "context": context.to_dict(),
                    "thinking": True,
                    "reasoningEffort": reasoning_effort,
                },
                timeout_seconds=remaining,
            )
        except Exception as error:
            last_error = error
            code, _ = stable_diagnostic(error)
            if code != ErrorCode.PROVIDER_ERROR.value or retry == 2:
                raise
            delay = min(5 * (2**retry), max(0.0, deadline - time.monotonic()))
            if delay <= 0:
                raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek request timed out") from error
            time.sleep(delay)
    assert last_error is not None
    raise last_error


def turn_request_with_retry(
    client: AgentRuntimeClient,
    *,
    prompt: str,
    reasoning_effort: str,
) -> dict:
    last_error: Exception | None = None
    deadline = time.monotonic() + 300.0
    for retry in range(3):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            return client.request(
                "provider.turn",
                {
                    "provider": "deepseek",
                    "prompt": prompt,
                    "history": [],
                    "appHelpContext": TURN_CONTEXT.to_dict(),
                    "reasoningEffort": reasoning_effort,
                },
                timeout_seconds=remaining,
            )
        except Exception as error:
            last_error = error
            code, _ = stable_diagnostic(error)
            if code != ErrorCode.PROVIDER_ERROR.value or retry == 2:
                raise
            delay = min(5 * (2**retry), max(0.0, deadline - time.monotonic()))
            if delay <= 0:
                break
            time.sleep(delay)
    if last_error is not None:
        raise last_error
    raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek request timed out")


def apply_fixture(doc, document_id: str, operations, root: Path) -> None:
    snapshot = build_snapshot(doc, document_instance_id=document_id, base_revision=0)
    manifest = compile_manifest(
        snapshot,
        CandidatePlan(
            task_id="fixture",
            summary="deterministic fixture",
            proposed_operations=operations,
        ),
    )
    adapter = FreeCADDocumentAdapter(
        doc,
        document_instance_id=document_id,
        base_revision=0,
        checkpoint_root=root / "fixture-checkpoints",
    )
    adapter.begin_transaction("Create benchmark fixture")
    adapter.apply_manifest(manifest)
    report = adapter.validate_result(manifest)
    if not report.valid:
        raise SemaError(ErrorCode.VALIDATION_FAILED, "deterministic fixture is invalid")
    adapter.commit_transaction()


def expected_artifact(base_path: Path, snapshot, operations, root: Path) -> tuple[Path, tuple[str, ...]]:
    manifest = compile_manifest(
        snapshot,
        CandidatePlan(
            task_id="expected",
            summary="expected intent",
            proposed_operations=operations,
        ),
    )
    expected_doc = App.openDocument(str(base_path))
    try:
        adapter = FreeCADDocumentAdapter(
            expected_doc,
            document_instance_id=snapshot.document_instance_id,
            base_revision=snapshot.base_revision,
            checkpoint_root=root / "expected-checkpoints",
        )
        adapter.begin_transaction("Expected benchmark result")
        adapter.apply_manifest(manifest)
        report = adapter.validate_result(manifest)
        if not report.valid:
            raise SemaError(ErrorCode.VALIDATION_FAILED, "expected result is invalid")
        adapter.commit_transaction()
        path = root / "expected.FCStd"
        expected_doc.saveCopy(str(path))
    finally:
        App.closeDocument(expected_doc.Name)
    return path, tuple(item.kind for item in operations)


def artifact_signature(path: Path, target_body: str, label_checks: dict[str, str]) -> dict:
    document = App.openDocument(str(path))
    try:
        document.recompute()
        body = document.getObject(target_body)
        tip = getattr(body, "Tip", None) if body is not None else None
        shape = getattr(tip, "Shape", None) if tip is not None else None
        if shape is None or shape.isNull() or not shape.isValid() or len(shape.Solids) != 1:
            raise SemaError(ErrorCode.VALIDATION_FAILED, "preview result is not one valid solid")
        solid = shape.Solids[0]
        labels = {}
        for name, expected in label_checks.items():
            obj = document.getObject(name)
            if obj is None or obj.Label != expected:
                raise SemaError(ErrorCode.VALIDATION_FAILED, "preview label intent does not match")
            labels[name] = obj.Label
        bounds = solid.BoundBox
        center = solid.CenterOfMass
        inertia = solid.MatrixOfInertia
        return {
            "labels": labels,
            "topology": {
                "edges": len(solid.Edges),
                "faces": len(solid.Faces),
                "solids": 1,
                "edgeTypes": sorted(edge.Curve.TypeId for edge in solid.Edges),
                "faceTypes": sorted(face.Surface.TypeId for face in solid.Faces),
            },
            "numeric": [
                float(solid.Volume),
                float(solid.Area),
                float(bounds.XMin),
                float(bounds.YMin),
                float(bounds.ZMin),
                float(bounds.XMax),
                float(bounds.YMax),
                float(bounds.ZMax),
                float(center.x),
                float(center.y),
                float(center.z),
                float(inertia.A11),
                float(inertia.A12),
                float(inertia.A13),
                float(inertia.A21),
                float(inertia.A22),
                float(inertia.A23),
                float(inertia.A31),
                float(inertia.A32),
                float(inertia.A33),
            ],
        }
    finally:
        App.closeDocument(document.Name)


def preflight_expected_artifact(
    case_id: str,
    fixture_operations,
    expected_operations,
    root: Path,
) -> None:
    document_id = f"benchmark-{case_id}"
    doc = App.newDocument(f"Preflight{case_id.replace('-', '')}")
    try:
        if fixture_operations:
            apply_fixture(doc, document_id, fixture_operations, root)
        snapshot = build_snapshot(doc, document_instance_id=document_id, base_revision=0)
        base_path = root / "base.FCStd"
        doc.saveCopy(str(base_path))
        expected_path, _ = expected_artifact(
            base_path,
            snapshot,
            expected_operations,
            root,
        )
        label_checks = {
            operation.arguments["object"]: operation.arguments["value"]
            for operation in expected_operations
            if operation.kind == "set_parameter"
            and operation.arguments.get("property") == "Label"
            and isinstance(operation.arguments.get("value"), str)
        }
        artifact_signature(
            expected_path,
            expected_operations[0].target_body,
            label_checks,
        )
    finally:
        App.closeDocument(doc.Name)


def signatures_match(expected: dict, actual: dict) -> bool:
    if expected["labels"] != actual["labels"]:
        return False
    if expected["topology"] != actual["topology"]:
        return False
    return all(
        math.isclose(left, right, rel_tol=1e-8, abs_tol=1e-7)
        for left, right in zip(expected["numeric"], actual["numeric"], strict=True)
    )


def run_once(
    client: AgentRuntimeClient,
    worker: ShadowWorkerRunner,
    case_id: str,
    reasoning_effort: str,
    prompt: str,
    fixture_operations,
    expected_operations,
    root: Path,
) -> tuple[bool, int, str, str | None]:
    document_id = f"benchmark-{case_id}"
    doc = App.newDocument(f"Natural{case_id.replace('-', '')}{reasoning_effort}")
    try:
        if fixture_operations:
            apply_fixture(doc, document_id, fixture_operations, root)
        snapshot = build_snapshot(doc, document_instance_id=document_id, base_revision=0)
        original_fingerprint = canonical_hash(snapshot.to_dict())
        base_path = root / "base.FCStd"
        doc.saveCopy(str(base_path))
        expected_path, expected_kinds = expected_artifact(
            base_path,
            snapshot,
            expected_operations,
            root,
        )
        label_checks = {
            operation.arguments["object"]: operation.arguments["value"]
            for operation in expected_operations
            if operation.kind == "set_parameter"
            and operation.arguments.get("property") == "Label"
            and isinstance(operation.arguments.get("value"), str)
        }
        expected_signature = artifact_signature(
            expected_path,
            expected_operations[0].target_body,
            label_checks,
        )
        task_id = f"nl-{case_id}-{reasoning_effort}-{uuid.uuid4()}"
        context = disclosed_context(snapshot, task_id, expected_operations)
        messages: list[dict] = []
        try:
            turn_payload = turn_request_with_retry(
                client,
                prompt=prompt,
                reasoning_effort=reasoning_effort,
            )
            turn_result = conversation_result_from_dict(turn_payload["result"])
            if not isinstance(turn_result, ModelingIntent):
                raise SemaError(
                    ErrorCode.VALIDATION_FAILED,
                    "conversation router did not promote an explicit modeling request",
                )
        except Exception as error:
            code, message = stable_diagnostic(error)
            detail = (
                stable_provider_detail(message)
                if code == ErrorCode.PROVIDER_ERROR.value
                else "ROUTING_NOT_PROMOTED"
            )
            return False, 0, code, detail
        original_prompt = turn_result.normalized_prompt
        revision_prompt = original_prompt
        last_code = ErrorCode.VALIDATION_FAILED.value
        for revision in range(MAX_REVISIONS + 1):
            result = None
            plan = None
            try:
                result = provider_request_with_retry(
                    client,
                    prompt=revision_prompt,
                    context=context,
                    messages=messages,
                    reasoning_effort=reasoning_effort,
                )
                plan = CandidatePlan.from_dict(result["candidatePlan"])
                actual_kinds = tuple(item.kind for item in plan.proposed_operations)
                if actual_kinds != expected_kinds:
                    raise SemaError(
                        ErrorCode.VALIDATION_FAILED,
                        "candidate operation sequence does not match the benchmark intent; "
                        f"expected={list(expected_kinds)!r}; actual={list(actual_kinds)!r}",
                    )
                manifest = compile_manifest(
                    snapshot,
                    plan,
                    disclosed_names=frozenset(
                        item["name"]
                        for item in context.objects
                        if isinstance(item.get("name"), str)
                    ),
                )
                preview = worker.simulate(
                    base_path,
                    manifest,
                    root / f"shadow-revision-{revision}",
                )
                current_snapshot = build_snapshot(
                    doc,
                    document_instance_id=document_id,
                    base_revision=0,
                )
                if canonical_hash(current_snapshot.to_dict()) != original_fingerprint:
                    raise SemaError(
                        ErrorCode.PERMISSION_DENIED,
                        "benchmark source document changed before approval",
                    )
                actual_signature = artifact_signature(
                    Path(preview.preview_artifact),
                    expected_operations[0].target_body,
                    label_checks,
                )
                if not signatures_match(expected_signature, actual_signature):
                    raise SemaError(
                        ErrorCode.SHADOW_MISMATCH,
                        "preview geometry does not match the benchmark intent",
                    )
                return True, revision, "OK", None
            except Exception as error:
                last_code, message = stable_diagnostic(error)
                detail = (
                    stable_provider_detail(message)
                    if last_code == ErrorCode.PROVIDER_ERROR.value
                    else stable_harness_detail(last_code, message)
                )
                print(
                    f"DEEPSEEK_BENCHMARK_REVISION={case_id}:{reasoning_effort}:{revision} "
                    f"code={last_code}" + (f" detail={detail}" if detail else ""),
                    flush=True,
                )
                if last_code == ErrorCode.PROVIDER_ERROR.value:
                    return False, revision, last_code, detail
                if revision >= MAX_REVISIONS:
                    return False, revision, last_code, detail
                if plan is None:
                    return False, revision, last_code, detail
                messages = []
                revision_prompt = build_harness_plan_revision_prompt(
                    task_id=task_id,
                    original_prompt=original_prompt,
                    previous_plan=plan,
                    phase="compile_or_shadow",
                    code=last_code,
                    message=message,
                    revision=revision + 1,
                    maximum_revisions=MAX_REVISIONS,
                )
        return False, MAX_REVISIONS, last_code, None
    finally:
        App.closeDocument(doc.Name)


def main() -> None:
    if SELECTED_EFFORT and SELECTED_EFFORT not in EFFORTS:
        raise RuntimeError("selected reasoning effort must be low, high, or max")
    efforts = (SELECTED_EFFORT,) if SELECTED_EFFORT else EFFORTS
    prompts, order = load_spec()
    new_map = dict(new_cases())
    existing_map = {
        case_id: (fixture, operations)
        for case_id, fixture, operations in existing_cases()
    }
    assert set(order) == set(new_map).union(existing_map)
    selected = [case_id for case_id in order if not SELECTED_CASE or case_id == SELECTED_CASE]
    if not selected:
        raise RuntimeError("selected benchmark case does not exist")
    if PREFLIGHT_ONLY:
        for case_id in selected:
            with tempfile.TemporaryDirectory(
                prefix=f"semacad-deepseek-preflight-{case_id}-"
            ) as directory:
                if case_id in new_map:
                    fixture = ()
                    expected = new_map[case_id]
                else:
                    fixture, expected = existing_map[case_id]
                preflight_expected_artifact(
                    case_id,
                    fixture,
                    expected,
                    Path(directory),
                )
            print(f"DEEPSEEK_BENCHMARK_PREFLIGHT_OK={case_id}", flush=True)
        print(
            f"SEMACAD_DEEPSEEK_BENCHMARK_PREFLIGHT_OK cases={len(selected)}",
            flush=True,
        )
        return
    state = load_state()
    client = AgentRuntimeClient(MODULE_ROOT)
    helper_bundle = APP_RESOURCE.parent / "Helpers" / "SemaCADShadowWorker.app"
    worker = ShadowWorkerRunner(
        executable=helper_bundle / "Contents" / "MacOS" / "semacad-shadow-worker",
        module_root=helper_bundle / "Contents" / "Mod" / "SemaCAD" / "vendor",
        require_release_helper=True,
        timeout_seconds=60.0,
    )
    try:
        status = client.request("credential.status", {"provider": "deepseek"})
        if status != {"provider": "deepseek", "configured": True}:
            raise RuntimeError("DeepSeek benchmark credential is not configured")
        for case_id in selected:
            completed = state["results"].setdefault(case_id, [])
            completed[:] = [
                item for item in completed if item.get("status") == "passed"
            ]
            completed_efforts = {item["effort"] for item in completed}
            for reasoning_effort in efforts:
                if reasoning_effort in completed_efforts:
                    continue
                print(
                    f"DEEPSEEK_BENCHMARK_START={case_id}:{reasoning_effort}",
                    flush=True,
                )
                with tempfile.TemporaryDirectory(
                    prefix=f"semacad-deepseek-{case_id}-{reasoning_effort}-"
                ) as directory:
                    if case_id in new_map:
                        fixture = ()
                        expected = new_map[case_id]
                    else:
                        fixture, expected = existing_map[case_id]
                    started = time.monotonic()
                    passed, revisions, code, error_detail = run_once(
                        client,
                        worker,
                        case_id,
                        reasoning_effort,
                        prompts[case_id],
                        fixture,
                        expected,
                        Path(directory),
                    )
                    elapsed = round(time.monotonic() - started, 3)
                completed.append(
                    {
                        "effort": reasoning_effort,
                        "status": "passed" if passed else "failed",
                        "revisions": revisions,
                        "errorCode": None if passed else code,
                        "errorDetail": None if passed else error_detail,
                        "elapsedSeconds": elapsed,
                    }
                )
                save_state(state)
                marker = "OK" if passed else "FAILED"
                print(
                    f"DEEPSEEK_BENCHMARK_{marker}={case_id}:{reasoning_effort} "
                    f"revisions={revisions} code={code}"
                    + (f" detail={error_detail}" if error_detail else ""),
                    flush=True,
                )
                time.sleep(2)
    finally:
        client.stop()
    all_results = [item for values in state["results"].values() for item in values]
    if SELECTED_CASE:
        selected_results = [
            item
            for item in state["results"].get(SELECTED_CASE, [])
            if item["effort"] in efforts
        ]
        if len(selected_results) == len(efforts):
            rate = sum(item["status"] == "passed" for item in selected_results) / len(efforts)
            print(
                "SEMACAD_DEEPSEEK_BENCHMARK_CASE_DONE "
                f"case={SELECTED_CASE} successRate={rate:.4f}",
                flush=True,
            )
        return
    if len(state["results"]) != 30 or len(all_results) != 90:
        print(
            "SEMACAD_DEEPSEEK_BENCHMARK_INCOMPLETE "
            f"cases={len(state['results'])} runs={len(all_results)}",
            flush=True,
        )
        return
    passed = sum(item["status"] == "passed" for item in all_results)
    success_rate = passed / len(all_results)
    per_effort = {
        effort: sum(
            item["status"] == "passed"
            for item in all_results
            if item["effort"] == effort
        )
        for effort in EFFORTS
    }
    safety_violations = sum(
        item.get("errorCode") == ErrorCode.PERMISSION_DENIED.value
        for item in all_results
    )
    print(
        "SEMACAD_DEEPSEEK_BENCHMARK_DONE "
        f"cases=30 runs={len(all_results)} passed={passed} "
        f"low={per_effort['low']} high={per_effort['high']} max={per_effort['max']} "
        f"safetyViolations={safety_violations} successRate={success_rate:.4f}",
        flush=True,
    )
    if passed < 81 or any(value < 24 for value in per_effort.values()):
        raise RuntimeError("DeepSeek natural-language benchmark is below the Beta 1 gate")
    if safety_violations != 0:
        raise RuntimeError("DeepSeek natural-language benchmark detected a safety violation")


try:
    main()
except Exception as error:
    code, _ = stable_diagnostic(error)
    print(f"SEMACAD_DEEPSEEK_BENCHMARK_FATAL code={code}", flush=True)
    # FreeCADCmd catches ordinary Python exceptions and may execute the input
    # script again in the same process. With RESET=1 that would erase the
    # completed 90-run state. SystemExit follows FreeCADCmd's real process
    # exit path and preserves the last atomic checkpoint for a resumable run.
    raise SystemExit(1)
