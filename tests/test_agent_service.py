from __future__ import annotations

import unittest

from semacad_core.agent_service import AgentApplicationService
from semacad_core.agent_state import AgentMode, AgentPhase, ReasoningEffort
from semacad_core.errors import SemaError
from semacad_core.protocol import CandidatePlan


def candidate(task_id: str) -> CandidatePlan:
    return CandidatePlan(
        task_id=task_id,
        summary="安全计划",
        proposed_operations=(),
        clarification_questions=(),
    )


class AgentApplicationServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = AgentApplicationService()
        self.state = self.service.submit(
            "创建法兰",
            AgentMode.PLAN,
            ReasoningEffort.HIGH,
            document_instance_id="doc-1",
            base_revision=4,
            task_id="task-1",
        )

    def test_commands_follow_plan_shadow_approval_commit_flow(self) -> None:
        ready = self.service.accept_candidate(
            candidate("task-1"),
            task_id="task-1",
            generation=0,
            document_instance_id="doc-1",
            base_revision=4,
            provider_revision=1,
        )
        compiling = self.service.execute_plan(
            "task-1", ready.candidate_revision, ready.generation
        )
        self.assertEqual(compiling.phase, AgentPhase.COMPILING)
        shadowing = self.service.begin_shadow("task-1", harness_revision=1)
        preview = self.service.accept_preview(
            task_id="task-1",
            generation=shadowing.generation,
            document_instance_id="doc-1",
            base_revision=4,
            preview_hash="preview-hash",
            summary="预览安全摘要",
        )
        self.assertEqual(preview.phase, AgentPhase.PREVIEW_READY)
        self.assertEqual(
            self.service.approve_preview("task-1", 0, "preview-hash").phase,
            AgentPhase.COMMITTING,
        )
        self.assertEqual(self.service.commit_succeeded("task-1").phase, AgentPhase.COMMITTED)

    def test_late_candidate_and_preview_are_discarded(self) -> None:
        stale = self.service.document_changed("task-1", base_revision=5)
        self.assertEqual(stale.generation, 1)
        self.assertIsNone(
            self.service.accept_candidate(
                candidate("task-1"),
                task_id="task-1",
                generation=0,
                document_instance_id="doc-1",
                base_revision=4,
                provider_revision=1,
            )
        )
        restarted = self.service.restart_after_stale("task-1")
        ready = self.service.accept_candidate(
            candidate("task-1"),
            task_id="task-1",
            generation=1,
            document_instance_id="doc-1",
            base_revision=5,
            provider_revision=2,
        )
        self.service.execute_plan("task-1", ready.candidate_revision, restarted.generation)
        self.service.begin_shadow("task-1", harness_revision=1)
        self.service.document_changed("task-1", base_revision=6)
        self.assertIsNone(
            self.service.accept_preview(
                task_id="task-1",
                generation=1,
                document_instance_id="doc-1",
                base_revision=5,
                preview_hash="old-preview",
                summary="late",
            )
        )

    def test_revision_invalidates_candidate_and_preview_identity(self) -> None:
        ready = self.service.accept_candidate(
            candidate("task-1"),
            task_id="task-1",
            generation=0,
            document_instance_id="doc-1",
            base_revision=4,
            provider_revision=1,
        )
        revised = self.service.revise_plan("task-1", "孔数改成 8")
        self.assertEqual(revised.phase, AgentPhase.REVISING)
        self.assertEqual(revised.generation, ready.generation + 1)
        self.assertIsNone(revised.candidate_plan)
        self.assertIsNone(revised.preview_hash)
        with self.assertRaises(SemaError):
            self.service.execute_plan("task-1", ready.candidate_revision, ready.generation)

    def test_new_submit_cancels_previous_active_task_for_document(self) -> None:
        second = self.service.submit(
            "修改法兰",
            "direct",
            "max",
            document_instance_id="doc-1",
            base_revision=4,
            task_id="task-2",
        )
        self.assertEqual(self.service.state("task-1").phase, AgentPhase.CANCELLED)
        self.assertEqual(self.service.active_for_document("doc-1"), second)


if __name__ == "__main__":
    unittest.main()
