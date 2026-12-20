"""Exact hard-rule exports and optional local FET 7.x round trips."""
from pathlib import Path
from xml.etree import ElementTree as ET
import os
import subprocess

import pytest

from src.data_models import SchoolScheduleInput
from src.solvers.fet_capabilities import fet_capabilities
from src.solvers.fet_xml import export_fet, import_fet_schedule


def _teacher(kind, **fields):
    return dict(scope="teacher", teacher_id="T", constraint_type=kind, **fields)


def _school(*constraints, presence=False, hours=4, pupil_gaps=False):
    return SchoolScheduleInput(
        school_name="Δοκιμή", days=["Monday", "Tuesday", "Wednesday"], periods_per_day=4,
        teachers=[dict(id="T", name="Διδάσκων")], subjects=[dict(id="M", name="Μαθηματικά")],
        sections=[dict(id="A", name="Α1", count=20, grade="Α")],
        rooms=[dict(id="R", name="Εργαστήριο", capacity=25,
                    unavailable_slots=[dict(day="Monday", period=4)])],
        assignments=[dict(id="L", teacher_id="T", subject_id="M", section_id="A", hours_per_week=hours)],
        solver_rules=dict(avoid_student_gaps=pupil_gaps, enforce_teacher_daily_presence=presence,
                          enforce_max_continuous=False, enforce_different_days_for_short_subjects=False),
        constraints=list(constraints),
    )


def _example():
    return _school(
        _teacher("teacher_max_period", min_days=2, max_period=4),
        _teacher("teacher_break_after_consecutive", min_consecutive_periods=2),
        _teacher("max_daily_hours", max_hours=2), _teacher("min_daily_hours", min_hours=2),
        _teacher("teacher_max_gaps", desired_gaps=0), _teacher("max_gaps_per_week", max_weekly_gaps=1),
        _teacher("unavailable", day="Wednesday", period=2),
        _teacher("avoid_last_period", day="Wednesday"),
        dict(scope="section", constraint_type="section_unavailable", section_id="A", day="Monday", period=3),
        dict(scope="room", constraint_type="room_unavailable", room_id="R", day="Tuesday", periods=[1, 4]),
        dict(scope="subject", constraint_type="subject_unavailable", subject_id="M", day="Wednesday", period=1),
    )


def test_resource_blocks_limits_and_clock_gap_counting(tmp_path):
    path = tmp_path / "rules.fet"
    export_fet(_example(), path)
    tree = ET.parse(path)
    assert tree.findtext(".//ConstraintTeacherMinHoursDaily/Allow_Empty_Days") == "true"
    assert tree.findtext(".//ConstraintTeacherMaxHoursContinuously/Maximum_Hours_Continuously") == "2"
    assert tree.findtext(".//ConstraintTeacherMinDaysPerWeek/Minimum_Days_Per_Week") == "2"
    assert tree.findtext(".//ConstraintTeacherMaxGapsPerDay/Max_Gaps") == "0"
    assert tree.findtext(".//ConstraintTeacherMaxGapsPerWeek/Max_Gaps") == "1"
    assert tree.findtext(".//ConstraintStudentsSetNotAvailableTimes/Students") == "A"
    rooms = tree.findall(".//ConstraintRoomNotAvailableTimes/Not_Available_Time")
    assert [(slot.findtext("Day"), slot.findtext("Hour")) for slot in rooms] == [
        ("Monday", "4"), ("Tuesday", "1"), ("Tuesday", "4")]
    assert tree.find(".//ConstraintTeacherNotAvailableTimes") is None
    filters = tree.findall(".//ConstraintActivitiesPreferredTimeSlots")
    assert len(filters) == 2
    allowed = {row.findtext("Subject") or row.findtext("Teacher"):
               {(item.findtext("Preferred_Day"), item.findtext("Preferred_Hour"))
                for item in row.findall("Preferred_Time_Slot")} for row in filters}
    assert len(allowed["M"]) == 11 and ("Wednesday", "1") not in allowed["M"]
    assert len(allowed["T"]) == 10
    assert not allowed["T"] & {("Wednesday", "2"), ("Wednesday", "4")}


def test_disabled_room_availability_and_gap_free_pupils(tmp_path):
    data = _school(dict(scope="section", constraint_type="section_unavailable", section_id="A",
                        day="Monday", period=2),
                   dict(scope="room", constraint_type="room_unavailable", room_id="R",
                        day="Tuesday", period=3), pupil_gaps=True)
    data.rooms[0].availability_enabled = False
    path = tmp_path / "school.fet"
    export_fet(data, path)
    tree = ET.parse(path)
    assert tree.find(".//ConstraintRoomNotAvailableTimes") is None
    slots = tree.findall(".//ConstraintStudentsSetNotAvailableTimes/Not_Available_Time")
    assert [s.findtext("Hour") for s in slots] == ["2", "3", "4"]


@pytest.mark.parametrize("rule", [
    _teacher("teacher_max_period", max_period=2, min_days=2),
    _teacher("min_daily_hours", min_hours=2, day="Monday"),
    _teacher("teacher_desired_gaps", desired_gaps=1),
    _teacher("teacher_no_gaps"),
    _teacher("teacher_max_gaps", desired_gaps=1, day="Monday"),
    _teacher("avoid_last_period", is_hard=False),
    _teacher("teacher_daily_hours_target", target_hours=2),
    _teacher("min_days_between_subject", subject_id="M", min_days_apart=2),
])
def test_unsupported_is_explicit_and_creates_no_files(tmp_path, rule):
    data = _school(dict(rule, id="UNSUPPORTED"))
    assert not fet_capabilities(data, probe=False)["supported"]
    with pytest.raises(ValueError, match="UNSUPPORTED"):
        export_fet(data, tmp_path / "school.fet")
    assert not list(tmp_path.iterdir())


def test_required_attendance_preserves_partial_early_finishes(tmp_path):
    data = _school(_teacher("teacher_max_period", max_period=2, min_days=2), presence=True)
    path = tmp_path / "school.fet"
    export_fet(data, path)
    tree = ET.parse(path)
    assert tree.findtext(".//ConstraintTeacherMinDaysPerWeek/Minimum_Days_Per_Week") == "3"
    assert tree.findtext(".//ConstraintTeacherIntervalMaxDaysPerWeek/Max_Days_Per_Week") == "1"
    assert tree.findtext(".//ConstraintTeacherIntervalMaxDaysPerWeek/Interval_Start_Hour") == "3"
    assert tree.find(".//ConstraintTeacherNotAvailableTimes") is None


def test_activity_order_uses_lesson_index_not_xml_order(tmp_path):
    data = _school(hours=2)
    mapping = export_fet(data, tmp_path / "school.fet")
    path = tmp_path / "school_activities.xml"
    path.write_text("""<Activities_Timetable>
      <Activity><Id>2</Id><Day>Monday</Day><Hour>1</Hour><Room>R</Room></Activity>
      <Activity><Id>1</Id><Day>Tuesday</Day><Hour>2</Hour><Room>R</Room></Activity>
      </Activities_Timetable>""", encoding="utf-8")
    solution = import_fet_schedule(data, path, mapping)
    assert [e.slot.day.value for e in solution.entries_by_assignment()["L"]] == ["Tuesday", "Monday"]


def _cli(data,path,binary):
    target = path / "school.fet"
    mapping = export_fet(data, target)
    result = subprocess.run([str(binary), f"--inputfile={target}", f"--outputdir={path / 'out'}",
                             "--timelimitseconds=4", "--language=en_US", "--writetimetablesxml=true"],
                            cwd=path, capture_output=True, text=True, timeout=12)
    assert result.returncode == 0, result.stdout + result.stderr
    for warning in (path / "out").rglob("warnings.txt"):
        assert "unrecognized XML" not in warning.read_text(encoding="utf-8")
    solution = next((path / "out").rglob("*_activities.xml"))
    schedule = import_fet_schedule(data, solution, mapping)
    return {(entry.slot.day.value, entry.slot.period) for entry in schedule.entries()}


@pytest.mark.skipif(not os.environ.get("SSA_TEST_FET_CLI"), reason="Optional local FET 7.x executable")
@pytest.mark.parametrize("case", ["availability", "interval", "selected", "section"])
def test_real_fet_solves_hard_rules(tmp_path, case):
    if case == "availability":
        data = _example()
    elif case == "interval":
        data = _school(_teacher("teacher_max_period", min_days=2, max_period=2), presence=True)
    elif case == "selected":
        data = _school(_teacher("teacher_daily_hours_target", day="Tuesday", target_hours=2),
                       _teacher("max_daily_hours", day="Monday", max_hours=2),
                       _teacher("teacher_break_after_consecutive", day="Wednesday", min_consecutive_periods=2))
    else:
        data = _school(dict(scope="section", constraint_type="section_early_finish", section_id="A", period=2),
                       dict(scope="global", constraint_type="subject_set_daily_limit",
                            subject_ids=["M"], section_ids=["A"], max_count=2),
                       _teacher("teacher_day_off"), pupil_gaps=True)
    slots = _cli(data, tmp_path, os.environ["SSA_TEST_FET_CLI"])
    assert len(slots) == 4
    if case == "availability":
        assert slots == {("Monday", 1), ("Monday", 2), ("Tuesday", 2), ("Tuesday", 3)}
    elif case == "interval":
        assert len({day for day, hour in slots if hour > 2}) <= 1
        assert len({day for day, _ in slots}) == 3
    elif case == "selected":
        assert sum(day == "Tuesday" for day, _ in slots) == 2
    else:
        assert {hour for _, hour in slots} == {1, 2}


def test_empty_selected_day_does_not_fail_daily_limits_or_other_day_bans(tmp_path):
    data = _school(
        _teacher("min_daily_hours", day="Monday", min_hours=2),
        _teacher("max_daily_hours", day="Monday", max_hours=2),
        _teacher("teacher_max_gaps", desired_gaps=0, day="Monday"),
        _teacher("avoid_first_period", day="Monday"),
        _teacher("avoid_last_period", day="Monday"),
        dict(scope="section", constraint_type="section_early_finish", section_id="A", day="Monday", period=2),
        hours=2)
    path = tmp_path / "school_activities.xml"
    path.write_text("""<Activities_Timetable>
      <Activity><Id>1</Id><Day>Tuesday</Day><Hour>1</Hour><Room>R</Room></Activity>
      <Activity><Id>2</Id><Day>Tuesday</Day><Hour>4</Hour><Room>R</Room></Activity>
      </Activities_Timetable>""", encoding="utf-8")
    mapping = {str(k + 1): {"requirement_id": "L", "lesson_index": k} for k in range(2)}
    assert len(import_fet_schedule(data, path, mapping).entries()) == 2
    path.write_text(path.read_text(encoding="utf-8").replace("Tuesday", "Monday"), encoding="utf-8")
    with pytest.raises(ValueError, match="FET"):
        import_fet_schedule(data, path, mapping)


def _relation_school(*constraints):
    return SchoolScheduleInput(
        school_name="Δοκιμή", days=["Monday", "Tuesday", "Wednesday"], periods_per_day=4,
        teachers=[dict(id=t, name=t) for t in ("T", "U")],
        subjects=[dict(id="M", name="Μαθηματικά")],
        sections=[dict(id=s, name=s, count=20, grade="Α") for s in ("A", "B")],
        assignments=[dict(id=rid, teacher_id=t, subject_id="M", section_id=s, hours_per_week=2)
                     for rid, t, s in [("L", "T", "A"), ("K", "U", "B")]],
        solver_rules=dict(avoid_student_gaps=False, enforce_teacher_daily_presence=False,
                          enforce_max_continuous=False, enforce_different_days_for_short_subjects=False),
        constraints=list(constraints),
    )


def _links(order):
    return dict(scope="global", constraint_type="lesson_adjacency", anchor_requirement_id="L",
                day="Monday", adjacency_links=[dict(requirement_id="K", order=order)])


def test_uncertain_attendance_ambiguous_links_and_teaching_groups_blocked():
    for example in [
        _school(_teacher("teacher_start_period", period=2)),
        _school(dict(scope="global", constraint_type="school_early_finish", max_period=2, min_days=1)),
        _relation_school(_links("before"), _links("after")),
        _school(dict(scope="global", constraint_type="teacher_time_region_days", teacher_ids=["T"],
                     time_slots=[dict(day="Monday", period=2)], max_days=1)),
    ]:
        assert not fet_capabilities(example, probe=False)["supported"]
    data = _school()
    data.sections[0].is_teaching_group = True
    assert not fet_capabilities(data, probe=False)["supported"]


@pytest.mark.skipif(not os.environ.get("SSA_TEST_FET_CLI"), reason="Optional local FET 7.x executable")
@pytest.mark.parametrize("case", ["staff", "start", "finish", "section_day", "interval", "before", "after", "either"])
def test_real_fet_relation_rules(tmp_path, case):
    if case == "staff":
        data = _relation_school(dict(scope="global", constraint_type="staff_no_overlap",
                                     teacher_ids=["T", "U"], use_school_leadership=False))
    elif case == "start":
        data = _school(_teacher("teacher_start_period", period=2), presence=True)
    elif case == "finish":
        data = _school(dict(scope="global", constraint_type="school_early_finish",
                            max_period=2, min_days=2, min_daily_periods=1), pupil_gaps=True, hours=6)
    elif case == "section_day":
        data = _school(_teacher("teacher_section_day", section_id="A", day="Tuesday"), hours=2)
    elif case == "interval":
        data = _school(dict(scope="global", constraint_type="teacher_time_region_days",
                            teacher_ids=["T"], max_days=1, time_slots=[
                                dict(day=day, period=p) for day in ["Monday", "Tuesday", "Wednesday"]
                                for p in [2, 3]]))
    else:
        data = _relation_school(_links(case))
    slots = _cli(data, tmp_path, os.environ["SSA_TEST_FET_CLI"])
    if case == "staff":
        assert len(slots) == 4
    elif case == "start":
        assert len({d for d, p in slots if p == 2}) == 3 and all(p >= 2 for d, p in slots)
    elif case == "finish":
        assert len({d for d, p in slots if p == 1}) == 3
        assert len({d for d, p in slots if p > 2}) <= 1
    elif case == "section_day":
        assert {d for d, p in slots} == {"Tuesday"}
    elif case == "interval":
        assert len({d for d, p in slots if 2 <= p <= 3}) <= 1
    else:
        assert any(("Monday", p) in slots and ("Monday", p+1) in slots for p in range(1, 4))


def test_preflight_rejects_invalid_calendar_and_inconsistent_minimum():
    data = _school()
    data.rooms[0].unavailable_slots[0].period = 5
    assert not fet_capabilities(data, probe=False)["supported"]
    data = _school(_teacher("min_daily_hours", min_hours=5))
    assert not fet_capabilities(data, probe=False)["supported"]
    data = _school(dict(scope="global", constraint_type="school_early_finish", max_period=2,
                        day="Monday", min_daily_periods=1))
    assert not fet_capabilities(data, probe=False)["supported"]
