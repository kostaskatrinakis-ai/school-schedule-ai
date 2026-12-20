import unittest

from src.data_models import (Assignment, ActionType, AssistantIntent, SchoolScheduleInput, Section, Subject, Teacher)
from src.services.assistant_deterministic import build_deterministic_intent
from src.services.assistant_school_edits import build_school_edit_intent
from src.services.action_executor import execute_assistant_intent


def school():
    return SchoolScheduleInput(teachers=[Teacher(id="T1", name="Δειγματίδου Μαρία"),
        Teacher(id="T2", name="Δοκιμάδου Ελένη")], subjects=[Subject(id="S1", name="Μαθηματικά"),
        Subject(id="S2", name="Ιστορία")], sections=[Section(id="G2", name="Γ2", grade="3")],
        assignments=[Assignment(id="R1", teacher_id="T1", subject_id="S1", section_id="G2", hours_per_week=2)])


EXACT_PROMPT = "δειγματιδου δοκιμαδου οταν εχουν 4 ωρες συνεχομενο μαθημα να εχουν κενο μετα με βαρος 10. Η δειγματιδου καινει μια ωρα στο Γ2 και όχι δυο αφαιρεσαι την απο τις αναθεσεις"


class SchoolEditTests(unittest.TestCase):
    def test_agent_reads_assignment_aliases_and_greek_names_without_accents(self):
        from src.services.timetable_agent_context import inspect_school
        data = school()
        result = inspect_school(data, {"collection": "assignments"})
        self.assertEqual(result["collection"], "teaching_requirements")
        self.assertEqual(result["rows"][0]["id"], "R1")
        teacher = inspect_school(data, {"collection": "teachers", "query": "δειγματιδου"})
        self.assertEqual(teacher["rows"][0]["id"], "T1")

    def test_agent_can_inspect_solver_and_frame_without_exposing_settings_secrets(self):
        from src.services.timetable_agent_context import inspect_school, context_prompt
        data = school()
        data.assistant_settings.telegram_bot_token = "test-private-token"
        data.assistant_settings.telegram_chat_id = "test-private-chat"
        for collection in ["solver_rules", "schedule_frame", "settings", "emergency_plans", "duty_exclusions"]:
            self.assertEqual(inspect_school(data, {"collection": collection})["status"], "ok")
        self.assertNotIn("test-private", context_prompt(data))
        self.assertNotIn("telegram_bot_token", str(inspect_school(data, {"collection": "settings"})))

    def test_exact_prompt_keeps_both_teachers_and_assignment_correction(self):
        data = school()
        intent = build_deterministic_intent(EXACT_PROMPT, data)
        self.assertFalse(intent.needs_clarification)
        self.assertEqual(len(intent.actions), 3)
        updated, receipt = execute_assistant_intent(data, intent)
        self.assertFalse(receipt.errors, receipt.errors)
        self.assertEqual({c.teacher_id for c in updated.constraints}, {"T1", "T2"})
        self.assertTrue(all(c.min_consecutive_periods == 4 and c.weight == 10 and not c.is_hard
                            for c in updated.constraints))
        self.assertEqual([(r.id, r.hours_per_week) for r in updated.teaching_requirements], [("R1", 1)])
        self.assertEqual(data.teaching_requirements[0].hours_per_week, 2)

    def test_existing_rule_updates_without_duplicate(self):
        data, _ = execute_assistant_intent(school(), build_school_edit_intent(EXACT_PROMPT, school()))
        intent = build_school_edit_intent("Δειγματίδου μετά από 3 συνεχόμενες ώρες να έχει κενό με βάρος 20", data)
        updated, result = execute_assistant_intent(data, intent)
        self.assertFalse(result.errors)
        self.assertEqual(len(updated.constraints), 2)
        self.assertEqual(next(c for c in updated.constraints if c.teacher_id == "T1").weight, 20)

    def test_add_assignment(self):
        intent = build_school_edit_intent("Πρόσθεσε ανάθεση Δοκιμάδου Ιστορία στο Γ2 με δύο ώρες", school())
        updated, result = execute_assistant_intent(school(), intent)
        self.assertFalse(result.errors, result.errors)
        self.assertEqual(len(updated.teaching_requirements), 2)
        self.assertEqual(updated.teaching_requirements[-1].hours_per_week, 2)

    def test_remove_unique_assignment_without_subject(self):
        intent = build_school_edit_intent("Αφαίρεσε την ανάθεση Δειγματίδου στο Γ2", school())
        updated, result = execute_assistant_intent(school(), intent)
        self.assertFalse(result.errors)
        self.assertEqual(updated.teaching_requirements, [])

    def test_subtract_one_hour_keeps_row(self):
        intent = build_school_edit_intent("Αφαίρεσε μία ώρα από την ανάθεση Δειγματίδου στο Γ2", school())
        updated, result = execute_assistant_intent(school(), intent)
        self.assertFalse(result.errors)
        self.assertEqual(updated.teaching_requirements[0].hours_per_week, 1)

    def test_ambiguous_subject_is_a_question_without_any_actions(self):
        data = school()
        data.teaching_requirements.append(Assignment(id="R2", teacher_id="T1", subject_id="S2", section_id="G2", hours_per_week=2))
        intent = build_school_edit_intent(EXACT_PROMPT, data)
        self.assertTrue(intent.needs_clarification)
        self.assertEqual(intent.actions, [])
        self.assertIn("Ιστορία", intent.clarification_question)

    def test_explicit_all_removes_only_matching_rows(self):
        data = school()
        data.teaching_requirements += [Assignment(id="R2", teacher_id="T1", subject_id="S2", section_id="G2", hours_per_week=2),
            Assignment(id="R3", teacher_id="T2", subject_id="S2", section_id="G2", hours_per_week=2)]
        data.sync_legacy_from_core()
        intent = build_school_edit_intent("Αφαίρεσε όλες τις αναθέσεις Δειγματίδου στο Γ2", data)
        updated, result = execute_assistant_intent(data, intent)
        self.assertFalse(result.errors)
        self.assertEqual([r.id for r in updated.teaching_requirements], ["R3"])

    def test_unknown_mixed_instruction_stays_with_tool_agent(self):
        self.assertIsNone(build_school_edit_intent("Δειγματίδου μετά από 4 συνεχόμενες ώρες να έχει κενό. Άλλαξε τις εφημερίες", school()))

    def test_duplicate_surname_requires_clarification(self):
        data = school()
        data.teachers.append(Teacher(id="T3", name="Δειγματίδου Άννα"))
        intent = build_school_edit_intent("Δειγματίδου μετά από 4 συνεχόμενες ώρες να έχει κενό", data)
        self.assertTrue(intent.needs_clarification)

    def test_structured_partial_target_updates_unique_row(self):
        updated, result = execute_assistant_intent(school(), AssistantIntent.model_validate({"actions": [{"action_type": "update_assignment",
            "assignment": {"teacher_id": "T1", "section_id": "G2", "hours_per_week": 1}}]}))
        self.assertFalse(result.errors, result.errors)
        self.assertEqual(updated.teaching_requirements[0].hours_per_week, 1)

    def test_stable_id_target(self):
        intent = build_school_edit_intent("Διόρθωσε την ανάθεση R1 σε 1 ώρα", school())
        self.assertEqual(intent.actions[0].assignment.id, "R1")
        self.assertEqual(intent.actions[0].action_type, ActionType.UPDATE_ASSIGNMENT)

    def test_hard_and_day_scope(self):
        intent = build_school_edit_intent("Δειγματίδου υποχρεωτικά Δευτέρα μετά από τέσσερις συνεχόμενες ώρες να έχει κενό", school())
        rule = intent.actions[0].constraint
        self.assertTrue(rule.is_hard)
        self.assertEqual(rule.day.value, "Monday")

    def test_accented_add_and_remove_in_one_sentence_keeps_both_actions(self):
        intent = build_school_edit_intent("Πρόσθεσε ανάθεση Δοκιμάδου Ιστορία στο Γ2 δύο ώρες και αφαίρεσε την ανάθεση Δειγματίδου στο Γ2", school())
        self.assertEqual([a.action_type for a in intent.actions], [ActionType.CREATE_ASSIGNMENT, ActionType.DELETE_ASSIGNMENT])

    def test_unresolved_second_teacher_does_not_apply_only_first(self):
        self.assertIsNone(build_school_edit_intent("Δειγματίδου Άγνωστη όταν έχουν 4 συνεχόμενες ώρες να έχουν κενό μετά", school()))

    def test_queries_and_negations_never_execute_assignment_removal(self):
        for prompt in ["Ποια ανάθεση Δειγματίδου στο Γ2 αφαίρεσες;", "Μην αφαιρέσεις την ανάθεση Δειγματίδου στο Γ2",
                       "Δεν θέλω να αφαιρέσεις την ανάθεση Δειγματίδου στο Γ2"]:
            self.assertIsNone(build_school_edit_intent(prompt, school()))

    def test_rule_removal_uses_full_agent_instead_of_creating_a_new_break(self):
        self.assertIsNone(build_school_edit_intent("Αφαίρεσε τον περιορισμό Δειγματίδου για κενό μετά από 4 συνεχόμενες ώρες", school()))


if __name__ == "__main__":
    unittest.main()
