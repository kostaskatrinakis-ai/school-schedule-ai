import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.services import emergency_diagnostics
from src.data_models import SchoolScheduleInput
from src.services.emergency_occurrences import schedule_of


def _fixture(*, diagnostics=None):
    data = SchoolScheduleInput.model_validate(dict(
        schedule_frame=dict(days=["Monday"], periods_per_day=4),
        solver_rules=dict(enforce_teacher_daily_presence=False, enforce_max_continuous=False)))
    data.base_schedule = schedule_of([])
    snapshot = SimpleNamespace(day="Monday", surviving=[], fixed=[])
    built = SimpleNamespace(
        coverage=SimpleNamespace(bundle_cohorts=[], cohorts={}),
        minimum_overrides={},
        diagnostics=list(diagnostics or []),
    )
    return data, snapshot, built


class EmergencyDiagnosticsTests(unittest.TestCase):
    def test_generic_infeasibility_does_not_label_preserved_rules_as_causes(self):
        rules = [
            SimpleNamespace(id="R1", is_hard=True, constraint_type=SimpleNamespace(value="teacher_consecutive_subject")),
            SimpleNamespace(id="R2", is_hard=True, constraint_type=SimpleNamespace(value="teacher_day_off")),
        ]
        with (
            patch.object(emergency_diagnostics, "active_constraints", return_value=rules),
            patch.object(emergency_diagnostics, "audit_registered_rules", return_value=[]),
        ):
            messages = emergency_diagnostics.infeasible_details(*_fixture())

        self.assertEqual(messages, [
            "Οι συγκρούσεις εκπαιδευτικών/αιθουσών, τα επιλεγμένα όρια λήξης των μαθητικών ομάδων "
            "και οι υποχρεωτικοί κανόνες δεν ικανοποιούνται μαζί με μετακινήσεις μέσα στην επιλεγμένη ημέρα."
        ])
        self.assertFalse(any("Υποχρεωτικός κανόνας που διατηρήθηκε" in message for message in messages))

    def test_named_model_diagnostic_remains_causal_without_rule_inventory(self):
        rules = [SimpleNamespace(id="R1", is_hard=True, constraint_type=SimpleNamespace(value="teacher_day_off"))]
        with (
            patch.object(emergency_diagnostics, "active_constraints", return_value=rules),
            patch.object(emergency_diagnostics, "audit_registered_rules", return_value=[]),
        ):
            messages = emergency_diagnostics.infeasible_details(
                *_fixture(diagnostics=["Καμία επιτρεπτή ώρα μέσα στο αρχικό ημερήσιο όριο για την ανάθεση ASN_TEST."])
            )

        self.assertEqual(messages, ["Καμία επιτρεπτή ώρα μέσα στο αρχικό ημερήσιο όριο για την ανάθεση ASN_TEST."])


if __name__ == "__main__":
    unittest.main()
