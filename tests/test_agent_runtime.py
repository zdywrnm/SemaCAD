from __future__ import annotations

import json
import unittest

from semacad_agent.keychain import MemoryCredentialStore
from semacad_agent.providers import DeepSeekProvider, PreviewMockProvider, ProviderReply
from semacad_agent.runtime import AgentRuntimeService
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.protocol import CandidatePlan, ProviderContext, SCHEMA_VERSION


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


class FakeProvider:
    def plan(self, **_: object) -> ProviderReply:
        plan = CandidatePlan(
            task_id="task-1",
            summary="需要补充尺寸",
            proposed_operations=(),
            clarification_questions=("凸台高度是多少？",),
        )
        return ProviderReply(plan, {"role": "assistant", "reasoning_content": "private"}, "fake", ())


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
        service = AgentRuntimeService(MemoryCredentialStore({"deepseek": "secret"}), {"deepseek": FakeProvider()})
        result = service.dispatch(
            "provider.plan",
            {"provider": "deepseek", "prompt": "做一个零件", "context": context().to_dict()},
        )
        self.assertEqual(result["candidatePlan"]["taskId"], "task-1")
        self.assertEqual(result["candidatePlan"]["clarificationQuestions"], ["凸台高度是多少？"])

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
        with self.assertRaises(SemaError) as caught:
            provider.plan(api_key="secret", prompt="test", context=context())
        self.assertEqual(caught.exception.code, ErrorCode.PROVIDER_ERROR)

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
