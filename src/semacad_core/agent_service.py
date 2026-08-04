from __future__ import annotations

import uuid

from .agent_state import AgentMode, AgentPhase, AgentRunState, ReasoningEffort
from .errors import ErrorCode, SemaError
from .protocol import CandidatePlan


class AgentApplicationService:
    """Pure command/state boundary used by the FreeCAD controller and tests."""

    def __init__(self) -> None:
        self._runs: dict[str, AgentRunState] = {}
        self._active_by_document: dict[str, str] = {}

    def submit(
        self,
        prompt: str,
        mode: AgentMode | str,
        reasoning_effort: ReasoningEffort | str,
        *,
        document_instance_id: str,
        base_revision: int,
        task_id: str | None = None,
    ) -> AgentRunState:
        previous_id = self._active_by_document.get(document_instance_id)
        if previous_id is not None:
            previous = self._runs[previous_id]
            if previous.is_active:
                self._runs[previous_id] = previous.cancel()
        state = AgentRunState.start(
            task_id=task_id or str(uuid.uuid4()),
            document_instance_id=document_instance_id,
            base_revision=base_revision,
            prompt=prompt,
            mode=mode,
            reasoning_effort=reasoning_effort,
        )
        self._put(state)
        return state

    def state(self, task_id: str) -> AgentRunState:
        try:
            return self._runs[task_id]
        except KeyError as error:
            raise SemaError(ErrorCode.INVALID_SCHEMA, "Unknown Agent task") from error

    def accept_candidate(
        self,
        plan: CandidatePlan,
        *,
        task_id: str,
        generation: int,
        document_instance_id: str,
        base_revision: int,
        provider_revision: int,
        elapsed_ms: int | None = None,
    ) -> AgentRunState | None:
        state = self.state(task_id)
        if not state.accepts_callback(
            task_id=task_id,
            generation=generation,
            document_instance_id=document_instance_id,
            base_revision=base_revision,
        ):
            return None
        updated = state.candidate_ready(
            plan,
            provider_revision=provider_revision,
            elapsed_ms=elapsed_ms,
        )
        self._put(updated)
        return updated

    def execute_plan(
        self,
        task_id: str,
        candidate_revision: int,
        generation: int,
    ) -> AgentRunState:
        updated = self.state(task_id).begin_execution(
            candidate_revision=candidate_revision,
            generation=generation,
        )
        self._put(updated)
        return updated

    def begin_shadow(self, task_id: str, *, harness_revision: int) -> AgentRunState:
        updated = self.state(task_id).begin_shadow(harness_revision=harness_revision)
        self._put(updated)
        return updated

    def accept_preview(
        self,
        *,
        task_id: str,
        generation: int,
        document_instance_id: str,
        base_revision: int,
        preview_hash: str,
        summary: str,
        elapsed_ms: int | None = None,
    ) -> AgentRunState | None:
        state = self.state(task_id)
        if not state.accepts_callback(
            task_id=task_id,
            generation=generation,
            document_instance_id=document_instance_id,
            base_revision=base_revision,
        ):
            return None
        updated = state.preview_ready(
            preview_hash=preview_hash,
            summary=summary,
            elapsed_ms=elapsed_ms,
        )
        self._put(updated)
        return updated

    def revise_plan(self, task_id: str, feedback: str) -> AgentRunState:
        updated = self.state(task_id).begin_revision(feedback)
        self._put(updated)
        return updated

    def approve_preview(
        self,
        task_id: str,
        generation: int,
        preview_hash: str,
    ) -> AgentRunState:
        updated = self.state(task_id).begin_commit(
            generation=generation,
            preview_hash=preview_hash,
        )
        self._put(updated)
        return updated

    def commit_succeeded(self, task_id: str, *, elapsed_ms: int | None = None) -> AgentRunState:
        updated = self.state(task_id).committed(elapsed_ms=elapsed_ms)
        self._put(updated)
        return updated

    def cancel_run(self, task_id: str) -> AgentRunState:
        updated = self.state(task_id).cancel()
        self._put(updated)
        return updated

    def document_changed(self, task_id: str, *, base_revision: int) -> AgentRunState:
        updated = self.state(task_id).document_changed(base_revision=base_revision)
        self._put(updated)
        return updated

    def restart_after_stale(self, task_id: str) -> AgentRunState:
        updated = self.state(task_id).restart_after_stale()
        self._put(updated)
        return updated

    def block(self, task_id: str, message: object) -> AgentRunState:
        updated = self.state(task_id).blocked(message)
        self._put(updated)
        return updated

    def active_for_document(self, document_instance_id: str) -> AgentRunState | None:
        task_id = self._active_by_document.get(document_instance_id)
        if task_id is None:
            return None
        state = self._runs[task_id]
        return state if state.is_active else None

    def restore_state(self, state: AgentRunState) -> None:
        """Hydrate a safe persisted state without replaying any command."""

        self._put(state)

    def _put(self, state: AgentRunState) -> None:
        self._runs[state.task_id] = state
        if state.is_active:
            self._active_by_document[state.document_instance_id] = state.task_id
        elif self._active_by_document.get(state.document_instance_id) == state.task_id:
            self._active_by_document.pop(state.document_instance_id, None)
