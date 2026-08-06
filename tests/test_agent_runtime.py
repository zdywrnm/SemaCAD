from __future__ import annotations

import json
import ssl
import unittest
from urllib import error

from semacad_agent.keychain import MemoryCredentialStore
from semacad_agent.providers import (
    DeepSeekProvider,
    PreviewMockProvider,
    ProviderReply,
    TurnReply,
    _required_maintained_recipe,
    _readonly_result,
    operation_contract,
)
from semacad_agent.runtime import AgentRuntimeService
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.conversation import AppHelpContext, AssistantReply, ModelingIntent
from semacad_core.protocol import CandidatePlan, ProviderContext, SCHEMA_VERSION, SemaRef
from semacad_core.recipes import expand_recipe


def context() -> ProviderContext:
    return ProviderContext(
        task_id="task-1",
        document_instance_id="doc-1",
        base_revision=0,
        objects=(),
        bound_refs=(),
        capabilities=("query_snapshot",),
        disclosure_categories=("object.identity",),
    )


def app_help() -> AppHelpContext:
    return AppHelpContext(
        app_version="0.2.0 Beta 1",
        locale="zh-CN",
        capabilities=("回答 semaCAD 使用问题", "讲解 CAD 建模方法"),
        safety_rules=("只有明确建模请求才进入本地试算", "确认前不修改文档"),
    )


def create_body_context() -> ProviderContext:
    return ProviderContext(
        task_id="task-1",
        document_instance_id="doc-1",
        base_revision=0,
        objects=(),
        bound_refs=(),
        capabilities=("create_body",),
        disclosure_categories=("capability.schema",),
    )


def create_body_candidate() -> dict[str, object]:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "taskId": "task-1",
        "summary": "创建零件 Body",
        "proposedOperations": [
            {
                "kind": "create_body",
                "targetBody": "Body",
                "arguments": {"nameHint": "Body", "label": "零件"},
                "readRefs": [],
                "writeNames": ["Body"],
            }
        ],
        "clarificationQuestions": [],
    }


def rectangle_recipe_arguments() -> dict[str, object]:
    quantity = lambda value: {"dimension": "length", "siValue": value}
    return {
        "schemaVersion": SCHEMA_VERSION,
        "taskId": "task-1",
        "summary": "创建矩形凸台",
        "targetBody": "Body",
        "supportPlane": "XY_Plane",
        "origin": {"x": quantity("0"), "y": quantity("0")},
        "width": quantity("0.04"),
        "height": quantity("0.02"),
        "length": quantity("0.01"),
    }


def base_pad_pocket_recipe_arguments() -> dict[str, object]:
    quantity = lambda value: {"dimension": "length", "siValue": value}
    point = lambda x, y: {"x": quantity(x), "y": quantity(y)}
    return {
        "schemaVersion": SCHEMA_VERSION,
        "taskId": "task-1",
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


def circular_flange_recipe_arguments() -> dict[str, object]:
    quantity = lambda value, dimension="length": {
        "dimension": dimension,
        "siValue": value,
    }
    point = lambda x, y: {"x": quantity(x), "y": quantity(y)}
    return {
        "schemaVersion": SCHEMA_VERSION,
        "taskId": "task-1",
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
    }


class FakeProvider:
    def __init__(self) -> None:
        self.params: dict[str, object] = {}

    def plan(self, **params: object) -> ProviderReply:
        self.params = params
        plan = CandidatePlan(
            task_id="task-1",
            summary="需要补充尺寸",
            proposed_operations=(),
            clarification_questions=("凸台高度是多少？",),
        )
        return ProviderReply(plan, {"role": "assistant", "reasoning_content": "private"}, "fake", ())

    def turn(self, **params: object) -> TurnReply:
        self.params = params
        return TurnReply(AssistantReply("你好，我可以回答 semaCAD 和 CAD 使用问题。"), "fake")


class FakeHttpResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def __enter__(self) -> "FakeHttpResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self, size: int = -1) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


class AgentRuntimeTests(unittest.TestCase):
    def test_l0_and_disclosed_l1_queries_are_read_only_and_minimal(self) -> None:
        bound = SemaRef(
            kind="identity",
            document_instance_id="doc-1",
            base_revision=4,
            object_name="Sketch",
            object_type="Sketcher::SketchObject",
            body_name="Body",
        )
        query_context = ProviderContext(
            task_id="task-query",
            document_instance_id="doc-1",
            base_revision=4,
            objects=(
                {
                    "name": "Sketch",
                    "label": "草图",
                    "typeId": "Sketcher::SketchObject",
                    "bodyName": "Body",
                    "dependencies": [],
                    "properties": {
                        "FullyConstrained": True,
                        "Constraints": [{"constraintId": "width", "type": "Distance"}],
                    },
                    "diagnostics": ["Up-to-date"],
                },
            ),
            bound_refs=(bound,),
            capabilities=(
                "L0:inspect_document",
                "L0:inspect_object",
                "L0:inspect_selection",
                "L0:get_diagnostics",
                "L1:inspect_sketch_constraints",
            ),
            disclosure_categories=("object.identity", "selection.references"),
        )

        def invoke(name: str, arguments: dict[str, object]) -> dict[str, object]:
            return _readonly_result(
                {
                    "id": name,
                    "function": {"name": name, "arguments": json.dumps(arguments)},
                },
                query_context,
            )

        document = invoke("inspect_document", {})
        self.assertEqual(document["disclosedObjectNames"], ["Sketch"])
        self.assertNotIn("path", json.dumps(document).lower())
        self.assertEqual(invoke("inspect_selection", {})["boundRefs"][0]["objectName"], "Sketch")
        self.assertEqual(invoke("get_diagnostics", {})["diagnostics"][0]["objectName"], "Sketch")
        constraints = invoke("inspect_sketch_constraints", {"name": "Sketch"})
        self.assertTrue(constraints["fullyConstrained"])
        self.assertEqual(
            invoke("inspect_object", {"name": "Undisclosed"})["status"],
            "not_disclosed",
        )

    def test_operation_contract_is_versioned_and_contains_no_local_path(self) -> None:
        contract = operation_contract("create_body")
        self.assertEqual(contract["kind"], "create_body")
        self.assertEqual(contract["argumentsSchema"], {"$ref": "#/$defs/BaseArgs"})
        self.assertIn("BaseArgs", contract["$defs"])
        self.assertTrue(any("first operation" in item for item in contract["rules"]))
        encoded = json.dumps(contract, ensure_ascii=False)
        self.assertNotIn("/Users/", encoded)
        self.assertNotIn("semacad-desktop", encoded)
        with self.assertRaises(SemaError) as caught:
            operation_contract("not_an_operation")
        self.assertEqual(caught.exception.code, ErrorCode.UNSUPPORTED_OPERATION)

    def test_credentials_are_returned_as_status_only(self) -> None:
        credentials = MemoryCredentialStore()
        service = AgentRuntimeService(credentials, {"deepseek": FakeProvider()})
        result = service.dispatch("credential.put", {"provider": "deepseek", "secret": "key-value"})
        self.assertEqual(result, {"provider": "deepseek", "configured": True})
        self.assertNotIn("key-value", repr(result))
        self.assertEqual(
            service.dispatch("credential.status", {"provider": "deepseek"}),
            {"provider": "deepseek", "configured": True},
        )

    def test_provider_plan_returns_only_validated_candidate(self) -> None:
        provider = FakeProvider()
        service = AgentRuntimeService(MemoryCredentialStore({"deepseek": "secret"}), {"deepseek": provider})
        result = service.dispatch(
            "provider.plan",
            {"provider": "deepseek", "prompt": "做一个零件", "context": context().to_dict()},
        )
        self.assertEqual(result["candidatePlan"]["taskId"], "task-1")
        self.assertEqual(result["candidatePlan"]["clarificationQuestions"], ["凸台高度是多少？"])
        self.assertEqual(provider.params["reasoning_effort"], "high")
        self.assertNotIn("assistantMessage", result)
        self.assertNotIn("continuationMessages", result)
        self.assertNotIn("reasoning_content", repr(result))

    def test_provider_turn_returns_only_strict_visible_result(self) -> None:
        provider = FakeProvider()
        service = AgentRuntimeService(
            MemoryCredentialStore({"deepseek": "secret"}),
            {"deepseek": provider},
        )
        result = service.dispatch(
            "provider.turn",
            {
                "provider": "deepseek",
                "prompt": "你好",
                "history": [{"role": "user", "content": "你能做什么？"}],
                "appHelpContext": app_help().to_dict(),
                "reasoningEffort": "high",
            },
        )
        self.assertEqual(result["result"]["kind"], "assistant_reply")
        self.assertNotIn("reasoning", repr(result).lower())
        self.assertNotIn("context", provider.params)
        self.assertNotIn("tools", provider.params)

    def test_provider_turn_rejects_cad_context_unknown_effort_and_unknown_fields(self) -> None:
        provider = FakeProvider()
        service = AgentRuntimeService(
            MemoryCredentialStore({"deepseek": "secret"}),
            {"deepseek": provider},
        )
        base = {
            "provider": "deepseek",
            "prompt": "如何创建孔？",
            "history": [],
            "appHelpContext": app_help().to_dict(),
            "reasoningEffort": "high",
        }
        for addition in (
            {"context": context().to_dict()},
            {"operationSchema": {}},
            {"reasoningEffort": "xhigh"},
        ):
            with self.assertRaises(SemaError) as caught:
                service.dispatch("provider.turn", {**base, **addition})
            self.assertEqual(caught.exception.code, ErrorCode.INVALID_SCHEMA)
        self.assertEqual(provider.params, {})

    def test_provider_plan_accepts_only_documented_flash_efforts(self) -> None:
        provider = FakeProvider()
        service = AgentRuntimeService(MemoryCredentialStore({"deepseek": "secret"}), {"deepseek": provider})
        for effort in ("low", "high", "max"):
            service.dispatch(
                "provider.plan",
                {
                    "provider": "deepseek",
                    "prompt": "做一个零件",
                    "context": context().to_dict(),
                    "reasoningEffort": effort,
                },
            )
            self.assertEqual(provider.params["reasoning_effort"], effort)
        for effort in ("medium", "xhigh", "unknown"):
            with self.assertRaises(SemaError) as caught:
                service.dispatch(
                    "provider.plan",
                    {
                        "provider": "deepseek",
                        "prompt": "做一个零件",
                        "context": context().to_dict(),
                        "reasoningEffort": effort,
                    },
                )
            self.assertEqual(caught.exception.code, ErrorCode.INVALID_SCHEMA)

    def test_preview_adapter_never_uses_network(self) -> None:
        with self.assertRaises(SemaError) as caught:
            PreviewMockProvider("OpenAI").plan()
        self.assertEqual(caught.exception.code, ErrorCode.UNSUPPORTED_OPERATION)

    def test_provider_without_key_is_fail_closed(self) -> None:
        service = AgentRuntimeService(MemoryCredentialStore(), {"deepseek": DeepSeekProvider()})
        with self.assertRaises(SemaError) as caught:
            service.dispatch(
                "provider.plan",
                {"provider": "deepseek", "prompt": "test", "context": context().to_dict()},
            )
        self.assertEqual(caught.exception.code, ErrorCode.VALIDATION_FAILED)

    def test_provider_network_failure_is_fail_closed(self) -> None:
        def unavailable(*_: object, **__: object):
            raise TimeoutError("provider unavailable")

        provider = DeepSeekProvider(opener=unavailable)
        self.assertEqual(provider.model, "deepseek-v4-flash")
        with self.assertRaises(SemaError) as caught:
            provider.plan(api_key="secret", prompt="test", context=context())
        self.assertEqual(caught.exception.code, ErrorCode.PROVIDER_ERROR)

    def test_provider_tls_failure_is_classified_without_exposing_transport_details(self) -> None:
        def invalid_certificate(*_: object, **__: object):
            raise error.URLError(ssl.SSLCertVerificationError(1, "private transport detail"))

        provider = DeepSeekProvider(opener=invalid_certificate)
        with self.assertRaises(SemaError) as caught:
            provider.plan(api_key="secret", prompt="test", context=context())
        self.assertEqual(caught.exception.code, ErrorCode.PROVIDER_ERROR)
        self.assertEqual(str(caught.exception), "PROVIDER_ERROR: DeepSeek TLS certificate verification failed")
        self.assertNotIn("private transport detail", str(caught.exception))

    def test_hello_version_mismatch_is_rejected(self) -> None:
        service = AgentRuntimeService(MemoryCredentialStore(), {"deepseek": FakeProvider()})
        with self.assertRaises(SemaError) as caught:
            service.dispatch("hello", {"clientVersion": "test", "protocolVersion": "future"})
        self.assertEqual(caught.exception.code, ErrorCode.VERSION_MISMATCH)

    def test_deepseek_reasoning_content_is_preserved_for_tool_round_trip(self) -> None:
        candidate = {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "task-1",
            "summary": "需要澄清",
            "proposedOperations": [],
            "clarificationQuestions": ["请选择 Body"],
        }
        raw = {
            "choices": [
                {
                    "message": {
                        "content": "",
                        "reasoning_content": "reasoning-token",
                        "tool_calls": [
                            {
                                "id": "call-1",
                                "type": "function",
                                "function": {
                                    "name": "propose_candidate_plan",
                                    "arguments": json.dumps(candidate),
                                },
                            }
                        ],
                    }
                }
            ]
        }
        captured: dict[str, object] = {}

        def opener(req, timeout):
            captured["body"] = json.loads(req.data.decode("utf-8"))
            captured["timeout"] = timeout
            return FakeHttpResponse(raw)

        provider = DeepSeekProvider(opener=opener)
        reply = provider.plan(api_key="secret", prompt="test", context=context(), thinking=True)
        self.assertEqual(reply.assistant_message["reasoning_content"], "reasoning-token")
        self.assertEqual(reply.continuation_messages[-2]["reasoning_content"], "reasoning-token")
        self.assertEqual(reply.continuation_messages[-1]["role"], "tool")
        self.assertEqual(reply.continuation_messages[-1]["tool_call_id"], "call-1")
        self.assertEqual(captured["body"]["thinking"], {"type": "enabled"})
        self.assertEqual(captured["body"]["reasoning_effort"], "high")
        self.assertEqual(captured["timeout"], 90.0)

    def test_deepseek_turn_discards_reasoning_and_has_no_cad_tools(self) -> None:
        raw = {
            "choices": [
                {
                    "message": {
                        "content": "",
                        "reasoning_content": "private-conversation-reasoning",
                        "tool_calls": [
                            {
                                "id": "reply-1",
                                "type": "function",
                                "function": {
                                    "name": "reply_to_user",
                                    "arguments": json.dumps({"message": "你好！有什么可以帮你？"}),
                                },
                            }
                        ],
                    }
                }
            ]
        }
        captured: dict[str, object] = {}

        def opener(req, timeout):
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return FakeHttpResponse(raw)

        reply = DeepSeekProvider(opener=opener).turn(
            api_key="secret",
            prompt="你好",
            app_help_context=app_help(),
            messages=[{"role": "assistant", "content": "欢迎使用 semaCAD"}],
            reasoning_effort="max",
        )
        self.assertIsInstance(reply.result, AssistantReply)
        self.assertNotIn("private-conversation-reasoning", repr(reply))
        body = captured["body"]
        self.assertEqual(body["thinking"], {"type": "enabled"})
        self.assertEqual(body["reasoning_effort"], "max")
        tool_names = {item["function"]["name"] for item in body["tools"]}
        self.assertEqual(
            tool_names,
            {"reply_to_user", "ask_clarification", "promote_modeling_intent"},
        )
        encoded = json.dumps(body, ensure_ascii=False)
        self.assertNotIn("providerContext", encoded)
        self.assertNotIn("create_body", encoded)
        self.assertNotIn("inspect_document", encoded)

    def test_deepseek_turn_retries_prose_with_thinking_compatible_tool_choice(self) -> None:
        responses = [
            {
                "choices": [{"message": {
                    "content": "这段自由文本不能直接成为可见回复。",
                    "reasoning_content": "private-first-pass",
                }}]
            },
            {
                "choices": [{"message": {
                    "content": "",
                    "reasoning_content": "private-tool-pass",
                    "tool_calls": [{
                        "id": "reply-after-prose",
                        "type": "function",
                        "function": {
                            "name": "reply_to_user",
                            "arguments": json.dumps({"message": "点击空文件即可新建空文档。"}),
                        },
                    }],
                }}]
            },
        ]
        bodies: list[dict[str, object]] = []

        def opener(req, timeout):
            bodies.append(json.loads(req.data.decode("utf-8")))
            return FakeHttpResponse(responses.pop(0))

        reply = DeepSeekProvider(opener=opener).turn(
            api_key="secret",
            prompt="如何新建空文档？",
            app_help_context=app_help(),
            reasoning_effort="high",
        )

        self.assertIsInstance(reply.result, AssistantReply)
        self.assertEqual(reply.result.message, "点击空文件即可新建空文档。")
        self.assertEqual([body["tool_choice"] for body in bodies], ["auto", "auto"])
        self.assertEqual(
            bodies[1]["messages"][-2]["reasoning_content"],
            "private-first-pass",
        )
        self.assertNotIn("private-first-pass", repr(reply))

    def test_deepseek_turn_can_promote_only_through_typed_tool(self) -> None:
        raw = {
            "choices": [{"message": {
                "content": "",
                "reasoning_content": "private",
                "tool_calls": [{
                    "id": "model-1",
                    "type": "function",
                    "function": {
                        "name": "promote_modeling_intent",
                        "arguments": json.dumps({"normalizedPrompt": "创建直径 80 mm 的圆盘"}),
                    },
                }],
            }}]
        }
        reply = DeepSeekProvider(opener=lambda *_args, **_kwargs: FakeHttpResponse(raw)).turn(
            api_key="secret",
            prompt="请在当前文档创建一个直径 80 mm 的圆盘",
            app_help_context=app_help(),
            reasoning_effort="low",
        )
        self.assertIsInstance(reply.result, ModelingIntent)
        self.assertEqual(reply.result.normalized_prompt, "创建直径 80 mm 的圆盘")

    def test_deepseek_transmits_each_supported_reasoning_effort(self) -> None:
        raw = {
            "choices": [{"message": {
                "content": "",
                "reasoning_content": "private",
                "tool_calls": [{
                    "id": "plan",
                    "type": "function",
                    "function": {
                        "name": "propose_candidate_plan",
                        "arguments": json.dumps(create_body_candidate()),
                    },
                }],
            }}]
        }
        captured: list[dict[str, object]] = []

        def opener(req, timeout):
            captured.append(json.loads(req.data.decode("utf-8")))
            return FakeHttpResponse(raw)

        provider = DeepSeekProvider(opener=opener)
        for effort in ("low", "high", "max"):
            provider.plan(
                api_key="secret",
                prompt="创建 Body",
                context=create_body_context(),
                reasoning_effort=effort,
            )
        self.assertEqual(
            [item["reasoning_effort"] for item in captured],
            ["low", "low", "high", "high", "max", "max"],
        )
        with self.assertRaises(SemaError):
            provider.plan(
                api_key="secret",
                prompt="创建 Body",
                context=create_body_context(),
                reasoning_effort="xhigh",
            )

    def test_readonly_tool_round_replays_reasoning_content(self) -> None:
        candidate = {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "task-1",
            "summary": "需要澄清",
            "proposedOperations": [],
            "clarificationQuestions": ["请选择 Body"],
        }
        responses = [
            {
                "choices": [{"message": {
                    "content": "",
                    "reasoning_content": "inspect-first",
                    "tool_calls": [{
                        "id": "query-1",
                        "type": "function",
                        "function": {"name": "get_capabilities", "arguments": "{}"},
                    }],
                }}]
            },
            {
                "choices": [{"message": {
                    "content": "",
                    "reasoning_content": "now-plan",
                    "tool_calls": [{
                        "id": "plan-1",
                        "type": "function",
                        "function": {
                            "name": "propose_candidate_plan",
                            "arguments": json.dumps(candidate),
                        },
                    }],
                }}]
            },
        ]
        bodies = []

        def opener(req, timeout):
            bodies.append(json.loads(req.data.decode("utf-8")))
            return FakeHttpResponse(responses.pop(0))

        reply = DeepSeekProvider(opener=opener).plan(
            api_key="secret", prompt="test", context=context(), thinking=True
        )
        self.assertEqual(reply.candidate_plan.task_id, "task-1")
        second_messages = bodies[1]["messages"]
        self.assertEqual(second_messages[-2]["reasoning_content"], "inspect-first")
        self.assertEqual(second_messages[-1]["role"], "tool")
        self.assertEqual(second_messages[-1]["tool_call_id"], "query-1")

    def test_undisclosed_operation_contract_requires_bounded_revision(self) -> None:
        candidate = create_body_candidate()
        response = {
            "choices": [{"message": {
                "content": "",
                "reasoning_content": "plan",
                "tool_calls": [{
                    "id": "plan-1",
                    "type": "function",
                    "function": {
                        "name": "propose_candidate_plan",
                        "arguments": json.dumps(candidate),
                    },
                }],
            }}]
        }
        responses = [response, response]
        bodies = []

        def opener(req, timeout):
            bodies.append(json.loads(req.data.decode("utf-8")))
            return FakeHttpResponse(responses.pop(0))

        reply = DeepSeekProvider(opener=opener).plan(
            api_key="secret", prompt="创建 Body", context=create_body_context(), thinking=True
        )
        self.assertEqual(reply.candidate_plan.proposed_operations[0].kind, "create_body")
        revision = json.loads(bodies[1]["messages"][-1]["content"])
        self.assertEqual(revision["status"], "revision_required")
        self.assertEqual(
            revision["operationContracts"]["create_body"]["kind"],
            "create_body",
        )

    def test_explicit_operation_schema_call_avoids_revision_round(self) -> None:
        candidate = create_body_candidate()
        responses = [
            {
                "choices": [{"message": {
                    "content": "",
                    "reasoning_content": "inspect",
                    "tool_calls": [{
                        "id": "schema-1",
                        "type": "function",
                        "function": {
                            "name": "get_operation_schema",
                            "arguments": json.dumps({"kind": "create_body"}),
                        },
                    }],
                }}]
            },
            {
                "choices": [{"message": {
                    "content": "",
                    "reasoning_content": "plan",
                    "tool_calls": [{
                        "id": "plan-1",
                        "type": "function",
                        "function": {
                            "name": "propose_candidate_plan",
                            "arguments": json.dumps(candidate),
                        },
                    }],
                }}]
            },
        ]
        bodies = []

        def opener(req, timeout):
            bodies.append(json.loads(req.data.decode("utf-8")))
            return FakeHttpResponse(responses.pop(0))

        reply = DeepSeekProvider(opener=opener).plan(
            api_key="secret", prompt="创建 Body", context=create_body_context(), thinking=True
        )
        self.assertEqual(reply.candidate_plan.proposed_operations[0].kind, "create_body")
        schema_result = json.loads(bodies[1]["messages"][-1]["content"])
        self.assertEqual(schema_result["status"], "ok")
        self.assertEqual(len(bodies), 2)

    def test_policy_authorized_small_contract_set_is_preloaded_once(self) -> None:
        candidate = create_body_candidate()
        response = {
            "choices": [{"message": {
                "content": "",
                "reasoning_content": "preloaded contract is sufficient",
                "tool_calls": [{
                    "id": "plan-preloaded",
                    "type": "function",
                    "function": {
                        "name": "propose_candidate_plan",
                        "arguments": json.dumps(candidate),
                    },
                }],
            }}]
        }
        bodies = []

        def opener(req, timeout):
            bodies.append(json.loads(req.data.decode("utf-8")))
            return FakeHttpResponse(response)

        preloaded_context = ProviderContext(
            task_id="task-1",
            document_instance_id="doc-1",
            base_revision=0,
            objects=(),
            bound_refs=(),
            capabilities=("L2:create_body",),
            disclosure_categories=(
                "capability.operationContracts",
                "capability.schema",
            ),
        )
        reply = DeepSeekProvider(opener=opener).plan(
            api_key="secret",
            prompt="创建 Body",
            context=preloaded_context,
            thinking=True,
        )
        self.assertEqual(reply.candidate_plan.proposed_operations[0].kind, "create_body")
        self.assertEqual(len(bodies), 1)
        user_payload = json.loads(bodies[0]["messages"][1]["content"])
        self.assertEqual(
            user_payload["operationContracts"]["create_body"]["kind"],
            "create_body",
        )

    def test_continuation_preserves_disclosed_contracts_across_revision_request(self) -> None:
        candidate = create_body_candidate()
        response = {
            "choices": [{"message": {
                "content": "",
                "reasoning_content": "revised",
                "tool_calls": [{
                    "id": "plan-revised",
                    "type": "function",
                    "function": {
                        "name": "propose_candidate_plan",
                        "arguments": json.dumps(candidate),
                    },
                }],
            }}]
        }
        contract_result = {
            "status": "revision_required",
            "operationContracts": {"create_body": operation_contract("create_body")},
        }
        previous = [
            {
                "role": "assistant",
                "content": "",
                "reasoning_content": "previous",
                "tool_calls": [{
                    "id": "old-plan",
                    "type": "function",
                    "function": {
                        "name": "propose_candidate_plan",
                        "arguments": json.dumps(candidate),
                    },
                }],
            },
            {
                "role": "tool",
                "tool_call_id": "old-plan",
                "content": json.dumps(contract_result),
            },
        ]
        calls = []

        def opener(req, timeout):
            calls.append(json.loads(req.data.decode("utf-8")))
            return FakeHttpResponse(response)

        reply = DeepSeekProvider(opener=opener).plan(
            api_key="secret",
            prompt="根据本地诊断修订",
            context=create_body_context(),
            messages=previous,
            thinking=True,
        )
        self.assertEqual(reply.candidate_plan.proposed_operations[0].kind, "create_body")
        self.assertEqual(len(calls), 1)

    def test_disclosed_l3_recipe_expands_before_candidate_reaches_harness(self) -> None:
        raw = {
            "choices": [{"message": {
                "content": "",
                "reasoning_content": "use maintained recipe",
                "tool_calls": [{
                    "id": "recipe-1",
                    "type": "function",
                    "function": {
                        "name": "recipe_fully_constrained_rectangle_pad",
                        "arguments": json.dumps(rectangle_recipe_arguments()),
                    },
                }],
            }}]
        }
        captured = {}

        def opener(req, timeout):
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return FakeHttpResponse(raw)

        recipe_context = ProviderContext(
            task_id="task-1",
            document_instance_id="doc-1",
            base_revision=0,
            objects=(),
            bound_refs=(),
            capabilities=("L3:recipe_fully_constrained_rectangle_pad",),
            disclosure_categories=("capability.schema",),
        )
        reply = DeepSeekProvider(opener=opener).plan(
            api_key="secret",
            prompt="创建矩形凸台",
            context=recipe_context,
            thinking=True,
        )
        self.assertEqual(len(reply.candidate_plan.proposed_operations), 5)
        self.assertEqual(reply.candidate_plan.proposed_operations[-1].kind, "create_pad")
        tool_names = {
            item["function"]["name"] for item in captured["body"]["tools"]
        }
        self.assertIn("recipe_fully_constrained_rectangle_pad", tool_names)
        system_prompt = captured["body"]["messages"][0]["content"]
        self.assertIn("MUST call that recipe directly", system_prompt)
        self.assertIn("never invent a value", system_prompt)
        self.assertIn("divide millimetres by 1000", system_prompt)

    def test_exact_circular_flange_l2_sequence_is_redirected_to_maintained_recipe(self) -> None:
        recipe_arguments = circular_flange_recipe_arguments()
        bypass_candidate = expand_recipe(
            "recipe_circular_flange_hole_pattern",
            recipe_arguments,
            document_instance_id="doc-1",
            base_revision=0,
        ).to_dict()
        responses = [
            {
                "choices": [{"message": {
                    "content": "",
                    "reasoning_content": "rebuild it with low-level operations",
                    "tool_calls": [{
                        "id": "bypass-l2",
                        "type": "function",
                        "function": {
                            "name": "propose_candidate_plan",
                            "arguments": json.dumps(bypass_candidate),
                        },
                    }],
                }}]
            },
            {
                "choices": [{"message": {
                    "content": "",
                    "reasoning_content": "use maintained recipe",
                    "tool_calls": [{
                        "id": "flange-recipe",
                        "type": "function",
                        "function": {
                            "name": "recipe_circular_flange_hole_pattern",
                            "arguments": json.dumps(recipe_arguments),
                        },
                    }],
                }}]
            },
        ]
        bodies = []

        def opener(req, timeout):
            bodies.append(json.loads(req.data.decode("utf-8")))
            return FakeHttpResponse(responses.pop(0))

        capabilities = (
            "L3:recipe_circular_flange_hole_pattern",
            *(f"L2:{operation.kind}" for operation in expand_recipe(
                "recipe_circular_flange_hole_pattern",
                recipe_arguments,
                document_instance_id="doc-1",
                base_revision=0,
            ).proposed_operations),
        )
        recipe_context = ProviderContext(
            task_id="task-1",
            document_instance_id="doc-1",
            base_revision=0,
            objects=(),
            bound_refs=(),
            capabilities=capabilities,
            disclosure_categories=("capability.schema",),
        )
        reply = DeepSeekProvider(opener=opener).plan(
            api_key="secret",
            prompt="创建六孔圆法兰",
            context=recipe_context,
            thinking=True,
        )
        self.assertEqual(len(bodies), 2)
        self.assertEqual(bodies[1]["tool_choice"], "auto")
        revision = json.loads(bodies[1]["messages"][-1]["content"])
        self.assertEqual(revision["status"], "revision_required")
        self.assertEqual(revision["recipe"], "recipe_circular_flange_hole_pattern")
        kinds = tuple(operation.kind for operation in reply.candidate_plan.proposed_operations)
        self.assertIn("create_hole", kinds)
        self.assertEqual(kinds[-1], "create_polar_pattern")

    def test_rectangular_pad_hole_pattern_is_not_misclassified_as_circular_flange(self) -> None:
        recipe_arguments = circular_flange_recipe_arguments()
        raw = expand_recipe(
            "recipe_circular_flange_hole_pattern",
            recipe_arguments,
            document_instance_id="doc-1",
            base_revision=0,
        ).to_dict()
        raw["proposedOperations"][2]["arguments"]["geometry"] = [{
            "kind": "rectangle",
            "geometryId": "BaseRectangle",
            "origin": {
                "x": {"dimension": "length", "siValue": "-0.04"},
                "y": {"dimension": "length", "siValue": "-0.04"},
            },
            "width": {"dimension": "length", "siValue": "0.08"},
            "height": {"dimension": "length", "siValue": "0.08"},
        }]
        candidate = CandidatePlan.from_dict(raw)
        self.assertIsNone(
            _required_maintained_recipe(
                candidate,
                ("recipe_circular_flange_hole_pattern",),
            )
        )

    def test_context_bound_l3_recipe_uses_local_document_identity(self) -> None:
        raw = {
            "choices": [{"message": {
                "content": "",
                "reasoning_content": "use maintained pocket recipe",
                "tool_calls": [{
                    "id": "recipe-pocket-1",
                    "type": "function",
                    "function": {
                        "name": "recipe_base_pad_pocket",
                        "arguments": json.dumps(base_pad_pocket_recipe_arguments()),
                    },
                }],
            }}]
        }
        captured = {}

        def opener(req, timeout):
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return FakeHttpResponse(raw)

        recipe_context = ProviderContext(
            task_id="task-1",
            document_instance_id="doc-local-bound",
            base_revision=4,
            objects=(),
            bound_refs=(),
            capabilities=("L3:recipe_base_pad_pocket",),
            disclosure_categories=("capability.schema",),
        )
        reply = DeepSeekProvider(opener=opener).plan(
            api_key="secret",
            prompt="创建基础凸台和中心凹槽",
            context=recipe_context,
            thinking=True,
        )
        self.assertEqual(len(reply.candidate_plan.proposed_operations), 9)
        support = reply.candidate_plan.proposed_operations[5].arguments["supportPlane"]
        self.assertEqual(support["documentInstanceId"], "doc-local-bound")
        self.assertEqual(support["baseRevision"], 4)
        self.assertEqual(support["objectName"], "Pad")
        self.assertEqual(support["mappedElement"], "Face6")
        tool_names = {
            item["function"]["name"] for item in captured["body"]["tools"]
        }
        self.assertIn("recipe_base_pad_pocket", tool_names)

    def test_invalid_l3_recipe_arguments_are_revised_in_same_tool_conversation(self) -> None:
        invalid = rectangle_recipe_arguments()
        invalid.pop("width")
        responses = [
            {
                "choices": [{"message": {
                    "content": "",
                    "reasoning_content": "missing one field",
                    "tool_calls": [{
                        "id": "recipe-invalid",
                        "type": "function",
                        "function": {
                            "name": "recipe_fully_constrained_rectangle_pad",
                            "arguments": json.dumps(invalid),
                        },
                    }],
                }}]
            },
            {
                "choices": [{"message": {
                    "content": "",
                    "reasoning_content": "corrected locally rejected call",
                    "tool_calls": [{
                        "id": "recipe-corrected",
                        "type": "function",
                        "function": {
                            "name": "recipe_fully_constrained_rectangle_pad",
                            "arguments": json.dumps(rectangle_recipe_arguments()),
                        },
                    }],
                }}]
            },
        ]
        bodies = []

        def opener(req, timeout):
            bodies.append(json.loads(req.data.decode("utf-8")))
            return FakeHttpResponse(responses.pop(0))

        recipe_context = ProviderContext(
            task_id="task-1",
            document_instance_id="doc-1",
            base_revision=0,
            objects=(),
            bound_refs=(),
            capabilities=("L3:recipe_fully_constrained_rectangle_pad",),
            disclosure_categories=("capability.schema",),
        )
        reply = DeepSeekProvider(opener=opener).plan(
            api_key="secret",
            prompt="创建矩形凸台",
            context=recipe_context,
            thinking=True,
        )
        self.assertEqual(len(reply.candidate_plan.proposed_operations), 5)
        self.assertEqual(len(bodies), 2)
        revision = json.loads(bodies[1]["messages"][-1]["content"])
        self.assertEqual(revision["status"], "revision_required")
        self.assertEqual(revision["code"], ErrorCode.INVALID_SCHEMA.value)
        self.assertEqual(revision["recipe"], "recipe_fully_constrained_rectangle_pad")
        self.assertEqual(
            bodies[1]["messages"][-2]["reasoning_content"],
            "missing one field",
        )

    def test_plain_text_response_forces_schema_tool_without_parsing_prose(self) -> None:
        candidate = {
            "schemaVersion": SCHEMA_VERSION,
            "taskId": "task-1",
            "summary": "需要澄清",
            "proposedOperations": [],
            "clarificationQuestions": ["请提供尺寸"],
        }
        responses = [
            {
                "choices": [{"message": {
                    "content": "自由文本不能成为计划",
                    "reasoning_content": "first attempt",
                }}]
            },
            {
                "choices": [{"message": {
                    "content": "",
                    "reasoning_content": "forced tool",
                    "tool_calls": [{
                        "id": "plan-forced",
                        "type": "function",
                        "function": {
                            "name": "propose_candidate_plan",
                            "arguments": json.dumps(candidate),
                        },
                    }],
                }}]
            },
        ]
        bodies = []

        def opener(req, timeout):
            bodies.append(json.loads(req.data.decode("utf-8")))
            return FakeHttpResponse(responses.pop(0))

        reply = DeepSeekProvider(opener=opener).plan(
            api_key="secret", prompt="test", context=context(), thinking=True
        )
        self.assertEqual(reply.candidate_plan.clarification_questions, ("请提供尺寸",))
        self.assertEqual(bodies[0]["tool_choice"], "auto")
        self.assertEqual(bodies[1]["tool_choice"], "auto")
        self.assertNotIn("自由文本不能成为计划", json.dumps(bodies[1], ensure_ascii=False))
