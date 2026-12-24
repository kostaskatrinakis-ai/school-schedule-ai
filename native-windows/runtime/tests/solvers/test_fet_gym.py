"""Direct FET generation from a synthetic Gymnasium, without a saved timetable."""
from collections import defaultdict
import os
from xml.etree import ElementTree as ET

import pytest

from src.data_models import SchoolScheduleInput
from src.services.fet_exchange import export_school
from src.services.schedule_quality import hard_schedule_errors
from src.solvers.fet_adapter import FETSolverAdapter
from src.solvers.fet_capabilities import fet_capabilities
from src.solvers.fet_xml import export_fet


@pytest.fixture
def school():
    sections = [dict(id="A", name="Α1", grade="Α", count=24)]
    for gid, count, band in (("GA", 12, "ROT"), ("GB", 12, "ROT"), ("FR", 9, "LANG"), ("DE", 15, "LANG")):
        sections.append(dict(
            id=gid, name=gid, grade="Α", count=count, is_teaching_group=True, parallel_group_id=band,
            member_section_ids=["A"], member_student_counts={"A": count},
            group_subject_ids=["IT", "TECH", "HOME"] if band == "ROT" else [gid],
            rotation=dict(primary_subject_id="IT", subject_hours={"IT": 2, "TECH": 1, "HOME": 1},
                          separate_primary_hours=True) if band == "ROT" else None))
    assignments = [
        dict(id=f"{group}_{subject}", teacher_id=teacher, subject_id=subject,
             section_id=group, hours_per_week=hours)
        for group, teacher, subject, hours in [
            ("GA", "I", "IT", 2), ("GB", "I", "IT", 2), ("GA", "T", "TECH", 1),
            ("GB", "T", "TECH", 1), ("FR", "F", "FR", 2), ("DE", "D", "DE", 2),
            ("A", "M", "ALG", 3), ("A", "M", "GEO", 2),
        ]]
    return SchoolScheduleInput(
        sections=sections, teachers=[dict(id=t, name=t) for t in "ITFDM"],
        subjects=[dict(id=s, name=s) for s in ("IT", "TECH", "HOME", "FR", "DE", "ALG", "GEO")],
        rooms=[dict(id=r, name=r, capacity=24) for r in ("R1", "R2")],
        external_schools=[dict(id="EXT", name="Άλλο σχολείο")],
        external_teaching=[dict(id="X", teacher_id="M", school_id="EXT", day="Monday", periods=[1], all_day=True)],
        assignments=assignments, solver_rules=dict(enforce_max_continuous=False),
        constraints=[dict(scope="teacher", teacher_id="F", constraint_type="teacher_start_period", period=1)])


def test_rotation_and_external_presence_without_fake_lessons(school, tmp_path):
    path = tmp_path / "week.fet"
    cap = fet_capabilities(school, probe=False)
    assert cap["supported"] and "SSA.time" in cap["quality_note"]
    before = school.model_dump_json()
    mapping = export_fet(school, path)
    tree = ET.parse(path)
    assert len(mapping) == 15
    assert len(tree.findall(".//ConstraintActivitiesSameStartingTime")) == 2
    assert len(tree.findall(".//ConstraintActivityEndsStudentsDay")) == 2
    assert tree.findtext(".//Year/Number_of_Students") == "24"
    assert not tree.findall(".//ConstraintTeacherMinDaysPerWeek")
    minimums = tree.findall(".//ConstraintActivitiesOccupyMinTimeSlotsFromSelection")
    assert len(minimums) == 4
    assert {n.findtext("Selected_Time_Slot/Selected_Day") for n in minimums} == {
        "Tuesday", "Wednesday", "Thursday", "Friday"}
    assert school.model_dump_json() == before


@pytest.mark.parametrize("missing", ["members", "partner", "unknown_travel"])
def test_reject_unrepresentable_groups_or_external_hours(school, tmp_path, missing):
    if missing == "members":
        school.sections[1].member_student_counts.clear()
    elif missing == "partner":
        school.assignments.pop(2)
        school.sync_core_from_legacy()
    else:
        school.external_schools[0].co_located = False
        school.external_schools[0].travel_periods = 1
        school.external_teaching[0].all_day = False
    assert not fet_capabilities(school, probe=False)["supported"]
    with pytest.raises(ValueError):
        export_fet(school, tmp_path / "week.fet")
    assert not (tmp_path / "week.fet").exists()


@pytest.mark.skipif(not os.getenv("SSA_TEST_FET_CLI"), reason="Requires local FET 7.x")
def test_solve_then_lock_a_rotation_in_either_occurrence_order(school, tmp_path):
    school.solver_rules.fet_executable = os.environ["SSA_TEST_FET_CLI"]
    school.solver_rules.solver_engine = "fet"
    result = FETSolverAdapter().solve(school, max_time_seconds=8, run_root=tmp_path)
    assert result.feasible, result.diagnostics
    assert len(result.schedule.entries()) == 15 and not school.base_schedule.entries()
    assert not hard_schedule_errors(school, result.schedule)
    slots = defaultdict(set)
    for entry in result.schedule.entries():
        slots[entry.section_id].add((entry.slot.day.value, entry.slot.period))
        if entry.teacher_id == "M":
            assert entry.slot.day.value != "Monday"
    assert slots["FR"] == slots["DE"] and all(p == 1 for _, p in slots["FR"])
    assert len(slots["GA"] | slots["GB"]) == 4
    for day, hour in slots["GA"] ^ slots["GB"]:
        assert all(p <= hour for d, p in set().union(*slots.values()) if d == day)
    school.base_schedule = result.schedule
    for row in school.base_schedule.scheduled_assignments:
        row.entries.reverse()
    school.sync_legacy_from_core()
    path = tmp_path / "locked.fet"
    export_school(school, path)
    tree = ET.parse(path)
    locks = {n.findtext("Activity_Id"): (n.findtext("Day"), n.findtext("Hour"))
             for n in tree.findall(".//ConstraintActivityPreferredStartingTime")}
    assert len(locks) == 15
    for same in tree.findall(".//ConstraintActivitiesSameStartingTime"):
        assert len({locks[item.text] for item in same.findall("Activity_Id")}) == 1
