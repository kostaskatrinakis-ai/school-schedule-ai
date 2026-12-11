from contextlib import closing
"""Selected archive provenance, readable views and zero state writes; no solver."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import load_workbook
from src.data_models import EmergencyPlan, SchoolScheduleInput
from src.services.schedule_archive import archive_base_schedule, archive_emergency_plan, JSON_SHEET_NAME
from src.services.schedule_archive_export import export_schedule_archive, export_schedule_archive_payload
from src.services.schedule_archive import ScheduleArchiveError


def sample():
    return SchoolScheduleInput.model_validate({
        "school_name": "Συνθετικό Αποθηκευμένο Σχολείο",
        "schedule_frame": {"days": ["Monday", "Tuesday"], "periods_per_day": 3},
        "teachers": [{"id": "T_ARCH", "name": "Αποθηκευμένη Εκπαιδευτικός"}, {"id": "CO_ARCH", "name": "Εκπαιδευτικός ΕΑΕ"}],
        "subjects": [{"id": "M_ARCH", "name": "Μαθηματικά"}, {"id": "FR_ARCH", "name": "Γαλλικά"}],
        "sections": [{"id": "A_OPAQUE", "name": "Α1", "grade": "1", "count": 25},
                     {"id": "B_OPAQUE", "name": "Α2", "grade": "1", "count": 25},
                     {"id": "LANG_OPAQUE", "name": "Γαλλικά", "grade": "1", "count": 25, "is_teaching_group": True,
                      "member_section_ids": ["A_OPAQUE", "B_OPAQUE"], "member_student_counts": {"A_OPAQUE": 13, "B_OPAQUE": 12}, "group_subject_ids": ["FR_ARCH"]}],
        "rooms": [{"id": "ROOM_OPAQUE", "name": "Αίθουσα Αποθηκευμένη", "capacity": 25}],
        "teaching_requirements": [{"id": "Q_ARCH", "teacher_id": "T_ARCH", "subject_id": "M_ARCH", "section_id": "A_OPAQUE", "hours_per_week": 1},
                                 {"id": "Q_LANG", "teacher_id": "T_ARCH", "subject_id": "FR_ARCH", "section_id": "LANG_OPAQUE", "hours_per_week": 1, "co_teacher_id": "CO_ARCH", "is_co_teaching": True}],
        "base_schedule": {"scheduled_assignments": [{"requirement_id": "Q_ARCH", "entries": [
            {"assignment_id": "Q_ARCH", "teacher_id": "T_ARCH", "subject_id": "M_ARCH", "section_id": "A_OPAQUE", "room_id": "ROOM_OPAQUE", "slot": {"day": "Tuesday", "period": 3}}]}]},
        "wordpress_publish": {"application_password": "SYNTHETIC_SECRET_NOT_FOR_EXPORT"},
    })


class ScheduleArchiveExportTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.previous = Path.cwd()
        os.chdir(self.directory.name)
        self.root = Path("schedule_archives")
        self.data = sample()
        active = self.data.model_copy(deep=True)
        active.school_name = "Τρέχον διαφορετικό σχολείο"
        active.teachers[0].name = "Τρέχων εκπαιδευτικός"
        active.subjects[0].name = "Τρέχον άλλο μάθημα"
        active.base_schedule.entries()[0].slot.period = 1
        Path("school_data.json").write_text(active.model_dump_json())
        with closing(sqlite3.connect("app_data.sqlite3")) as db, db:
            db.execute("create table app_documents(key text, value_json text)")
            db.execute("insert into app_documents values('school_data', ?)", (active.model_dump_json(),))
        self.current_before = self.hashes()

    def tearDown(self):
        os.chdir(self.previous)
        self.directory.cleanup()

    def hashes(self):
        return {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in ["school_data.json", "app_data.sqlite3"]}

    def workbook(self, path):
        book = load_workbook(path)
        self.addCleanup(book.close)
        self.assertEqual(book.active.title, "Προβολές")
        self.assertNotIn(JSON_SHEET_NAME, book.sheetnames)
        for sheet in book:
            self.assertEqual(sheet.sheet_state, "visible")
            for row in sheet:
                for cell in row:
                    self.assertNotIn("SYNTHETIC_SECRET_NOT_FOR_EXPORT", str(cell.value or ""))
                    if cell.hyperlink:
                        self.assertIsNone(cell.hyperlink.target)
                        target = cell.hyperlink.location.rsplit("!", 1)[0][1:-1].replace("''", "'")
                        self.assertIn(target, book.sheetnames)
        return book

    def test_regular_uses_saved_names_and_selected_schedule_without_restoring(self):
        record = archive_base_schedule(self.data)
        before = record.path.read_bytes()
        output = export_schedule_archive(record.path, "Επιλεγμένο.xlsx", kind="base")
        book = self.workbook(output)
        report = book["Συνολικό Εκπαιδευτικών"]
        self.assertEqual(report["A6"].value, "Αποθηκευμένη Εκπαιδευτικός")
        self.assertIsNone(report["E6"].value)
        self.assertIn("Μαθηματικά", report["G6"].comment.text)
        self.assertIn("Αίθουσα Αποθηκευμένη", report["G6"].comment.text)
        self.assertEqual(report["E4"].value, "Τρίτη")
        self.assertEqual(report["G5"].value, "3η\n10:00-10:45")
        self.assertEqual(report.freeze_panes, "B6")
        self.assertEqual(report.column_dimensions["B"].width, 9.2)
        self.assertIn("Συνολικό Εβδομάδας", book.sheetnames)
        self.assertEqual(before, record.path.read_bytes())
        self.assertEqual(self.current_before, self.hashes())

    def test_emergency_uses_archived_plan_day_actual_co_teacher_and_present_group_members(self):
        plan = EmergencyPlan.model_validate({"id": "E_ARCH", "day": "Tuesday", "format_version": 3,
            "absent_teacher_ids": ["CO_ARCH"], "absent_section_ids": ["B_OPAQUE"],
            "repaired_schedule": {"scheduled_assignments": [{"requirement_id": "Q_LANG", "entries": [
                {"assignment_id": "Q_LANG", "teacher_id": "T_ARCH", "subject_id": "FR_ARCH", "section_id": "LANG_OPAQUE", "co_teacher_id": None, "slot": {"day": "Tuesday", "period": 2}}]}]}})
        record = archive_emergency_plan(self.data, plan)
        before = record.path.read_bytes()
        book = self.workbook(export_schedule_archive(record.path, "Έκτακτο.xlsx", kind="emergency"))
        report = book["Συνολικό Εκπαιδευτικών"]
        self.assertEqual(report["B4"].value, "Τρίτη")
        self.assertIn("Γαλλικά", report["C6"].comment.text)
        self.assertIn("Α1", report["C6"].comment.text)
        self.assertNotIn("Α2", report["C6"].comment.text)
        self.assertIsNone(report["C7"].value)
        self.assertNotIn("Τ Α2", book.sheetnames)
        self.assertIn("Συνολικό Ημέρας", book.sheetnames)
        self.assertIn("Αλλαγές και κάλυψη", book.sheetnames)
        self.assertNotIn("Δευτέρα", book.sheetnames)
        self.assertEqual(before, record.path.read_bytes())
        self.assertEqual(self.current_before, self.hashes())

    def test_cli_route_never_opens_state_manager_and_repeated_export_is_safe(self):
        from src.services.timetable_agent_control import run_control_command
        record = archive_base_schedule(self.data)
        archives_before = {p: p.read_bytes() for p in self.root.rglob("*.xlsx")}
        with patch("src.services.timetable_agent_control.StateManager", side_effect=AssertionError("must not read active state")):
            for name in ["First.xlsx", "Second.xlsx", "First.xlsx"]:
                result = run_control_command("export-schedule-archive", json.dumps({"path": str(record.path), "kind": "base", "output_path": name}))
                self.assertEqual(result["status"], "ok", result)
                self.assertFalse(result["saved"])
                self.assertEqual(self.workbook(name)["Συνολικό Εκπαιδευτικών"]["A6"].value, "Αποθηκευμένη Εκπαιδευτικός")
        self.assertEqual(self.current_before, self.hashes())
        self.assertEqual(archives_before, {p: p.read_bytes() for p in self.root.rglob("*.xlsx")})
        self.assertFalse(list(Path.cwd().glob(".*.tmp")))

    def test_protects_archive_destination_and_rejects_wrong_kind_without_writing(self):
        record = archive_base_schedule(self.data)
        original = record.path.read_bytes()
        for target in [record.path, self.root / "Other.xlsx"]:
            with self.assertRaises(ScheduleArchiveError):
                export_schedule_archive(record.path, target, kind="base")
        result = export_schedule_archive_payload({"path": str(record.path), "kind": "emergency", "output_path": "Wrong.xlsx"})
        self.assertEqual(result["status"], "error")
        self.assertFalse(Path("Wrong.xlsx").exists())
        self.assertEqual(original, record.path.read_bytes())
        self.assertEqual(self.current_before, self.hashes())

    def test_missing_saved_school_data_does_not_fall_back_to_active_names(self):
        record = archive_base_schedule(self.data)
        book = load_workbook(record.path)
        payload = json.loads("".join(str(row[0]) for row in book[JSON_SHEET_NAME].values if row[0]))
        del payload["school_data"]
        book[JSON_SHEET_NAME].delete_rows(1, book[JSON_SHEET_NAME].max_row)
        book[JSON_SHEET_NAME]["A1"] = json.dumps(payload)
        book.save(record.path); book.close()
        result = export_schedule_archive_payload({"path": str(record.path), "kind": "base", "output_path": "Missing.xlsx"})
        self.assertEqual(result["status"], "error")
        self.assertFalse(Path("Missing.xlsx").exists())
        self.assertEqual(self.current_before, self.hashes())

    def test_failed_write_preserves_previous_destination_and_state(self):
        record = archive_base_schedule(self.data)
        Path("Previous.xlsx").write_bytes(b"existing user file")
        with patch("src.services.schedule_archive_export.os.replace", side_effect=OSError("write interrupted")):
            result = export_schedule_archive_payload({"path": str(record.path), "kind": "base", "output_path": "Previous.xlsx"})
        self.assertEqual(result["status"], "error")
        self.assertEqual(Path("Previous.xlsx").read_bytes(), b"existing user file")
        self.assertFalse(list(Path.cwd().glob(".*.tmp")))
        self.assertEqual(self.current_before, self.hashes())


if __name__ == "__main__":
    unittest.main()
