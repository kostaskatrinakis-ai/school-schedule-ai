"""Tests για τον infeasibility explainer."""
import unittest

from src.data_models import (
    Assignment,
    ConstraintType,
    Day,
    SchoolScheduleInput,
    Section,
    Subject,
    Teacher,
    TeacherConstraint,
)
from src.services.infeasibility_explainer import explain_infeasibility


class TestInfeasibilityExplainer(unittest.TestCase):
    def test_blocking_constraint_group_is_identified(self):
        # Ο T1 έχει 2 ώρες αλλά είναι hard-unavailable όλες τις ώρες της
        # Δευτέρας και της Τρίτης εκτός από μία → δεν χωράνε 2 ώρες σε
        # διαφορετικές μέρες. Η άρση των unavailable τον ξεμπλοκάρει.
        constraints = [
            TeacherConstraint(
                id=f"CTR_BLOCK_{day.value}",
                teacher_id="T1",
                constraint_type=ConstraintType.UNAVAILABLE,
                day=day,
                is_hard=True,
            )
            for day in [Day.MONDAY, Day.TUESDAY]
        ]
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Παπαδόπουλος", max_weekly_hours=20)],
            subjects=[Subject(id="MATH", name="Μαθηματικά")],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[
                Assignment(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=2),
            ],
            constraints=constraints,
            days=[Day.MONDAY, Day.TUESDAY],
            periods_per_day=4,
        )
        findings = explain_infeasibility(data, probe_time_seconds=5.0)
        self.assertTrue(findings, "Περίμενα ευρήματα από τον explainer")
        text = "\n".join(findings)
        self.assertIn("Παπαδόπουλος", text)
        self.assertIn("unavailable", text)

    def test_feasible_input_with_no_probes_returns_empty_or_structural_note(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="T1", max_weekly_hours=20)],
            subjects=[Subject(id="MATH", name="Math")],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[
                Assignment(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=1),
            ],
            constraints=[],
            days=[Day.MONDAY],
            periods_per_day=2,
        )
        # Χωρίς hard constraints, τρέχουν μόνο τα global-rule probes.
        findings = explain_infeasibility(data, probe_time_seconds=3.0, max_probes=2)
        self.assertIsInstance(findings, list)


if __name__ == "__main__":
    unittest.main()
