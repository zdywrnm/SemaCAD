from __future__ import annotations

import unittest

from semacad_core.conversation import (
    APP_HELP_CONTEXT_VERSION,
    AppHelpContext,
    AssistantReply,
    Clarification,
    ConversationApplicationService,
    ConversationPhase,
    ConversationTurnState,
    InteractionMode,
    ModelingIntent,
    conversation_result_from_dict,
    sanitize_visible_message,
)
from semacad_core.errors import ErrorCode, SemaError


class ConversationResultTests(unittest.TestCase):
    def test_app_help_context_is_versioned_and_strict(self) -> None:
        context = AppHelpContext(
            app_version="0.2.0 Beta 1",
            locale="zh-CN",
            capabilities=("普通 CAD 问答", "明确建模请求可进入本地试算"),
            safety_rules=("确认前不修改文档",),
        )
        self.assertEqual(context.to_dict()["schemaVersion"], APP_HELP_CONTEXT_VERSION)
        self.assertEqual(AppHelpContext.from_dict(context.to_dict()), context)
        invalid = context.to_dict()
        invalid["localPath"] = "/Users/a/model.FCStd"
        with self.assertRaises(SemaError):
            AppHelpContext.from_dict(invalid)

    def test_all_three_results_round_trip_strictly(self) -> None:
        values = (
            AssistantReply("你好，我可以介绍 semaCAD 的使用方法。"),
            Clarification("你是想了解操作步骤，还是要我修改当前模型？"),
            ModelingIntent("创建直径 80 mm、厚 10 mm 的圆盘"),
        )
        for value in values:
            self.assertEqual(conversation_result_from_dict(value.to_dict()), value)

    def test_unknown_kind_fields_and_empty_text_fail_closed(self) -> None:
        invalid = (
            {"kind": "other", "message": "x"},
            {"kind": "assistant_reply", "message": "ok", "plan": {}},
            {"kind": "modeling_intent", "normalizedPrompt": ""},
        )
        for value in invalid:
            with self.assertRaises(SemaError):
                conversation_result_from_dict(value)

    def test_visible_text_is_bounded_and_secret_values_are_redacted(self) -> None:
        visible = sanitize_visible_message(
            "如何计算 token？ api_key=sk-private /Users/alice/model.FCStd " + "甲" * 20_000
        )
        self.assertIn("如何计算 token", visible)
        self.assertNotIn("sk-private", visible)
        self.assertNotIn("/Users/alice", visible)
        self.assertLessEqual(len(visible), 16_384)


class ConversationTurnStateTests(unittest.TestCase):
    def start(self, *, mode: str = "normal") -> ConversationTurnState:
        return ConversationTurnState.start(
            turn_id="turn-1",
            conversation_id="conversation-1",
            generation=3,
            prompt="你好",
            mode=mode,
            reasoning_effort="high",
            document_instance_hint=None,
        )

    def test_normal_mode_is_default_capable_and_not_agent_direct_mode(self) -> None:
        state = self.start()
        self.assertEqual(state.mode, InteractionMode.NORMAL)
        self.assertEqual(state.phase, ConversationPhase.ROUTING)
        self.assertTrue(
            state.accepts_callback(
                turn_id="turn-1", conversation_id="conversation-1", generation=3
            )
        )

    def test_reply_and_clarification_end_routing_without_agent_task(self) -> None:
        replied = self.start().accept_result(AssistantReply("你好！"))
        clarified = self.start().accept_result(Clarification("需要我做什么？"))
        self.assertEqual(replied.phase, ConversationPhase.ANSWERED)
        self.assertEqual(clarified.phase, ConversationPhase.CLARIFICATION_REQUIRED)
        self.assertIsNone(replied.source_agent_task_id)
        self.assertIsNone(clarified.source_agent_task_id)

    def test_only_modeling_intent_can_promote(self) -> None:
        routing = self.start().accept_result(ModelingIntent("创建法兰"))
        promoted = routing.promote("task-1")
        self.assertEqual(promoted.phase, ConversationPhase.PROMOTED)
        self.assertEqual(promoted.source_agent_task_id, "task-1")
        with self.assertRaises(SemaError):
            self.start().promote("task-2")

    def test_unknown_effort_and_xhigh_are_rejected(self) -> None:
        for effort in ("xhigh", "unknown"):
            with self.assertRaises(SemaError) as caught:
                ConversationTurnState.start(
                    turn_id="turn",
                    conversation_id="conversation",
                    generation=0,
                    prompt="test",
                    mode="normal",
                    reasoning_effort=effort,
                )
            self.assertEqual(caught.exception.code, ErrorCode.INVALID_SCHEMA)


class ConversationApplicationServiceTests(unittest.TestCase):
    def test_new_turn_cancels_inflight_turn_and_discards_late_result(self) -> None:
        service = ConversationApplicationService()
        first = service.submit(
            "你好",
            "normal",
            "high",
            conversation_id="global",
            turn_id="turn-1",
        )
        second = service.submit(
            "怎么创建孔？",
            "plan",
            "max",
            conversation_id="global",
            turn_id="turn-2",
        )
        self.assertEqual(service.state(first.turn_id).phase, ConversationPhase.CANCELLED)
        self.assertEqual(second.generation, first.generation + 1)
        self.assertIsNone(
            service.accept_result(
                AssistantReply("迟到"),
                turn_id=first.turn_id,
                conversation_id="global",
                generation=first.generation,
            )
        )

    def test_modeling_result_requires_explicit_promotion(self) -> None:
        service = ConversationApplicationService()
        turn = service.submit(
            "创建法兰",
            "normal",
            "low",
            conversation_id="global",
            turn_id="turn-1",
        )
        routing = service.accept_result(
            ModelingIntent("创建圆形法兰"),
            turn_id=turn.turn_id,
            conversation_id=turn.conversation_id,
            generation=turn.generation,
        )
        self.assertIsNotNone(routing)
        self.assertEqual(routing.phase, ConversationPhase.ROUTING)
        promoted = service.promote(turn.turn_id, "agent-task")
        self.assertEqual(promoted.phase, ConversationPhase.PROMOTED)


if __name__ == "__main__":
    unittest.main()
