"""Navigation and displayed timetable coverage; no solver is invoked."""
from io import BytesIO
import unittest

from openpyxl import load_workbook
from src.data_models import SchoolScheduleInput
from src.services.schedule_excel_views import export_schedule_views


def sample():
    return SchoolScheduleInput.model_validate({
        "school_name": "Σχολείο",
        "schedule_frame": {"days": ["Wednesday", "Friday"], "periods_per_day": 2},
        "teachers": [{"id": "T1", "name": "Teacher / one"},
                     {"id": "T2", "name": "Teacher : one"},
                     {"id": "T3", "name": "=literal"}],
        "sections": [{"id": "S1", "name": "Α1", "grade": "Α", "count": 24},
                     {"id": "S2", "name": "Α2", "grade": "Α", "count": 24},
                     {"id": "G", "name": "Γαλλικά", "grade": "Α", "count": 24,
                      "is_teaching_group": True, "member_section_ids": ["S1", "S2"],
                      "group_subject_ids": ["FR"]}],
        "subjects": [{"id": "FR", "name": "Γαλλικά"}],
        "teaching_requirements": [{"id": "R", "teacher_id": "T1", "co_teacher_id": "T2",
                                  "is_co_teaching": True, "subject_id": "FR", "section_id": "G",
                                  "hours_per_week": 1}],
        "base_schedule": {"scheduled_assignments": [{"requirement_id": "R", "entries": [
            {"assignment_id": "R", "teacher_id": "T1", "co_teacher_id": "T2", "subject_id": "FR",
             "section_id": "G", "slot": {"day": "Friday", "period": 2}}]}]},
    })


class ScheduleExcelViewsTests(unittest.TestCase):
    def test_first_sheet_and_all_internal_links_resolve_with_colliding_names(self):
        data = sample()
        book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
        self.assertEqual(book.active.title, "Προβολές")
        self.assertEqual(len(book.sheetnames), len({s.casefold() for s in book.sheetnames}))
        self.assertTrue(all(len(name) <= 31 for name in book.sheetnames))
        for sheet in book:
            for row in sheet:
                for cell in row:
                    if cell.hyperlink:
                        self.assertIsNone(cell.hyperlink.target)
                        name, anchor = cell.hyperlink.location.rsplit("!", 1)
                        self.assertIn(name[1:-1].replace("''", "'"), book.sheetnames)
                        self.assertRegex(anchor, r"^[A-Z]+[1-9][0-9]*$")
        for name in ["Ανά Τμήμα", "Ανά Καθηγητή", "Ανά Ημέρα",
                     "Συνολικό Πρόγραμμα Εκπαιδευτικών", "Συνολικό Εβδομάδας"]:
            self.assertTrue(any(c.value == name for row in book.active for c in row))

    def test_co_teacher_and_combined_group_visible_in_all_correct_views(self):
        data = sample()
        original = data.model_dump(mode="json")
        book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
        report = book["Συνολικό Εκπαιδευτικών"]
        self.assertEqual(report["E6"].value, "Α1+Α2\nΑ(")
        self.assertEqual(report["E7"].value, report["E6"].value)
        self.assertEqual(report["E8"].value, None)
        self.assertIn("Teacher / one + Teacher : one", book["Τ Α1"]["C6"].value)
        self.assertEqual(book["Τ Α1"]["C6"].value, book["Τ Α2"]["C6"].value)
        self.assertIn("Α1+Α2", book["Παρασκευή"]["C6"].value)
        self.assertIn("Α1+Α2", book["Κ Teacher   one"]["C6"].value)
        self.assertIn("Teacher / one + Teacher : one", report["E6"].comment.text)
        self.assertEqual(data.model_dump(mode="json"), original)

    def test_dynamic_days_header_freeze_and_literal_names(self):
        data = sample()
        book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
        report = book["Συνολικό Εκπαιδευτικών"]
        self.assertEqual(report["B4"].value, "Τετάρτη")
        self.assertEqual(report["D4"].value, "Παρασκευή")
        self.assertEqual(report["B5"].value, "1η\n08:15-09:00")
        self.assertEqual(report.freeze_panes, "B6")
        self.assertEqual(report["A8"].data_type, "s")
        self.assertEqual(report["A8"].value, "=literal")

    def test_empty_schedule_still_has_navigable_views_without_fabricated_lessons(self):
        data = sample()
        data.base_schedule.scheduled_assignments = []
        book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
        self.assertIn("Κ =literal", book.sheetnames)
        report = book["Συνολικό Εκπαιδευτικών"]
        self.assertFalse(any(report.cell(row, col).value for row in range(6, 9) for col in range(2, 6)))


    def test_both_native_modes_have_distinct_navigation_targets(self):
        data = sample()
        book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
        menu = book.active
        for detailed, compact in [("B6", "C6"), ("B14", "C14"), ("E14", "F14")]:
            self.assertEqual(menu[detailed].value, "Αναλυτική")
            self.assertEqual(menu[compact].value, "Συνοπτική")
            self.assertNotEqual(menu[detailed].hyperlink.location, menu[compact].hyperlink.location)
        self.assertIn("Teacher / one + Teacher : one", book["Τ Α1"]["C6"].value)
        self.assertEqual(book["Σ Τ Α1"]["C6"].value, "Α(\nTO")
        self.assertEqual(book["Σ Κ Teacher   one"]["C6"].value, "Α(\nΑ1+Α2 (Γαλλικά)")
        self.assertTrue(book["Κ Teacher   one"]["C6"].value.startswith("Α1+Α2 (Γαλλικά)\n"))
        self.assertEqual(book["Σ Τ Α1"]["B5"].value, "—")

    def test_parallel_group_cards_join_subjects_and_teacher_names_like_native(self):
        payload = sample().model_dump(mode="json")
        payload['subjects'].append({'id': 'DE', 'name': 'Γερμανικά'})
        group = {**payload['sections'][-1], 'id': 'G2', 'name': 'Γερμανικά', 'group_subject_ids': ['DE']}
        payload['sections'].append(group)
        payload['teaching_requirements'].append({**payload['teaching_requirements'][0],
            'id': 'R2', 'teacher_id': 'T3', 'co_teacher_id': None, 'is_co_teaching': False, 'subject_id': 'DE', 'section_id': 'G2'})
        entry = {**payload['base_schedule']['scheduled_assignments'][0]['entries'][0],
            'assignment_id': 'R2', 'teacher_id': 'T3', 'co_teacher_id': None, 'subject_id': 'DE', 'section_id': 'G2'}
        payload['base_schedule']['scheduled_assignments'].insert(0, {'requirement_id': 'R2', 'entries': [entry]})
        data = SchoolScheduleInput.model_validate(payload)
        book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
        cell = book['Τ Α1']['C6']
        self.assertEqual(cell.value, 'Α1+Α2 (Γαλλικά) | Α1+Α2 (Γερμανικά)\nTeacher / one + Teacher : one | =literal')
        self.assertEqual(book['Σ Τ Α1']['C6'].value, 'Α( | Α(\nTO | =L')
        self.assertIn('Γερμανικά', cell.comment.text)

    def test_legacy_language_suffix_is_preserved_in_display_and_full_comment(self):
        payload = sample().model_dump(mode='json')
        payload['sections'].append({'id': 'S1_FR', 'name': 'Α1 (Γαλλικά)', 'grade': 'Α', 'count': 12})
        payload['teaching_requirements'][0]['section_id'] = 'S1_FR'
        payload['base_schedule']['scheduled_assignments'][0]['entries'][0]['section_id'] = 'S1_FR'
        data = SchoolScheduleInput.model_validate(payload)
        book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
        self.assertEqual(book['Τ Α1']['C6'].value.splitlines()[0], 'Γαλλικά [FR]')
        self.assertEqual(book['Συνολικό Εκπαιδευτικών']['E6'].value, 'Α1\nΓαλλικά  FR')
        self.assertIn('Α1 (Γαλλικά)', book['Τ Α1']['C6'].comment.text)

    def test_actual_participants_do_not_restore_absent_support_teacher_in_either_mode(self):
        data = sample()
        before = data.model_dump(mode='json')
        schedule = data.base_schedule.model_copy(deep=True)
        schedule.entries()[0].co_teacher_id = None
        book = load_workbook(BytesIO(export_schedule_views(data, schedule, actual_participants=True)))
        self.assertIsNone(book['Συνολικό Εκπαιδευτικών']['E7'].value)
        self.assertNotIn('Teacher : one', book['Τ Α1']['C6'].value)
        self.assertNotIn('Teacher : one', book['Σ Τ Α1']['C6'].comment.text)
        self.assertEqual(data.model_dump(mode='json'), before)

    def test_report_matches_native_geometry_and_freezes_header_and_names(self):
        data = sample()
        book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
        report = book['Συνολικό Εκπαιδευτικών']
        self.assertEqual(report.column_dimensions['A'].width, 27)
        self.assertEqual(report.column_dimensions['B'].width, 9.2)
        self.assertEqual(report.row_dimensions[6].height, 33)
        self.assertEqual(report.print_title_rows, '$4:$5')
        self.assertEqual(report.freeze_panes, 'B6')
        self.assertIn('B4:C4', [str(r) for r in report.merged_cells.ranges])
