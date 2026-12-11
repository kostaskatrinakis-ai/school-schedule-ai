"""Real weekly generation and improvement must preserve protected teacher slots."""
import pytest

from src.data_models import SchoolScheduleInput, Teacher, TeacherConstraint
from src.domain.external_school import ExternalSchool, ExternalTeaching, TeacherTravel
from src.domain.scheduling import ScheduleEntry
from src.services.emergency_occurrences import schedule_of
from src.services.schedule_quality import hard_schedule_errors
from src.services.timetable_improvement import improve_schedule_candidate
from src.services.teacher_load_balance import available_teacher_days
from src.solvers.ortools_adapter import ORToolsSolverAdapter
from tests.services.test_external_school import school
from tests.services.test_timetable_improvement import Manager


CASES = [
    ("colocated", [1], 0, {1}),
    ("travel_start", [1], 1, {1, 2}),
    ("travel_middle", [4], 1, {3, 4, 5}),
    ("travel_end", [7], 1, {6, 7}),
    ("long_travel", [4], 2, {2, 3, 4, 5, 6}),
    ("manual", [1, 2, 4], 0, {1, 2, 4}),
    ("all_day", [], 0, set(range(1, 8))),
    ("excluded", [1, 2, 3], 0, {1, 3}),
    ("all_day_excluded", [], 0, {1, 2, 5, 6, 7}),
]


def protected_fixture(case, co_teacher):
    name, periods, travel, blocked = case
    data = school(2, ("Monday", "Tuesday"))
    teacher = "COVER" if co_teacher else "T"
    if co_teacher:
        data.teachers.append(Teacher(id=teacher, name="Συνδιδάσκων", is_special_education=True))
        data.teaching_requirements[0].is_co_teaching = True
        data.teaching_requirements[0].co_teacher_id = teacher
    if name == "manual":
        data.teacher_travel = [TeacherTravel(id="TR", teacher_id=teacher, day="Monday", periods=periods)]
    else:
        data.external_schools = [ExternalSchool(id="X", name="Άλλο σχολείο", co_located=travel == 0, travel_periods=travel)]
        data.external_teaching = [ExternalTeaching(id="E", teacher_id=teacher, school_id="X", day="Monday",
            periods=periods, all_day=name.startswith("all_day"), teaching_hours_known=not name.startswith("all_day"),
            excluded_periods=[2] if name == "excluded" else [3, 4] if name == "all_day_excluded" else [])]
    data.base_schedule = schedule_of([ScheduleEntry(assignment_id="R", teacher_id="T", subject_id="S", section_id="C",
        co_teacher_id=teacher if co_teacher else None, slot={"day": day, "period": min(blocked) if day == "Monday" else 1})
        for day in ("Monday", "Tuesday")])
    data.solver_rules.solver_workers = 1
    data.solver_rules.solver_time_budget_seconds = 2
    data.sync_legacy_from_core()
    return data


@pytest.mark.parametrize("case", CASES, ids=[case[0] for case in CASES])
@pytest.mark.parametrize("co_teacher", [False, True], ids=["primary", "co_teacher"])
@pytest.mark.parametrize("route", ["generate", "improve"])
def test_weekly_routes_repair_protected_slots(case, co_teacher, route, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    data = protected_fixture(case, co_teacher)
    original = data.model_dump_json()
    if route == "generate":
        result = ORToolsSolverAdapter().solve(data, max_time_seconds=2, random_seed=1)
        assert result.feasible, result
        schedule = result.schedule
    else:
        manager = Manager(data, tmp_path)
        result = improve_schedule_candidate({"prompt": ""}, manager)
        assert result["schedule_generated"], result
        schedule = SchoolScheduleInput.model_validate(result["candidate_data"]).base_schedule
        assert manager.saves == 0 and manager.data.model_dump_json() == original
    assert len(schedule.entries()) == 2
    assert not hard_schedule_errors(data, schedule)
    assert all(entry.slot.day.value != "Monday" or entry.slot.period not in case[3] for entry in schedule.entries())
    assert data.model_dump_json() == original


def test_partial_travel_day_still_requires_presence():
    data = school(2, ("Monday", "Tuesday"))
    data.solver_rules.enforce_teacher_daily_presence = True
    data.teacher_travel = [TeacherTravel(id="TR", teacher_id="T", day="Monday", periods=list(range(1, 7)))]
    assert available_teacher_days(data, "T") == ["Monday", "Tuesday"]
    result = ORToolsSolverAdapter().solve(data, max_time_seconds=2, random_seed=1)
    assert result.feasible, result
    assert {entry.slot.day.value for entry in result.schedule.entries()} == {"Monday", "Tuesday"}
    assert [entry.slot.period for entry in result.schedule.entries() if entry.slot.day.value == "Monday"] == [7]
    assert not hard_schedule_errors(data, result.schedule)


def test_known_external_teaching_satisfies_presence_without_local_lessons():
    data = school(2, ("Monday", "Tuesday"))
    data.solver_rules.enforce_teacher_daily_presence = True
    data.external_schools = [ExternalSchool(id="X", name="Άλλο")]
    data.external_teaching = [ExternalTeaching(id="E", teacher_id="T", school_id="X", day="Monday", periods=list(range(1, 8)))]
    assert available_teacher_days(data, "T") == ["Monday", "Tuesday"]
    result = ORToolsSolverAdapter().solve(data, max_time_seconds=2, random_seed=1)
    assert result.feasible, result
    assert {entry.slot.day.value for entry in result.schedule.entries()} == {"Tuesday"}
    assert not hard_schedule_errors(data, result.schedule)


@pytest.mark.parametrize("case", CASES[:6], ids=[case[0] for case in CASES[:6]])
def test_conflict_toggle_and_lock_cannot_override_protected_hours(case, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    data = protected_fixture(case, False)
    data.solver_rules.enforce_teacher_conflicts = False
    result = ORToolsSolverAdapter().solve(data, max_time_seconds=2, random_seed=1)
    assert result.feasible, result
    assert not hard_schedule_errors(data, result.schedule)
    manager = Manager(data, tmp_path)
    before = manager.data.model_dump_json()
    locked = improve_schedule_candidate({"prompt": "", "locked_teacher_ids": ["T"]}, manager)
    assert not locked["schedule_generated"] and locked["errors"], locked
    assert manager.saves == 0 and manager.data.model_dump_json() == before


@pytest.mark.parametrize("case", CASES, ids=[case[0] for case in CASES])
def test_acceptance_rejects_a_candidate_in_protected_hours(case, tmp_path, monkeypatch):
    from src.services.timetable_agent_control import accept_schedule_candidate_payload
    monkeypatch.chdir(tmp_path)
    data = protected_fixture(case, False)
    manager = Manager(data, tmp_path)
    before = manager.data.model_dump_json()
    result = accept_schedule_candidate_payload({"base_schedule": data.base_schedule.model_dump(mode="json")}, state_manager=manager)
    assert result["status"] == "error" and result["errors"], result
    assert manager.saves == 0 and manager.data.model_dump_json() == before


@pytest.mark.parametrize("protection", ["external", "travel"])
def test_local_swaps_do_not_move_lessons_into_protected_hours(protection):
    import time
    from src.services.schedule_local_improvement import improve_schedule_locally
    from tests.services.test_timetable_improvement import gap_fixture
    data = gap_fixture()
    if protection == "external":
        data.external_schools = [ExternalSchool(id="X", name="Άλλο")]
        data.external_teaching = [ExternalTeaching(id="E", teacher_id="T2", school_id="X", day="Monday", periods=[3])]
    else:
        data.teacher_travel = [TeacherTravel(id="TR", teacher_id="T2", day="Monday", periods=[3])]
    assert not hard_schedule_errors(data, data.base_schedule)
    schedule, report = improve_schedule_locally(data, data.base_schedule, time.monotonic() + 2)
    assert report["tested"] > 0
    assert not hard_schedule_errors(data, schedule)
    assert all(entry.teacher_id != "T2" or entry.slot.period != 3 for entry in schedule.entries())


@pytest.mark.parametrize("kind", ["unknown_external_day", "travel_day", "travel_plus_bans"])
@pytest.mark.parametrize("route", ["generate", "improve"])
def test_daily_presence_does_not_require_teaching_on_a_fully_protected_day(kind, route, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    data = protected_fixture(CASES[6], False)
    data.solver_rules.enforce_teacher_daily_presence = True
    if kind != "unknown_external_day":
        data.external_teaching = []
        data.external_schools = []
        data.teacher_travel = [TeacherTravel(id="TR", teacher_id="T", day="Monday",
            periods=list(range(1 if kind == "travel_day" else 4, 8)))]
        if kind == "travel_plus_bans":
            data.constraints = [TeacherConstraint(id="OFF", teacher_id="T", constraint_type="unavailable",
                day="Monday", periods=[1, 2, 3], is_hard=True)]
    data.sync_legacy_from_core()
    if route == "generate":
        result = ORToolsSolverAdapter().solve(data, max_time_seconds=2, random_seed=1)
        assert result.feasible, result
        schedule = result.schedule
    else:
        manager = Manager(data, tmp_path)
        result = improve_schedule_candidate({"prompt": ""}, manager)
        assert result["schedule_generated"], result
        schedule = SchoolScheduleInput.model_validate(result["candidate_data"]).base_schedule
        assert manager.saves == 0
    assert {entry.slot.day.value for entry in schedule.entries()} == {"Tuesday"}
    assert not hard_schedule_errors(data, schedule)
