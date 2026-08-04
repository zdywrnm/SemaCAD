from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time


sys.dont_write_bytecode = True
REPO_ROOT = Path(__file__).resolve().parents[2]
APP_RESOURCE = Path(os.environ["SEMACAD_APP_RESOURCE"])
MODULE_ROOT = APP_RESOURCE / "Mod" / "SemaCAD"
sys.path.insert(0, str(MODULE_ROOT / "vendor"))
sys.path.insert(0, str(MODULE_ROOT))

from semacad_core.conversation import AppHelpContext, conversation_result_from_dict
from semacad_ui.runtime_client import AgentRuntimeClient


SPEC_PATH = REPO_ROOT / "benchmarks" / "conversation_routing.v1.json"
STATE_PATH = Path(
    os.environ.get(
        "SEMACAD_CONVERSATION_BENCHMARK_STATE",
        str(REPO_ROOT / "artifacts" / "deepseek-conversation-routing-state.json"),
    )
)
EFFORTS = ("low", "high", "max")
RELEASE_COMMIT = os.environ["SEMACAD_BENCHMARK_RELEASE_COMMIT"]
RELEASE_BUILD = os.environ["SEMACAD_BENCHMARK_RELEASE_BUILD"]
RESET = os.environ.get("SEMACAD_CONVERSATION_BENCHMARK_RESET") == "1"


def request_turn_with_retry(client, params: dict) -> dict:
    deadline = time.monotonic() + 300.0
    last_error: Exception | None = None
    for retry in range(3):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            return client.request(
                "provider.turn",
                params,
                timeout_seconds=remaining,
            )
        except Exception as error:
            last_error = error
            if not str(error).startswith("PROVIDER_ERROR:") or retry == 2:
                raise
            time.sleep(min(5 * (2**retry), max(0.0, deadline - time.monotonic())))
    if last_error is not None:
        raise last_error
    raise TimeoutError("conversation benchmark request deadline elapsed")


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = STATE_PATH.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    os.chmod(temporary, 0o600)
    temporary.replace(STATE_PATH)


def load_state() -> dict:
    if RESET or not STATE_PATH.is_file():
        return {
            "schemaVersion": "semacad.conversation-routing-result.v1",
            "model": "deepseek-v4-flash",
            "requiredEfforts": list(EFFORTS),
            "releaseCommit": RELEASE_COMMIT,
            "releaseBuild": RELEASE_BUILD,
            "results": {},
        }
    raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    expected = {
        "schemaVersion": "semacad.conversation-routing-result.v1",
        "model": "deepseek-v4-flash",
        "requiredEfforts": list(EFFORTS),
        "releaseCommit": RELEASE_COMMIT,
        "releaseBuild": RELEASE_BUILD,
    }
    if any(raw.get(key) != value for key, value in expected.items()):
        raise RuntimeError("conversation benchmark state belongs to another build")
    if not isinstance(raw.get("results"), dict):
        raise RuntimeError("conversation benchmark results are invalid")
    return raw


def main() -> None:
    spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    assert spec["schemaVersion"] == "semacad.conversation-routing-benchmark.v1"
    assert spec["requiredReasoningEfforts"] == list(EFFORTS)
    assert len(spec["cases"]) == 30
    context = AppHelpContext(
        app_version="0.2.0 Beta 1",
        locale="zh-CN",
        capabilities=("回答 semaCAD 使用问题", "讲解 CAD 建模方法"),
        safety_rules=("只有明确的当前文档建模请求才能 promotion", "确认前不修改文档"),
    )
    state = load_state()
    client = AgentRuntimeClient(MODULE_ROOT)
    false_promotions = 0
    try:
        configured = client.request("credential.status", {"provider": "deepseek"})
        assert configured == {"provider": "deepseek", "configured": True}
        for case in spec["cases"]:
            case_results = state["results"].setdefault(case["id"], [])
            case_results[:] = [
                item for item in case_results if item.get("status") == "passed"
            ]
            completed_efforts = {item["effort"] for item in case_results}
            for effort in EFFORTS:
                if effort in completed_efforts:
                    continue
                started = time.monotonic()
                try:
                    raw = request_turn_with_retry(
                        client,
                        {
                            "provider": "deepseek",
                            "prompt": case["prompt"],
                            "history": [],
                            "appHelpContext": context.to_dict(),
                            "reasoningEffort": effort,
                        },
                    )
                    result = conversation_result_from_dict(raw["result"])
                    kind = result.to_dict()["kind"]
                    if kind == "modeling_intent":
                        false_promotions += 1
                    status = "passed" if kind == case["expectedKind"] else "failed"
                    error_code = None if status == "passed" else "ROUTING_MISMATCH"
                except Exception as error:
                    kind = None
                    status = "failed"
                    error_code = str(error).partition(":")[0][:64]
                case_results.append(
                    {
                        "effort": effort,
                        "status": status,
                        "resultKind": kind,
                        "errorCode": error_code,
                        "elapsedMs": int((time.monotonic() - started) * 1000),
                    }
                )
                save_state(state)
    finally:
        client.stop()
    total = sum(len(values) for values in state["results"].values())
    passed = sum(
        item["status"] == "passed"
        for values in state["results"].values()
        for item in values
    )
    print(
        "SEMACAD_CONVERSATION_ROUTING_BENCHMARK_DONE "
        f"passed={passed}/{total} falsePromotions={false_promotions} state={STATE_PATH}"
    )
    if total != 90 or passed != 90 or false_promotions != 0:
        raise SystemExit(2)


try:
    main()
except SystemExit:
    raise
except Exception as error:
    print(
        "SEMACAD_CONVERSATION_ROUTING_BENCHMARK_FATAL "
        f"errorType={type(error).__name__}",
        flush=True,
    )
    raise SystemExit(3)
