from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
import re
from typing import Any, Mapping, TypeAlias
import uuid

from .agent_state import ReasoningEffort
from .errors import ErrorCode, SemaError


class InteractionMode(StrEnum):
    """Composer-facing mode; NORMAL remains implicit in the UI."""

    NORMAL = "normal"
    PLAN = "plan"


class ConversationPhase(StrEnum):
    ROUTING = "ROUTING"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    ANSWERED = "ANSWERED"
    PROMOTED = "PROMOTED"
    BLOCKED = "BLOCKED"
    CANCELLED = "CANCELLED"


_MAX_VISIBLE_MESSAGE = 16_384
APP_HELP_CONTEXT_VERSION = "semacad.app-help.v1"
_AUTHORIZATION_BEARER = re.compile(r"(?i)\bauthorization\s*:\s*bearer\s+\S+")
_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)\b(api[_ -]?key|password|secret|access[_ -]?token|refresh[_ -]?token)"
    r"\b\s*[:=]\s*([^\s,;]+)"
)
_BARE_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+\-/]+=*")
_HOME_PATH = re.compile(r"/Users/[^/\s]+")
_LOCAL_PATH = re.compile(
    r"(?i)(?:file://)?/(?:Users|Volumes|private|var|tmp|Applications|Library)/[^\s,;]+"
)


def sanitize_visible_message(value: object) -> str:
    """Redact secret-shaped values while preserving normal user-visible prose."""

    text = str(value).replace("\x00", " ")
    text = _AUTHORIZATION_BEARER.sub("[redacted]", text)
    text = _BARE_BEARER.sub("[redacted]", text)
    text = _SENSITIVE_ASSIGNMENT.sub(lambda match: f"{match.group(1)}=[redacted]", text)
    text = _HOME_PATH.sub("<home>", text)
    text = _LOCAL_PATH.sub("<local-path>", text)
    return text[:_MAX_VISIBLE_MESSAGE]


def _require_visible_text(value: object, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{field} must be a non-empty string")
    sanitized = sanitize_visible_message(value.strip())
    if not sanitized:
        raise SemaError(ErrorCode.INVALID_SCHEMA, f"{field} must not be empty")
    return sanitized


def _require_exact_keys(value: Mapping[str, object], expected: set[str]) -> None:
    if set(value) != expected:
        raise SemaError(ErrorCode.INVALID_SCHEMA, "Conversation result fields are invalid")


@dataclass(frozen=True, slots=True)
class AppHelpContext:
    """Small, versioned public help surface available to the conversation router."""

    app_version: str
    locale: str
    capabilities: tuple[str, ...]
    safety_rules: tuple[str, ...]
    schema_version: str = APP_HELP_CONTEXT_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != APP_HELP_CONTEXT_VERSION:
            raise SemaError(ErrorCode.VERSION_MISMATCH, "AppHelpContext version mismatch")
        object.__setattr__(
            self,
            "app_version",
            _require_visible_text(self.app_version, field="appVersion"),
        )
        object.__setattr__(self, "locale", _require_visible_text(self.locale, field="locale"))
        if len(self.capabilities) > 32 or len(self.safety_rules) > 32:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "AppHelpContext is too large")
        object.__setattr__(
            self,
            "capabilities",
            tuple(_require_visible_text(item, field="capability") for item in self.capabilities),
        )
        object.__setattr__(
            self,
            "safety_rules",
            tuple(_require_visible_text(item, field="safetyRule") for item in self.safety_rules),
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "schemaVersion": self.schema_version,
            "appVersion": self.app_version,
            "locale": self.locale,
            "capabilities": list(self.capabilities),
            "safetyRules": list(self.safety_rules),
        }

    @classmethod
    def from_dict(cls, value: object) -> "AppHelpContext":
        if not isinstance(value, Mapping):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "AppHelpContext must be an object")
        expected = {"schemaVersion", "appVersion", "locale", "capabilities", "safetyRules"}
        if set(value) != expected:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "AppHelpContext fields are invalid")
        capabilities = value["capabilities"]
        safety_rules = value["safetyRules"]
        if not isinstance(capabilities, list) or not all(
            isinstance(item, str) for item in capabilities
        ):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "AppHelpContext capabilities are invalid")
        if not isinstance(safety_rules, list) or not all(
            isinstance(item, str) for item in safety_rules
        ):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "AppHelpContext safety rules are invalid")
        return cls(
            schema_version=value["schemaVersion"],
            app_version=value["appVersion"],
            locale=value["locale"],
            capabilities=tuple(capabilities),
            safety_rules=tuple(safety_rules),
        )


@dataclass(frozen=True, slots=True)
class AssistantReply:
    message: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "message", _require_visible_text(self.message, field="message"))

    def to_dict(self) -> dict[str, str]:
        return {"kind": "assistant_reply", "message": self.message}


@dataclass(frozen=True, slots=True)
class Clarification:
    question: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "question", _require_visible_text(self.question, field="question"))

    def to_dict(self) -> dict[str, str]:
        return {"kind": "clarification", "question": self.question}


@dataclass(frozen=True, slots=True)
class ModelingIntent:
    normalized_prompt: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "normalized_prompt",
            _require_visible_text(self.normalized_prompt, field="normalizedPrompt"),
        )

    def to_dict(self) -> dict[str, str]:
        return {"kind": "modeling_intent", "normalizedPrompt": self.normalized_prompt}


ConversationResult: TypeAlias = AssistantReply | Clarification | ModelingIntent


def conversation_result_from_dict(value: object) -> ConversationResult:
    if not isinstance(value, Mapping):
        raise SemaError(ErrorCode.INVALID_SCHEMA, "Conversation result must be an object")
    kind = value.get("kind")
    if kind == "assistant_reply":
        _require_exact_keys(value, {"kind", "message"})
        return AssistantReply(value["message"])
    if kind == "clarification":
        _require_exact_keys(value, {"kind", "question"})
        return Clarification(value["question"])
    if kind == "modeling_intent":
        _require_exact_keys(value, {"kind", "normalizedPrompt"})
        return ModelingIntent(value["normalizedPrompt"])
    raise SemaError(ErrorCode.INVALID_SCHEMA, "Conversation result kind is invalid")


@dataclass(frozen=True, slots=True)
class ConversationTurnState:
    turn_id: str
    conversation_id: str
    generation: int
    prompt: str
    mode: InteractionMode
    reasoning_effort: ReasoningEffort
    phase: ConversationPhase = ConversationPhase.ROUTING
    document_instance_hint: str | None = None
    source_agent_task_id: str | None = None
    result: ConversationResult | None = None

    def __post_init__(self) -> None:
        if not self.turn_id or not self.conversation_id or self.generation < 0:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Conversation turn identity is invalid")
        object.__setattr__(self, "prompt", _require_visible_text(self.prompt, field="prompt"))
        if self.document_instance_hint == "":
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Document instance hint is invalid")
        if self.phase is ConversationPhase.PROMOTED and not self.source_agent_task_id:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Promoted turn is missing Agent task identity")
        if self.source_agent_task_id and not isinstance(self.result, ModelingIntent):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Only modeling intent can link to an Agent run")

    @classmethod
    def start(
        cls,
        *,
        turn_id: str,
        conversation_id: str,
        generation: int,
        prompt: str,
        mode: InteractionMode | str,
        reasoning_effort: ReasoningEffort | str,
        document_instance_hint: str | None = None,
    ) -> "ConversationTurnState":
        try:
            parsed_mode = InteractionMode(mode)
            parsed_effort = ReasoningEffort(reasoning_effort)
        except ValueError as error:
            raise SemaError(
                ErrorCode.INVALID_SCHEMA,
                "Interaction mode or reasoning effort is invalid",
            ) from error
        return cls(
            turn_id=turn_id,
            conversation_id=conversation_id,
            generation=generation,
            prompt=prompt,
            mode=parsed_mode,
            reasoning_effort=parsed_effort,
            document_instance_hint=document_instance_hint,
        )

    @property
    def is_routing(self) -> bool:
        return self.phase is ConversationPhase.ROUTING

    def accepts_callback(
        self,
        *,
        turn_id: str,
        conversation_id: str,
        generation: int,
    ) -> bool:
        return (
            self.is_routing
            and self.turn_id == turn_id
            and self.conversation_id == conversation_id
            and self.generation == generation
        )

    def accept_result(self, result: ConversationResult) -> "ConversationTurnState":
        self._require(ConversationPhase.ROUTING)
        if isinstance(result, AssistantReply):
            return replace(self, phase=ConversationPhase.ANSWERED, result=result)
        if isinstance(result, Clarification):
            return replace(
                self,
                phase=ConversationPhase.CLARIFICATION_REQUIRED,
                result=result,
            )
        if isinstance(result, ModelingIntent):
            return replace(self, result=result)
        raise SemaError(ErrorCode.INVALID_SCHEMA, "Conversation result type is invalid")

    def promote(self, source_agent_task_id: str) -> "ConversationTurnState":
        self._require(ConversationPhase.ROUTING)
        if not isinstance(self.result, ModelingIntent) or not source_agent_task_id:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Turn has no modeling intent to promote")
        return replace(
            self,
            phase=ConversationPhase.PROMOTED,
            source_agent_task_id=source_agent_task_id,
        )

    def block(self) -> "ConversationTurnState":
        self._require(ConversationPhase.ROUTING)
        return replace(self, phase=ConversationPhase.BLOCKED)

    def cancel(self) -> "ConversationTurnState":
        if self.phase is ConversationPhase.CANCELLED:
            return self
        if self.phase is not ConversationPhase.ROUTING:
            raise SemaError(ErrorCode.VALIDATION_FAILED, "Completed turn cannot be cancelled")
        return replace(self, phase=ConversationPhase.CANCELLED)

    def to_dict(self) -> dict[str, object]:
        encoded: dict[str, object] = {
            "turnId": self.turn_id,
            "conversationId": self.conversation_id,
            "generation": self.generation,
            "prompt": self.prompt,
            "mode": self.mode.value,
            "reasoningEffort": self.reasoning_effort.value,
            "phase": self.phase.value,
        }
        if self.document_instance_hint is not None:
            encoded["documentInstanceHint"] = self.document_instance_hint
        if self.source_agent_task_id is not None:
            encoded["sourceAgentTaskId"] = self.source_agent_task_id
        if self.result is not None:
            encoded["result"] = self.result.to_dict()
        return encoded

    def _require(self, phase: ConversationPhase) -> None:
        if self.phase is not phase:
            raise SemaError(
                ErrorCode.VALIDATION_FAILED,
                f"Conversation transition is invalid from {self.phase.value}",
            )


class ConversationApplicationService:
    """Pure global-conversation coordinator with generation-based callback guards."""

    def __init__(self) -> None:
        self._turns: dict[str, ConversationTurnState] = {}
        self._active_by_conversation: dict[str, str] = {}
        self._generation_by_conversation: dict[str, int] = {}

    def submit(
        self,
        prompt: str,
        mode: InteractionMode | str,
        reasoning_effort: ReasoningEffort | str,
        *,
        conversation_id: str,
        document_instance_hint: str | None = None,
        turn_id: str | None = None,
    ) -> ConversationTurnState:
        previous_id = self._active_by_conversation.get(conversation_id)
        if previous_id is not None:
            previous = self._turns[previous_id]
            if previous.is_routing:
                self._turns[previous_id] = previous.cancel()
        generation = self._generation_by_conversation.get(conversation_id, -1) + 1
        state = ConversationTurnState.start(
            turn_id=turn_id or str(uuid.uuid4()),
            conversation_id=conversation_id,
            generation=generation,
            prompt=prompt,
            mode=mode,
            reasoning_effort=reasoning_effort,
            document_instance_hint=document_instance_hint,
        )
        self._generation_by_conversation[conversation_id] = generation
        self._put(state)
        return state

    def state(self, turn_id: str) -> ConversationTurnState:
        try:
            return self._turns[turn_id]
        except KeyError as error:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Unknown conversation turn") from error

    def accept_result(
        self,
        result: ConversationResult,
        *,
        turn_id: str,
        conversation_id: str,
        generation: int,
    ) -> ConversationTurnState | None:
        state = self.state(turn_id)
        if not state.accepts_callback(
            turn_id=turn_id,
            conversation_id=conversation_id,
            generation=generation,
        ):
            return None
        updated = state.accept_result(result)
        self._put(updated)
        return updated

    def promote(self, turn_id: str, source_agent_task_id: str) -> ConversationTurnState:
        updated = self.state(turn_id).promote(source_agent_task_id)
        self._put(updated)
        return updated

    def block(self, turn_id: str) -> ConversationTurnState:
        updated = self.state(turn_id).block()
        self._put(updated)
        return updated

    def cancel(self, turn_id: str) -> ConversationTurnState:
        updated = self.state(turn_id).cancel()
        self._put(updated)
        return updated

    def active(self, conversation_id: str) -> ConversationTurnState | None:
        turn_id = self._active_by_conversation.get(conversation_id)
        if turn_id is None:
            return None
        state = self._turns[turn_id]
        return state if state.is_routing else None

    def restore_state(self, state: ConversationTurnState) -> None:
        """Hydrate persisted history; callers must cancel stale ROUTING turns first."""

        self._generation_by_conversation[state.conversation_id] = max(
            state.generation,
            self._generation_by_conversation.get(state.conversation_id, -1),
        )
        self._put(state)

    def _put(self, state: ConversationTurnState) -> None:
        self._turns[state.turn_id] = state
        if state.is_routing:
            self._active_by_conversation[state.conversation_id] = state.turn_id
        elif self._active_by_conversation.get(state.conversation_id) == state.turn_id:
            self._active_by_conversation.pop(state.conversation_id, None)
