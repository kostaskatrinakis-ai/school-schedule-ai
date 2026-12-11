"""Emergency integration: protected slots survive absences and validation."""
import pytest

from src.data_models import EmergencyPlan
from src.domain.external_school import ExternalSchool, ExternalTeaching, TeacherTravel
from src.services.emergency_workflow import checked_plan, generate_emergency
from tests.services.test_emergency_day_repair import MemoryManager, fixture


@pytest.mark.parametrize("mode", ["full_absence", "hourly_absence", "co_teacher"])
@pytest.mark.parametrize("protection,expected", [
    ("external", 2), ("automatic_travel", 3), ("manual_travel", 3),
    ("external_late", 1), ("all_day", None),
])
def test_protected_hours_across_emergency_scenarios(mode, protection, expected):
    data = fixture()
    request = dict(day="Monday", time_budget_seconds=3, solver_workers=1)
    if mode == "full_absence":
        request["absent_teacher_ids"] = ["T1"]
    elif mode == "hourly_absence":
        request["absent_teacher_ids"] = ["T1"]
        request["absent_teacher_periods"] = {"T2": [4]}
    else:
        data.teaching_requirements[1].is_co_teaching = True
        data.teaching_requirements[1].co_teacher_id = "EAE"
        for entry in data.base_schedule.entries():
            if entry.assignment_id == "Q2":
                entry.co_teacher_id = "EAE"
        request["absent_teacher_ids"] = ["T1"]
    teacher = "EAE" if mode == "co_teacher" else "T2"
    if protection == "manual_travel":
        data.teacher_travel = [TeacherTravel(id="TR", teacher_id=teacher, day="Monday", periods=[1, 2])]
    else:
        travel = protection in {"automatic_travel", "external_late"}
        data.external_schools = [ExternalSchool(id="X", name="Άλλο σχολείο", co_located=not travel, travel_periods=int(travel))]
        data.external_teaching = [ExternalTeaching(id="E", teacher_id=teacher, school_id="X", day="Monday",
            periods=[] if protection == "all_day" else [3 if protection == "external_late" else 1],
            all_day=protection == "all_day", teaching_hours_known=protection != "all_day")]
    data.sync_legacy_from_core()
    original = data.model_dump_json()
    manager = MemoryManager(data)
    response = generate_emergency(request, manager)
    assert manager.saves == 0 and data.model_dump_json() == original
    if expected is None:
        assert response["solver_status"] == "INFEASIBLE", response
        assert response["errors"], response
    else:
        assert response["status"] == "ok", response
        plan = EmergencyPlan.model_validate(response["emergency_plan"])
        checked_plan(data, plan)
        assert [entry.slot.period for entry in plan.repaired_schedule.entries()] == [expected]
        assert not plan.validation["errors"]
