import unittest

from src.data_models import PreferenceProfile, ScheduleMetrics, ScoreBreakdown
from src.services.preference_scorer import effective_objective_weights, score_schedule_for_preferences


class TestPreferenceScorer(unittest.TestCase):
    def test_effective_objective_weights_override_defaults(self):
        profile = PreferenceProfile(objective_weights={"teacher_gap_penalty": 1.7})
        weights = effective_objective_weights(profile)
        self.assertEqual(weights["teacher_gap_penalty"], 1.7)
        self.assertIn("load_balance_penalty", weights)

    def test_preference_score_penalizes_weighted_metrics_more_strongly(self):
        metrics = ScheduleMetrics(gap_score=0.5, load_balance_score=0.8, fairness_score=0.9)
        breakdown = ScoreBreakdown(teacher_gap_penalty=2, section_gap_penalty=0)
        default_score = score_schedule_for_preferences(metrics, breakdown, None)
        weighted_score = score_schedule_for_preferences(
            metrics,
            breakdown,
            PreferenceProfile(objective_weights={"teacher_gap_penalty": 2.0}),
        )
        self.assertLess(weighted_score, default_score)


if __name__ == "__main__":
    unittest.main()
