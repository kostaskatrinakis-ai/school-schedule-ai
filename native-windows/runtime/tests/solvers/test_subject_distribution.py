"""Small synthetic fixtures only; no StateManager, app data or production solve."""
from collections import Counter
import copy

import pytest

from src.data_models import ReplanningRequest, SchoolScheduleInput, WeeklySchedule
from src.services.constraint_compliance import evaluate_constraint_compliance
from src.services.emergency_rule_audit import audit_registered_rules
from src.services.schedule_quality import hard_schedule_errors
from src.services.subject_distribution import audit_subject_distribution, distribution_plans
from src.solvers.ortools_adapter import ORToolsSolverAdapter

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


def fixture(hours=4, classes=("A1",), days=DAYS):
    return SchoolScheduleInput.model_validate(dict(
        schedule_frame=dict(days=days, periods_per_day=4),
        teachers=[dict(id="T"+c, name="Teacher "+c, max_weekly_hours=23) for c in classes],
        subjects=[dict(id="M", name="Μαθηματικά")],
        sections=[dict(id=c, name=c, grade="1", count=25) for c in classes],
        teaching_requirements=[dict(id="R"+c, teacher_id="T"+c, subject_id="M", section_id=c, hours_per_week=hours) for c in classes],
        solver_rules=dict(solver_workers=1, enforce_teacher_daily_presence=False,
                          avoid_student_gaps=False, enforce_max_continuous=False)))


def solve(data, locked=()):
    replan = ReplanningRequest(base_schedule=data.base_schedule, affected_day="Monday", locked_entries=list(locked)) if locked else None
    return ORToolsSolverAdapter().solve(data, replanning_request=replan, max_time_seconds=0.7, random_seed=1)


def placed(data, placements):
    reqs = {r.id: r for r in data.teaching_requirements}
    rows = []
    for rid, slots in placements.items():
        req = reqs[rid]
        entries = [dict(assignment_id=rid, teacher_id=req.teacher_id, co_teacher_id=req.co_teacher_id,
            subject_id=req.subject_id, section_id=req.section_id, room_id=req.room_id,
            slot=dict(day=d, period=p)) for d, p in slots]
        rows.append(dict(requirement_id=rid, entries=entries))
    return WeeklySchedule.model_validate(dict(scheduled_assignments=rows))


def block(data, *, section="A1", hard=True, enabled=True, day=None):
    from src.data_models import TeacherConstraint
    data.constraints.append(TeacherConstraint(id="PAIR", teacher_id="T"+section,
        subject_id="M", section_id=section, constraint_type="teacher_consecutive_subject",
        min_consecutive_periods=2, is_hard=hard, is_enabled=enabled, day=day))


def test_four_hours_use_four_days_for_every_class_without_mutating_inputs():
    data = fixture(classes=("A1", "B1", "C1")); before = data.model_dump(mode="json")
    result = solve(data)
    assert result.feasible, result.diagnostics
    assert data.model_dump(mode="json") == before
    assert not hard_schedule_errors(data, result.schedule)
    assert len(result.schedule.entries()) == 12
    assert all(row["used_days"] == 4 and max(row["daily_loads"].values()) == 1
               for row in audit_subject_distribution(data, result.schedule))


@pytest.mark.parametrize("hours", [6, 7, 9])
def test_above_day_count_uses_all_school_days_and_ceiling_daily_cap(hours):
    data = fixture(hours); result = solve(data)
    assert result.feasible, result.diagnostics
    row = audit_subject_distribution(data, result.schedule)[0]
    assert row["used_days"] == 5 and row["violation_units"] == 0
    assert max(row["daily_loads"].values()) <= -(-hours//5)
    assert sum(row["daily_loads"].values()) == hours


def test_explicit_double_period_is_scoped_and_does_not_exempt_other_classes():
    data = fixture(classes=("A1", "B1")); block(data)
    schedule = placed(data, {"RA1": [("Monday",1),("Monday",2),("Tuesday",1),("Tuesday",2)]})
    result = solve(data, schedule.entries())
    assert result.feasible, result.diagnostics
    rows = {r["section_id"]: r for r in audit_subject_distribution(data, result.schedule)}
    assert rows["A1"]["used_days"] == 2 and rows["A1"]["block_rule_ids"] == ["PAIR"]
    assert rows["B1"]["used_days"] == 4 and rows["B1"]["block_rule_ids"] == []
    assert not hard_schedule_errors(data, result.schedule)


@pytest.mark.parametrize("hard,enabled", [(False,True),(True,False)])
def test_soft_or_disabled_blocks_do_not_relax_the_hard_default(hard, enabled):
    data = fixture(); block(data, hard=hard, enabled=enabled)
    result = solve(data)
    assert result.feasible, result.diagnostics
    assert audit_subject_distribution(data, result.schedule)[0]["used_days"] == 4


def test_day_scoped_block_permits_repetitions_only_on_that_day():
    data = fixture(); block(data, day="Monday")
    plan = distribution_plans(data)[0]
    assert plan["daily_caps"] == dict(zip(DAYS, [2,1,1,1,1]))
    invalid = placed(data, {"RA1": [("Monday",1),("Monday",2),("Tuesday",1),("Tuesday",2)]})
    assert audit_subject_distribution(data, invalid)[0]["excess_periods"] == 1
    assert hard_schedule_errors(data, invalid)
    result = solve(data)
    assert result.feasible
    assert Counter(e.slot.day.value for e in result.schedule.entries())["Monday"] == 2


def test_limited_co_teacher_availability_is_a_named_conflict_and_never_relaxed():
    data = fixture()
    raw = data.model_dump(mode="json")
    raw["teachers"].append(dict(id="CO", name="Co-teacher", max_weekly_hours=23))
    raw["teaching_requirements"][0].update(is_co_teaching=True, co_teacher_id="CO")
    raw["constraints"] = [dict(id="OFF"+d, scope="teacher", teacher_id="CO", constraint_type="teacher_day_off", day=d) for d in DAYS[2:]]
    data = SchoolScheduleInput.model_validate(raw); before = copy.deepcopy(data.model_dump(mode="json"))
    result = solve(data)
    assert not result.feasible and result.status == "INFEASIBLE"
    assert any("A1" in d and "Μαθηματικά" in d and "2 ημέρες" in d for d in result.diagnostics)
    assert data.model_dump(mode="json") == before


def test_locked_two_day_cluster_is_rejected_without_moving_or_dropping_locks():
    data = fixture()
    schedule = placed(data, {"RA1": [("Monday",1),("Monday",2),("Tuesday",1),("Tuesday",2)]})
    before = schedule.model_dump(mode="json")
    result = solve(data, schedule.entries())
    assert not result.feasible and result.status == "INFEASIBLE"
    assert schedule.model_dump(mode="json") == before
    assert any("Υποχρεωτική κατανομή" in message for message in hard_schedule_errors(data, schedule))


def test_same_subject_from_two_teacher_requirements_is_aggregated():
    data = fixture(2); raw = data.model_dump(mode="json")
    raw["teachers"].append(dict(id="OTHER", name="Other", max_weekly_hours=23))
    raw["teaching_requirements"].append(dict(id="OTHER", teacher_id="OTHER", subject_id="M", section_id="A1", hours_per_week=2))
    data = SchoolScheduleInput.model_validate(raw); result = solve(data)
    assert result.feasible
    row = audit_subject_distribution(data, result.schedule)[0]
    assert row["weekly_hours"] == 4 and row["used_days"] == 4
    assert row["requirement_ids"] == ["OTHER", "RA1"]


def test_declared_parallel_pupil_paths_include_shared_base_lessons_once():
    data = fixture(2); raw = data.model_dump(mode="json")
    for gid,count in [("G1",12),("G2",13)]:
        raw["sections"].append(dict(id=gid,name=gid,grade="1",count=count,is_teaching_group=True,
            member_section_ids=["A1"],member_student_counts={"A1":count},parallel_group_id="SPLIT"))
        raw["teachers"].append(dict(id=gid,name=gid,max_weekly_hours=23))
        raw["teaching_requirements"].append(dict(id=gid,teacher_id=gid,section_id=gid,subject_id="M",hours_per_week=2))
    data = SchoolScheduleInput.model_validate(raw); result = solve(data)
    assert result.feasible, result.diagnostics
    rows = audit_subject_distribution(data,result.schedule)
    assert all(r["used_days"] == 4 for r in rows if r["group_id"])
    own = result.schedule.entries_by_assignment()
    assert {(e.slot.day,e.slot.period) for e in own["G1"]} == {(e.slot.day,e.slot.period) for e in own["G2"]}
    assert not hard_schedule_errors(data,result.schedule)


def test_soft_and_hard_explicit_spread_have_the_same_independent_audit():
    from src.data_models import SubjectConstraint
    data = fixture(); data.solver_rules.enforce_different_days_for_short_subjects = False
    rule = SubjectConstraint(id="SPREAD", subject_id="M", constraint_type="subject_spread", is_hard=False, weight=17)
    data.constraints = [rule]
    clustered = placed(data,{"RA1":[("Monday",1),("Monday",2),("Tuesday",1),("Tuesday",2)]})
    result = solve(data,clustered.entries())
    assert result.feasible, result.diagnostics
    row = audit_subject_distribution(data, result.schedule, explicit_rule=rule)[0]
    registered = audit_registered_rules(data,result.schedule)[0]
    assert row["excess_periods"] == row["missing_days"] == 2
    assert row["violation_units"] == registered["violation_units"] == 4
    assert row["weighted_penalty"] == registered["weighted_penalty"] == 68
    assert evaluate_constraint_compliance(data,result.schedule)[0].is_hard is False
    assert not hard_schedule_errors(data,result.schedule)
    rule.is_hard = True
    assert not solve(data,clustered.entries()).feasible


def test_explicit_hard_spread_and_double_period_conflict_is_preserved():
    from src.data_models import SubjectConstraint
    data=fixture(); block(data)
    data.constraints.append(SubjectConstraint(id="SPREAD",subject_id="M",constraint_type="subject_spread",is_hard=True))
    result=solve(data)
    assert not result.feasible and result.status == "INFEASIBLE"


def test_stored_false_disables_general_distribution_without_changing_schema():
    data=fixture(); data.solver_rules.enforce_different_days_for_short_subjects=False
    assert distribution_plans(data) == []
    raw=data.model_dump(mode="json")
    assert raw["solver_rules"]["enforce_different_days_for_short_subjects"] is False
    assert "enforce_weekly_subject_distribution" not in raw["solver_rules"]


def test_fet_exports_aggregate_distinct_days_or_rejects_untranslatable_policy(tmp_path):
    from src.solvers.fet_capabilities import fet_capabilities
    from src.solvers.fet_xml import export_fet
    from xml.etree import ElementTree as ET
    data=fixture(); path=tmp_path/"synthetic.fet"
    assert fet_capabilities(data,probe=False)["supported"]
    export_fet(data,path)
    rules=ET.parse(path).findall("Time_Constraints_List/ConstraintMinDaysBetweenActivities")
    assert len(rules)==1 and rules[0].findtext("Number_of_Activities")=="4"
    assert not fet_capabilities(fixture(7),probe=False)["supported"]
