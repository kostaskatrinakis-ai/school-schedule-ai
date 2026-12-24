from io import BytesIO
from types import SimpleNamespace
import unittest

from openpyxl import load_workbook

from src.data_models import Assignment, EmergencyPlan, SchoolScheduleInput, Teacher
from src.services.display_names import display_report, rule_target_names
from src.services.emergency_excel import export_emergency_plan
from src.services.emergency_occurrences import lesson_name, schedule_of, snapshot_occurrences
from src.services.emergency_rule_audit import rule_label
from src.services.gel_groups import set_school_type, update_groups
from src.services.schedule_comparison import compare_schedules


class EmergencyLabelTests(unittest.TestCase):
    def test_shared_ids_do_not_mix_teacher_subject_room_or_section(self):
        data = SchoolScheduleInput(
            sections=[dict(id="X", name="Γ1", grade="3", count=4)],
            teachers=[dict(id="X", name="Μαρία")], subjects=[dict(id="X", name="Ιστορία")],
            rooms=[dict(id="X", name="Αίθουσα Γ1", capacity=20)],
            assignments=[dict(id="A", section_id="X", teacher_id="X", subject_id="X", room_id="X",
                              hours_per_week=1, schedule_entries=[dict(day="Monday", period=1)])],
        )
        entry = data.base_schedule.entries()[0]
        self.assertEqual(lesson_name(data, entry), "Γ1 · Ιστορία · Μαρία")
        before = compare_schedules(data, data.base_schedule, data, schedule_of([]))["changes"][0]["before"]
        self.assertEqual([before[key] for key in ("teacher", "subject", "section", "room")],
                         ["Μαρία", "Ιστορία", "Γ1", "Αίθουσα Γ1"])
        rule = SimpleNamespace(id="R", constraint_type=SimpleNamespace(value="section_unavailable"),
                               section_id="X", day=None)
        self.assertIn(" · Γ1 · ", rule_label(data, rule))
        self.assertEqual(rule_target_names(data, SimpleNamespace(teacher_ids=["X"], subject_ids=["X"], section_ids=["X"])),
                         ["Μαρία", "Ιστορία", "Γ1"])
        plan = EmergencyPlan(id="absent", day="Monday", absent_teacher_ids=["X"], absent_section_ids=["X"])
        notes = load_workbook(BytesIO(export_emergency_plan(data, plan)))["Αλλαγές και κάλυψη"]
        self.assertEqual(notes["A4"].value, "Απόντες εκπαιδευτικοί: Μαρία")
        self.assertEqual(notes["A5"].value, "Απόντα τμήματα: Γ1")

    def test_gel_excursion_preserves_all_ten_group_labels_and_links(self):
        ids = ["Γ1", "Γ2", "Γ3"]
        data = SchoolScheduleInput(school_type="gel",
            sections=[dict(id=s, name=s, grade="3", count=4) for s in ids],
            rooms=[dict(id=s, name="Αίθουσα " + s, capacity=24) for s in ids])
        set_school_type(data, "gel")
        update_groups(data, dict(grade="3", section_ids=ids, kind="orientation", groups=[
            dict(name=title, track=track, members={s: str(n) for s in ids}, shared=shared)
            for n, (track, title, shared) in enumerate([
                ("humanities", "Ανθρωπιστικών", ""), ("science", "Θετικών", "ΘΥ"),
                ("health", "Υγείας", "ΘΥ"), ("economics", "Οικονομίας", "")], 1)]))
        groups = [s for s in data.sections if s.is_teaching_group]
        self.assertEqual(len(groups), 10)
        for n, (sid, subject, period) in enumerate([
                ("Γ1", "GLOS_GEL", 1), ("Γ2", "ENG_GEL", 1),
                (next(s.id for s in groups if "OP_PHYS_GEL" in s.group_subject_ids), "OP_PHYS_GEL", 2)]):
            teacher = Teacher(id=f"T{n}", name=f"Εκπαιδευτικός {n}")
            data.teachers.append(teacher)
            data.assignments.append(Assignment(
                id=f"R{n}", teacher_id=teacher.id, section_id=sid, subject_id=subject,
                hours_per_week=1, schedule_entries=[dict(day="Monday", period=period)]))
        data.sync_core_from_legacy()
        original = data.model_dump(mode="json")
        snapshot = snapshot_occurrences(data, "Monday", [], [], ["Γ1"])
        self.assertTrue(snapshot.changes[0]["label"].startswith("Γ1 · "))
        # A previously saved 1.2.0 proposal contains the homeroom as its class label.
        snapshot.changes[0]["label"] = "Αίθουσα Γ1 · Γλώσσα · Εκπαιδευτικός 0"
        plan = EmergencyPlan(id="test", day="Monday", format_version=3, absent_section_ids=["Γ1"],
            repaired_schedule=schedule_of(snapshot.surviving), changes=snapshot.changes,
            pupil_coverage=[dict(section_id="Γ2", covered_students=2, total_students=4, period=2, full_class=False)])
        before = plan.model_dump(mode="json")
        book = load_workbook(BytesIO(export_emergency_plan(data, plan)))
        notes = book["Αλλαγές και κάλυψη"]
        self.assertEqual(notes["A5"].value, "Απόντα τμήματα: Γ1")
        self.assertTrue(notes["A7"].value.startswith("Γ1 · "))
        self.assertIn("Γ2 · 2η ώρα", [c.value for c in notes["A"]])
        self.assertNotIn("Γ2+Γ3", [c.value for c in book.active["A"]])
        self.assertNotIn("Τ Γ1", book.sheetnames)
        targets = set()
        for group in groups:
            row, = [c.row for c in book.active["A"] if c.value == group.name]
            for col in "BC":
                sheet_name = book.active[f"{col}{row}"].hyperlink.location.split("!")[0].strip("'")
                targets.add(sheet_name)
                sheet = book[sheet_name]
                self.assertIn(group.name, sheet["A1"].value)
                if group.name in {"Θετικών", "Υγείας"}:
                    self.assertIn("Κοινή Φυσική και Χημεία · ΘΥ", sheet["B6"].value)
                    self.assertNotIn("Γ1:", sheet["B6"].value)
                    self.assertIn("Γ2: 2 μαθητές", sheet["B6"].value)
                    self.assertIn("Γ3: 2 μαθητές", sheet["B6"].value)
        self.assertEqual(len(targets), 20)
        report = {"section": "Γ1", "room": "Αίθουσα Γ1", "message": "Γ1 · Αίθουσα Γ1"}
        self.assertEqual(display_report(data, report), report)
        self.assertEqual(original, data.model_dump(mode="json"))
        self.assertEqual(before, plan.model_dump(mode="json"))
