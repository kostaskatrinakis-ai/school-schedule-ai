"""Known cancellations project only their own subject paths and actual lost day."""
from collections import Counter

import pytest

from src.data_models import SchoolScheduleInput, SubjectConstraint
from src.services.emergency_occurrences import snapshot_occurrences, schedule_of
from src.services.emergency_subject_distribution import project_emergency_distribution
from src.services.emergency_rule_audit import audit_registered_rules
from src.services.subject_distribution import audit_subject_distribution, distribution_errors
from tests.services.test_emergency_adjacency_projection import linked_fixture, Manager
from src.services.emergency_workflow import generate_emergency
from tests.solvers.test_subject_distribution import fixture, placed, DAYS


@pytest.mark.parametrize("hard", [True, False])
def test_cancelled_anchor_regressions_keep_other_days_and_report_the_projected_bound(hard):
    data = linked_fixture("Monday", hard)
    data.constraints[-1].adjacency_links = data.constraints[-1].adjacency_links[:1]
    data.constraints.append(SubjectConstraint(id="F-SPREAD",subject_id="F",constraint_type="subject_spread",is_hard=hard))
    before = data.model_dump(mode="json")
    result = generate_emergency(dict(day="Monday",absent_teacher_ids=["TF","EAE"],time_budget_seconds=0.7),Manager(data))
    assert result["status"] == "ok", result
    plan = result["emergency_plan"]
    validation = plan["validation"]
    adjustments = validation["subject_distribution_adjustments"]
    assert adjustments and all(row["subject_id"] == "F" for row in adjustments)
    assert all(row["configured_minimum_days"] == 2 and row["minimum_days"] == 1 for row in adjustments)
    assert all(row["cancelled_occurrences"] == row["lost_subject_days"] == 1 for row in adjustments)
    assert all(row["daily_caps"] == dict(Monday=1,Tuesday=1) for row in adjustments)
    assert all(row["violation_units"] == 0 for row in validation["subject_distribution"])
    if hard:
        assert next(row for row in validation["rules"] if row["rule_id"] == "F-SPREAD")["violation_units"] == 0
    else:
        assert any(row.get('rule_id') == 'F-SPREAD' for row in validation['ignored_preferences'])
    assert any("ελάχιστες ημέρες" in message for message in result["warnings"])
    assert data.model_dump(mode="json") == before
    assert validation["other_days_fixed"] and validation["base_schedule_unchanged"]
    assert all(e["slot"]["day"] == "Monday" for row in plan["repaired_schedule"]["scheduled_assignments"] for e in row["entries"])


def test_co_teacher_absence_keeps_instruction_and_creates_no_day_exception():
    data = linked_fixture("Monday",False)
    snapshot = snapshot_occurrences(data,"Monday",["EAE"],[])
    overrides, adjustments = project_emergency_distribution(data,snapshot)
    assert not overrides and not adjustments
    assert Counter(e.assignment_id for e in snapshot.originals) == Counter(e.assignment_id for e in snapshot.surviving)
    assert any(row["kind"] == "support_lost" for row in snapshot.changes)


def test_mixed_group_absence_excludes_only_the_absent_class_path_for_that_day():
    data = linked_fixture("Monday",False)
    snapshot = snapshot_occurrences(data,"Monday",[],[],["A"])
    overrides, adjustments = project_emergency_distribution(data,snapshot)
    assert adjustments and all(row["section_id"] == "A" for row in adjustments)
    assert all(row["excluded_days"] == ["Monday"] for row in adjustments)
    assert any(e.assignment_id == "QF" for e in snapshot.surviving)
    remaining = schedule_of(snapshot.fixed + snapshot.surviving)
    rows = audit_subject_distribution(data,remaining,emergency_overrides=overrides)
    french = {row["section_id"]: row for row in rows if row["subject_id"] == "F"}
    assert french["A"]["daily_loads"] == dict(Monday=0,Tuesday=1)
    assert french["B"]["daily_loads"] == dict(Monday=1,Tuesday=1)
    assert french["A"]["minimum_days"] == 1 and french["B"]["minimum_days"] == 2


def test_cancelled_subject_does_not_relax_another_class_or_the_daily_cap():
    data = fixture(classes=("A1","B1"))
    slots = [(d,1) for d in DAYS[:4]]
    data.base_schedule = placed(data,{"RA1":slots,"RB1":slots}); data.sync_legacy_from_core()
    snapshot = snapshot_occurrences(data,"Monday",["TA1"],[])
    overrides, adjustments = project_emergency_distribution(data,snapshot)
    assert len(adjustments) == 1 and adjustments[0]["section_id"] == "A1"
    remaining = schedule_of(snapshot.fixed + snapshot.surviving)
    rows = {row["section_id"]: row for row in audit_subject_distribution(data,remaining,emergency_overrides=overrides)}
    assert rows["A1"]["minimum_days"] == 3 and rows["B1"]["minimum_days"] == 4
    assert not distribution_errors(data,remaining,emergency_overrides=overrides)
    clustered = placed(data,{"RA1":[("Tuesday",1),("Tuesday",2),("Wednesday",1)],"RB1":slots})
    assert distribution_errors(data,clustered,emergency_overrides=overrides)
    assert distribution_errors(data,remaining)  # The regular hard rule is never projected.


def test_two_cancelled_hours_lose_only_one_subject_day_and_keep_the_original_cap():
    data = fixture(7)
    slots = [("Monday",1),("Monday",2),("Tuesday",1),("Tuesday",2),("Wednesday",1),("Thursday",1),("Friday",1)]
    data.base_schedule = placed(data,{"RA1":slots}); data.sync_legacy_from_core()
    snapshot = snapshot_occurrences(data,"Monday",["TA1"],[])
    overrides, adjustments = project_emergency_distribution(data,snapshot)
    assert adjustments[0]["cancelled_occurrences"] == 2
    assert adjustments[0]["lost_subject_days"] == 1
    assert adjustments[0]["configured_minimum_days"] == 5 and adjustments[0]["minimum_days"] == 4
    assert adjustments[0]["required_hours"] == 5 and set(adjustments[0]["daily_caps"].values()) == {2}
    assert not distribution_errors(data,schedule_of(snapshot.fixed+snapshot.surviving),emergency_overrides=overrides)


def test_partial_day_cancellation_keeps_the_minimum_when_the_subject_day_survives():
    data = fixture(6); raw = data.model_dump(mode="json")
    raw["teachers"].append(dict(id="SECOND",name="Second"))
    raw["teaching_requirements"].append(dict(id="SECOND",teacher_id="SECOND",subject_id="M",section_id="A1",hours_per_week=1))
    data = SchoolScheduleInput.model_validate(raw)
    data.base_schedule = placed(data,{"RA1":[("Monday",1),("Tuesday",1),("Tuesday",2),("Wednesday",1),("Thursday",1),("Friday",1)],"SECOND":[("Monday",2)]})
    data.sync_legacy_from_core()
    snapshot = snapshot_occurrences(data,"Monday",["SECOND"],[])
    _, adjustments = project_emergency_distribution(data,snapshot)
    row = adjustments[0]
    assert row["cancelled_occurrences"] == 1 and row["lost_subject_days"] == 0
    assert row["configured_minimum_days"] == row["minimum_days"] == 5


def test_soft_registered_spread_projection_and_audit_agree_without_general_rule():
    data=fixture(classes=("A1","B1")); data.solver_rules.enforce_different_days_for_short_subjects=False
    rule=SubjectConstraint(id="SPREAD",subject_id="M",constraint_type="subject_spread",is_hard=False,weight=17)
    data.constraints=[rule]
    slots=[(d,1) for d in DAYS[:4]]
    data.base_schedule=placed(data,{"RA1":slots,"RB1":slots}); data.sync_legacy_from_core()
    snapshot=snapshot_occurrences(data,"Monday",["TA1"],[])
    overrides,adjustments=project_emergency_distribution(data,snapshot)
    assert len(adjustments)==1 and adjustments[0]["is_hard"] is False
    remaining=schedule_of(snapshot.fixed+snapshot.surviving)
    rows=audit_subject_distribution(data,remaining,explicit_rule=rule,emergency_overrides=overrides)
    registered=audit_registered_rules(data,remaining,distribution_overrides=overrides)[0]
    assert sum(r["violation_units"] for r in rows)==registered["violation_units"]==0
    assert sum(r["weighted_penalty"] for r in rows)==registered["weighted_penalty"]==0


def test_no_cancellation_preserves_known_shortfall_without_changing_regular_rule():
    data=fixture(); data.base_schedule=placed(data,{"RA1":[("Tuesday",1)]}); data.sync_legacy_from_core()
    snapshot=snapshot_occurrences(data,"Monday",[],[])
    overrides,adjustments=project_emergency_distribution(data,snapshot)
    assert adjustments and adjustments[0]["reason"] == "preexisting_distribution"
    assert adjustments[0]["emergency_baseline"]["missing_original_hours"] == 3
    assert not distribution_errors(data,data.base_schedule,emergency_overrides=overrides)
    assert distribution_errors(data,data.base_schedule)
