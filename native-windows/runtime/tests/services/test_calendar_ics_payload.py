from contextlib import closing
"""Request-level date/selection validation and read-only export evidence."""
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

from src.services.timetable_agent_control import export_ics_payload
from calendar_ics_fixture import parse_calendar, sample


class CalendarICSPayloadTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.data = sample()
        self.manager = SimpleNamespace(data=self.data, get_validation_issue_counts=lambda **_: {})
        (self.root / "school_data.json").write_text(self.data.model_dump_json(), encoding="utf-8")
        with closing(sqlite3.connect(self.root / "app_data.sqlite3")) as db, db:
            db.execute("create table app_documents (key text, value_json text)")
            db.execute("insert into app_documents values (?, ?)", ("school_data", self.data.model_dump_json()))
        self.before = self.hashes()
        self.before_model = self.data.model_dump_json()
        self.path = self.root / "export.ics"
        self.payload = {"path": str(self.path), "scope": "teacher", "target_id": "T_MAIN",
                        "include_duties": True, "date_from": "2026-10-19", "date_to": "2026-10-26",
                        "schedule_kind": "base", "expected_schedule": self.data.base_schedule.model_dump(mode="json")}

    def hashes(self):
        return {name: hashlib.sha256((self.root/name).read_bytes()).hexdigest() for name in ["school_data.json", "app_data.sqlite3"]}

    def unchanged(self):
        self.assertEqual(self.hashes(), self.before)
        self.assertEqual(self.data.model_dump_json(), self.before_model)

    def test_success_reports_lesson_duty_counts_range_and_never_saves_data(self):
        result = export_ics_payload(self.payload, state_manager=self.manager)
        self.assertEqual(result["status"], "ok", result)
        self.assertFalse(result["saved"])
        self.assertEqual((result["lesson_event_count"], result["duty_event_count"]), (4, 3))
        self.assertEqual(result["timezone"], "Europe/Athens")
        self.assertEqual(result["date_from"], "2026-10-19")
        self.assertEqual(result["date_to"], "2026-10-26")
        self.assertEqual(len(parse_calendar(self.path.read_bytes().decode())), 7)
        self.unchanged()

    def test_school_export_json_request_and_legacy_lesson_only_request(self):
        payload = {**self.payload, "scope": "all", "target_id": None}
        result = export_ics_payload(json.dumps(payload), state_manager=self.manager)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual((result["lesson_event_count"], result["duty_event_count"]), (5, 4))
        result = export_ics_payload({"path": str(self.path)}, state_manager=self.manager)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual((result["event_count"], result["duty_event_count"]), (4, 0))
        self.assertIn("RRULE:FREQ=WEEKLY;BYDAY=", self.path.read_bytes().decode())
        self.unchanged()

    def test_missing_duties_returns_success_with_visible_warning_and_lessons(self):
        self.data.duty_assignments = []
        before = self.data.model_dump_json()
        result = export_ics_payload(self.payload, state_manager=self.manager)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual((result["lesson_event_count"], result["duty_event_count"]), (4, 0))
        self.assertTrue(result["warnings"])
        self.assertIn("Εξάγονται μόνο τα μαθήματα", " ".join(result["warnings"]))
        self.assertEqual(self.data.model_dump_json(), before)
        self.assertEqual(self.hashes(), self.before)

    def test_invalid_dates_boolean_scope_teacher_and_source_do_not_touch_destination(self):
        changes = [{"date_from": "2026-10-30"}, {"date_from": "2026-02-30"}, {"date_from": "2026-1-1"},
                   {"date_to": None}, {"date_to": "2026-10-26T00:00:00Z"}, {"date_from": 123},
                   {"include_duties": "false"}, {"include_duties": 1}, {"scope": "section", "target_id": "A"},
                   {"target_id": "MISSING"}, {"schedule_kind": "emergency"}]
        self.path.write_bytes(b"UNCHANGED_DESTINATION")
        for change in changes:
            with self.subTest(change=change):
                result = export_ics_payload({**self.payload, **change}, state_manager=self.manager)
                self.assertEqual(result["status"], "error", result)
                self.assertEqual(self.path.read_bytes(), b"UNCHANGED_DESTINATION")
                self.unchanged()

    def test_selected_snapshot_mismatch_fails_before_creating_output_folder(self):
        selected = self.data.base_schedule.model_dump(mode="json")
        selected["scheduled_assignments"][0]["entries"][0]["slot"]["period"] = 3
        output = self.root / "never_created" / "different.ics"
        result = export_ics_payload({**self.payload, "expected_schedule": selected, "path": str(output)}, state_manager=self.manager)
        self.assertEqual(result["status"], "error", result)
        self.assertIn("Το επιλεγμένο πρόγραμμα άλλαξε", " ".join(result["errors"]))
        self.assertFalse(output.parent.exists())
        self.unchanged()

    def test_empty_schedule_returns_attention_without_writing_and_duty_only_still_works(self):
        self.data.base_schedule.scheduled_assignments = []
        self.data.sync_legacy_from_core()
        before = self.data.model_dump_json()
        result = export_ics_payload({"path": str(self.path)}, state_manager=self.manager)
        self.assertEqual(result["status"], "needs_attention", result)
        self.assertFalse(self.path.exists())
        payload = {**self.payload, "expected_schedule": self.data.base_schedule.model_dump(mode="json")}
        result = export_ics_payload(payload, state_manager=self.manager)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual((result["lesson_event_count"], result["duty_event_count"]), (0, 3))
        self.assertEqual(self.data.model_dump_json(), before)
        self.assertEqual(self.hashes(), self.before)

    def test_export_reads_selected_core_without_legacy_model_copy_side_effect(self):
        self.data.base_schedule.scheduled_assignments[0].entries[0].slot.period = 5
        selected = self.data.base_schedule.model_dump(mode="json")
        legacy_before = [assignment.model_dump(mode="json") for assignment in self.data.assignments]
        result = export_ics_payload({**self.payload, "expected_schedule": selected}, state_manager=self.manager)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(self.data.base_schedule.model_dump(mode="json"), selected)
        self.assertEqual([assignment.model_dump(mode="json") for assignment in self.data.assignments], legacy_before)
        self.assertEqual(self.hashes(), self.before)
        events = parse_calendar(self.path.read_bytes().decode())
        self.assertTrue(any(event["CATEGORIES"] == "LESSON" and event["DTSTART"].strftime("%Y%m%dT%H%M%SZ") == "20261019T085000Z" for event in events))

    def test_native_compact_slots_and_teaching_requirements_match_without_loss(self):
        expected = {"scheduled_assignments": [{"requirement_id": row.requirement_id,
                    "entries": [{"slot": entry.slot.model_dump(mode="json"), "room_id": entry.room_id,
                                 "co_teacher_id": entry.co_teacher_id} for entry in row.entries]}
                    for row in self.data.base_schedule.scheduled_assignments]}
        requirements = [row.model_dump(mode="json") for row in self.data.teaching_requirements]
        payload = {**self.payload, "expected_schedule": expected, "expected_teaching_requirements": requirements}
        result = export_ics_payload(payload, state_manager=self.manager)
        self.assertEqual(result["status"], "ok", result)
        requirements[0]["teacher_id"] = "CHANGED_OWNER"
        result = export_ics_payload(payload, state_manager=self.manager)
        self.assertEqual(result["status"], "error", result)
        self.assertIn("Οι αναθέσεις διδασκαλίας άλλαξαν", " ".join(result["errors"]))
        self.unchanged()


if __name__ == "__main__":
    unittest.main()
