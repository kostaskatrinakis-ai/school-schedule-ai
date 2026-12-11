import importlib.util
import os
import sys
import unittest
from pathlib import Path


HERE = Path(__file__).resolve()
PROJECT_ROOT = HERE.parents[2]
SOURCE_ROOT = PROJECT_ROOT
if not (SOURCE_ROOT / "src/data_models.py").exists():
    SOURCE_ROOT = Path(os.environ["SCHOOL_SCHEDULE_SOURCE_ROOT"])
sys.path.insert(0, str(SOURCE_ROOT))

from src.data_models import SchoolScheduleInput
import src.solvers.emergency_day_model as runtime_day_model


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODEL = load("staged_emergency_day_model", PROJECT_ROOT / "src/solvers/emergency_day_model.py")
runtime_day_model.build_day_model = MODEL.build_day_model
VALIDATION = load("staged_emergency_validation", PROJECT_ROOT / "src/services/emergency_validation.py")
WORKFLOW = load("staged_emergency_workflow", PROJECT_ROOT / "src/services/emergency_workflow.py")
WORKFLOW.build_day_model = MODEL.build_day_model
WORKFLOW.validate_day_candidate = VALIDATION.validate_day_candidate


class MemoryManager:
    def __init__(self, data):
        self.data = data
        self.saves = 0

    def save_data(self, data):
        self.saves += 1
        raise AssertionError("Preview must not save")


def rotation_fixture(unavailable):
    shared_periods = [1, 2, 3, 4, 6, 7]
    groups = [
        {
            "id": group_id,
            "name": f"Α2 ({label} ομάδα)",
            "grade": "Α",
            "count": 12,
            "is_teaching_group": True,
            "member_section_ids": ["B"],
            "member_student_counts": {"B": 12},
            "parallel_group_id": "ROTATION",
            "group_subject_ids": ["IT", "TECH", "HOME"],
            "rotation": {
                "primary_subject_id": "IT",
                "subject_hours": {"IT": 2, "TECH": 1, "HOME": 1},
                "separate_primary_hours": True,
            },
        }
        for group_id, label in [("GA", "Α"), ("GB", "Β")]
    ]
    requirements = [
        {
            "id": f"Q{period}",
            "teacher_id": "T0",
            "subject_id": f"S{period}",
            "section_id": "B",
            "hours_per_week": 1,
            "room_id": "R",
        }
        for period in shared_periods
    ]
    requirements += [
        {"id": "QA", "teacher_id": "T1", "subject_id": "IT", "section_id": "GA", "hours_per_week": 1, "room_id": "R"},
        {"id": "QB", "teacher_id": "T2", "subject_id": "IT", "section_id": "GB", "hours_per_week": 1, "room_id": "R2"},
    ]
    entries = [
        {
            "requirement_id": requirement["id"],
            "entries": [{
                "assignment_id": requirement["id"],
                "teacher_id": requirement["teacher_id"],
                "subject_id": requirement["subject_id"],
                "section_id": requirement["section_id"],
                "room_id": requirement["room_id"],
                "slot": {"day": "Friday", "period": 5 if requirement["id"] in {"QA", "QB"} else int(requirement["id"][1:])},
            }],
        }
        for requirement in requirements
    ]
    constraints = []
    if unavailable:
        constraints.append({
            "id": "T1_LATE_UNAVAILABLE",
            "scope": "teacher",
            "constraint_type": "unavailable",
            "teacher_id": "T1",
            "day": "Friday",
            "periods": [6, 7],
            "is_hard": True,
        })
    data = SchoolScheduleInput.model_validate({
        "school_name": "Residual rotation gap",
        "schedule_frame": {"days": ["Friday"], "periods_per_day": 7},
        "teachers": [{"id": teacher, "name": teacher, "max_hours_per_week": 30} for teacher in ["T0", "T1", "T2"]],
        "subjects": [{"id": f"S{period}", "name": f"Κοινό {period}"} for period in shared_periods]
            + [{"id": subject, "name": subject} for subject in ["IT", "TECH", "HOME"]],
        "sections": [{"id": "B", "name": "Α2", "grade": "Α", "count": 24}] + groups,
        "rooms": [{"id": "R", "name": "Αίθουσα", "capacity": 24}, {"id": "R2", "name": "Εργαστήριο", "capacity": 24}],
        "teaching_requirements": requirements,
        "constraints": constraints,
        "solver_rules": {
            "solver_workers": 1,
            "solver_time_budget_seconds": 5,
            "enforce_teacher_daily_presence": False,
            "enforce_max_continuous": False,
            "enforce_different_days_for_short_subjects": False,
        },
        "base_schedule": {"scheduled_assignments": entries},
    })
    data.sync_legacy_from_core()
    return data


class EmergencyRotationResidualGapTests(unittest.TestCase):
    def generate(self, unavailable):
        manager = MemoryManager(rotation_fixture(unavailable))
        result = WORKFLOW.generate_emergency({
            "day": "Friday",
            "absent_teacher_ids": ["T2"],
            "time_budget_seconds": 5,
            "random_seed": 0,
        }, manager)
        self.assertEqual(manager.saves, 0)
        return result

    def test_zero_gap_remains_first_priority_when_terminal_period_is_available(self):
        result = self.generate(False)

        self.assertEqual(result["solver_status"], "OPTIMAL", result)
        optimization = result["emergency_plan"]["validation"]["optimization"]
        self.assertEqual(optimization["achieved_pupil_gap_periods"], 0)
        self.assertTrue(optimization["pupil_gap_minimum_proven"])

    def test_unavoidable_rotation_gap_is_minimized_reported_and_not_rejected(self):
        result = self.generate(True)

        self.assertEqual(result["solver_status"], "OPTIMAL", result)
        validation = result["emergency_plan"]["validation"]
        optimization = validation["optimization"]
        self.assertEqual(optimization["achieved_pupil_gap_periods"], 1)
        self.assertEqual(optimization["pupil_gap_lower_bound"], 1)
        self.assertTrue(optimization["pupil_gap_minimum_proven"])
        self.assertEqual(validation["pupil_gap_periods"], 1)
        self.assertTrue(validation["pupil_gap_messages"])
        self.assertTrue(any("ελάχιστο είναι 1 κενή περίοδος" in message for message in result["applied"]))
        self.assertTrue(any("κενό" in warning.lower() for warning in result["warnings"]))


if __name__ == "__main__":
    unittest.main()
