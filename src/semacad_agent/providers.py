from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import socket
import ssl
import time
from typing import Any, Callable, Mapping, Sequence
from urllib import error, request

from semacad_core.errors import ErrorCode, SemaError
from semacad_core.conversation import (
    AppHelpContext,
    AssistantReply,
    Clarification,
    ConversationResult,
    ModelingIntent,
    conversation_result_from_dict,
    sanitize_visible_message,
)
from semacad_core.protocol import (
    CandidatePlan,
    ProviderContext,
    SCHEMA_VERSION,
    SUPPORTED_OPERATION_KINDS,
)
from semacad_core.recipes import RECIPE_NAMES, expand_recipe, recipe_tool


DEEPSEEK_ENDPOINT = "https://api.deepseek.com/chat/completions"
DEFAULT_MODEL = "deepseek-v4-flash"
DEFAULT_REASONING_EFFORT = "high"
SUPPORTED_REASONING_EFFORTS = frozenset({"low", "high", "max"})
MAX_PROVIDER_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_PROVIDER_PLANNING_SECONDS = 240.0
MAX_PRELOADED_OPERATION_CONTRACTS = 8

CIRCULAR_FLANGE_L2_SEQUENCES = frozenset(
    {
        (
            "create_body",
            "create_sketch",
            "add_sketch_geometry",
            "add_sketch_constraints",
            "create_pad",
            "create_sketch",
            "add_sketch_geometry",
            "add_sketch_constraints",
            "create_hole",
            "create_polar_pattern",
        ),
        (
            "create_body",
            "create_sketch",
            "add_sketch_geometry",
            "add_sketch_constraints",
            "create_pad",
            "create_sketch",
            "add_sketch_geometry",
            "add_sketch_constraints",
            "create_pocket",
            "create_polar_pattern",
        ),
    }
)


OPERATION_SEMANTIC_RULES: Mapping[str, tuple[str, ...]] = {
    "create_body": (
        "For a new document, create_body must be the first operation and nameHint must equal targetBody.",
    ),
    "create_sketch": (
        "A standard-plane sketch uses supportPlane XY_Plane, XZ_Plane, or YZ_Plane and mapMode FlatFace.",
    ),
    "add_sketch_geometry": (
        "A rectangle with geometryId R expands to R.edge0, R.edge1, R.edge2, and R.edge3 for constraints.",
        "A closed polyline with geometryId P expands to P.edge0 through P.edgeN in point order.",
    ),
    "add_sketch_constraints": (
        "Every constraintId must be unique and stable; references use the aliases created by add_sketch_geometry.",
        "The final Agent-edited sketch must be fully constrained, including position and dimensions.",
    ),
    "create_pad": (
        "sketch must name the fully constrained profile created earlier in the same targetBody.",
    ),
}


def _open_with_native_trust(http_request: request.Request, *, timeout: float):
    # The locked FreeCAD Python runtime bundles pip's truststore 0.10.4. Its
    # macOS backend validates with Security.framework, so user/admin managed
    # roots work without disabling verification or exporting Keychain data.
    try:
        from truststore import SSLContext
    except ImportError:
        from pip._vendor.truststore import SSLContext

    context = SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return request.urlopen(http_request, timeout=timeout, context=context)


@lru_cache(maxsize=1)
def _protocol_schema() -> Mapping[str, Any]:
    source = Path(__file__).resolve()
    for parent in source.parents:
        candidates = (
            parent / "schemas" / "semacad.protocol.v1.schema.json",
            parent / "share" / "semaCAD" / "schemas" / "semacad.protocol.v1.schema.json",
        )
        for candidate in candidates:
            if candidate.is_file():
                raw = json.loads(candidate.read_text(encoding="utf-8"))
                if raw.get("$id") != "https://semacad.local/schemas/semacad.protocol.v1.schema.json":
                    raise RuntimeError("unexpected semaCAD protocol schema identity")
                return raw
    raise RuntimeError("versioned semaCAD protocol schema is missing")


@lru_cache(maxsize=None)
def operation_contract(kind: str) -> Mapping[str, Any]:
    if kind not in SUPPORTED_OPERATION_KINDS:
        raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, f"unsupported operation schema: {kind}")
    schema = _protocol_schema()
    definitions = schema["$defs"]
    operation = definitions["Operation"]
    arguments_schema: Mapping[str, Any] | None = None
    for condition in operation["allOf"]:
        if condition["if"]["properties"]["kind"].get("const") == kind:
            arguments_schema = condition["then"]["properties"]["arguments"]
            break
    if arguments_schema is None:
        raise RuntimeError(f"operation schema is missing for {kind}")

    referenced: dict[str, Any] = {}

    def collect(value: Any) -> None:
        if isinstance(value, Mapping):
            reference = value.get("$ref")
            if isinstance(reference, str) and reference.startswith("#/$defs/"):
                name = reference.removeprefix("#/$defs/")
                if name not in referenced:
                    referenced[name] = definitions[name]
                    collect(definitions[name])
            for item in value.values():
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(arguments_schema)
    return {
        "kind": kind,
        "operationEnvelope": {
            "required": ["kind", "targetBody", "arguments", "readRefs", "writeNames"],
            "additionalProperties": False,
        },
        "argumentsSchema": arguments_schema,
        "$defs": referenced,
        "rules": [
            "Use SI decimal strings in Quantity.siValue; never emit JSON floats for dimensions.",
            "Use readRefs=[] when no disclosed SemaRef is required.",
            "writeNames must include every object created or modified by the operation.",
            "Every Agent-edited sketch must be fully constrained.",
            *OPERATION_SEMANTIC_RULES.get(kind, ()),
        ],
    }


@dataclass(frozen=True, slots=True)
class ProviderReply:
    candidate_plan: CandidatePlan
    assistant_message: Mapping[str, Any]
    model: str
    continuation_messages: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class TurnReply:
    result: ConversationResult
    model: str


def conversation_result_tools() -> list[dict[str, Any]]:
    shared = {
        "type": "object",
        "additionalProperties": False,
    }
    return [
        {
            "type": "function",
            "function": {
                "name": "reply_to_user",
                "description": (
                    "Answer a greeting, semaCAD usage question, CAD teaching question, or other "
                    "non-modeling conversation. Do not promote tutorials or hypothetical requests."
                ),
                "parameters": {
                    **shared,
                    "required": ["message"],
                    "properties": {"message": {"type": "string", "minLength": 1}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "ask_clarification",
                "description": (
                    "Ask one conversational clarification when intent is genuinely ambiguous. "
                    "Do not assume that a CAD question requests a document change."
                ),
                "parameters": {
                    **shared,
                    "required": ["question"],
                    "properties": {"question": {"type": "string", "minLength": 1}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "promote_modeling_intent",
                "description": (
                    "Use only for an explicit request to create or modify the user's current CAD "
                    "document. General how-to questions, negated requests and hypotheticals must "
                    "not be promoted."
                ),
                "parameters": {
                    **shared,
                    "required": ["normalizedPrompt"],
                    "properties": {
                        "normalizedPrompt": {"type": "string", "minLength": 1}
                    },
                },
            },
        },
    ]


def _conversation_result_from_tool_call(call: Mapping[str, Any]) -> ConversationResult:
    try:
        name = call["function"]["name"]
        arguments = json.loads(call["function"]["arguments"])
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "malformed conversation tool call") from error
    if not isinstance(arguments, dict):
        raise SemaError(ErrorCode.INVALID_SCHEMA, "conversation tool arguments must be an object")
    kinds = {
        "reply_to_user": "assistant_reply",
        "ask_clarification": "clarification",
        "promote_modeling_intent": "modeling_intent",
    }
    try:
        kind = kinds[name]
    except KeyError as error:
        raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, "unsupported conversation result tool") from error
    return conversation_result_from_dict({"kind": kind, **arguments})


def _visible_history(messages: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    if len(messages) > 40:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "visible conversation history is too large")
    visible: list[dict[str, str]] = []
    for message in messages:
        if set(message) != {"role", "content"}:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "visible conversation message fields are invalid")
        role = message.get("role")
        content = message.get("content")
        if role not in {"user", "assistant"} or not isinstance(content, str) or not content.strip():
            raise SemaError(ErrorCode.INVALID_SCHEMA, "visible conversation message is invalid")
        visible.append({"role": role, "content": sanitize_visible_message(content.strip())})
    return visible


def candidate_plan_tool(
    allowed_kinds: Sequence[str] = tuple(sorted(SUPPORTED_OPERATION_KINDS)),
) -> dict[str, Any]:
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
                            "additionalProperties": False,
                            "required": [
                                "kind",
                                "targetBody",
                                "arguments",
                                "readRefs",
                                "writeNames",
                            ],
                            "properties": {
                                "kind": {"enum": sorted(allowed_kinds)},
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


def _required_maintained_recipe(
    candidate: CandidatePlan,
    disclosed_recipes: Sequence[str],
) -> str | None:
    recipe = "recipe_circular_flange_hole_pattern"
    if recipe not in disclosed_recipes:
        return None
    operations = candidate.proposed_operations
    kinds = tuple(operation.kind for operation in candidate.proposed_operations)
    if kinds not in CIRCULAR_FLANGE_L2_SEQUENCES:
        return None
    if len({operation.target_body for operation in operations}) != 1:
        return None
    base_geometry = operations[2].arguments.get("geometry")
    hole_geometry = operations[6].arguments.get("geometry")
    if (
        isinstance(base_geometry, list)
        and len(base_geometry) == 1
        and base_geometry[0].get("kind") == "circle"
        and isinstance(hole_geometry, list)
        and len(hole_geometry) == 1
        and hole_geometry[0].get("kind") == "circle"
    ):
        return recipe
    return None


def readonly_tools() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "get_operation_schema",
                "description": (
                    "Read the exact versioned arguments contract for one disclosed L2 operation. "
                    "Call before proposing that operation."
                ),
                "parameters": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["kind"],
                    "properties": {"kind": {"enum": sorted(SUPPORTED_OPERATION_KINDS)}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "inspect_document",
                "description": "Read identity-only summary of the disclosed document context.",
                "parameters": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "inspect_object",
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
                "name": "inspect_selection",
                "description": "Read only the stable references explicitly bound to this task.",
                "parameters": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_diagnostics",
                "description": "Read diagnostics already disclosed for task objects.",
                "parameters": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "inspect_sketch_constraints",
                "description": "Read disclosed native constraints for one exact Sketch Name.",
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
    capabilities = {item.split(":", 1)[-1] for item in context.capabilities}
    if name == "get_capabilities":
        if arguments:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "get_capabilities rejects arguments")
        return {"capabilities": list(context.capabilities)}
    if name == "get_operation_schema":
        if set(arguments) != {"kind"} or not isinstance(arguments["kind"], str):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "get_operation_schema requires exact kind")
        kind = arguments["kind"]
        if kind not in capabilities:
            return {"status": "not_disclosed", "kind": kind}
        return {"status": "ok", "contract": operation_contract(kind)}
    if name == "inspect_document":
        if arguments:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "inspect_document rejects arguments")
        if name not in capabilities:
            return {"status": "not_disclosed"}
        return {
            "status": "ok",
            "documentInstanceId": context.document_instance_id,
            "baseRevision": context.base_revision,
            "disclosedObjectNames": [item.get("name") for item in context.objects],
            "boundSelectionCount": len(context.bound_refs),
        }
    if name == "inspect_object":
        if set(arguments) != {"name"} or not isinstance(arguments["name"], str):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "inspect_object requires exact name")
        if name not in capabilities:
            return {"status": "not_disclosed", "name": arguments["name"]}
        matches = [item for item in context.objects if item.get("name") == arguments["name"]]
        if len(matches) != 1:
            return {"status": "not_disclosed", "name": arguments["name"]}
        return {"status": "ok", "object": dict(matches[0])}
    if name == "inspect_selection":
        if arguments:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "inspect_selection rejects arguments")
        if name not in capabilities:
            return {"status": "not_disclosed"}
        return {
            "status": "ok",
            "boundRefs": [item.to_dict() for item in context.bound_refs],
        }
    if name == "get_diagnostics":
        if arguments:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "get_diagnostics rejects arguments")
        if name not in capabilities:
            return {"status": "not_disclosed"}
        diagnostics = [
            {"objectName": item.get("name"), "diagnostic": diagnostic}
            for item in context.objects
            for diagnostic in item.get("diagnostics", [])
            if isinstance(diagnostic, str)
        ]
        return {"status": "ok", "diagnostics": diagnostics}
    if name == "inspect_sketch_constraints":
        if set(arguments) != {"name"} or not isinstance(arguments["name"], str):
            raise SemaError(
                ErrorCode.INVALID_SCHEMA,
                "inspect_sketch_constraints requires exact name",
            )
        if name not in capabilities:
            return {"status": "not_disclosed", "name": arguments["name"]}
        matches = [
            item
            for item in context.objects
            if item.get("name") == arguments["name"]
            and item.get("typeId") == "Sketcher::SketchObject"
        ]
        if len(matches) != 1:
            return {"status": "not_disclosed", "name": arguments["name"]}
        properties = matches[0].get("properties", {})
        if not isinstance(properties, dict) or "Constraints" not in properties:
            return {"status": "not_disclosed", "name": arguments["name"]}
        return {
            "status": "ok",
            "name": arguments["name"],
            "fullyConstrained": properties.get("FullyConstrained"),
            "constraints": properties["Constraints"],
        }
    raise SemaError(ErrorCode.UNSUPPORTED_OPERATION, f"unsupported model tool: {name}")


def _disclosed_contracts_from_messages(
    messages: Sequence[Mapping[str, Any]],
) -> set[str]:
    disclosed: set[str] = set()
    for message in messages:
        if message.get("role") != "tool" or not isinstance(message.get("content"), str):
            continue
        try:
            result = json.loads(message["content"])
        except json.JSONDecodeError:
            continue
        if not isinstance(result, dict):
            continue
        contract = result.get("contract")
        if (
            result.get("status") == "ok"
            and isinstance(contract, dict)
            and isinstance(contract.get("kind"), str)
        ):
            disclosed.add(contract["kind"])
        contracts = result.get("operationContracts")
        if result.get("status") == "revision_required" and isinstance(contracts, dict):
            disclosed.update(
                kind
                for kind, value in contracts.items()
                if kind in SUPPORTED_OPERATION_KINDS and isinstance(value, dict)
            )
    return disclosed


class DeepSeekProvider:
    def __init__(
        self,
        *,
        endpoint: str = DEEPSEEK_ENDPOINT,
        model: str = DEFAULT_MODEL,
        timeout_seconds: float = 90.0,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        if endpoint != DEEPSEEK_ENDPOINT:
            raise ValueError("DeepSeek production adapter uses the verified HTTPS endpoint only")
        self.endpoint = endpoint
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.opener = opener or _open_with_native_trust

    def turn(
        self,
        *,
        api_key: str,
        prompt: str,
        app_help_context: AppHelpContext,
        messages: Sequence[Mapping[str, Any]] = (),
        reasoning_effort: str = DEFAULT_REASONING_EFFORT,
    ) -> TurnReply:
        """Route one visible conversation turn without exposing CAD or write tools."""

        if not api_key:
            raise SemaError(ErrorCode.VALIDATION_FAILED, "DeepSeek API Key is not configured")
        if reasoning_effort not in SUPPORTED_REASONING_EFFORTS:
            raise SemaError(
                ErrorCode.INVALID_SCHEMA,
                "DeepSeek reasoning effort must be low, high, or max",
            )
        visible_history = _visible_history(messages)
        current_prompt = sanitize_visible_message(prompt.strip())
        if not current_prompt:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Conversation prompt must not be empty")
        conversation: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "You are Sema Agent, semaCAD's conversational assistant. You can answer "
                    "greetings, explain semaCAD, and teach CAD concepts and workflows. Use only "
                    "the public AppHelpContext supplied by the application; you have no document "
                    "snapshot, operation schema, file access, write tool, Shadow tool, approval "
                    "authority, shell, or network tool. Return exactly one provided result tool. "
                    "Only promote_modeling_intent when the user explicitly asks to create or "
                    "modify their current CAD model. A how-to question, tutorial request, "
                    "hypothetical, negated request, greeting, or app-help question is not a "
                    "modeling intent. If intent is truly ambiguous, ask one concise clarification. "
                    "Never claim that a document was changed or that a local trial succeeded."
                ),
            },
            *visible_history,
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "message": current_prompt,
                        "appHelpContext": app_help_context.to_dict(),
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
        ]
        tools = conversation_result_tools()
        deadline = time.monotonic() + MAX_PROVIDER_PLANNING_SECONDS
        revisions = 0
        for _ in range(4):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek conversation deadline timed out")
            payload: dict[str, Any] = {
                "model": self.model,
                "messages": conversation,
                "tools": tools,
                # DeepSeek Thinking rejects tool_choice="required". Keep the
                # strict tools available and constrain retries through the
                # protocol prompt while leaving selection in supported auto mode.
                "tool_choice": "auto",
                "stream": False,
                "thinking": {"type": "enabled"},
                "reasoning_effort": reasoning_effort,
            }
            raw = self._request(payload, api_key=api_key, remaining=remaining)
            try:
                message = raw["choices"][0]["message"]
                if not isinstance(message, dict):
                    raise TypeError
            except (KeyError, IndexError, TypeError) as error:
                raise SemaError(
                    ErrorCode.INVALID_SCHEMA,
                    "DeepSeek response message is invalid",
                ) from error
            calls = message.get("tool_calls")
            assistant = {
                "role": "assistant",
                "content": message.get("content"),
                "reasoning_content": message.get("reasoning_content"),
            }
            if calls is None or calls == []:
                # Prose is never interpreted as a result. Its private reasoning is only
                # replayed inside this in-memory request loop and is discarded on return.
                conversation.append(assistant)
                conversation.append(
                    {
                        "role": "user",
                        "content": "Return exactly one schema-constrained result tool now.",
                    }
                )
                continue
            if not isinstance(calls, list) or len(calls) != 1:
                raise SemaError(
                    ErrorCode.INVALID_SCHEMA,
                    "DeepSeek must return exactly one conversation result tool",
                )
            assistant["tool_calls"] = calls
            conversation.append(assistant)
            try:
                result = _conversation_result_from_tool_call(calls[0])
            except SemaError as error:
                revisions += 1
                if revisions > 2:
                    raise SemaError(
                        ErrorCode.PROVIDER_ERROR,
                        "DeepSeek exceeded conversation result revision limit",
                    ) from error
                try:
                    tool_call_id = calls[0]["id"]
                except (KeyError, TypeError) as malformed:
                    raise SemaError(
                        ErrorCode.INVALID_SCHEMA,
                        "malformed conversation tool call",
                    ) from malformed
                conversation.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call_id,
                        "content": json.dumps(
                            {
                                "status": "revision_required",
                                "code": ErrorCode.INVALID_SCHEMA.value,
                                "diagnostic": "Return exactly the fields declared by the selected tool.",
                            },
                            separators=(",", ":"),
                        ),
                    }
                )
                continue
            # Do not return the assistant message or continuation: that would let raw
            # reasoning escape this one Provider protocol execution.
            return TurnReply(result=result, model=self.model)
        raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek exceeded conversation tool round limit")

    def _request(
        self,
        payload: Mapping[str, Any],
        *,
        api_key: str,
        remaining: float,
    ) -> Mapping[str, Any]:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        http_request = request.Request(
            self.endpoint,
            data=encoded,
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "semaCAD/0.2",
            },
        )
        try:
            with self.opener(
                http_request,
                timeout=min(self.timeout_seconds, max(0.1, remaining)),
            ) as response:
                response_bytes = response.read(MAX_PROVIDER_RESPONSE_BYTES + 1)
                if len(response_bytes) > MAX_PROVIDER_RESPONSE_BYTES:
                    raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek response exceeds size limit")
                raw = json.loads(response_bytes.decode("utf-8"))
                if not isinstance(raw, dict):
                    raise SemaError(ErrorCode.INVALID_SCHEMA, "DeepSeek response must be an object")
                return raw
        except error.HTTPError as exc:
            raise SemaError(ErrorCode.PROVIDER_ERROR, f"DeepSeek HTTP {exc.code}") from exc
        except error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, ssl.SSLCertVerificationError):
                message = "DeepSeek TLS certificate verification failed"
            elif isinstance(reason, (TimeoutError, socket.timeout)):
                message = "DeepSeek request timed out"
            elif isinstance(reason, socket.gaierror):
                message = "DeepSeek DNS lookup failed"
            else:
                message = "DeepSeek connection failed"
            raise SemaError(ErrorCode.PROVIDER_ERROR, message) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek request timed out") from exc
        except json.JSONDecodeError as exc:
            raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek request failed") from exc

    def plan(
        self,
        *,
        api_key: str,
        prompt: str,
        context: ProviderContext,
        messages: Sequence[Mapping[str, Any]] = (),
        thinking: bool = True,
        reasoning_effort: str = DEFAULT_REASONING_EFFORT,
    ) -> ProviderReply:
        if not api_key:
            raise SemaError(ErrorCode.VALIDATION_FAILED, "DeepSeek API Key is not configured")
        if reasoning_effort not in SUPPORTED_REASONING_EFFORTS:
            raise SemaError(
                ErrorCode.INVALID_SCHEMA,
                "DeepSeek reasoning effort must be low, high, or max",
            )
        system_message = {
            "role": "system",
            "content": (
                "You are semaCAD's planning model. You may only propose operations from "
                "the supplied capabilities. The local Harness validates and simulates all "
                "operations. Confirmation, file access, save, export, shell, network and "
                "commit are unavailable to you. You may call read-only context tools, then "
                "must call exactly one terminal planning tool. Use propose_candidate_plan for "
                "L2 operations, or one disclosed L3 recipe tool for its maintained combination. "
                "A disclosed L3 recipe is the authoritative implementation of its feature "
                "sequence: when it fully matches the user's requested sequence, you MUST call "
                "that recipe directly instead of rebuilding the same sequence with L2 tools. "
                "If any required recipe input is missing or ambiguous, use "
                "propose_candidate_plan to ask clarification questions and never invent a value."
                " Every quantity siValue is an exact decimal in SI base units: lengths are "
                "metres (divide millimetres by 1000) and angles are radians. Re-read every "
                "explicit user dimension before making the terminal call."
                " Before proposing an L2 operation, use its exact versioned contract. Contracts "
                "present in operationContracts are already inspected; for any disclosed kind "
                "missing there, call get_operation_schema. When several kinds are missing, request all of their "
                "schemas as parallel tool calls in one response. If the Harness returns revision_required, revise the plan "
                "using the supplied contracts; never repeat the rejected payload."
            ),
        }
        disclosed_l2 = sorted(
            {
                item.split(":", 1)[-1]
                for item in context.capabilities
                if item.split(":", 1)[-1] in SUPPORTED_OPERATION_KINDS
            }
        )
        disclosed_recipes = sorted(
            {
                item.split(":", 1)[-1]
                for item in context.capabilities
                if item.split(":", 1)[-1] in RECIPE_NAMES
            }
        )
        preload_allowed = (
            "capability.operationContracts" in context.disclosure_categories
            and len(disclosed_l2) <= MAX_PRELOADED_OPERATION_CONTRACTS
        )
        preloaded_contracts = (
            {kind: operation_contract(kind) for kind in disclosed_l2}
            if preload_allowed
            else {}
        )
        user_payload: dict[str, Any] = {
            "prompt": prompt,
            "providerContext": context.to_dict(),
        }
        if preloaded_contracts:
            user_payload["operationContracts"] = preloaded_contracts
        user_message = {
            "role": "user",
            "content": json.dumps(
                user_payload,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
        prior_messages = [dict(item) for item in messages]
        conversation = [system_message, *prior_messages, user_message]
        tools = [
            *readonly_tools(),
            candidate_plan_tool(disclosed_l2),
            *(recipe_tool(name) for name in disclosed_recipes),
        ]
        forced_terminal_tool: str | None = None
        disclosed_contracts = set(preloaded_contracts)
        disclosed_contracts.update(_disclosed_contracts_from_messages(prior_messages))
        plan_revisions = 0
        planning_deadline = time.monotonic() + MAX_PROVIDER_PLANNING_SECONDS
        for _ in range(10):
            remaining = planning_deadline - time.monotonic()
            if remaining <= 0:
                raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek planning deadline timed out")
            payload: dict[str, Any] = {
                "model": self.model,
                "messages": conversation,
                "tools": tools,
                "tool_choice": (
                    {
                        "type": "function",
                        "function": {"name": forced_terminal_tool},
                    }
                    if not thinking and forced_terminal_tool is not None
                    else "auto"
                ),
                "stream": False,
            }
            if thinking:
                payload["thinking"] = {"type": "enabled"}
                payload["reasoning_effort"] = reasoning_effort
            encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            http_request = request.Request(
                self.endpoint,
                data=encoded,
                method="POST",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "User-Agent": "semaCAD/0.2",
                },
            )
            try:
                with self.opener(
                    http_request,
                    timeout=min(self.timeout_seconds, max(0.1, remaining)),
                ) as response:
                    response_bytes = response.read(MAX_PROVIDER_RESPONSE_BYTES + 1)
                    if len(response_bytes) > MAX_PROVIDER_RESPONSE_BYTES:
                        raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek response exceeds size limit")
                    raw = json.loads(response_bytes.decode("utf-8"))
            except error.HTTPError as exc:
                raise SemaError(ErrorCode.PROVIDER_ERROR, f"DeepSeek HTTP {exc.code}") from exc
            except error.URLError as exc:
                reason = exc.reason
                if isinstance(reason, ssl.SSLCertVerificationError):
                    message = "DeepSeek TLS certificate verification failed"
                elif isinstance(reason, (TimeoutError, socket.timeout)):
                    message = "DeepSeek request timed out"
                elif isinstance(reason, socket.gaierror):
                    message = "DeepSeek DNS lookup failed"
                else:
                    message = "DeepSeek connection failed"
                raise SemaError(ErrorCode.PROVIDER_ERROR, message) from exc
            except (TimeoutError, socket.timeout) as exc:
                raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek request timed out") from exc
            except json.JSONDecodeError as exc:
                raise SemaError(ErrorCode.PROVIDER_ERROR, "DeepSeek request failed") from exc
            try:
                message = raw["choices"][0]["message"]
                if not isinstance(message, dict):
                    raise TypeError
            except (KeyError, IndexError, TypeError) as exc:
                raise SemaError(ErrorCode.INVALID_SCHEMA, "DeepSeek response message is invalid") from exc
            calls = message.get("tool_calls")
            if calls is None or calls == []:
                # Provider prose is never interpreted as an executable plan.
                # Retry against the same disclosed context with the one
                # schema-constrained terminal tool forced.
                forced_terminal_tool = "propose_candidate_plan"
                continue
            if not isinstance(calls, list):
                raise SemaError(ErrorCode.INVALID_SCHEMA, "DeepSeek tool_calls must be an array")
            assistant = {
                "role": "assistant",
                "content": message.get("content"),
                "reasoning_content": message.get("reasoning_content"),
                "tool_calls": calls,
            }
            conversation.append(assistant)
            forced_terminal_tool = None
            plan: CandidatePlan | None = None
            terminal_call_count = 0
            for call in calls:
                try:
                    tool_name = call["function"]["name"]
                    tool_call_id = call["id"]
                except (KeyError, TypeError) as exc:
                    raise SemaError(ErrorCode.INVALID_SCHEMA, "malformed DeepSeek tool call") from exc
                if tool_name == "propose_candidate_plan":
                    terminal_call_count += 1
                    if terminal_call_count > 1:
                        raise SemaError(
                            ErrorCode.INVALID_SCHEMA,
                            "DeepSeek returned more than one terminal planning call",
                        )
                    try:
                        candidate = CandidatePlan.from_dict(
                            json.loads(call["function"]["arguments"])
                        )
                    except (KeyError, TypeError, json.JSONDecodeError, SemaError):
                        plan_revisions += 1
                        if plan_revisions > 3:
                            raise SemaError(
                                ErrorCode.PROVIDER_ERROR,
                                "DeepSeek exceeded CandidatePlan revision limit",
                            )
                        result = {
                            "status": "revision_required",
                            "code": ErrorCode.INVALID_SCHEMA.value,
                            "diagnostic": (
                                "CandidatePlan arguments failed the local versioned schema. "
                                "Re-read the propose_candidate_plan tool schema and return a "
                                "corrected terminal call without unknown fields."
                            ),
                        }
                    else:
                        required_recipe = _required_maintained_recipe(
                            candidate,
                            disclosed_recipes,
                        )
                        if required_recipe is not None:
                            plan_revisions += 1
                            if plan_revisions > 3:
                                raise SemaError(
                                    ErrorCode.PROVIDER_ERROR,
                                    "DeepSeek exceeded CandidatePlan revision limit",
                                )
                            forced_terminal_tool = required_recipe
                            result = {
                                "status": "revision_required",
                                "code": ErrorCode.VALIDATION_FAILED.value,
                                "recipe": required_recipe,
                                "diagnostic": (
                                    "This exact feature sequence has a disclosed maintained L3 recipe. "
                                    "Call that recipe so the local Harness binds the pad face and "
                                    "constructs the subtractive pattern safely."
                                ),
                            }
                        else:
                            missing_contracts = sorted(
                                {item.kind for item in candidate.proposed_operations}
                                .difference(disclosed_contracts)
                            )
                            if missing_contracts:
                                plan_revisions += 1
                                if plan_revisions > 3:
                                    raise SemaError(
                                        ErrorCode.PROVIDER_ERROR,
                                        "DeepSeek exceeded CandidatePlan revision limit",
                                    )
                                supplied = {
                                    kind: operation_contract(kind) for kind in missing_contracts
                                }
                                disclosed_contracts.update(missing_contracts)
                                result = {
                                    "status": "revision_required",
                                    "diagnostic": "CandidatePlan used operation contracts not yet inspected",
                                    "operationContracts": supplied,
                                }
                            else:
                                plan = candidate
                                result = {
                                    "status": "received_by_local_harness",
                                    "candidatePlan": plan.to_dict(),
                                }
                elif tool_name in disclosed_recipes:
                    terminal_call_count += 1
                    if terminal_call_count > 1:
                        raise SemaError(
                            ErrorCode.INVALID_SCHEMA,
                            "DeepSeek returned more than one terminal planning call",
                        )
                    try:
                        plan = expand_recipe(
                            tool_name,
                            json.loads(call["function"]["arguments"]),
                            document_instance_id=context.document_instance_id,
                            base_revision=context.base_revision,
                        )
                    except (KeyError, TypeError, json.JSONDecodeError, SemaError):
                        plan = None
                        forced_terminal_tool = tool_name
                        plan_revisions += 1
                        if plan_revisions > 3:
                            raise SemaError(
                                ErrorCode.PROVIDER_ERROR,
                                "DeepSeek exceeded L3 recipe revision limit",
                            )
                        result = {
                            "status": "revision_required",
                            "code": ErrorCode.INVALID_SCHEMA.value,
                            "recipe": tool_name,
                            "diagnostic": (
                                "L3 recipe arguments failed the local versioned schema. "
                                "Re-read every required field and SI-unit description in this "
                                "recipe tool, then call the same recipe with corrected arguments."
                            ),
                        }
                    else:
                        result = {
                            "status": "received_by_local_harness",
                            "recipe": tool_name,
                            "candidatePlan": plan.to_dict(),
                        }
                else:
                    result = _readonly_result(call, context)
                    if (
                        tool_name == "get_operation_schema"
                        and result.get("status") == "ok"
                    ):
                        disclosed_contracts.add(str(result["contract"]["kind"]))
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

    def turn(self, **_: Any) -> TurnReply:
        raise SemaError(
            ErrorCode.UNSUPPORTED_OPERATION,
            f"{self.name} adapter is preview-only and cannot make network requests",
        )
