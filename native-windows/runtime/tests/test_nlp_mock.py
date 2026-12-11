import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

from src.data_models import ActionType, RoomUsageMode, SchoolScheduleInput, Section, Subject
import src.nlp_engine as nlp_engine
from src.nlp_engine import CodexAssistantNLP, NLPConfigurationError, NLPInferenceError


class FakeModel:
    def __init__(self, text):
        self.text = text

    def get_status(self):
        return {"authenticated": True}

    def run_streamed(self, *args, **kwargs):
        yield {"type": "chunk", "content": self.text}


class FailingModel:
    def get_status(self):
        raise AssertionError("The heuristic path should have returned before calling the model.")


class SequenceModel:
    def __init__(self, texts):
        self.texts = list(texts)
        self.calls = 0

    def get_status(self):
        return {"authenticated": True}

    def run_streamed(self, *args, **kwargs):
        if not self.texts:
            raise AssertionError("Unexpected extra request")
        self.calls += 1
        yield {"type": "chunk", "content": self.texts.pop(0)}


class TestNLPEngine(unittest.TestCase):
    def test_old_local_settings_migrate_without_losing_preferences(self):
        from src.data_models import AssistantSettings
        settings = AssistantSettings.model_validate({
            "provider": "local_llama", "local_model_path": "/old/model.gguf",
            "codex_allow_network": False, "telegram_relay_enabled": True,
            "telegram_last_update_id": 123,
        })
        self.assertEqual(settings.provider, "codex_sdk_auth0")
        self.assertNotIn("local_model_path", settings.model_dump())
        self.assertFalse(settings.codex_allow_network)
        self.assertTrue(settings.telegram_relay_enabled)
        self.assertEqual(settings.telegram_last_update_id, 123)

    def test_missing_codex_login_does_not_attempt_inference(self):
        agent = mock.Mock()
        agent.get_status.return_value = {"authenticated": False}
        with self.assertRaises(NLPConfigurationError):
            CodexAssistantNLP(agent=agent).parse_preference_feedback("βελτίωσε το πρόγραμμα", 3)
        agent.run_streamed.assert_not_called()

    def test_codex_error_is_reported_without_local_fallback(self):
        agent = mock.Mock()
        agent.get_status.return_value = {"authenticated": True}
        agent.run_streamed.return_value = iter([{"type": "error", "content": "offline"}])
        with self.assertRaisesRegex(NLPInferenceError, "offline"):
            CodexAssistantNLP(agent=agent).parse_preference_feedback("βελτίωσε το πρόγραμμα", 3)


    def test_parse_intent_with_injected_model(self):
        fake_json = (
            '{'
            '"assistant_text":"Προσθέτω περιορισμό.",'
            '"actions":[{'
            '"action_type":"create_constraint",'
            '"constraint":{'
            '"teacher_id":"PAPADOPOULOS",'
            '"constraint_type":"unavailable",'
            '"day":"Tuesday",'
            '"period":1,'
            '"weight":10,'
            '"is_hard":true'
            '}'
            '}],'
            '"needs_clarification":false,'
            '"clarification_question":null'
            '}'
        )

        nlp = CodexAssistantNLP(agent=FakeModel(fake_json))
        intent = nlp.parse_intent("Ο Παπαδόπουλος δεν μπορεί την Τρίτη 1η ώρα")

        self.assertEqual(intent.actions[0].action_type, ActionType.CREATE_CONSTRAINT)
        self.assertEqual(intent.actions[0].constraint.teacher_id, "PAPADOPOULOS")
        self.assertFalse(intent.needs_clarification)

    def test_parse_intent_keeps_empty_assistant_text(self):
        fake_json = (
            '{'
            '"assistant_text":"",'
            '"actions":[],'
            '"needs_clarification":false,'
            '"clarification_question":null'
            '}'
        )

        nlp = CodexAssistantNLP(agent=FakeModel(fake_json))
        intent = nlp.parse_intent("γεια σου")

        self.assertEqual(intent.assistant_text, "")
        self.assertEqual(intent.actions, [])

    def test_parse_followup_intent_with_injected_model(self):
        fake_json = (
            '{'
            '"assistant_text":"Θα ενημερώσω τον καθηγητή.",'
            '"actions":[{'
            '"action_type":"update_teacher",'
            '"teacher":{'
            '"id":"PAPADOPOULOS",'
            '"max_weekly_hours":21'
            '}'
            '}],'
            '"needs_clarification":false,'
            '"clarification_question":null'
            '}'
        )

        nlp = CodexAssistantNLP(agent=FakeModel(fake_json))
        intent = nlp.parse_followup_intent(
            original_user_text="ενημέρωσε τον Παπαδόπουλο",
            clarification_question="Πόσες ώρες θέλεις να έχει;",
            followup_answer="21",
        )

        self.assertEqual(intent.actions[0].action_type, ActionType.UPDATE_TEACHER)
        self.assertEqual(intent.actions[0].teacher.max_weekly_hours, 21)



    def test_room_request_asks_clarification_when_scope_is_ambiguous(self):
        state_data = SchoolScheduleInput(
            sections=[Section(id="A1", name="A1", grade="1")],
            subjects=[
                Subject(id="TECH_GYM", name="Τεχνολογία"),
                Subject(id="MUS_GYM", name="Μουσική"),
            ],
        )
        nlp = CodexAssistantNLP(agent=FailingModel())
        intent = nlp.parse_intent("Φτιάξε αίθουσες", state_data=state_data)

        self.assertTrue(intent.needs_clarification)
        self.assertEqual(intent.actions, [])
        self.assertIn("βασικές αίθουσες", intent.clarification_question)

    def test_room_request_builds_section_rooms_without_model_call(self):
        state_data = SchoolScheduleInput(
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="A2", name="A2", grade="1"),
            ],
            subjects=[Subject(id="TECH_GYM", name="Τεχνολογία")],
        )
        nlp = CodexAssistantNLP(agent=FailingModel())
        intent = nlp.parse_intent("Δημιούργησε αίθουσες για κάθε τμήμα", state_data=state_data)

        self.assertFalse(intent.needs_clarification)
        self.assertEqual(len(intent.actions), 2)
        self.assertTrue(all(action.action_type == ActionType.CREATE_ROOM for action in intent.actions))
        self.assertTrue(all(action.room.usage_mode == RoomUsageMode.SECTION_HOME for action in intent.actions))

    def test_room_request_builds_general_and_special_rooms(self):
        state_data = SchoolScheduleInput(
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="A2", name="A2", grade="1"),
            ],
            subjects=[
                Subject(id="TECH_GYM", name="Τεχνολογία"),
                Subject(id="ART_GYM", name="Καλλιτεχνικά"),
                Subject(id="MUS_GYM", name="Μουσική"),
                Subject(id="ENG_GYM", name="Αγγλικά"),
                Subject(id="2LANG_GYM", name="2η Ξένη Γλώσσα"),
            ],
        )
        nlp = CodexAssistantNLP(agent=FailingModel())
        intent = nlp.parse_intent(
            "Δημιούργησε αίθουσες για τα τμήματα γενικής και ειδικές για τεχνολογία, καλλιτεχνικά, μουσική και ξένες γλώσσες",
            state_data=state_data,
        )

        self.assertFalse(intent.needs_clarification)
        self.assertEqual(len(intent.actions), 6)
        special_actions = [action for action in intent.actions if action.room and action.room.usage_mode == RoomUsageMode.SUBJECT_SPECIFIC]
        self.assertEqual(len(special_actions), 4)
        language_room = next(action for action in special_actions if action.room.name == "Αίθουσα Ξένων Γλωσσών")
        self.assertIn("ENG_GYM", language_room.room.subject_ids)
        self.assertIn("2LANG_GYM", language_room.room.subject_ids)

    def test_parse_intent_supports_shorthand_room_list_without_model_call(self):
        state_data = SchoolScheduleInput(
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="A2", name="A2", grade="1"),
            ],
            subjects=[],
            rooms=[],
        )
        nlp = CodexAssistantNLP(agent=FailingModel())
        intent = nlp.parse_intent("A1 -> 1\nA2 -> 2", state_data=state_data)

        self.assertFalse(intent.needs_clarification)
        self.assertEqual(len(intent.actions), 2)
        self.assertEqual([action.room.section_id for action in intent.actions], ["A1", "A2"])
        self.assertEqual([action.room.name for action in intent.actions], ["1", "2"])

    def test_parse_intent_compound_prompt_combines_model_steps_in_order(self):
        model = SequenceModel(
            [
                (
                    '{'
                    '"assistant_text":"Πρώτο βήμα.",'
                    '"actions":[{'
                    '"action_type":"update_solver_rules",'
                    '"solver_rules":{"enforce_max_continuous":true,"max_continuous_hours":3}'
                    '}],'
                    '"needs_clarification":false,'
                    '"clarification_question":null'
                    '}'
                ),
                (
                    '{'
                    '"assistant_text":"Δεύτερο βήμα.",'
                    '"actions":[{'
                    '"action_type":"generate_schedule"'
                    '}],'
                    '"needs_clarification":false,'
                    '"clarification_question":null'
                    '}'
                ),
            ]
        )
        nlp = CodexAssistantNLP(agent=model)
        intent = nlp.parse_intent("ενημέρωσε το πρώτο αίτημα και μετά ενημέρωσε το δεύτερο αίτημα")

        self.assertFalse(intent.needs_clarification)
        self.assertEqual(model.calls, 2)
        self.assertEqual([action.action_type for action in intent.actions], [ActionType.UPDATE_SOLVER_RULES, ActionType.GENERATE_SCHEDULE])
        self.assertIn("σειρά", intent.assistant_text)

    def test_parse_intent_compound_prompt_reuses_previewed_state_between_steps(self):
        state_data = SchoolScheduleInput(subjects=[])
        model = SequenceModel(
            [
                (
                    '{'
                    '"assistant_text":"Καταχωρώ μάθημα.",'
                    '"actions":[{'
                    '"action_type":"create_subject",'
                    '"subject":{"name":"Φυσική"}'
                    '}],'
                    '"needs_clarification":false,'
                    '"clarification_question":null'
                    '}'
                )
            ]
        )
        nlp = CodexAssistantNLP(agent=model)
        intent = nlp.parse_intent(
            "καταχώρησε νέο γνωστικό αντικείμενο Φυσική και μετά ενημέρωσε το μάθημα Φυσική ώστε να είναι εργαστήριο",
            state_data=state_data,
        )

        self.assertFalse(intent.needs_clarification)
        self.assertEqual(model.calls, 1)
        self.assertEqual([action.action_type for action in intent.actions], [ActionType.CREATE_SUBJECT, ActionType.UPDATE_SUBJECT])
        self.assertEqual(intent.actions[0].subject.name, "Φυσική")
        self.assertTrue(intent.actions[1].subject.id)
        self.assertTrue(intent.actions[1].subject.is_lab)


if __name__ == "__main__":
    unittest.main()
