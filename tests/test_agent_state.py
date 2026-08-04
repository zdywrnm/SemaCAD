from __future__ import annotations

import unittest

from semacad_core.agent_state import (
    AgentMode,
    AgentPhase,
    AgentRunState,
    ReasoningEffort,
    sanitize_agent_message,
)
from semacad_core.errors import ErrorCode, SemaError
from semacad_core.protocol import CandidatePlan


def candidate(*, clarification: bool = False) -> CandidatePlan:
    return CandidatePlan(
        task_id="task-1",
        summary="创建法兰",
        proposed_operations=(),
        clarification_questions=("请提供孔径",) if clarification else (),
    )


class AgentStateTests(unittest.TestCase):
    def start(self, *, mode: str = "plan") -> AgentRunState:
        return AgentRunState.start(
            task_id="task-1",
            document_instance_id="doc-1",
            base_revision=4,
            prompt="创建法兰",
            mode=mode,
            reasoning_effort="high",
        )

    def test_plan_preview_commit_flow_is_explicit(self) -> None:
        state = self.start().candidate_ready(candidate(), provider_revision=0)
        self.assertEqual(state.phase, AgentPhase.PLAN_READY)
        self.assertEqual(state.candidate_revision, 1)
        state = state.begin_execution(candidate_revision=1, generation=0)
        self.assertEqual(state.phase, AgentPhase.COMPILING)
        state = state.begin_shadow(harness_revision=2)
        state = state.preview_ready(preview_hash="preview-1", summary="6 个孔")
        self.assertEqual(state.phase, AgentPhase.PREVIEW_READY)
        state = state.begin_commit(generation=0, preview_hash="preview-1")
        state = state.committed()
        self.assertEqual(state.phase, AgentPhase.COMMITTED)
        self.assertFalse(state.is_active)

    def test_clarification_plan_cannot_execute(self) -> None:
        state = self.start().candidate_ready(candidate(clarification=True), provider_revision=0)
        self.assertEqual(state.phase, AgentPhase.CLARIFICATION_REQUIRED)
        with self.assertRaises(SemaError) as caught:
            state.begin_execution(candidate_revision=1, generation=0)
        self.assertEqual(caught.exception.code, ErrorCode.VALIDATION_FAILED)

    def test_document_change_invalidates_preview_and_guards_late_callbacks(self) -> None:
        state = self.start().candidate_ready(candidate(), provider_revision=0)
        state = state.begin_execution(candidate_revision=1, generation=0)
        state = state.begin_shadow(harness_revision=0)
        state = state.preview_ready(preview_hash="preview-1", summary="ready")
        self.assertTrue(
            state.accepts_callback(
                task_id="task-1",
                generation=0,
                document_instance_id="doc-1",
                base_revision=4,
            )
        )
        stale = state.document_changed(base_revision=5)
        self.assertEqual(stale.phase, AgentPhase.STALE)
        self.assertEqual(stale.generation, 1)
        self.assertEqual(stale.auto_replan_count, 1)
        self.assertIsNone(stale.preview_hash)
        self.assertFalse(
            stale.accepts_callback(
                task_id="task-1",
                generation=0,
                document_instance_id="doc-1",
                base_revision=4,
            )
        )
        self.assertEqual(stale.restart_after_stale().phase, AgentPhase.PLANNING)

    def test_revision_increments_generation_and_clears_candidate(self) -> None:
        state = self.start().candidate_ready(candidate(), provider_revision=0)
        revised = state.begin_revision("孔数改为 8")
        self.assertEqual(revised.phase, AgentPhase.REVISING)
        self.assertEqual(revised.generation, 1)
        self.assertIsNone(revised.candidate_plan)

    def test_invalid_modes_efforts_and_stale_approvals_fail_closed(self) -> None:
        with self.assertRaises(SemaError):
            AgentRunState.start(
                task_id="task-1",
                document_instance_id="doc-1",
                base_revision=0,
                prompt="test",
                mode="unsafe",
                reasoning_effort="high",
            )
        with self.assertRaises(SemaError):
            AgentRunState.start(
                task_id="task-1",
                document_instance_id="doc-1",
                base_revision=0,
                prompt="test",
                mode=AgentMode.PLAN,
                reasoning_effort="xhigh",
            )
        state = self.start().candidate_ready(candidate(), provider_revision=0)
        with self.assertRaises(SemaError) as caught:
            state.begin_execution(candidate_revision=1, generation=9)
        self.assertEqual(caught.exception.code, ErrorCode.STALE_BASE)

    def test_events_are_sanitized_and_never_store_secret_material(self) -> None:
        state = self.start().blocked(
            "Authorization: Bearer abc api_key=secret /Users/private/model.FCStd"
        )
        encoded = repr([event.to_dict() for event in state.events])
        self.assertNotIn("abc", encoded)
        self.assertNotIn("secret", encoded.lower())
        self.assertNotIn("/Users/private", encoded)
        self.assertIn("<home>", encoded)
        self.assertEqual(
            sanitize_agent_message("token=top-secret"),
            "[redacted]",
        )

    def test_direct_mode_is_a_valid_explicit_mode(self) -> None:
        state = self.start(mode="direct")
        self.assertEqual(state.mode, AgentMode.DIRECT)
        self.assertEqual(state.reasoning_effort, ReasoningEffort.HIGH)


if __name__ == "__main__":
    unittest.main()
