import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from src.data_models import SchoolScheduleInput
from src.services.codex_action_bridge import execute_plan, summarize_results
from src.services.timetable_agent_control import build_general_sections_payload, run_control_command
from src.state_manager import StateManager

_cwd = os.getcwd()
_spec = importlib.util.spec_from_file_location("codex_cli_under_test", Path(__file__).resolve().parents[1] / "scripts/timetable_codex_cli.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)
os.chdir(_cwd)


def section_command(grade, students=75):
    return {"command": "build-general-sections", "payload": {
        "grade_num": str(grade), "total_students": students, "max_students_per_section": 25,
    }}


def plan_text(commands):
    return "```codex-app-control\n" + json.dumps({"assistant_text": "Η ενέργεια ολοκληρώθηκε.", "commands": commands}, ensure_ascii=False) + "\n```"


class FakeEngine:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = []
    def get_status(self): return {"authenticated": True}
    def run_streamed(self, prompt, **kwargs):
        self.calls.append({"prompt": prompt, **kwargs})
        yield {"type": "chunk", "content": next(self.replies)}


class CodexActionTests(unittest.TestCase):
    def test_exact_school_edits_persist_through_native_chat_without_model_guess(self):
        from tests.services.test_assistant_school_edits import school, EXACT_PROMPT
        self.manager.save_data(school())
        engine = FakeEngine([])
        with patch.object(cli, "_engine", return_value=engine), patch.object(cli, "StateManager", return_value=self.manager):
            result = cli._chat({"prompt": EXACT_PROMPT})
        self.assertTrue(result["saved"], result)
        self.assertEqual(engine.calls, [])
        loaded = self.manager.load_data()
        self.assertEqual(len(loaded.constraints), 2)
        self.assertEqual(loaded.teaching_requirements[0].hours_per_week, 1)

    def test_explicit_assignment_removal_from_native_chat_is_authorized(self):
        from tests.services.test_assistant_school_edits import school
        self.manager.save_data(school())
        with patch.object(cli, "_engine", return_value=FakeEngine([])), patch.object(cli, "StateManager", return_value=self.manager):
            result = cli._chat({"prompt": "Αφαίρεσε την ανάθεση Δειγματίδου στο Γ2"})
        self.assertTrue(result["saved"], result)
        self.assertEqual(self.manager.load_data().teaching_requirements, [])

    def test_chat_edits_respect_app_write_permission(self):
        from tests.services.test_assistant_school_edits import school, EXACT_PROMPT
        data = school()
        data.assistant_settings.codex_admin_write = False
        self.manager.save_data(data)
        with patch.object(cli, "_engine", return_value=FakeEngine([])), patch.object(cli, "StateManager", return_value=self.manager):
            result = cli._chat({"prompt": EXACT_PROMPT})
        self.assertFalse(result["saved"])
        self.assertEqual(self.manager.load_data().constraints, [])

    def test_native_instructions_expose_full_controls_and_assignment_semantics(self):
        text = cli.build_native_codex_instruction_block()
        for token in ["teacher_break_after_consecutive", "hours_per_week=1", "create_assignment", "delete_assignment",
                      "Rooms", "Assistant settings", "archives", "solver"]:
            self.assertIn(token, text)

    def test_bad_collection_read_is_corrected_internally_then_assignment_changes(self):
        from tests.services.test_assistant_school_edits import school
        self.manager.save_data(school())
        first = {"command": "inspect-school", "payload": {"collection": "wrong-collection"}}
        second = {"command": "apply-intent", "payload": {"actions": [{"action_type": "update_assignment",
            "assignment": {"id": "R1", "hours_per_week": 1}}]}}
        engine = FakeEngine([plan_text([first]), plan_text([second])])
        with patch.object(cli, "_engine", return_value=engine), patch.object(cli, "StateManager", return_value=self.manager):
            result = cli._chat({"prompt": "Διόρθωσε τις αναθέσεις όπως συζητήσαμε"})
        self.assertTrue(result["saved"], result)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(engine.calls), 2)
        self.assertEqual(self.manager.load_data().teaching_requirements[0].hours_per_week, 1)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        original = os.getcwd()
        os.chdir(directory.name)
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, original)
        auth = patch("src.codex_agent_wrapper.CodexAgentWrapper.get_status", return_value={"authenticated": False})
        auth.start()
        self.addCleanup(auth.stop)
        self.manager = StateManager()
        self.manager.data = SchoolScheduleInput()
        self.manager.save_data(self.manager.data)

    def test_missing_students_asks_without_saving(self):
        result = build_general_sections_payload({"grade_num": "1"}, state_manager=self.manager)
        self.assertTrue(result["needs_clarification"])
        self.assertIn("Πόσοι μαθητές", result["clarification_question"])
        self.assertFalse(result["saved"])
        self.assertEqual(self.manager.data.sections, [])

    def test_all_commands_preflight_before_first_write(self):
        run = Mock()
        result = execute_plan({"commands": [section_command(1), section_command(2, 0)]}, self.manager, run)
        run.assert_not_called()
        self.assertTrue(result["needs_clarification"])
        self.assertFalse(result["saved"])

    def test_creates_and_persists_nine_sections_with_25_students(self):
        result = execute_plan({"commands": [section_command(grade) for grade in (1, 2, 3)]}, self.manager, run_control_command)
        saved = StateManager().data.sections
        self.assertEqual(len(saved), 9)
        self.assertEqual({section.count for section in saved}, {25})
        self.assertEqual({grade: sum(section.grade == grade for section in saved) for grade in ("1", "2", "3")}, {"1": 3, "2": 3, "3": 3})
        self.assertTrue(result["saved"])
        self.assertIn("9 τμήματα", result["message"])
        self.assertIn("225 μαθητές", result["message"])
        self.assertNotIn("build-general-sections", result["message"])

    def test_two_turn_clarification_keeps_original_request(self):
        first = "Βάλε 3 τμήματα στην Α, 3 στη Β και 3 στη Γ Γυμνασίου."
        question = "Πόσους μαθητές θέλεις σε κάθε τμήμα; Δεν έχει γίνει ακόμη αλλαγή."
        engine = FakeEngine([question, plan_text([section_command(grade) for grade in (1, 2, 3)])])
        with patch.object(cli, "_engine", return_value=engine):
            response = cli._chat({"prompt": first})
            self.assertFalse(response["saved"])
            self.assertEqual(StateManager().data.sections, [])
            second = cli._chat({"prompt": "Βάλε από 25 μαθητές σε κάθε τμήμα", "conversation": [
                {"role": "user", "content": first}, {"role": "assistant", "content": question},
            ]})
        self.assertEqual(engine.calls[1]["conversation"][0]["content"], first)
        self.assertTrue(second["saved"])
        self.assertEqual(len(StateManager().data.sections), 9)
        self.assertNotIn("Η ενέργεια ολοκληρώθηκε", second["message"])

    def test_schema_query_continues_internally_to_actual_action(self):
        engine = FakeEngine([plan_text([{"command": "schema"}]), plan_text([section_command(1)])])
        with patch.object(cli, "_engine", return_value=engine):
            result = cli._chat({"prompt": "Δημιούργησε 3 τμήματα Α με 25 μαθητές το καθένα."})
        self.assertEqual(len(engine.calls), 2)
        self.assertTrue(result["saved"])
        self.assertEqual(len(StateManager().data.sections), 3)
        self.assertNotIn("Unsupported", result["message"])

    def test_malformed_section_plan_can_be_repaired_from_known_facts(self):
        engine = FakeEngine([plan_text([{"command": "build-general-sections", "payload": {"grade_counts": {"Α": 3}}}]), plan_text([section_command(1)])])
        with patch.object(cli, "_engine", return_value=engine):
            result = cli._chat({"prompt": "3 τμήματα Α με 25 μαθητές το καθένα"})
        self.assertTrue(result["saved"])
        self.assertEqual(len(StateManager().data.sections), 3)

    def test_missing_fact_returns_question_after_preflight(self):
        engine = FakeEngine([plan_text([section_command(1, 0)]), "Πόσους μαθητές θέλεις σε κάθε τμήμα; Δεν έχει αποθηκευτεί αλλαγή."])
        with patch.object(cli, "_engine", return_value=engine):
            result = cli._chat({"prompt": "Δημιούργησε 3 τμήματα Α"})
        self.assertFalse(result["saved"])
        self.assertIn("Πόσους", result["message"])
        self.assertEqual(StateManager().data.sections, [])

    def test_unknown_command_does_not_leak_internal_english(self):
        result = execute_plan({"assistant_text": "Success", "commands": [{"command": "unknown-command"}]}, self.manager, Mock())
        self.assertFalse(result["saved"])
        self.assertNotIn("unknown-command", result["message"])
        self.assertNotIn("Success", result["message"])

    def test_partial_failure_is_reported_and_remaining_commands_stop(self):
        run = Mock(side_effect=[
            {"status": "ok", "saved": True, "sections": [{"name": "Α1", "count": 25}]},
            {"status": "error", "saved": False, "errors": ["Unsupported internal command"]},
        ])
        result = execute_plan({"commands": [section_command(grade) for grade in (1, 2, 3)]}, self.manager, run)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["saved"])
        self.assertIn("μόνο μέρος", result["message"])
        self.assertNotIn("Unsupported", result["message"])

    def test_rolled_back_applied_list_is_not_reported_as_saved(self):
        result = summarize_results([{"command": "apply-intent", "result": {
            "status": "needs_attention", "saved": False, "applied": ["Δημιουργήθηκε τμήμα Α1."],
            "errors": ["Δεν βρέθηκε εκπαιδευτικός."],
        }}], expected_count=1)
        self.assertNotIn("Δημιουργήθηκε", result["message"])
        self.assertIn("Δεν αποθηκεύτηκε", result["message"])

    def test_read_only_schema_does_not_require_write_permission(self):
        self.manager.data.assistant_settings.codex_admin_write = False
        result = execute_plan({"commands": [{"command": "schema"}]}, self.manager, run_control_command)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["continue_model"])

    def test_operation_failure_does_not_mark_valid_connection_broken(self):
        self.assertEqual(cli._cli_exit_code("chat", {"status": "needs_clarification", "saved": False}), 0)
        self.assertEqual(cli._cli_exit_code("chat", {"status": "partial", "saved": True}), 0)
        self.assertEqual(cli._cli_exit_code("chat", {"status": "error", "authenticated": False}), 1)

    def test_prompt_uses_actual_schema_and_no_nonexistent_confirmation(self):
        instructions = cli._codex_app_control_instructions(self.manager)
        self.assertIn('"total_students":75', instructions)
        self.assertIn("Complete apply-intent payload schema", instructions)
        self.assertIn("never", instructions.lower())


class AgentLoopTests(unittest.TestCase):
    setUp = CodexActionTests.setUp

    def test_compound_task_reads_fresh_saved_state_before_next_write(self):
        first = json.dumps({"commands": [section_command(1)], "continue_task": True})
        engine = FakeEngine([first, plan_text([{"command": "inspect-school", "payload": {"collection": "sections"}}]),
                             plan_text([section_command(2)])])
        with patch.object(cli, "_engine", return_value=engine):
            result = cli._chat({"prompt": "Βάλε τμήματα στην Α και Β και έλεγξέ τα."})
        self.assertTrue(result["saved"])
        self.assertEqual(len(StateManager().data.sections), 6)
        self.assertEqual(len(result["agent_run"]["steps"]), 3)
        self.assertIn('"sections": 3', engine.calls[1]["instructions"])
        self.assertTrue(result["agent_run"]["steps"][0]["verified_revision"])

    def test_repeated_mutation_is_not_executed_again(self):
        value = json.dumps({"commands": [section_command(1)], "continue_task": True})
        engine = FakeEngine([value, value])
        with patch.object(cli, "_engine", return_value=engine):
            result = cli._chat({"prompt": "Πρόσθεσε 3 τμήματα Α με 25 μαθητές."})
        self.assertTrue(result["saved"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(StateManager().data.sections), 3)
        self.assertIn("Δεν την επανέλαβα", result["message"])

    def test_concurrent_school_change_forces_replan_before_writing(self):
        class ChangingEngine(FakeEngine):
            def run_streamed(self, prompt, **kwargs):
                if not self.calls:
                    other = StateManager()
                    other.data.school_name = "Άλλο σχολείο — ενημερωμένη ονομασία"
                    other.save_data(other.data)
                yield from super().run_streamed(prompt, **kwargs)

        engine = ChangingEngine([plan_text([section_command(1)]), plan_text([section_command(2)])])
        with patch.object(cli, "_engine", return_value=engine):
            result = cli._chat({"prompt": "Πρόσθεσε τα τμήματα που χρειάζονται."})
        self.assertTrue(result["saved"])
        self.assertEqual(result["agent_run"]["steps"][0]["status"], "stale")
        self.assertEqual({s.grade for s in StateManager().data.sections}, {"2"})
        self.assertIn("Άλλο σχολείο", engine.calls[1]["instructions"])

    def test_question_after_saved_step_keeps_receipt_and_only_one_question(self):
        engine = FakeEngine([json.dumps({"commands": [section_command(1)], "continue_task": True}),
                             json.dumps({"needs_clarification": True, "clarification_question": "Πόσοι μαθητές στη Β; Πόσοι στη Γ;"})])
        with patch.object(cli, "_engine", return_value=engine):
            result = cli._chat({"prompt": "Βάλε 3 τμήματα Α με 25 μαθητές και μετά τη Β."})
        self.assertTrue(result["saved"])
        self.assertEqual(result["clarification_question"], "Πόσοι μαθητές στη Β;")
        self.assertNotIn("καμία αλλαγή", result["message"])

    def test_context_keeps_constraints_and_filters_credentials(self):
        from src.services.timetable_agent_context import context_prompt
        data = self.manager.data.model_dump(mode="json")
        data["assistant_settings"]["telegram_bot_token"] = "PRIVATE_SENTINEL"
        self.manager.data = SchoolScheduleInput.model_validate(data)
        text = context_prompt(self.manager.data)
        self.assertNotIn("PRIVATE_SENTINEL", text)
        self.assertIn('"constraints"', text)
        self.assertIn('"solver_rules"', text)

    def test_preview_does_not_persist_and_skill_loader_is_allowlisted(self):
        before = Path(self.manager.file_path).read_bytes()
        result = run_control_command("preview-intent", json.dumps({"actions": [{"action_type": "create_teacher", "teacher": {"name": "Δοκιμή Μαρία"}}]}))
        self.assertFalse(result["saved"])
        self.assertTrue(result["applied"])
        self.assertEqual(Path(self.manager.file_path).read_bytes(), before)
        skill = run_control_command("load-agent-skill", '{"name":"school-constraints"}')
        self.assertIn("min_consecutive_periods", skill["instructions"])
        with self.assertRaises(ValueError):
            run_control_command("load-agent-skill", '{"name":"../../school_data.json"}')

    def test_group_skill_is_loaded_and_language_creation_persists_memberships(self):
        from src.data_models import Section, Subject
        self.manager.data.sections = [Section(id=sid, name=sid, grade="2", count=24) for sid in ["B1", "B2"]]
        self.manager.data.subjects = [Subject(id="FR_GYM", name="Γαλλικά"), Subject(id="DE_GYM", name="Γερμανικά")]
        self.manager.save_data(self.manager.data)
        command = {"command": "build-teaching-groups", "payload": {
            "preset": "language", "member_section_ids": ["B1", "B2"],
            "french_count": 24, "german_count": 24,
            "french_member_counts": {"B1": 12, "B2": 12},
            "german_member_counts": {"B1": 12, "B2": 12}, "replace_conflicts": False}}
        engine = FakeEngine([plan_text([command])])
        with patch.object(cli, "_engine", return_value=engine):
            result = cli._chat({"prompt": "Συγχρόνισε τα Γαλλικά και Γερμανικά του Β1+Β2, μισοί μαθητές σε κάθε γλώσσα."})
        self.assertTrue(result["saved"], result)
        self.assertIn("school-groups", result["agent_run"]["skills"])
        self.assertIn("They never swap languages", engine.calls[0]["instructions"])
        groups = [row for row in StateManager().data.sections if row.is_teaching_group]
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0].member_student_counts, {"B1": 12, "B2": 12})
        self.assertEqual(groups[0].parallel_group_id, groups[1].parallel_group_id)
        self.assertIsNone(groups[0].rotation)

    def test_bounded_read_loop(self):
        engine = FakeEngine([plan_text([{"command": "inspect-school"}])] * 6)
        with patch.object(cli, "_engine", return_value=engine):
            result = cli._chat({"prompt": "Έλεγξε τα δεδομένα."})
        self.assertEqual(len(engine.calls), 6)
        self.assertFalse(result["saved"])
        self.assertEqual(result["status"], "needs_attention")

    def test_failed_atomic_save_never_returns_saved_receipt(self):
        with patch("src.services.school_data_store.atomic_bytes", side_effect=OSError("disk full")):
            result = execute_plan({"commands": [section_command(1)]}, self.manager, run_control_command)
        self.assertFalse(result["saved"])
        self.assertEqual(StateManager().data.sections, [])

    def test_deletion_inside_intent_requires_explicit_confirmation_flag(self):
        run = Mock()
        result = execute_plan({"commands": [{"command": "apply-intent", "payload": {"actions": [
            {"action_type": "delete_teacher", "teacher": {"id": "T1"}}]}}]}, self.manager, run)
        run.assert_not_called()
        self.assertTrue(result["needs_clarification"])


@unittest.skipUnless(os.getenv("SCHOOL_SCHEDULE_LIVE_CODEX_TEST") == "1", "Opt-in real Codex account test")
class LiveCodexSectionConversationTests(unittest.TestCase):
    def test_real_two_turn_conversation_in_isolated_school(self):
        original = os.getcwd()
        with tempfile.TemporaryDirectory() as directory:
            try:
                os.chdir(directory)
                manager = StateManager()
                manager.data = SchoolScheduleInput()
                manager.data.assistant_settings.codex_allow_network = False
                manager.save_data(manager.data)
                first_prompt = "Μπορείς να βάλεις 3 τμήματα στην Α Γυμνασίου, 3 στη Β και 3 στη Γ;"
                settings = {"model": "gpt-6-sol", "reasoning_effort": "low"}
                first = cli._chat({**settings, "prompt": first_prompt})
                print("FIRST REPLY:", first.get("message"), flush=True)
                self.assertFalse(first.get("saved"))
                self.assertEqual(len(StateManager().data.sections), 0)
                self.assertIn("μαθητ", first["message"].lower())
                second = cli._chat({**settings, "prompt": "Βάλε από 25 μαθητές σε κάθε τμήμα", "conversation": [
                    {"role": "user", "content": first_prompt}, {"role": "assistant", "content": first["message"]},
                ]})
                print("SECOND REPLY:", second.get("message"), flush=True)
                self.assertTrue(second.get("saved"))
                sections = StateManager().data.sections
                self.assertEqual(len(sections), 9)
                self.assertEqual({section.count for section in sections}, {25})
                self.assertEqual({grade: sum(section.grade == grade for section in sections) for grade in ("1", "2", "3")}, {"1": 3, "2": 3, "3": 3})
            finally:
                os.chdir(original)


if __name__ == "__main__":
    unittest.main()
