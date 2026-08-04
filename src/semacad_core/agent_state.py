from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
import re
from typing import Iterable

from .errors import ErrorCode, SemaError
from .protocol import CandidatePlan


class AgentMode(StrEnum):
    PLAN = "plan"
    DIRECT = "direct"


class ReasoningEffort(StrEnum):
    LOW = "low"
    HIGH = "high"
    MAX = "max"


class AgentPhase(StrEnum):
    IDLE = "IDLE"
    PLANNING = "PLANNING"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    PLAN_READY = "PLAN_READY"
    REVISING = "REVISING"
    COMPILING = "COMPILING"
    SHADOWING = "SHADOWING"
    PREVIEW_READY = "PREVIEW_READY"
    COMMITTING = "COMMITTING"
    COMMITTED = "COMMITTED"
    BLOCKED = "BLOCKED"
    STALE = "STALE"
    CANCELLED = "CANCELLED"


ACTIVE_PHASES = frozenset(
    {
        AgentPhase.PLANNING,
        AgentPhase.CLARIFICATION_REQUIRED,
        AgentPhase.PLAN_READY,
        AgentPhase.REVISING,
        AgentPhase.COMPILING,
        AgentPhase.SHADOWING,
        AgentPhase.PREVIEW_READY,
        AgentPhase.BLOCKED,
        AgentPhase.STALE,
    }
)

_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)\b(api[_ -]?key|authorization|bearer|password|secret|token)\b\s*[:=]?\s*\S*"
)
_AUTHORIZATION_BEARER = re.compile(r"(?i)\bauthorization\s*:\s*bearer\s+\S+")
_HOME_PATH = re.compile(r"/Users/[^/\s]+")
_MAX_EVENT_MESSAGE = 512


def sanitize_agent_message(value: object) -> str:
    text = str(value).replace("\x00", " ")
    text = _AUTHORIZATION_BEARER.sub("[redacted]", text)
    text = _SENSITIVE_ASSIGNMENT.sub("[redacted]", text)
    text = _HOME_PATH.sub("<home>", text)
    return text[:_MAX_EVENT_MESSAGE]


@dataclass(frozen=True, slots=True)
class SafeAgentEvent:
    sequence: int
    generation: int
    event_type: str
    message: str
    elapsed_ms: int | None = None

    def __post_init__(self) -> None:
        if self.sequence < 1 or self.generation < 0:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Agent event counters are invalid")
        if not self.event_type or len(self.event_type) > 64:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Agent event type is invalid")
        if self.message != sanitize_agent_message(self.message):
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Agent event message is not sanitized")
        if self.elapsed_ms is not None and self.elapsed_ms < 0:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Agent event elapsed time is invalid")

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "sequence": self.sequence,
            "generation": self.generation,
            "eventType": self.event_type,
            "message": self.message,
        }
        if self.elapsed_ms is not None:
            result["elapsedMs"] = self.elapsed_ms
        return result


@dataclass(frozen=True, slots=True)
class AgentRunState:
    task_id: str
    document_instance_id: str
    base_revision: int
    prompt: str
    mode: AgentMode
    reasoning_effort: ReasoningEffort
    phase: AgentPhase = AgentPhase.IDLE
    generation: int = 0
    candidate_revision: int = 0
    provider_revision: int = 0
    harness_revision: int = 0
    auto_replan_count: int = 0
    candidate_plan: CandidatePlan | None = None
    preview_hash: str | None = None
    preview_summary: str | None = None
    events: tuple[SafeAgentEvent, ...] = ()

    def __post_init__(self) -> None:
        if not self.task_id or not self.document_instance_id or not self.prompt:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Agent run identity is incomplete")
        if self.base_revision < 0 or self.generation < 0:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Agent run revision is invalid")
        if min(self.candidate_revision, self.provider_revision, self.harness_revision) < 0:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Agent run counters are invalid")
        if self.candidate_plan is not None and self.candidate_plan.task_id != self.task_id:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "CandidatePlan taskId does not match run")

    @classmethod
    def start(
        cls,
        *,
        task_id: str,
        document_instance_id: str,
        base_revision: int,
        prompt: str,
        mode: AgentMode | str,
        reasoning_effort: ReasoningEffort | str,
    ) -> "AgentRunState":
        try:
            parsed_mode = AgentMode(mode)
            parsed_effort = ReasoningEffort(reasoning_effort)
        except ValueError as error:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Agent mode or reasoning effort is invalid") from error
        state = cls(
            task_id=task_id,
            document_instance_id=document_instance_id,
            base_revision=base_revision,
            prompt=prompt,
            mode=parsed_mode,
            reasoning_effort=parsed_effort,
            phase=AgentPhase.PLANNING,
        )
        return state._event("planning", "正在生成计划")

    @property
    def is_active(self) -> bool:
        return self.phase in ACTIVE_PHASES

    def accepts_callback(
        self,
        *,
        task_id: str,
        generation: int,
        document_instance_id: str,
        base_revision: int,
    ) -> bool:
        return (
            self.is_active
            and self.task_id == task_id
            and self.generation == generation
            and self.document_instance_id == document_instance_id
            and self.base_revision == base_revision
        )

    def candidate_ready(
        self,
        plan: CandidatePlan,
        *,
        provider_revision: int,
        elapsed_ms: int | None = None,
    ) -> "AgentRunState":
        self._require({AgentPhase.PLANNING, AgentPhase.REVISING})
        phase = (
            AgentPhase.CLARIFICATION_REQUIRED
            if plan.clarification_questions
            else AgentPhase.PLAN_READY
        )
        updated = replace(
            self,
            phase=phase,
            candidate_plan=plan,
            candidate_revision=self.candidate_revision + 1,
            provider_revision=provider_revision,
            harness_revision=0,
            preview_hash=None,
            preview_summary=None,
        )
        event_type = "clarification" if plan.clarification_questions else "plan_ready"
        message = "需要补充信息" if plan.clarification_questions else "计划已生成"
        return updated._event(event_type, message, elapsed_ms=elapsed_ms)

    def begin_revision(self, feedback: str) -> "AgentRunState":
        self._require(
            {
                AgentPhase.CLARIFICATION_REQUIRED,
                AgentPhase.PLAN_READY,
                AgentPhase.PREVIEW_READY,
                AgentPhase.BLOCKED,
            }
        )
        if not feedback.strip():
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Revision feedback must not be empty")
        updated = replace(
            self,
            phase=AgentPhase.REVISING,
            generation=self.generation + 1,
            candidate_plan=None,
            preview_hash=None,
            preview_summary=None,
            harness_revision=0,
        )
        return updated._event("revision", "正在根据反馈修改计划")

    def begin_execution(self, *, candidate_revision: int, generation: int) -> "AgentRunState":
        self._require({AgentPhase.PLAN_READY})
        if generation != self.generation or candidate_revision != self.candidate_revision:
            raise SemaError(ErrorCode.STALE_BASE, "Candidate plan is no longer current")
        if self.candidate_plan is None or self.candidate_plan.clarification_questions:
            raise SemaError(ErrorCode.NEEDS_CLARIFICATION, "Candidate plan is not executable")
        return replace(self, phase=AgentPhase.COMPILING)._event("compiling", "正在本地编译计划")

    def begin_shadow(self, *, harness_revision: int) -> "AgentRunState":
        self._require({AgentPhase.COMPILING})
        if harness_revision < 0:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Harness revision is invalid")
        return replace(
            self,
            phase=AgentPhase.SHADOWING,
            harness_revision=harness_revision,
        )._event("shadowing", "正在本地试算")

    def preview_ready(
        self,
        *,
        preview_hash: str,
        summary: str,
        elapsed_ms: int | None = None,
    ) -> "AgentRunState":
        self._require({AgentPhase.SHADOWING})
        if not preview_hash:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Preview hash is missing")
        return replace(
            self,
            phase=AgentPhase.PREVIEW_READY,
            preview_hash=preview_hash,
            preview_summary=sanitize_agent_message(summary),
        )._event("preview_ready", "本地试算完成", elapsed_ms=elapsed_ms)

    def begin_commit(self, *, generation: int, preview_hash: str) -> "AgentRunState":
        self._require({AgentPhase.PREVIEW_READY})
        if generation != self.generation or preview_hash != self.preview_hash:
            raise SemaError(ErrorCode.APPROVAL_MISMATCH, "Preview approval is no longer current")
        return replace(self, phase=AgentPhase.COMMITTING)._event("committing", "正在写入当前文档")

    def committed(self, *, elapsed_ms: int | None = None) -> "AgentRunState":
        self._require({AgentPhase.COMMITTING})
        return replace(self, phase=AgentPhase.COMMITTED)._event(
            "committed",
            "已写入当前文档；原 FCStd 尚未自动保存",
            elapsed_ms=elapsed_ms,
        )

    def document_changed(self, *, base_revision: int) -> "AgentRunState":
        if not self.is_active:
            return self
        if base_revision < 0:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Document revision is invalid")
        updated = replace(
            self,
            phase=AgentPhase.STALE,
            generation=self.generation + 1,
            base_revision=base_revision,
            candidate_plan=None,
            preview_hash=None,
            preview_summary=None,
            harness_revision=0,
            auto_replan_count=self.auto_replan_count + 1,
        )
        return updated._event("document_changed", "文档已变化，等待稳定后重新计算")

    def restart_after_stale(self) -> "AgentRunState":
        self._require({AgentPhase.STALE})
        return replace(self, phase=AgentPhase.PLANNING)._event("auto_replan", "正在基于当前文档重新生成")

    def blocked(self, message: object) -> "AgentRunState":
        if self.phase in {AgentPhase.COMMITTED, AgentPhase.CANCELLED}:
            raise SemaError(ErrorCode.VALIDATION_FAILED, "Completed Agent run cannot be blocked")
        return replace(self, phase=AgentPhase.BLOCKED)._event("blocked", sanitize_agent_message(message))

    def cancel(self) -> "AgentRunState":
        if not self.is_active:
            return self
        return replace(
            self,
            phase=AgentPhase.CANCELLED,
            candidate_plan=None,
            preview_hash=None,
            preview_summary=None,
        )._event("cancelled", "任务已取消")

    def _event(
        self,
        event_type: str,
        message: object,
        *,
        elapsed_ms: int | None = None,
    ) -> "AgentRunState":
        event = SafeAgentEvent(
            sequence=len(self.events) + 1,
            generation=self.generation,
            event_type=event_type,
            message=sanitize_agent_message(message),
            elapsed_ms=elapsed_ms,
        )
        return replace(self, events=(*self.events, event))

    def _require(self, allowed: Iterable[AgentPhase]) -> None:
        allowed_set = frozenset(allowed)
        if self.phase not in allowed_set:
            expected = ", ".join(sorted(item.value for item in allowed_set))
            raise SemaError(
                ErrorCode.VALIDATION_FAILED,
                f"Agent phase {self.phase.value} does not allow this action; expected {expected}",
            )
