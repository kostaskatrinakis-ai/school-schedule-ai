"""Synthetic input and an independent parser for the exported RFC 5545 subset."""
from datetime import datetime, timezone
from src.data_models import SchoolScheduleInput


def sample():
    def lesson(assignment, teacher, section, day, period, co_teacher=None):
        return {"assignment_id": assignment, "teacher_id": teacher, "co_teacher_id": co_teacher,
                "subject_id": "MATH", "section_id": section, "room_id": "R",
                "slot": {"day": day, "period": period}}
    monday = lesson("A", "T_MAIN", "A", "Monday", 1, "T_CO")
    rows = [monday, dict(monday), lesson("B", "T_MAIN", "B", "Monday", 1, "T_CO"),
            lesson("C", "T_CO", "A", "Tuesday", 4, "T_MAIN"),
            lesson("D", "T_MAIN", "B", "Tuesday", 4, "T_CO"),
            lesson("E", "T_OTHER", "B", "Tuesday", 2),
            lesson("F", "T_MAIN", "A", "Friday", 7)]
    data = SchoolScheduleInput.model_validate({
        "school_name": "Συνθετικό σχολείο ημερολογίου",
        "schedule_frame": {"days": ["Monday", "Tuesday", "Friday"], "periods_per_day": 7},
        "teachers": [{"id": "T_MAIN", "name": "Προσωπικός Εκπαιδευτικός"},
                     {"id": "T_CO", "name": "ΕΚΠΑΙΔΕΥΤΙΚΟΣ ΣΥΝΔΙΔΑΣΚΑΛΙΑΣ"},
                     {"id": "T_OTHER", "name": "ΑΛΛΟΣ ΕΚΠΑΙΔΕΥΤΙΚΟΣ"}],
        "subjects": [{"id": "MATH", "name": "Μαθηματικά"}],
        "sections": [{"id": "A", "name": "Α1", "grade": "1", "count": 10},
                     {"id": "B", "name": "Γαλλικά Α1 / Α2", "grade": "1", "count": 20,
                      "is_teaching_group": True, "member_section_ids": ["A"],
                      "member_student_counts": {"A": 10}, "group_subject_ids": ["MATH"]}],
        "rooms": [{"id": "R", "name": "Αίθουσα, 1;\\Εργαστήριο", "capacity": 30}],
        "teaching_requirements": [{"id": row["assignment_id"], "teacher_id": row["teacher_id"],
                                  "subject_id": row["subject_id"], "section_id": row["section_id"],
                                  "hours_per_week": 1, "co_teacher_id": row["co_teacher_id"],
                                  "is_co_teaching": bool(row["co_teacher_id"])} for row in rows[1:]],
        "base_schedule": {"scheduled_assignments": [{"requirement_id": row["assignment_id"], "entries": [row]} for row in rows]},
        "duty_posts": [{"id": "P_FULL", "name": "Αυλή, Δυτική;\\Πτέρυγα", "required_teachers": 1},
                       {"id": "P_SPLIT", "name": "Είσοδος", "split_enabled": True, "split_after_period": 3}],
        "duty_assignments": [
            {"post_id": "P_FULL", "day": "Monday", "segment": "full", "teacher_id": "T_MAIN"},
            {"post_id": "P_SPLIT", "day": "Tuesday", "segment": "first", "teacher_id": "T_MAIN"},
            {"post_id": "P_SPLIT", "day": "Tuesday", "segment": "second", "teacher_id": "T_OTHER"},
            {"post_id": "P_FULL", "day": "Friday", "segment": "full", "teacher_id": ""}],
    })
    return data


def parse_calendar(text):
    """No production helpers: unfold octets, parse VEVENTs, decode TEXT/date values."""
    assert text.endswith("\r\n") and "\n" not in text.replace("\r\n", "")
    logical = []
    for line in text[:-2].split("\r\n"):
        assert len(line.encode("utf-8")) <= 75, line
        if line.startswith((" ", "\t")):
            assert logical
            logical[-1] += line[1:]
        else:
            logical.append(line)
    events, event = [], None
    for line in logical:
        if line == "BEGIN:VEVENT":
            assert event is None
            event = {}
        elif line == "END:VEVENT":
            assert event and all(name in event for name in ("UID", "DTSTAMP", "DTSTART", "DTEND", "SUMMARY"))
            events.append(event)
            event = None
        elif event is not None:
            name, value = line.split(":", 1)
            key, *params = name.split(";")
            assert key not in event
            if key in {"SUMMARY", "LOCATION", "DESCRIPTION"}:
                result, index = "", 0
                while index < len(value):
                    if value[index] == "\\":
                        index += 1
                        assert index < len(value) and value[index] in "nN,;\\"
                        result += "\n" if value[index] in "nN" else value[index]
                    else:
                        result += value[index]
                    index += 1
                value = result
            elif key in {"DTSTART", "DTEND", "DTSTAMP"} and value.endswith("Z"):
                value = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            event[key] = value
            if params:
                event[key + "_PARAMS"] = params
    assert event is None
    assert len({event["UID"] for event in events}) == len(events)
    return events
