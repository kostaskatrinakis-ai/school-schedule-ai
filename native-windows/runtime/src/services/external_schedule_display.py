"""Read-only timetable overlays, separate from the local lesson inventory."""
from collections import defaultdict


def external_teacher_slots(data):
    slots = defaultdict(list)
    schools = {school.id: school for school in data.external_schools}
    teachers = {teacher.id: teacher.name for teacher in data.teachers}
    frame = set(range(1, data.schedule_frame.periods_per_day + 1))
    days = set(data.schedule_frame.days)
    for row in data.external_teaching:
        if row.day not in days:
            continue
        school = schools.get(row.school_id)
        periods = (frame if row.all_day else set(row.periods)) - set(row.excluded_periods)
        for period in sorted(periods & frame):
            teaching = row.teaching_hours_known and period in row.periods
            slots[row.teacher_id, row.day.value, period].append({
                "external_kind": "teaching" if teaching else "reservation",
                "school": school.name if school else "Άλλο σχολείο",
                "section": row.section_name if teaching else "",
                "subject": row.subject_name if teaching else "",
                "subject_id": "", "lesson": "Άλλο σχολείο" if teaching else "Δέσμευση ημέρας",
                "teachers": teachers.get(row.teacher_id, row.teacher_id), "room": "",
            })
    return slots


def external_slot_text(lesson):
    title = "Άλλο σχολείο" if lesson["external_kind"] == "teaching" else "Δέσμευση ημέρας"
    details = " · ".join(value for value in (lesson["subject"], lesson["section"]) if value)
    return "\n".join(value for value in (title, lesson["school"], details) if value)
