from __future__ import annotations

import json
import unittest

from semacad_core.plan_revision import (
    build_harness_plan_revision_prompt,
    build_user_plan_revision_prompt,
)
from semacad_core.protocol import CandidatePlan


def clarification_plan() -> CandidatePlan:
    return CandidatePlan(
        task_id="flange-task",
        summary="创建六孔法兰；等待确认放置方向",
        proposed_operations=(),
        clarification_questions=("是否在 XY 平面沿 +Z 拉伸？",),
    )


class PlanRevisionPromptTests(unittest.TestCase):
    def test_user_revision_preserves_original_request_and_safe_candidate(self) -> None:
        prompt = build_user_plan_revision_prompt(
            task_id="flange-task",
            original_prompt="创建外径80毫米、厚10毫米、孔径6毫米的六孔法兰",
            previous_plan=clarification_plan(),
            feedback="确认 XY 平面、沿 +Z 拉伸",
        )
        payload = json.loads(prompt)

        self.assertEqual(payload["taskId"], "flange-task")
        self.assertIn("外径80毫米", payload["originalRequest"])
        self.assertEqual(payload["previousCandidatePlan"]["taskId"], "flange-task")
        self.assertEqual(payload["revision"]["kind"], "user_feedback")
        self.assertIn("沿 +Z", payload["revision"]["feedback"])
        self.assertNotIn("reasoning_content", prompt)

    def test_harness_revision_preserves_plan_and_only_safe_diagnostic(self) -> None:
        prompt = build_harness_plan_revision_prompt(
            task_id="flange-task",
            original_prompt="创建六孔法兰",
            previous_plan=clarification_plan(),
            phase="compile",
            code="VALIDATION_FAILED",
            message="The local Harness rejected the candidate plan.",
            revision=1,
            maximum_revisions=3,
        )
        payload = json.loads(prompt)

        self.assertEqual(payload["originalRequest"], "创建六孔法兰")
        self.assertEqual(payload["previousCandidatePlan"]["summary"], "创建六孔法兰；等待确认放置方向")
        self.assertEqual(payload["revision"]["kind"], "harness_diagnostic")
        self.assertEqual(payload["revision"]["code"], "VALIDATION_FAILED")
        self.assertNotIn("reasoning_content", prompt)

    def test_user_revision_rejects_empty_feedback(self) -> None:
        with self.assertRaises(ValueError):
            build_user_plan_revision_prompt(
                task_id="flange-task",
                original_prompt="创建六孔法兰",
                previous_plan=None,
                feedback="  ",
            )

    def test_revision_redacts_secrets_paths_and_bounds_visible_text(self) -> None:
        prompt = build_user_plan_revision_prompt(
            task_id="flange-task",
            original_prompt=("尺寸说明" * 5_000) + " api_key=original-secret",
            previous_plan=None,
            feedback="Authorization: Bearer feedback-secret /Users/alice/private.FCStd",
        )
        payload = json.loads(prompt)

        self.assertLessEqual(len(payload["originalRequest"]), 16_384)
        self.assertNotIn("original-secret", prompt)
        self.assertNotIn("feedback-secret", prompt)
        self.assertNotIn("/Users/alice", prompt)
        self.assertIn("[redacted]", payload["revision"]["feedback"])
        self.assertIn("<home>", payload["revision"]["feedback"])


if __name__ == "__main__":
    unittest.main()
