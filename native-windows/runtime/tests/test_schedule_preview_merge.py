import unittest

from src.data_models import Assignment, Day, SchoolScheduleInput, Section, Subject, Teacher
from src.ui.schedule_page import _build_day_schedule_dataframe


class TestSchedulePreviewMerge(unittest.TestCase):
    def test_split_sections_are_merged_into_base_columns(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T1", name="Teacher 1"),
                Teacher(id="T2", name="Teacher 2"),
                Teacher(id="T3", name="Teacher 3"),
            ],
            subjects=[
                Subject(id="MATH", name="Math"),
                Subject(id="FRENCH", name="French"),
                Subject(id="GERMAN", name="German"),
            ],
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="A1_FR", name="A1 FR", grade="1"),
                Section(id="A1_DE", name="A1 DE", grade="1"),
            ],
            assignments=[
                Assignment(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=1),
                Assignment(id="ASN2", teacher_id="T2", subject_id="FRENCH", section_id="A1_FR", hours_per_week=1),
                Assignment(id="ASN3", teacher_id="T3", subject_id="GERMAN", section_id="A1_DE", hours_per_week=1),
            ],
            constraints=[],
            days=[Day.MONDAY],
            periods_per_day=2,
        )

        assignment_slots = {
            "ASN1": [{"day": "Monday", "period": 2}],
            "ASN2": [{"day": "Monday", "period": 1}],
            "ASN3": [{"day": "Monday", "period": 1}],
        }

        df = _build_day_schedule_dataframe(data, assignment_slots, "Monday")

        self.assertIn("A1", df.columns)
        self.assertNotIn("A1 FR", df.columns)
        self.assertNotIn("A1 DE", df.columns)

        period_1_value = str(df.iloc[0]["A1"])
        self.assertIn("[FR]", period_1_value)
        self.assertIn("[DE]", period_1_value)


if __name__ == "__main__":
    unittest.main()
