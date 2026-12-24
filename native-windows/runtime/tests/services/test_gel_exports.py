from io import BytesIO
import unittest

from openpyxl import load_workbook

from src.data_models import Assignment, SchoolScheduleInput, Section, Teacher
from src.services.calendar_ics import build_ics_calendar
from src.services.gel_exports import gel_group_targets
from src.services.gel_groups import set_school_type, update_groups
from src.services.schedule_excel_views import export_schedule_views
from src.services.schedule_web_export import _build_public_schedule_maps, build_public_schedule_html


def sample_gel():
    data = SchoolScheduleInput(school_name="ΓΕΛ ελέγχου")
    set_school_type(data, "gel")
    data.sections = [Section(id="C1", name="Γ1", grade="3", count=4),
                     Section(id="C2", name="Γ2", grade="3", count=4)]
    update_groups(data, dict(kind="orientation", grade="3", section_ids=["C1", "C2"], groups=[
        dict(name="Θετική Α", track="science", shared="Κ1", members={"C1": "1"}),
        dict(name="Υγεία <Β>", track="health", shared="Κ1", members={"C1": "2"}),
        dict(name="Οικονομίας", track="economics", members={"C1": "3-4", "C2": "1-4"}),
    ]))
    for idx, (label, sid, period) in enumerate([
        ("Θετική Α", "OP_MATH_GEL", 1),
        ("Υγεία <Β>", "OP_BIO_GEL", 1),
        ("Οικονομίας", "OP_MATH_GEL", 1),
        ("Κοινή Φυσική και Χημεία · Κ1", "OP_PHYS_GEL", 2),
        ("Κοινή Φυσική και Χημεία · Κ1", "OP_CHEM_GEL", 3),
        ("Κοινή Ιστορία ΓΠ · Κ1", "HIST_GEL", 4),
    ]):
        group = next(s for s in data.sections if s.name == label)
        teacher = Teacher(id=f"T{idx}", name=f"Καθηγητής {idx}")
        data.teachers.append(teacher)
        data.assignments.append(Assignment(
            id=f"R{idx}", teacher_id=teacher.id, section_id=group.id,
            subject_id=sid, hours_per_week=1,
            schedule_entries=[dict(day="Monday", period=period)],
        ))
    data.sync_core_from_legacy()
    return data


class TestGelExports(unittest.TestCase):
    def test_calendar_projects_only_participating_groups_and_preserves_other_scopes(self):
        data = sample_gel()
        original = data.model_dump(mode="json")
        science = next(s for s in data.sections if s.name == "Θετική Α")
        def calendar(scope, target=None):
            text, count = build_ics_calendar(data, scope=scope, target_id=target)
            unfolded = text.replace("\r\n ", "")
            self.assertEqual(count, len({line for line in unfolded.splitlines() if line.startswith("UID:")}))
            return [line for line in unfolded.splitlines() if line.startswith("SUMMARY:")]
        rows = calendar("section", science.id)
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum("Κοινή Φυσική και Χημεία" in r for r in rows), 2)
        self.assertTrue(any("Κοινή Ιστορία" in r for r in rows))
        self.assertFalse(any("Βιολογία" in r for r in rows))
        self.assertEqual(len(calendar("section", "C1")), 6)
        rows = calendar("section", "C2")
        self.assertEqual(len(rows), 1)
        self.assertIn("Οικονομίας", rows[0])
        self.assertEqual(len(calendar("teacher", "T3")), 1)
        self.assertEqual(len(calendar("all")), 6)
        self.assertEqual(original, data.model_dump(mode="json"))
        data = data.model_copy(update={"school_type": "gymnasium"})
        self.assertEqual(len(calendar("section", science.id)), 1)
        self.assertFalse(calendar("section", "C1"))

    def test_html_separates_same_subject_groups_and_links_only_matching_pupils(self):
        data = sample_gel()
        original = data.model_dump(mode="json")
        maps = _build_public_schedule_maps(data)
        weeks = maps["section_weeks"]
        science = next(s for s in data.sections if s.name == "Θετική Α")
        self.assertEqual(len(maps["groups"]), len(data.sections)-2)
        self.assertEqual([lesson["group"] for lesson in weeks["C1"][0][0]],
                         ["Θετική Α", "Υγεία <Β>", "Οικονομίας"])
        self.assertEqual([lesson["group"] for lesson in weeks["C2"][0][0]], ["Οικονομίας"])
        self.assertFalse(weeks["C2"][0][1])
        self.assertEqual([slot[0]["subject_id"] for slot in weeks[science.id][0][:4]],
                         ["OP_MATH_GEL", "OP_PHYS_GEL", "OP_CHEM_GEL", "HIST_GEL"])
        self.assertEqual(len(maps["teacher_weeks"]["T3"][0][1]), 1)
        result = build_public_schedule_html(data)
        self.assertIn('for="ssp-tab-groups">Ανά Ομάδα ΓΕΛ', result)
        self.assertIn("<summary>Υγεία &lt;Β&gt;</summary>", result)
        self.assertNotIn("Υγεία <Β>", result)
        self.assertEqual(original, data.model_dump(mode="json"))

    def test_group_sheets_have_internal_links_and_distinct_names_even_for_maths(self):
        data = sample_gel()
        original = data.model_dump(mode="json")
        book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
        self.assertEqual(book.active["D7"].value, "Ανά Ομάδα ΓΕΛ")
        for group in (s for s in data.sections if s.is_teaching_group):
            cell = next(c for c in book.active["A"] if c.value == group.name)
            self.assertTrue(cell.hyperlink.location.startswith("'Ο "))
            for col in "BC":
                target = book.active[f"{col}{cell.row}"].hyperlink.location.split("!")[0].strip("'")
                self.assertIn(target, book.sheetnames)
        for prefix in ("", "Σ "):
            c1, c2 = book[prefix + "Τ Γ1"], book[prefix + "Τ Γ2"]
            self.assertIn("Θετική Α", c1["B5"].value)
            self.assertIn("Οικονομίας", c1["B5"].value)
            self.assertNotIn("Θετική Α", c2["B5"].value)
            self.assertEqual(c2["B6"].value, "—")
            self.assertIn("Κοινή Φυσική", book[prefix + "Ο Θετική Α"]["B6"].value)
            self.assertIn("Κοινή Ιστορία", book[prefix + "Ο Υγεία <Β>"]["B8"].value)
            self.assertEqual(book[prefix + "Ο Οικονομίας"]["B6"].value, "—")
        self.assertEqual(original, data.model_dump(mode="json"))

    def test_incomplete_membership_does_not_invent_joint_classes(self):
        data = sample_gel()
        main = next(s for s in data.sections if s.name == "Θετική Α")
        core = next(s for s in data.sections if s.name.startswith("Κοινή Φυσική"))
        core.member_student_numbers = {}
        self.assertNotIn(main.id, gel_group_targets(data)[core.id])

    def test_gymnasium_retains_original_views_and_no_gel_tabs(self):
        data = sample_gel().model_copy(update={"school_type": "gymnasium"})
        self.assertFalse(gel_group_targets(data))
        self.assertNotIn("ssp-tab-groups", build_public_schedule_html(data))
        book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
        self.assertFalse(any(title.startswith("Ο ") for title in book.sheetnames))
        self.assertIsNone(book.active["D7"].value)
