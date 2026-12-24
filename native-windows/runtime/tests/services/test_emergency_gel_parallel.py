"""Repeated lessons can have different partners during the same school day."""
from unittest.mock import patch

import pytest

from src.data_models import EmergencyPlan, SchoolScheduleInput
from src.domain.scheduling import ScheduleEntry
from src.services.emergency_occurrences import schedule_of, snapshot_occurrences
from src.services.emergency_staffing import align_parallel_occurrences, align_staffed_occurrences
from src.services.emergency_validation import validate_day_candidate
from src.services.emergency_workflow import accept_emergency, checked_plan, generate_emergency
from tests.services.test_emergency_day_repair import MemoryManager


def school():
    # Three hours of the common orientation window. The two sets of pupils
    # attend Ancient Greek + IT, Ancient Greek + Economics, then Latin + IT.
    lessons = [
        ("ANC", "H", [1, 2]), ("LAT", "H", [3]),
        ("IT", "E", [1, 3]), ("ECON", "E", [2]),
    ]
    data = SchoolScheduleInput(
        school_type="gel",
        schedule_frame=dict(days=["Monday"], periods_per_day=3),
        sections=[dict(id="C", name="Γ1", grade="3", count=8)] + [
            dict(id=k, name=k, grade="3", count=4, is_teaching_group=True,
                 member_section_ids=["C"], member_student_counts={"C": 4},
                 member_student_numbers={"C": list(numbers)},
                 group_subject_ids=[f"OP_{s}_GEL" for s, g, _ in lessons if g == k],
                 parallel_group_id="GEL_orientation_example_core")
            for k, numbers in [("H", range(1, 5)), ("E", range(5, 9))]
        ],
        teachers=[dict(id="T"+s, name=s) for s, _, _ in lessons],
        subjects=[dict(id=f"OP_{s}_GEL", name=s) for s, _, _ in lessons],
        rooms=[dict(id=key, name=key, capacity=8) for key in ("R1", "R2")],
        teaching_requirements=[
            dict(id=s, teacher_id="T"+s, subject_id=f"OP_{s}_GEL", section_id=g,
                 hours_per_week=len(periods), room_id="R1" if g == "H" else "R2")
            for s, g, periods in lessons
        ],
        solver_rules=dict(enforce_different_days_for_short_subjects=False,
                          enforce_teacher_daily_presence=False),
    )
    data.base_schedule = schedule_of([
        ScheduleEntry(assignment_id=s, teacher_id="T"+s, subject_id=f"OP_{s}_GEL",
                      section_id=g, room_id="R1" if g == "H" else "R2",
                      slot=dict(day="Monday", period=p))
        for s, g, periods in lessons for p in periods
    ])
    data.sync_legacy_from_core()
    data.sync_core_from_legacy()
    return data


def rearranged(data, hours, absent=()):
    entries = []
    for original in data.base_schedule.entries():
        if original.teacher_id in absent:
            continue
        entry = original.model_copy(deep=True)
        entry.slot.period = hours[entry.assignment_id][entry.slot.period]
        entries.append(entry)
    return schedule_of(reversed(entries))


ROTATE = {"ANC": {1: 2, 2: 3}, "LAT": {3: 1},
          "IT": {1: 2, 3: 1}, "ECON": {2: 3}}


@pytest.mark.parametrize("absent", [[], ["TECON"]])
def test_parallel_repeats_are_matched_together_even_after_one_partner_is_cancelled(absent):
    data = school()
    candidate = rearranged(data, ROTATE, absent)
    original = candidate.model_dump_json()
    snapshot = snapshot_occurrences(data, "Monday", absent, [])
    independent = align_staffed_occurrences(snapshot, candidate.entries())
    assert any(len({independent[i].slot.period for i in bundle}) > 1 for bundle in snapshot.bundles)
    report = validate_day_candidate(data, "Monday", absent, [], candidate)
    assert report["errors"] == []
    for change in report["changes"]:
        expected = None if change["teacher_id"] in absent else ROTATE[change["assignment_id"]][change["original_period"]]
        assert change["new_period"] == expected
    assert report["moved_surviving_lessons"] == 6 - len(absent)
    assert candidate.model_dump_json() == original
    for row in candidate.scheduled_assignments:
        row.entries.reverse()
    assert validate_day_candidate(data, "Monday", absent, [], candidate) == report


def test_repeated_parallel_hours_survive_solver_acceptance_and_reload():
    data = school()
    weekly = data.base_schedule.model_dump_json()
    manager = MemoryManager(data)
    # These hourly absences force the three bundles through the cycle in ROTATE.
    response = generate_emergency(dict(day="Monday", time_budget_seconds=3,
        absent_teacher_periods={"TLAT": [2, 3], "TECON": [1, 2]}), manager)
    assert response["status"] == "ok", response
    plan = EmergencyPlan.model_validate(response["emergency_plan"])
    assert plan.validation["moved_surviving_lessons"] == 6
    assert not plan.validation["pupil_gap_periods"]
    saved = accept_emergency({"emergency_plan": plan.model_dump(mode="json")}, manager)
    assert saved["saved"], saved
    restored = manager.load_data()
    checked_plan(restored, restored.emergency_plans[0])
    assert restored.base_schedule.model_dump_json() == weekly


def test_no_match_for_split_partners_even_when_each_individual_lesson_is_present():
    data = school()
    candidate = rearranged(data, dict(ROTATE, IT={1: 2, 3: 3}, ECON={2: 1}))
    report = validate_day_candidate(data, "Monday", [], [], candidate)
    assert any("ταυτόχρονα" in error for error in report["errors"])


@pytest.mark.parametrize("attribute,value", [
    ("teacher_id", "TLAT"), ("co_teacher_id", "TLAT"), ("room_id", "R2"),
    ("subject_id", "OP_LAT_GEL"), ("section_id", "E"),
])
def test_unauthorized_substitutions_cannot_be_repaired_by_swapping_identical_hours(attribute, value):
    data = school()
    candidate = rearranged(data, ROTATE)
    entry = next(e for e in candidate.entries() if e.assignment_id == "ANC")
    setattr(entry, attribute, value)
    assert validate_day_candidate(data, "Monday", [], [], candidate)["errors"]


def test_matcher_rechecks_staffing_at_candidate_hour():
    data = school()
    snapshot = snapshot_occurrences(data, "Monday", [], [], absent_teacher_periods={"TANC": [1]})
    candidate = rearranged(data, ROTATE)
    rows = align_staffed_occurrences(snapshot, candidate.entries())
    assert align_parallel_occurrences(snapshot, rows) is not None
    snapshot.absent_teacher_periods = {"TANC": [2]}
    assert align_parallel_occurrences(snapshot, rows) is None


def test_existing_gymnasium_path_does_not_invoke_gel_matching():
    data = school().model_copy(update={"school_type": "gymnasium"})
    with patch("src.services.emergency_staffing.align_parallel_occurrences",
               side_effect=AssertionError("Unexpected GEL matcher")):
        assert not validate_day_candidate(data, "Monday", [], [], data.base_schedule)["errors"]
