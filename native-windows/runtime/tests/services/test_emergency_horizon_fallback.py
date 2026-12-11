import importlib.util
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


HERE = Path(__file__).resolve()
STAGING_ROOT = HERE.parents[2]
SOURCE_ROOT = STAGING_ROOT
if not (SOURCE_ROOT / "src/data_models.py").exists():
    SOURCE_ROOT = Path(os.environ["SCHOOL_SCHEDULE_SOURCE_ROOT"])
sys.path.insert(0, str(SOURCE_ROOT))
SPEC = importlib.util.spec_from_file_location(
    "staged_emergency_day_model",
    STAGING_ROOT / "src/solvers/emergency_day_model.py",
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class EmergencyHorizonFallbackTests(unittest.TestCase):
    def test_exact_cohort_wins_and_alternate_family_uses_proven_common_bound(self):
        original_rows = [
            {"section_id": "A1", "cohort_id": "A1:STEM:A", "day": "Monday", "periods": [1, 2, 3], "count": 13},
            {"section_id": "A1", "cohort_id": "A1:STEM:B", "day": "Monday", "periods": [1, 2, 3, 4], "count": 12},
            {"section_id": "B1", "cohort_id": "B1", "day": "Monday", "periods": [1, 2, 3, 4, 5], "count": 24},
            {"section_id": "A1", "cohort_id": "A1:LANG:FR", "day": "Wednesday", "periods": [1, 2, 3, 4, 5, 6], "count": 10},
        ]
        coverage = SimpleNamespace(
            cohorts={"A1": ["A1:LANG:FR", "A1:LANG:DE"], "B1": ["B1"]},
            bundle_cohorts=[{"A1:LANG:FR"}, {"A1:LANG:DE", "B1"}, {"B1"}],
        )

        resolution = MODULE.original_bundle_horizons(
            original_rows, coverage, "Monday", [2, 2, 4]
        )

        self.assertEqual(resolution.bundle_horizons, {0: 3, 1: 3, 2: 5})
        self.assertEqual(len(resolution.cross_family_fallbacks), 2)
        self.assertTrue(all(row["common_original_end"] == 3 for row in resolution.cross_family_fallbacks))

    def test_original_bundle_period_is_preserved_when_common_end_is_earlier(self):
        original_rows = [
            {"section_id": "A1", "cohort_id": "A1:STEM:A", "day": "Monday", "periods": [1, 2, 3], "count": 13},
            {"section_id": "A1", "cohort_id": "A1:STEM:B", "day": "Monday", "periods": [1, 2, 3, 4], "count": 12},
        ]
        coverage = SimpleNamespace(
            cohorts={"A1": ["A1:LANG:FR"]},
            bundle_cohorts=[{"A1:LANG:FR"}],
        )

        resolution = MODULE.original_bundle_horizons(
            original_rows, coverage, "Monday", [4]
        )

        self.assertEqual(resolution.bundle_horizons, {0: 4})
        self.assertEqual(resolution.cross_family_fallbacks[0]["applied_safe_end"], 4)

    def test_no_recorded_cross_family_horizon_uses_only_saved_bundle_period(self):
        coverage = SimpleNamespace(
            cohorts={"Γ1": ["Γ1:LANG:FR"]},
            bundle_cohorts=[{"Γ1:LANG:FR"}],
        )

        resolution = MODULE.original_bundle_horizons([], coverage, "Friday", [6])

        self.assertEqual(resolution.bundle_horizons, {0: 6})
        self.assertEqual(resolution.cross_family_fallbacks[0]["common_original_end"], 0)

    def test_empty_day_has_no_horizon_work(self):
        coverage = SimpleNamespace(cohorts={"A1": ["A1"]}, bundle_cohorts=[])

        resolution = MODULE.original_bundle_horizons([], coverage, "Tuesday", [])

        self.assertEqual(resolution.bundle_horizons, {})
        self.assertEqual(resolution.cross_family_fallbacks, ())

    def test_unknown_base_empty_cohort_and_length_mismatch_are_rejected(self):
        unknown = SimpleNamespace(cohorts={}, bundle_cohorts=[{"A1:LANG:FR"}])
        with self.assertRaisesRegex(ValueError, "βασικό τμήμα"):
            MODULE.original_bundle_horizons([], unknown, "Monday", [2])

        empty = SimpleNamespace(cohorts={"A1": ["A1"]}, bundle_cohorts=[set()])
        with self.assertRaisesRegex(ValueError, "Δεν προσδιορίστηκε μαθητική ομάδα"):
            MODULE.original_bundle_horizons([], empty, "Monday", [2])

        with self.assertRaisesRegex(ValueError, "Ασυμφωνία"):
            MODULE.original_bundle_horizons([], empty, "Monday", [])


if __name__ == "__main__":
    unittest.main()
