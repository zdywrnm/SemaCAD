from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Callable, Mapping, Sequence
from urllib import error, request

from semacad_core.errors import ErrorCode, SemaError
from semacad_core.protocol import CandidatePlan, ProviderContext, SCHEMA_VERSION


DEEPSEEK_ENDPOINT = "https://api.deepseek.com/chat/completions"
DEFAULT_MODEL = "deepseek-v4-pro"
MAX_PROVIDER_RESPONSE_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class ProviderReply:
    candidate_plan: CandidatePlan
    assistant_message: Mapping[str, Any]
    model: str
    continuation_messages: tuple[Mapping[str, Any], ...] = ()


def candidate_plan_tool() -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": "propose_candidate_plan",
            "description": (
                "Return a semaCAD CandidatePlan. Ask clarification questions instead of "
                "guessing dimensions, references, planes, or directions. Never claim a commit."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "schemaVersion",
                    "taskId",
                    "summary",
                    "proposedOperations",
                    "clarificationQuestions",
                ],
                "properties": {
                    "schemaVersion": {"type": "string", "const": SCHEMA_VERSION},
                    "taskId": {"type": "string"},
                    "summary": {"type": "string"},
                    "proposedOperations": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["kind", "targetBody", "arguments"],
                            "properties": {
                                "kind": {"type": "string"},
                                "targetBody": {"type": "string"},
                                "arguments": {"type": "object"},
                                "readRefs": {"type": "array", "items": {"type": "object"}},
                                "writeNames": {"type": "array", "items": {"type": "string"}},
                            },
                        },
                    },
                    "clarificationQuestions": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    }


def readonly_tools() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "inspect_disclosed_object",
                "description": "Read one object already present in ProviderContext by exact Name.",
                "parameters": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["name"],
                    "properties": {"name": {"type": "string"}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_capabilities",
                "description": "Read the capability names available for this task.",
                "parameters": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {},
                },
            },
        },
    ]


def _readonly_result(call: Mapping[str, Any], context: ProviderContext) -> dict[str, Any]:
    try:
        name = call["function"]["name"]
        arguments = json.loads(call["function"]["arguments"])
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "malformed read-only tool call") from exc
    if not isinstance(arguments, dict):
        raise SemaError(ErrorCode.INVALID_SCHEMA, "read-only tool arguments must be an object")
    if name == "get_capabilities":
        if arguments:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "get_capabilities rejects arguments")
        return {"capabilities": list(context.capabilities)}
    if name == "inspect_disclosed_object":
        if set(arguments) != {"name"} or not isinstance(arguments["name"], str):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "inspect_disclosed_object requires exact name")
        matches = [item for item in context.objects if item.get("name") == arguments["name"]]
        if len(matches) != 1:
            return {"status": "not_disclosed", "name": arguments["name"]}
        return {"status": "ok", "object": dict(matches[0])}
    raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, f"unsupported model tool: {name}")


class DeepSeekProvider:
    def __init__(
        self,
        *,
        endpoint: str = DEEPSEEK_ENDPOINT,
        model: str = DEFAULT_MODEL,
        timeout_seconds: float = 45.0,
        opener: Callable[..., Any] = request.urlopen,
    ) -> None:
        if endpoint != DEEPSEEK_ENDPOINT:
            raise ValueError("DeepSeek production adapter uses the verified HTTPS endpoint only")
        self.endpoint = endpoint
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.opener = opener

    def plan(
        self,
        *,
        api_key: str,
        prompt: str,
        context: ProviderContext,
        messages: Sequence[Mapping[str, Any]] = (),
        thinking: bool = True,
    ) -> ProviderReply:
        if not api_key:
            raise SemaError(ErrorCode.VALIDATION_FAILED, "DeepSeek API Key is not configured")
        system_message = {
            "role": "system",
            "content": (
                "You are semaCAD's planning model. You may only propose operations from "
                "the supplied capabilities. The local Harness validates and simulates all "
                "operations. Confirmation, file access, save, export, shell, network and "
                "commit are unavailable to you. You may call read-only context tools, then "
                "must call propose_candidate_plan exactly once."
            ),
        }
        user_message = {
            "role": "user",
            "content": json.dumps(
                {"prompt": prompt, "providerContext": context.to_dict()},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
        prior_messages = [dict(item) for item in messages]
        conversation = [system_message, *prior_messages, user_message]
        tools = [*readonly_tools(), candidate_plan_tool()]
        for _ in range(6):
            payload: dict[str, Any] = {
                "model": self.model,
                "messages": conversation,
                "tools": tools,
                "tool_choice": "auto",
                "stream": False,
            }
            if thinking:
                payload["thinking"] = {"type": "enabled"}
                payload["reasoning_effort"] = "high"
            encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            http_request = request.Request(
                self.endpoint,
                data=encoded,
                method="POST",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "User-Agent": "semaCAD/0.1",
                },
            )
            try:
                with self.opener(http_request, timeout=self.timeout_seconds) as response:
                    response_bytes = response.read(MAX_PROVIDER_RESPONSE_BYTES + 1)
                    if len(response_bytes) > MAX_PROVIDER_RESPONSE_BYTES:
                        raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek response exceeds size limit")
                    raw = json.loads(response_bytes.decode("utf-8"))
            except error.HTTPError as exc:
                raise SemaError(ErrorCode.PROVIDER_ERROR, f"DeepSeek HTTP {exc.code}") from exc
            except (error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek request failed") from exc
            try:
                message = raw["choices"][0]["message"]
                calls = message["tool_calls"]
                if not isinstance(calls, list) or not calls:
                    raise TypeError
            except (KeyError, IndexError, TypeError) as exc:
                raise SemaError(ErrorCode.INVALID_SCHEMA, "DeepSeek did not return tool calls") from exc
            assistant = {
                "role": "assistant",
                "content": message.get("content"),
                "reasoning_content": message.get("reasoning_content"),
                "tool_calls": calls,
            }
            conversation.append(assistant)
            plan: CandidatePlan | None = None
            for call in calls:
                try:
                    tool_name = call["function"]["name"]
                    tool_call_id = call["id"]
                except (KeyError, TypeError) as exc:
                    raise SemaError(ErrorCode.INVALID_SCHEMA, "malformed DeepSeek tool call") from exc
                if tool_name == "propose_candidate_plan":
                    try:
                        plan = CandidatePlan.from_dict(json.loads(call["function"]["arguments"]))
                    except (KeyError, TypeError, json.JSONDecodeError) as exc:
                        raise SemaError(ErrorCode.INVALID_SCHEMA, "invalid CandidatePlan tool arguments") from exc
                    result = {
                        "status": "received_by_local_harness",
                        "candidatePlan": plan.to_dict(),
                    }
                else:
                    result = _readonly_result(call, context)
                conversation.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call_id,
                        "content": json.dumps(result, ensure_ascii=False, separators=(",", ":")),
                    }
                )
            if plan is not None:
                if plan.task_id != context.task_id:
                    raise SemaError(ErrorCode.INVALID_SCHEMA, "CandidatePlan taskId does not match ProviderContext")
                return ProviderReply(
                    plan,
                    assistant,
                    self.model,
                    tuple(conversation[1:]),
                )
        raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek exceeded read-only tool round limit")


class PreviewMockProvider:
    """Contract-only adapter for providers not yet verified for V1."""

    def __init__(self, name: str) -> None:
        self.name = name

    def plan(self, **_: Any) -> ProviderReply:
        raise SemaError(
            ErrorCode.UNSUPPORTED_OPERATION,
            f"{self.name} adapter is preview-only and cannot make network requests",
        )
