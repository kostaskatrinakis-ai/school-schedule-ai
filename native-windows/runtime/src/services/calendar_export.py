"""Calendar export facade and the independent FET XML exporter.

ICS implementation lives in calendar_ics; existing lesson-only callers retain
build_ics_calendar(data, scope=..., target_id=..., anchor_day=...).
"""
from __future__ import annotations

from typing import Any, Optional
from xml.etree import ElementTree as ET

from src.services.calendar_ics import build_ics_calendar

_GREEK_DAY_LABELS = {
    "Monday": "Δευτέρα", "Tuesday": "Τρίτη", "Wednesday": "Τετάρτη",
    "Thursday": "Πέμπτη", "Friday": "Παρασκευή",
}


def _day_value(day: Any) -> str:
    return day.value if hasattr(day, "value") else str(day)


# ── FET export ────────────────────────────────────────────────────────


def _fet_sub(parent: ET.Element, tag: str, text: Optional[str] = None) -> ET.Element:
    node = ET.SubElement(parent, tag)
    if text is not None:
        node.text = str(text)
    return node


def build_fet_xml(data: Any) -> tuple[str, int]:
    """Επιστρέφει (fet xml, αριθμός activities)."""
    data.sync_core_from_legacy()
    days = [_day_value(day) for day in data.schedule_frame.days]
    periods = list(range(1, int(data.schedule_frame.periods_per_day) + 1))
    teacher_names = {teacher.id: teacher.name for teacher in data.teachers}
    subject_names = {subject.id: subject.name for subject in data.subjects}
    section_names = {section.id: section.name for section in data.sections}

    root = ET.Element("fet", version="6.9.0")
    _fet_sub(root, "Institution_Name", str(getattr(data, "school_name", "") or "School"))
    from src.services.staffing_deficits import staffing_notes
    _fet_sub(root, "Comments", "Exported by School Schedule AI\n" + "\n".join(staffing_notes(data)))

    days_list = _fet_sub(root, "Days_List")
    _fet_sub(days_list, "Number_of_Days", str(len(days)))
    for day in days:
        day_node = _fet_sub(days_list, "Day")
        _fet_sub(day_node, "Name", _GREEK_DAY_LABELS.get(day, day))

    hours_list = _fet_sub(root, "Hours_List")
    _fet_sub(hours_list, "Number_of_Hours", str(len(periods)))
    for period in periods:
        hour_node = _fet_sub(hours_list, "Hour")
        _fet_sub(hour_node, "Name", str(period))

    subjects_list = _fet_sub(root, "Subjects_List")
    for subject in data.subjects:
        subject_node = _fet_sub(subjects_list, "Subject")
        _fet_sub(subject_node, "Name", subject.name)
        _fet_sub(subject_node, "Comments", subject.id)

    _fet_sub(root, "Activity_Tags_List")

    teachers_list = _fet_sub(root, "Teachers_List")
    for teacher in data.teachers:
        teacher_node = _fet_sub(teachers_list, "Teacher")
        _fet_sub(teacher_node, "Name", teacher.name)
        _fet_sub(teacher_node, "Target_Number_of_Hours", str(int(getattr(teacher, "max_weekly_hours", 0) or 0)))
        _fet_sub(teacher_node, "Comments", teacher.id)

    students_list = _fet_sub(root, "Students_List")
    year_node = _fet_sub(students_list, "Year")
    _fet_sub(year_node, "Name", "Σχολείο")
    total_students = 0
    for section in data.sections:
        count = int(getattr(section, "count", None) or getattr(section, "student_count", None) or 0)
        total_students += count
        group_node = _fet_sub(year_node, "Group")
        _fet_sub(group_node, "Name", section.name)
        _fet_sub(group_node, "Number_of_Students", str(count))
        _fet_sub(group_node, "Comments", section.id)
    year_node.insert(1, ET.Element("Number_of_Students"))
    year_node[1].text = str(total_students)

    activities_list = _fet_sub(root, "Activities_List")
    activity_id = 0
    for requirement in getattr(data, "teaching_requirements", []) or []:
        hours = int(getattr(requirement, "hours_per_week", 0) or 0)
        if hours <= 0:
            continue
        teacher_name = teacher_names.get(requirement.teacher_id)
        subject_name = subject_names.get(requirement.subject_id)
        section_name = section_names.get(str(requirement.section_id))
        if not teacher_name or not subject_name or not section_name:
            continue
        group_id = activity_id + 1 if hours > 1 else 0
        for _ in range(hours):
            activity_id += 1
            activity_node = _fet_sub(activities_list, "Activity")
            _fet_sub(activity_node, "Teacher", teacher_name)
            if requirement.co_teacher_id and teacher_names.get(requirement.co_teacher_id):
                _fet_sub(activity_node, "Teacher", teacher_names[requirement.co_teacher_id])
            _fet_sub(activity_node, "Subject", subject_name)
            _fet_sub(activity_node, "Students", section_name)
            _fet_sub(activity_node, "Duration", "1")
            _fet_sub(activity_node, "Total_Duration", str(hours))
            _fet_sub(activity_node, "Id", str(activity_id))
            _fet_sub(activity_node, "Activity_Group_Id", str(group_id))
            _fet_sub(activity_node, "Active", "true")

    _fet_sub(root, "Buildings_List")
    rooms_list = _fet_sub(root, "Rooms_List")
    for room in data.rooms:
        room_node = _fet_sub(rooms_list, "Room")
        _fet_sub(room_node, "Name", room.name)
        _fet_sub(room_node, "Building", "")
        _fet_sub(room_node, "Capacity", str(int(getattr(room, "capacity", None) or 30)))
        _fet_sub(room_node, "Virtual", "false")
        _fet_sub(room_node, "Comments", room.id)

    time_constraints = _fet_sub(root, "Time_Constraints_List")
    basic_time = _fet_sub(time_constraints, "ConstraintBasicCompulsoryTime")
    _fet_sub(basic_time, "Weight_Percentage", "100")
    _fet_sub(basic_time, "Active", "true")
    _fet_sub(basic_time, "Comments", "")

    # Hard teacher availability → ConstraintTeacherNotAvailableTimes.
    from src.solvers.common import blocked_slots_for_constraint, is_slot_availability_constraint

    blocked_by_teacher: dict[str, set[tuple[int, int]]] = {}
    for constraint in getattr(data, "constraints", []) or []:
        scope_value = getattr(getattr(constraint, "scope", None), "value", getattr(constraint, "scope", None))
        if scope_value != "teacher" or not bool(getattr(constraint, "is_hard", True)):
            continue
        if not is_slot_availability_constraint(constraint):
            continue
        teacher_id = getattr(constraint, "teacher_id", None)
        if not teacher_id or teacher_id not in teacher_names:
            continue
        slots = blocked_slots_for_constraint(data, constraint)
        if slots:
            blocked_by_teacher.setdefault(teacher_id, set()).update(slots)

    for teacher_id, slots in sorted(blocked_by_teacher.items()):
        constraint_node = _fet_sub(time_constraints, "ConstraintTeacherNotAvailableTimes")
        _fet_sub(constraint_node, "Weight_Percentage", "100")
        _fet_sub(constraint_node, "Teacher", teacher_names[teacher_id])
        _fet_sub(constraint_node, "Number_of_Not_Available_Times", str(len(slots)))
        for day_idx, period_idx in sorted(slots):
            if day_idx >= len(days) or (period_idx + 1) not in periods:
                continue
            slot_node = _fet_sub(constraint_node, "Not_Available_Time")
            _fet_sub(slot_node, "Day", _GREEK_DAY_LABELS.get(days[day_idx], days[day_idx]))
            _fet_sub(slot_node, "Hour", str(period_idx + 1))
        _fet_sub(constraint_node, "Active", "true")
        _fet_sub(constraint_node, "Comments", "")

    space_constraints = _fet_sub(root, "Space_Constraints_List")
    basic_space = _fet_sub(space_constraints, "ConstraintBasicCompulsorySpace")
    _fet_sub(basic_space, "Weight_Percentage", "100")
    _fet_sub(basic_space, "Active", "true")
    _fet_sub(basic_space, "Comments", "")

    ET.indent(root, space="  ")
    xml_text = ET.tostring(root, encoding="unicode", xml_declaration=False)
    header = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fet>\n'
    return header + xml_text + "\n", activity_id
