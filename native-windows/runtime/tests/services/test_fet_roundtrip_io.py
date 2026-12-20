"""FET XML compatibility tests. No FET installation or live school required."""
from xml.etree import ElementTree as ET

import pytest

from src.data_models import SchoolScheduleInput
from src.services.calendar_export import build_fet_xml
from src.services.fet_import import parse_fet_file
from src.solvers.fet_xml import export_fet


def _school():
    return SchoolScheduleInput(
        school_name="Δοκιμή", days=["Monday", "Tuesday"], periods_per_day=3,
        teachers=[dict(id="T", name="Διδάσκων", max_weekly_hours=17)],
        subjects=[dict(id="M", name="Μαθηματικά")],
        sections=[dict(id="A1", name="Α1", count=23, grade="Α")],
        rooms=[dict(id="R", name="Εργαστήριο", capacity=25)],
        assignments=[dict(id="A", teacher_id="T", section_id="A1", subject_id="M", hours_per_week=2)],
        solver_rules=dict(enforce_teacher_daily_presence=False, avoid_student_gaps=False,
                          enforce_different_days_for_short_subjects=False, enforce_max_continuous=False),
    )


@pytest.mark.parametrize("origin", ["legacy", "native", "resaved"])
def test_exporters_keep_identifiers_and_display_names(tmp_path, origin):
    path = tmp_path / "school.fet"
    data = _school()
    data.sync_core_from_legacy()
    if origin == "legacy":
        path.write_text(build_fet_xml(data)[0], encoding="utf-8")
    else:
        export_fet(data, path)
        if origin == "resaved":
            tree = ET.parse(path)
            tree.find("Comments").text = "Αλλαγή σχολίου από το FET"
            tree.write(path, encoding="utf-8")
    result = parse_fet_file(path)
    assert not result.blocking_issues
    for entity, key, name in ((result.teachers[0], "T", "Διδάσκων"), (result.subjects[0], "M", "Μαθηματικά"),
                              (result.sections[0], "A1", "Α1"), (result.rooms[0], "R", "Εργαστήριο")):
        assert (entity["id"], entity["name"]) == (key, name)
    assert result.sections[0]["count"] == 23
    assert result.rooms[0]["capacity"] == 25
    assert result.assignments[0]["hours_per_week"] == 2
    if origin == "legacy":
        assert result.teachers[0]["max_weekly_hours"] == 17
    else:
        assert result.activity_map["2"] == dict(requirement_id="A", lesson_index=1, duration=1)


def _activity(aid, students="Α1", duration=1, extra=""):
    return f"""<Activity><Id>{aid}</Id><Teacher>T</Teacher>{extra}<Subject>M</Subject>
        <Students>{students}</Students><Duration>{duration}</Duration></Activity>"""


def _parse(tmp_path, *, activities=None, time="", space="", subgroups=""):
    if activities is None:
        activities = _activity(1) + _activity(2)
    xml = f"""<fet version="7.11.0"><Mode>Official</Mode>
    <Days_List><Day><Name>Δευτέρα</Name></Day><Day><Name>Τετάρτη</Name></Day></Days_List>
    <Hours_List><Hour><Name>08:15</Name></Hour><Hour><Name>09:10</Name></Hour></Hours_List>
    <Teachers_List><Teacher><Name>T</Name><Comments>free-text</Comments></Teacher>
    <Teacher><Name>U</Name></Teacher></Teachers_List>
    <Students_List><Year><Name>Α</Name><Number_of_Students>23</Number_of_Students>
      <Group><Name>Α1</Name><Number_of_Students>23</Number_of_Students>{subgroups}</Group></Year></Students_List>
    <Subjects_List><Subject><Name>M</Name></Subject></Subjects_List>
    <Rooms_List><Room><Name>R</Name><Capacity>25</Capacity></Room>
      <Room><Name>S</Name><Capacity>0</Capacity></Room></Rooms_List>
    <Activities_List>{activities}</Activities_List>
    <Time_Constraints_List>{time}</Time_Constraints_List>
    <Space_Constraints_List>{space}</Space_Constraints_List></fet>"""
    path = tmp_path / "school_data_and_timetable.fet"
    path.write_text(xml, encoding="utf-8")
    result = parse_fet_file(path)
    assert path.read_text(encoding="utf-8") == xml
    return result


def _start(aid, day="Δευτέρα", hour="08:15", weight="100"):
    return f"""<ConstraintActivityPreferredStartingTime><Weight_Percentage>{weight}</Weight_Percentage>
      <Activity_Id>{aid}</Activity_Id><Day>{day}</Day><Hour>{hour}</Hour>
      <Permanently_Locked>false</Permanently_Locked></ConstraintActivityPreferredStartingTime>"""


def _room(aid, room="R"):
    return f"""<ConstraintActivityPreferredRoom><Weight_Percentage>100</Weight_Percentage>
      <Activity_Id>{aid}</Activity_Id><Room>{room}</Room></ConstraintActivityPreferredRoom>"""


def test_full_locks_variable_rooms_clocks_duration_and_co_teaching(tmp_path):
    result = _parse(tmp_path, activities=_activity(1, duration=2, extra="<Teacher>U</Teacher>") +
                    _activity(2, extra="<Teacher>U</Teacher>"),
                    time=_start(1) + _start(2, "Τετάρτη"),
                    space="""<ConstraintActivityPreferredRooms><Activity_Id>1</Activity_Id>
                    <Preferred_Room>R</Preferred_Room><Preferred_Room>S</Preferred_Room>
                    </ConstraintActivityPreferredRooms>""" + _room(1) + _room(2, "S"))
    assert not result.blocking_issues
    assert result.days == ["Monday", "Wednesday"]
    assert result.teachers[0]["id"] != "free-text"
    assert result.rooms[1]["capacity"] == 0
    assert result.assignments[0]["co_teacher_id"] == result.teacher_ids_by_name["U"]
    assert result.assignments[0]["hours_per_week"] == 3
    assert result.activity_map["2"]["lesson_index"] == 2
    assert "Duration" in result.native_only_rules
    assert result.scheduled_entries == [
        dict(assignment_index=0, day="Monday", period=1, room_id="ROOM_R"),
        dict(assignment_index=0, day="Monday", period=2, room_id="ROOM_R"),
        dict(assignment_index=0, day="Wednesday", period=1, room_id="ROOM_S"),
    ]


@pytest.mark.parametrize("time,space", [
    (_start(1), ""), (_start(1) + _start(2, "Τετάρτη", weight="99.999"), ""),
    (_start(1) + _start(2, "Τετάρτη"), _room(1)),
])
def test_partial_locks_stay_in_fet_only(tmp_path, time, space):
    result = _parse(tmp_path, time=time, space=space)
    assert not result.scheduled_entries and not result.blocking_issues
    assert "ConstraintActivityPreferredStartingTime" in result.native_only_rules
    assert any("Μερική λύση" in w for w in result.warnings)


@pytest.mark.parametrize("time,space", [
    (_start(1) + _start(2), ""), (_start(1) + _start(1, "Τετάρτη"), ""),
    (_start(1, hour="00:00"), ""), (_start(5), ""), (_start(1, weight="NaN"), ""),
    ("", _room(1, "X")), ("", _room(1) + _room(1, "S")),
])
def test_conflicting_or_invalid_locks_block_import(tmp_path, time, space):
    result = _parse(tmp_path, time=time, space=space)
    assert result.blocking_issues and not result.scheduled_entries


def test_multi_hour_lesson_cannot_spill_over(tmp_path):
    result = _parse(tmp_path, activities=_activity(1, duration=2), time=_start(1, hour="09:10"))
    assert result.blocking_issues and not result.scheduled_entries


_SUBGROUPS = """<Subgroup><Name>Α1α</Name><Number_of_Students>11</Number_of_Students></Subgroup>
    <Subgroup><Name>Α1β</Name><Number_of_Students>12</Number_of_Students></Subgroup>"""


def test_only_subgroups_count_once_and_mixed_levels_fail_closed(tmp_path):
    result = _parse(tmp_path, activities=_activity(1, "Α1α") + _activity(2, "Α1β"), subgroups=_SUBGROUPS)
    assert not result.blocking_issues
    assert [(s["name"], s["count"]) for s in result.sections] == [("Α1α", 11), ("Α1β", 12)]
    assert [a["section_id"] for a in result.assignments] == ["Α1α", "Α1β"]
    mixed = _parse(tmp_path, activities=_activity(1, "Α1α") + _activity(2, "Α1"), subgroups=_SUBGROUPS)
    assert mixed.blocking_issues


def test_only_year_or_single_group_alias(tmp_path):
    result = _parse(tmp_path, activities=_activity(1, "Α"), subgroups=_SUBGROUPS)
    assert not result.blocking_issues
    assert result.sections[0]["count"] == 23
    assert result.assignments[0]["section_id"] == "Α"
    result = _parse(tmp_path, activities=_activity(1, "Α1α"),
                    subgroups="<Subgroup><Name>Α1α</Name><Number_of_Students>23</Number_of_Students></Subgroup>")
    assert not result.blocking_issues
    assert result.assignments[0]["section_id"] == result.sections[0]["id"]


def test_limits_days_and_native_only_rules(tmp_path):
    time = """<ConstraintTeachersMaxHoursContinuously><Maximum_Hours_Continuously>2</Maximum_Hours_Continuously>
      </ConstraintTeachersMaxHoursContinuously>
      <ConstraintTeacherMinDaysPerWeek><Teacher>T</Teacher><Minimum_Days_Per_Week>2</Minimum_Days_Per_Week></ConstraintTeacherMinDaysPerWeek>
      <ConstraintTeacherMaxDaysPerWeek><Teacher>U</Teacher><Max_Days_Per_Week>1</Max_Days_Per_Week></ConstraintTeacherMaxDaysPerWeek>
      <ConstraintMinDaysBetweenActivities><Number_of_Activities>2</Number_of_Activities><MinDays>1</MinDays>
        <Activity_Id>1</Activity_Id><Activity_Id>2</Activity_Id></ConstraintMinDaysBetweenActivities>
      <ConstraintTeacherMaxHoursDaily><Teacher>T</Teacher><Weight_Percentage>85</Weight_Percentage>
        <Maximum_Hours_Daily>1</Maximum_Hours_Daily></ConstraintTeacherMaxHoursDaily>
      <ConstraintStudentsSetMaxGapsPerDay><Students>Α1</Students><Max_Gaps>0</Max_Gaps></ConstraintStudentsSetMaxGapsPerDay>
      <ConstraintBreakTimes><Active>false</Active></ConstraintBreakTimes>"""
    result = _parse(tmp_path, time=time)
    assert not result.blocking_issues
    assert result.native_only_rules == ["ConstraintTeacherMaxHoursDaily", "ConstraintStudentsSetMaxGapsPerDay"]
    assert [c["constraint_type"] for c in result.constraints] == [
        "teacher_break_after_consecutive", "teacher_break_after_consecutive", "teacher_max_period",
        "teacher_time_region_days", "subject_set_daily_limit"]
    school = SchoolScheduleInput(days=result.days, periods_per_day=result.periods_per_day, teachers=result.teachers,
                                 assignments=result.assignments, sections=result.sections, subjects=result.subjects,
                                 constraints=result.constraints, rooms=result.rooms)
    assert len(school.constraints) == 5
    assert school.constraints[2].min_days == 2
    assert len(school.constraints[3].time_slots) == 4
