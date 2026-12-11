import unittest

from src.data_models import (
    Assignment,
    ScheduleMetrics,
    SchoolScheduleInput,
    ScoreBreakdown,
    SolveResult,
)
from src.services.preference_memory import PreferenceMemory, record_schedule_review


class TestPreferenceMemory(unittest.TestCase):
    def test_record_review_updates_profile(self):
        data = SchoolScheduleInput(assignments=[], constraints=[])
        data.assignments.append(
            Assignment(
                id="ASN1",
                teacher_id="T1",
                subject_id="SUB1",
                section_id="A1",
                hours_per_week=2,
            )
        )

        result = SolveResult(
            status="FEASIBLE",
            feasible=True,
            metrics=ScheduleMetrics(gap_score=0.7, fairness_score=0.8, load_balance_score=0.9),
            score_breakdown=ScoreBreakdown(teacher_gap_penalty=1, section_gap_penalty=0),
        )

        memory = PreferenceMemory(school_name="Test")
        review = record_schedule_review(
            memory=memory,
            input_data=data,
            solve_result=result,
            schedule_kind="base",
            rating=5,
            comment="Πολύ καλό, λιγότερα κενά στους καθηγητές",
        )

        self.assertEqual(review.rating, 5)
        self.assertGreater(memory.weekly_schedule_profile.review_count, 0)
        self.assertIn("teacher_gap_penalty", memory.weekly_schedule_profile.positive_keywords)
        self.assertIn("teacher_gap_penalty", review.preference_weight_updates)
        self.assertTrue(review.preference_explanation)


if __name__ == "__main__":
    unittest.main()
