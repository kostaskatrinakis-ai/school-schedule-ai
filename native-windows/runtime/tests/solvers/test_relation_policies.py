from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.data_models import SchoolScheduleInput, EmergencyPlan
from src.domain.constraints import GlobalConstraint
from src.domain.scheduling import ScheduleEntry
from src.services.emergency_occurrences import schedule_of, weekly_overlay
from src.services.emergency_rule_audit import audit_registered_rules
from src.services.emergency_workflow import generate_emergency
from src.services.relation_policies import audit_relation, relation_cells
from src.solvers.ortools_adapter import ORToolsSolverAdapter


def school(kind, hard=True):
    rule = dict(id="REL", scope="global", constraint_type=kind, is_hard=hard, weight=30)
    if kind == "subject_set_daily_limit":
        rule.update(subject_ids=["M", "P"], section_ids=["C"], max_count=1)
    else:
        rule.update(teacher_ids=["T2"], time_slots=[{"day": d, "period": 3} for d in ["Monday", "Tuesday"]], max_days=1)
    result = SchoolScheduleInput.model_validate({
        "schedule_frame": {"days": ["Monday", "Tuesday"], "periods_per_day": 3},
        "teachers": [{"id": "T", "name": "Teacher"}, {"id": "T2", "name": "Co teacher"}],
        "subjects": [{"id": "M", "name": "Math"}, {"id": "P", "name": "Physics"}],
        "sections": [{"id": "C", "name": "Class", "grade": "1", "count": 20}],
        "teaching_requirements": [dict(id=s, teacher_id="T", co_teacher_id="T2", is_co_teaching=True,
            subject_id=s, section_id="C", hours_per_week=1) for s in ["M", "P"]],
        "constraints": [rule],
        "solver_rules": {"enforce_teacher_daily_presence": False, "avoid_student_gaps": False,
                         "enforce_different_days_for_short_subjects": False}})
    return result


@pytest.mark.parametrize("kind", ["subject_set_daily_limit", "teacher_time_region_days"])
@pytest.mark.parametrize("hard", [True, False])
def test_regular_hard_soft_and_independent_audit(kind, hard):
    data = school(kind, hard)
    if kind == "subject_set_daily_limit":
        for req in data.teaching_requirements:
            req.hours_per_week = 2
    else:
        data.constraints.append(GlobalConstraint(scope="global", constraint_type="subject_set_daily_limit",
            subject_ids=["M", "P"], section_ids=["C"], max_count=1))
        from src.domain.constraints import TeacherConstraint
        data.constraints.append(TeacherConstraint(teacher_id="T", constraint_type="unavailable", periods=[1,2]))
    data.solver_rules.solver_workers = 1
    data.sync_legacy_from_core()
    before = data.model_dump_json()
    result = ORToolsSolverAdapter().solve(payload=data, max_time_seconds=2)
    assert data.model_dump_json() == before
    if hard:
        assert result.status == "INFEASIBLE", result.diagnostics
    else:
        assert result.feasible, result.diagnostics
        audit = audit_relation(data, result.schedule, data.constraints[0])
        assert audit["units"] > 0
        row = next(r for r in audit_registered_rules(data, result.schedule) if r["rule_id"] == "REL")
        assert row["violation_units"] == audit["units"]


def test_subject_time_map_counts_only_selected_cells_and_multiple_sections_separately():
    data = school("subject_set_daily_limit")
    rule = data.constraints[0]
    rule.time_slots = []
    entries = [ScheduleEntry(assignment_id=s, teacher_id="T", subject_id=s, section_id="C",
                            slot={"day": "Monday", "period": p}) for s,p in [("M",1),("P",3)]]
    assert audit_relation(data, schedule_of(entries), rule)["units"] == 1
    rule.time_slots = GlobalConstraint(constraint_type="subject_set_daily_limit", subject_ids=["M","P"],
        section_ids=["C"], max_count=1, time_slots=[{"day":"Monday","period":3}]).time_slots
    assert audit_relation(data, schedule_of(entries), rule)["units"] == 0


@pytest.mark.parametrize("hard", [True, False])
def test_emergency_region_includes_fixed_week_and_actual_coteachers(hard):
    data = school("teacher_time_region_days", hard)
    data.constraints[0].max_days = 0
    data.base_schedule = schedule_of([ScheduleEntry(assignment_id=s, teacher_id="T", co_teacher_id="T2",
        subject_id=s, section_id="C", slot={"day":d,"period":3}) for s,d in [("M","Monday"),("P","Tuesday")]])
    data.sync_legacy_from_core()
    before = data.model_dump_json()
    result = generate_emergency({"day":"Monday","absent_teacher_ids":["T2"],"time_budget_seconds":2},
                                SimpleNamespace(data=data), save=False)
    assert data.model_dump_json() == before
    if hard:
        assert result["solver_status"] == "INFEASIBLE", result
    else:
        assert result["status"] == "ok", result
        plan = EmergencyPlan.model_validate(result["emergency_plan"])
        week = weekly_overlay(data,"Monday",plan.repaired_schedule.entries())
        audit = audit_relation(data,week,data.constraints[0])
        assert audit["units"] == 1
        assert audit["observations"][0]["days"] == ["Tuesday"]


def test_invalid_shape_and_unknown_entities_are_rejected():
    with pytest.raises(ValidationError):
        GlobalConstraint(constraint_type="teacher_time_region_days", teacher_ids=["T"], max_days=1)
    data = school("subject_set_daily_limit")
    data.constraints[0].section_ids = ["MISSING"]
    with pytest.raises(ValueError, match="MISSING"):
        relation_cells(data,data.constraints[0])
