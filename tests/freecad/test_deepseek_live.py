from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import os
from pathlib import Path
import tempfile
import traceback

import FreeCAD as App


APP_RESOURCE = Path(os.environ["SEMACAD_APP_RESOURCE"])
MODULE_ROOT = APP_RESOURCE / "Mod" / "SemaCAD"
sys.path.insert(0, str(MODULE_ROOT / "vendor"))
sys.path.insert(0, str(MODULE_ROOT))

from semacad_core.operations import compile_manifest
from semacad_core.protocol import CandidatePlan, SCHEMA_VERSION
from semacad_freecad.snapshot import build_snapshot
from semacad_freecad.worker_runner import ShadowWorkerRunner
from semacad_ui.runtime_client import AgentRuntimeClient


CAPABILITIES = [
    "L2:create_body",
    "L2:create_sketch",
    "L2:add_sketch_geometry",
    "L2:add_sketch_constraints",
    "L2:create_pad",
    "L3:recipe_fully_constrained_rectangle_pad",
]


def provider_context(task_id: str, document_id: str) -> dict[str, object]:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "taskId": task_id,
        "documentInstanceId": document_id,
        "baseRevision": 0,
        "objects": [],
        "boundRefs": [],
        "capabilities": CAPABILITIES,
        "disclosureCategories": ["object.identity", "capability.schema"],
    }


def clarification_case(client: AgentRuntimeClient) -> tuple[str, int, int]:
    task_id = "deepseek-live-clarification"
    result = client.request(
        "provider.plan",
        {
            "provider": "deepseek",
            "prompt": (
                "请创建一个矩形凸台。尺寸、基准面和凸台高度都还没有给出；"
                "不要猜测，先提出澄清问题。"
            ),
            "context": provider_context(task_id, "deepseek-live-clarification-document"),
            "messages": [],
            "thinking": True,
        },
        timeout_seconds=90.0,
    )
    plan = CandidatePlan.from_dict(result["candidatePlan"])
    assert plan.task_id == task_id
    assert plan.proposed_operations == ()
    assert plan.clarification_questions
    assert result["model"] == "deepseek-v4-flash"
    assistant = result["assistantMessage"]
    assert isinstance(assistant.get("reasoning_content"), str)
    assert assistant["reasoning_content"]
    continuation = result["continuationMessages"]
    assert isinstance(continuation, list) and continuation
    assert any(
        item.get("role") == "assistant" and item.get("reasoning_content")
        for item in continuation
    )
    tool_rounds = sum(item.get("role") == "tool" for item in continuation)
    assert tool_rounds
    return result["model"], len(plan.clarification_questions), tool_rounds


def positive_shadow_case(client: AgentRuntimeClient, root: Path) -> tuple[int, str]:
    task_id = "deepseek-live-rectangle-pad"
    document_id = "deepseek-live-positive-document"
    doc = App.newDocument("DeepSeekLivePositive")
    try:
        snapshot = build_snapshot(
            doc,
            document_instance_id=document_id,
            base_revision=0,
        )
        result = client.request(
            "provider.plan",
            {
                "provider": "deepseek",
                "prompt": (
                    "在空文档中创建一个原生 Part Design 单实体零件：先创建 Name 为 Body 的 Body；"
                    "在 XY_Plane 上创建 Name 为 Sketch、mapMode 为 FlatFace 的草图；"
                    "从原点 (0 m, 0 m) 创建 geometryId 为 base 的 0.04 m × 0.02 m 矩形；"
                    "用带稳定 constraintId 的水平、垂直、端点重合、原点 X/Y、宽和高约束使草图完全约束；"
                    "最后创建 Name 为 Pad 的 0.01 m 凸台，reversed=false、midplane=false。"
                    "所有尺寸使用 length 物理维度和 SI 十进制定点字符串。信息完整，不要再提问。"
                ),
                "context": provider_context(task_id, document_id),
                "messages": [],
                "thinking": True,
            },
            timeout_seconds=180.0,
        )
        plan = CandidatePlan.from_dict(result["candidatePlan"])
        assert plan.task_id == task_id
        assert not plan.clarification_questions
        manifest = compile_manifest(snapshot, plan, disclosed_names=frozenset())
        assert {item.kind for item in manifest.operations} == {
            "create_body",
            "create_sketch",
            "add_sketch_geometry",
            "add_sketch_constraints",
            "create_pad",
        }
        base_path = root / "base.FCStd"
        doc.saveCopy(str(base_path))
        helper_bundle = (
            APP_RESOURCE.parent
            / "Helpers"
            / "SemaCADShadowWorker.app"
        )
        worker = ShadowWorkerRunner(
            executable=helper_bundle / "Contents" / "MacOS" / "semacad-shadow-worker",
            module_root=helper_bundle / "Contents" / "Mod" / "SemaCAD" / "vendor",
            require_release_helper=True,
            timeout_seconds=60.0,
        )
        preview = worker.simulate(base_path, manifest, root / "shadow")
        assert preview.preview_result_fingerprint
        assert preview.preview_artifact and Path(preview.preview_artifact).is_file()
        assert any(item["name"] == "Pad" for item in preview.feature_diff)
        return len(plan.proposed_operations), preview.preview_result_fingerprint
    finally:
        App.closeDocument(doc.Name)


def main() -> None:
    client = AgentRuntimeClient(MODULE_ROOT)
    with tempfile.TemporaryDirectory(prefix="semacad-deepseek-live-") as temporary:
        try:
            status = client.request("credential.status", {"provider": "deepseek"})
            assert status == {"provider": "deepseek", "configured": True}
            model, questions, tool_rounds = clarification_case(client)
            operations, fingerprint = positive_shadow_case(client, Path(temporary))
            print(
                "SEMACAD_DEEPSEEK_LIVE_OK "
                f"model={model} questions={questions} toolRounds={tool_rounds} "
                f"positiveOperations={operations} shadowFingerprint={fingerprint[:12]}"
            )
        finally:
            client.stop()


try:
    main()
except Exception:
    traceback.print_exc()
    print("SEMACAD_DEEPSEEK_LIVE_FAILED")
