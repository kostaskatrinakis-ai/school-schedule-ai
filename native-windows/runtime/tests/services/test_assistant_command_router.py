"""Tests για τον τοπικό NL command router."""
import unittest
from typing import Any

from src.services.assistant_command_router import route_assistant_command


class _FakeSlot:
    def __init__(self, day: str, period: int):
        self.day = day
        self.period = period


class _FakeEntry:
    def __init__(self, day: str, period: int):
        self.slot = _FakeSlot(day, period)


class _FakeScheduled:
    def __init__(self, requirement_id: str, entries):
        self.requirement_id = requirement_id
        self.entries = entries


class _FakeObj:
    def __init__(self, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)


class _FakeManager:
    def __init__(self):
        teacher = _FakeObj(id="T1", name="Παπαδόπουλος")
        subject = _FakeObj(id="MATH", name="Μαθηματικά")
        section = _FakeObj(id="A1", name="Α1")
        requirement = _FakeObj(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", co_teacher_id=None)
        base_schedule = _FakeObj(
            scheduled_assignments=[_FakeScheduled("ASN1", [_FakeEntry("Monday", 2)])]
        )
        self.data = _FakeObj(
            teachers=[teacher],
            subjects=[subject],
            sections=[section],
            teaching_requirements=[requirement],
            assignments=[requirement],
            base_schedule=base_schedule,
        )


class _RecordingRunner:
    def __init__(self, responses: dict[str, dict[str, Any]]):
        self.responses = responses
        self.calls: list[tuple[str, str]] = []

    def __call__(self, command: str, payload: str = "") -> dict[str, Any]:
        self.calls.append((command, payload))
        return dict(self.responses.get(command, {"status": "ok"}))


class TestArchiveRouting(unittest.TestCase):
    def test_list_archives(self):
        runner = _RecordingRunner(
            {
                "list-schedule-archives": {
                    "archives": [
                        {"filename": "base_2026-06-01.json", "kind": "base", "created_at": "2026-06-01", "path": "/a/base_2026-06-01.json"},
                    ]
                }
            }
        )
        outcome = route_assistant_command("Δείξε μου τα αποθηκευμένα προγράμματα", _FakeManager(), runner)
        self.assertIsNotNone(outcome)
        self.assertIn("base_2026-06-01.json", outcome.message)
        self.assertEqual(runner.calls[0][0], "list-schedule-archives")

    def test_restore_with_unique_match_executes(self):
        runner = _RecordingRunner(
            {
                "list-schedule-archives": {
                    "archives": [
                        {"filename": "base_2026-06-01.json", "kind": "base", "created_at": "2026-06-01", "path": "/a/base_2026-06-01.json"},
                        {"filename": "base_2026-05-12.json", "kind": "base", "created_at": "2026-05-12", "path": "/a/base_2026-05-12.json"},
                    ]
                },
                "restore-schedule-archive": {"applied": ["Επαναφέρθηκε."], "saved": True},
            }
        )
        outcome = route_assistant_command(
            "Κάνε επαναφορά το αποθηκευμένο πρόγραμμα base_2026-05-12.json",
            _FakeManager(),
            runner,
        )
        self.assertIsNotNone(outcome)
        self.assertTrue(outcome.saved)
        restore_calls = [call for call in runner.calls if call[0] == "restore-schedule-archive"]
        self.assertEqual(len(restore_calls), 1)
        self.assertIn("base_2026-05-12.json", restore_calls[0][1])

    def test_restore_ambiguous_asks_for_clarification(self):
        runner = _RecordingRunner(
            {
                "list-schedule-archives": {
                    "archives": [
                        {"filename": "base_a.json", "kind": "base", "path": "/a/base_a.json"},
                        {"filename": "base_b.json", "kind": "base", "path": "/a/base_b.json"},
                    ]
                },
            }
        )
        outcome = route_assistant_command("Επανέφερε το αποθηκευμένο πρόγραμμα", _FakeManager(), runner)
        self.assertIsNotNone(outcome)
        self.assertTrue(outcome.needs_clarification)
        self.assertFalse(any(call[0] == "restore-schedule-archive" for call in runner.calls))


class TestDutyRouting(unittest.TestCase):
    def test_generate_duties(self):
        runner = _RecordingRunner({"generate-duties": {"applied": ["Δημιουργήθηκαν 12 εφημερίες."], "saved": True}})
        outcome = route_assistant_command("Φτιάξε τις εφημερίες της εβδομάδας", _FakeManager(), runner)
        self.assertIsNotNone(outcome)
        self.assertIn("12", outcome.message)

    def test_duty_summary(self):
        runner = _RecordingRunner(
            {
                "duty-summary": {
                    "duty_summary": {
                        "per_teacher": [
                            {"teacher_id": "T1", "teacher_name": "Παπαδόπουλος", "count": 2.0},
                        ],
                        "uncovered": 0,
                    }
                }
            }
        )
        outcome = route_assistant_command("Ποιος έχει τις περισσότερες εφημερίες; Δείξε σύνοψη εφημεριών", _FakeManager(), runner)
        self.assertIsNotNone(outcome)
        self.assertIn("Παπαδόπουλος", outcome.message)


class TestEmergencyRouting(unittest.TestCase):
    def test_emergency_with_teacher_and_day(self):
        runner = _RecordingRunner(
            {"generate-emergency-schedule": {"applied": ["Έκτακτο πρόγραμμα δημιουργήθηκε."], "saved": True}}
        )
        outcome = route_assistant_command(
            "Ο Παπαδόπουλος λείπει, φτιάξε έκτακτο πρόγραμμα για Δευτέρα",
            _FakeManager(),
            runner,
        )
        self.assertIsNotNone(outcome)
        self.assertTrue(outcome.saved)
        call = next(call for call in runner.calls if call[0] == "generate-emergency-schedule")
        self.assertIn("T1", call[1])
        self.assertIn("Monday", call[1])

    def test_emergency_without_day_asks(self):
        runner = _RecordingRunner({})
        outcome = route_assistant_command(
            "Φτιάξε έκτακτο πρόγραμμα, λείπει ο Παπαδόπουλος",
            _FakeManager(),
            runner,
        )
        self.assertIsNotNone(outcome)
        self.assertTrue(outcome.needs_clarification)


class TestMoveRouting(unittest.TestCase):
    def test_move_entry(self):
        runner = _RecordingRunner({"move-schedule-entry": {"applied": ["Μετακινήθηκε."], "saved": True}})
        outcome = route_assistant_command(
            "Μετακίνησε τα Μαθηματικά του Α1 από Δευτέρα 2η ώρα σε Τρίτη 3η ώρα",
            _FakeManager(),
            runner,
        )
        self.assertIsNotNone(outcome)
        self.assertTrue(outcome.saved, outcome.message)
        call = next(call for call in runner.calls if call[0] == "move-schedule-entry")
        self.assertIn("ASN1", call[1])
        self.assertIn("Tuesday", call[1])

    def test_move_unknown_slot_asks(self):
        runner = _RecordingRunner({})
        outcome = route_assistant_command(
            "Μετακίνησε τα Μαθηματικά του Α1 από Παρασκευή 5η ώρα σε Τρίτη 3η ώρα",
            _FakeManager(),
            runner,
        )
        self.assertIsNotNone(outcome)
        self.assertTrue(outcome.needs_clarification)


class TestClearScheduleRouting(unittest.TestCase):
    def test_clear_without_confirm_asks(self):
        runner = _RecordingRunner({})
        outcome = route_assistant_command("Καθάρισε το πρόγραμμα", _FakeManager(), runner)
        self.assertIsNotNone(outcome)
        self.assertTrue(outcome.needs_clarification)
        self.assertEqual(runner.calls, [])

    def test_clear_with_confirm_executes(self):
        runner = _RecordingRunner({"clear-schedule": {"applied": ["Καθαρίστηκε."], "saved": True}})
        outcome = route_assistant_command("καθαρισμός προγράμματος οριστικά", _FakeManager(), runner)
        self.assertIsNotNone(outcome)
        self.assertTrue(outcome.saved)
        self.assertEqual(runner.calls[0][0], "clear-schedule")


class TestNonMatchingPrompts(unittest.TestCase):
    def test_unrelated_prompt_returns_none(self):
        runner = _RecordingRunner({})
        outcome = route_assistant_command("Πρόσθεσε καθηγητή Νίκο Μαθηματικό", _FakeManager(), runner)
        self.assertIsNone(outcome)
        self.assertEqual(runner.calls, [])


if __name__ == "__main__":
    unittest.main()
