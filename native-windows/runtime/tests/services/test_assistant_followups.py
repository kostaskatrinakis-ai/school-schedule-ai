import unittest

from src.data_models import (
    ActionType,
    AssistantAction,
    AssistantIntent,
    Room,
    RoomActionPayload,
    RoomUsageMode,
    SchoolScheduleInput,
    Section,
)
from src.services.assistant_followups import resolve_pending_followup_intent


class TestAssistantFollowups(unittest.TestCase):
    def setUp(self):
        self.state = SchoolScheduleInput(
            sections=[
                Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=24),
                Section(id="A2", name="A2 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=25),
                Section(id="A3", name="A3 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=24),
                Section(id="B1", name="B1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="2", count=26),
            ],
            rooms=[Room(id="ROOM_A1", name="Α1", usage_mode="general", room_type="classroom")],
        )

    def test_resolve_pending_followup_uses_deterministic_reconstruction(self):
        intent, error, original_prompt = resolve_pending_followup_intent(
            prompt="26 μαθητές",
            raw_task={
                "kind": "llm_clarification",
                "original_prompt": "ενημέρωσε το τμήμα Α1",
                "clarification_question": "Πόσους μαθητές θέλεις να βάλω;",
            },
            state_data=self.state,
            history=[],
            parse_followup_intent=lambda **kwargs: AssistantIntent(assistant_text="fallback", actions=[]),
        )
        self.assertIsNone(error)
        self.assertEqual(original_prompt, "ενημέρωσε το τμήμα Α1")
        self.assertIsNotNone(intent)
        self.assertEqual(len(intent.actions), 1)
        self.assertEqual(intent.actions[0].section.id, "A1")
        self.assertEqual(intent.actions[0].section.count, 26)

    def test_resolve_pending_followup_falls_back_to_llm_callback(self):
        callback_calls = []

        def _callback(**kwargs):
            callback_calls.append(kwargs)
            return AssistantIntent(assistant_text="llm", actions=[])

        intent, error, original_prompt = resolve_pending_followup_intent(
            prompt="ναι",
            raw_task={
                "kind": "llm_clarification",
                "original_prompt": "κάνε κάτι σύνθετο",
                "clarification_question": "Θέλεις να συνεχίσω;",
            },
            state_data=self.state,
            history=[{"role": "user", "content": "κάνε κάτι σύνθετο"}],
            parse_followup_intent=_callback,
        )
        self.assertIsNone(error)
        self.assertEqual(original_prompt, "κάνε κάτι σύνθετο")
        self.assertEqual(intent.assistant_text, "llm")
        self.assertEqual(len(callback_calls), 1)
        self.assertEqual(callback_calls[0]["followup_answer"], "ναι")

    def test_resolve_pending_followup_can_disambiguate_exact_section_answer(self):
        intent, error, original_prompt = resolve_pending_followup_intent(
            prompt="A1",
            raw_task={
                "kind": "llm_clarification",
                "original_prompt": "η αιθουσα Α1 ειναι σταθερη για το τμημα ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ αποθηκευσε την αιθουσα αυτη",
                "clarification_question": "Ποιο τμήμα εννοείς; Πιθανά: A1, A2, A3, B1",
            },
            state_data=self.state,
            history=[],
            parse_followup_intent=lambda **kwargs: AssistantIntent(assistant_text="llm", actions=[]),
        )
        self.assertIsNone(error)
        self.assertEqual(original_prompt, "η αιθουσα Α1 ειναι σταθερη για το τμημα ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ αποθηκευσε την αιθουσα αυτη")
        self.assertIsNotNone(intent)
        self.assertEqual(len(intent.actions), 1)
        self.assertEqual(intent.actions[0].room.id, "ROOM_A1")
        self.assertEqual(intent.actions[0].room.section_id, "A1")

    def test_resolve_pending_followup_prefers_raw_intent_slot_filling(self):
        intent, error, original_prompt = resolve_pending_followup_intent(
            prompt="A1",
            raw_task={
                "kind": "llm_clarification",
                "original_prompt": "η αιθουσα Α1 ειναι σταθερη για το τμημα ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ αποθηκευσε την αιθουσα αυτη",
                "clarification_question": "Ποιο τμήμα εννοείς;",
                "raw_intent": AssistantIntent(
                    assistant_text="Θα ενημερώσω την αίθουσα Α1.",
                    actions=[
                        AssistantAction(
                            action_type=ActionType.UPDATE_ROOM,
                            room=RoomActionPayload(
                                id="ROOM_A1",
                                usage_mode=RoomUsageMode.SECTION_HOME,
                            ),
                        )
                    ],
                ).model_dump(mode="json"),
            },
            state_data=self.state,
            history=[],
            parse_followup_intent=lambda **kwargs: AssistantIntent(assistant_text="llm", actions=[]),
        )
        self.assertIsNone(error)
        self.assertEqual(original_prompt, "η αιθουσα Α1 ειναι σταθερη για το τμημα ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ αποθηκευσε την αιθουσα αυτη")
        self.assertIsNotNone(intent)
        self.assertEqual(len(intent.actions), 1)
        self.assertEqual(intent.actions[0].room.id, "ROOM_A1")
        self.assertEqual(intent.actions[0].room.section_id, "A1")

    def test_resolve_pending_followup_rejects_invalid_payload(self):
        intent, error, original_prompt = resolve_pending_followup_intent(
            prompt="ναι",
            raw_task={"broken": True},
            state_data=self.state,
            history=[],
            parse_followup_intent=lambda **kwargs: AssistantIntent(assistant_text="llm", actions=[]),
        )
        self.assertIsNone(intent)
        self.assertIsNotNone(error)
        self.assertIsNone(original_prompt)


if __name__ == "__main__":
    unittest.main()
