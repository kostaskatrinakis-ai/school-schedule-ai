"""Read-only teacher/section/school calendars from a saved weekly timetable."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from src.services.calendar_ics_format import (
    ATHENS, DAY_CODES, athens_timezone_lines, day_value, escape_text, serialize, stable_uid, utc_text,
)
from src.services.gel_exports import gel_group_targets
from src.services.period_times import period_range


@dataclass(frozen=True)
class CalendarExport:
    text: str
    lesson_count: int
    duty_count: int
    warnings: tuple[str, ...] = ()

    @property
    def event_count(self) -> int:
        return self.lesson_count + self.duty_count


def _lesson_rows(data: Any, scope: str, target_id: Optional[str]) -> list[dict[str, Any]]:
    names = {key: {item.id: item.name for item in getattr(data, key)}
             for key in ("teachers", "subjects", "sections", "rooms")}
    groups: dict[tuple[Any, ...], dict[str, Any]] = {}
    targets = gel_group_targets(data) if scope == "section" else {}
    for assignment in getattr(getattr(data, "base_schedule", None), "scheduled_assignments", []) or []:
        for entry in assignment.entries:
            participants = tuple(sorted({teacher for teacher in (entry.teacher_id, entry.co_teacher_id) if teacher}))
            if scope == "teacher" and target_id not in participants:
                continue
            projected = scope == "section" and entry.section_id != target_id
            if projected and target_id not in targets.get(entry.section_id, ()):
                continue
            # A teacher's shared group lesson occupies one physical time slot.
            # Mirror co-teacher rows normalize the same participant set.
            owners = (target_id,) if scope == "teacher" else participants
            key = (scope, owners, entry.subject_id, day_value(entry.slot.day), int(entry.slot.period))
            if scope == "section":
                key += (target_id,)
                if projected:
                    # Keep simultaneous parallel groups distinct in a base calendar.
                    key += (entry.section_id,)
            row = groups.setdefault(key, {
                "identity": key, "section_ids": set(), "section_names": set(), "locations": set(),
                "day": day_value(entry.slot.day),
                "start": period_range(entry.slot.period)[0], "end": period_range(entry.slot.period)[1],
                "teacher_name": names["teachers"].get(target_id, "Εκπαιδευτικός που λείπει") if scope == "teacher" else
                                " / ".join(names["teachers"].get(teacher, teacher) for teacher in participants),
                "subject_name": names["subjects"].get(entry.subject_id, "Μάθημα που λείπει"),
            })
            row["section_ids"].add(entry.section_id)
            row["section_names"].add(names["sections"].get(entry.section_id, "Τμήμα που λείπει"))
            if entry.room_id:
                row["locations"].add(names["rooms"].get(entry.room_id, "Αίθουσα που λείπει"))
    rows = list(groups.values())
    for row in rows:
        row["section_name"] = " / ".join(sorted(row["section_names"]))
        row["location"] = " / ".join(sorted(row["locations"]))
    return rows


def _duty_rows(data: Any, teacher_id: Optional[str]) -> tuple[list[dict[str, Any]], list[str]]:
    posts = {post.id: post for post in getattr(data, "duty_posts", []) or []}
    assignments = list(getattr(data, "duty_assignments", []) or [])
    frame = data.schedule_frame
    periods = int(frame.periods_per_day)
    days = {day_value(day) for day in frame.days}
    teacher_names = {teacher.id: teacher.name for teacher in data.teachers}
    rows, warnings, unfilled = [], [], 0
    if not assignments:
        return [], ["Δεν υπάρχει αποθηκευμένη ανάθεση εφημεριών. Εξάγονται μόνο τα μαθήματα."]
    for assignment in assignments:
        if not assignment.teacher_id:
            unfilled += 1
            continue
        if teacher_id is not None and assignment.teacher_id != teacher_id:
            continue
        post = posts.get(assignment.post_id)
        day = day_value(assignment.day)
        segment = assignment.segment
        if post is None or assignment.teacher_id not in teacher_names or day not in days or day not in DAY_CODES or periods < 1:
            warnings.append("Παραλείφθηκε εφημερία χωρίς έγκυρο πόστο ή ημέρα σχολείου.")
            continue
        split = max(1, min(int(post.split_after_period), periods - 1))
        windows = {"first": (1, split), "second": (split + 1, periods)} if post.split_enabled and periods >= 2 else {"full": (1, periods)}
        if segment not in windows or not 0 <= assignment.slot_index < post.required_teachers:
            warnings.append(f"Παραλείφθηκε παλιά ή μη έγκυρη βάρδια εφημερίας στο πόστο «{post.name or post.id}».")
            continue
        low, high = windows[segment]
        label = {"full": "Όλη η ημέρα", "first": "1η βάρδια", "second": "2η βάρδια"}[segment]
        location = post.name or post.id
        rows.append({
            "identity": (post.id, day, assignment.slot_index, segment, assignment.teacher_id), "day": day,
            "start": period_range(low)[0], "end": period_range(high)[1],
            "summary": f"Εφημερία — {location} ({label})" + (f" — {teacher_names[assignment.teacher_id]}" if teacher_id is None else ""),
            "location": location,
            "description": f"Καθηγητής: {teacher_names[assignment.teacher_id]}\nΠόστο: {location}\n{label}: {low}η–{high}η ώρα\nΑποθηκευμένη εβδομαδιαία ανάθεση εφημεριών.",
        })
    if not rows:
        warnings.append("Δεν υπάρχει έγκυρη ανάθεση εφημερίας" + (" για τον επιλεγμένο εκπαιδευτικό" if teacher_id else "") + ". Εξάγονται μόνο τα μαθήματα.")
    if teacher_id is None and unfilled:
        warnings.append(f"Δεν εξήχθησαν {unfilled} ακάλυπτες θέσεις εφημερίας χωρίς εκπαιδευτικό.")
    return rows, list(dict.fromkeys(warnings))


def _dates(day: str, anchor: date, end: Optional[date]) -> list[date]:
    weekday = DAY_CODES[day][1]
    first = anchor + timedelta(days=(weekday - anchor.weekday()) % 7)
    if end is None:
        return [first]
    result = []
    while first <= end:
        result.append(first)
        if (end - first).days < 7:
            break
        first += timedelta(days=7)
    return result


def export_calendar(
    data: Any, *, scope: str = "all", target_id: Optional[str] = None,
    anchor_day: Optional[date] = None, date_from: Optional[date] = None,
    date_to: Optional[date] = None, include_duties: bool = False,
    generated_at: Optional[datetime] = None,
) -> CalendarExport:
    scope = str(scope or "all").strip().lower()
    target_id = str(target_id or "").strip() or None
    if scope not in {"all", "teacher", "section"}:
        raise ValueError("scope must be one of: all, teacher, section")
    if scope in {"teacher", "section"} and target_id is None:
        raise ValueError(f"target_id is required for scope '{scope}'")
    if not isinstance(include_duties, bool):
        raise ValueError("include_duties must be a boolean")
    if (date_from is None) != (date_to is None):
        raise ValueError("date_from and date_to must be supplied together")
    if date_from and date_to and date_to < date_from:
        raise ValueError("date_to must be on or after date_from")
    if include_duties and (scope not in {"all", "teacher"} or date_from is None):
        raise ValueError("Duty export requires all/teacher scope and an explicit date range")

    now = generated_at or datetime.now(timezone.utc)
    anchor = date_from or anchor_day or now.astimezone(ATHENS).date()
    bounded = date_to is not None
    school = str(getattr(data, "school_name", "") or "School Schedule AI")
    rows = _lesson_rows(data, scope, target_id)
    collection = data.teachers if scope == "teacher" else data.sections
    target_name = next((item.name for item in collection if item.id == target_id), target_id)
    label = f"{school} — {target_name}" if scope != "all" else school
    if include_duties:
        label += " — Μαθήματα και εφημερίες"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//School Schedule AI//Weekly Timetable//EL",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH", f"X-WR-CALNAME:{escape_text(label)}", "X-WR-TIMEZONE:Europe/Athens"]
    if not bounded:
        lines.extend(athens_timezone_lines())
    stamp, seen, counts = utc_text(now), set(), {"lesson": 0, "duty": 0}

    def append(kind: str, row: dict[str, Any]) -> None:
        if row["day"] not in DAY_CODES:
            return
        for day in _dates(row["day"], anchor, date_to):
            uid = stable_uid(kind, school, row["identity"], day if bounded else None)
            if uid in seen:
                continue
            seen.add(uid)
            start = datetime.combine(day, row["start"]).replace(tzinfo=ATHENS)
            end = datetime.combine(day, row["end"]).replace(tzinfo=ATHENS)
            lines.extend(["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}"])
            if bounded:
                lines.extend([f"DTSTART:{utc_text(start)}", f"DTEND:{utc_text(end)}"])
            else:
                lines.extend([f"DTSTART;TZID=Europe/Athens:{start.strftime('%Y%m%dT%H%M%S')}",
                              f"DTEND;TZID=Europe/Athens:{end.strftime('%Y%m%dT%H%M%S')}",
                              f"RRULE:FREQ=WEEKLY;BYDAY={DAY_CODES[row['day']][0]}"])
            lines.extend([f"CATEGORIES:{kind.upper()}", f"SUMMARY:{escape_text(row['summary'])}"])
            if row["location"]:
                lines.append(f"LOCATION:{escape_text(row['location'])}")
            lines.extend([f"DESCRIPTION:{escape_text(row['description'])}", "END:VEVENT"])
            counts[kind] += 1

    for row in sorted(rows, key=lambda item: str(item["identity"])):
        row["summary"] = f"{row['subject_name']} — {row['section_name']}"
        if scope == "section":
            row["summary"] = f"{row['subject_name']} — {row['teacher_name']}"
            if target_id not in row["section_ids"]:
                row["summary"] += f" · {row['section_name']}"
        elif scope == "all":
            row["summary"] += f" ({row['teacher_name']})"
        description = [f"Καθηγητής: {row['teacher_name']}"]
        description.append(f"Τμήμα: {row['section_name']}")
        row["description"] = "\n".join(description)
        append("lesson", row)
    duty_rows, warnings = _duty_rows(data, target_id if scope == "teacher" else None) if include_duties else ([], [])
    for row in sorted(duty_rows, key=lambda item: str(item["identity"])):
        append("duty", row)
    from src.services.staffing_deficits import staffing_notes
    notes = (staffing_notes(data) if scope != "teacher" else []) + warnings
    if notes:
        lines.append(f"X-WR-CALDESC:{escape_text(chr(10).join(notes))}")
    lines.append("END:VCALENDAR")
    return CalendarExport(serialize(lines), counts["lesson"], counts["duty"], tuple(warnings))


def build_ics_calendar(data: Any, **options: Any) -> tuple[str, int]:
    """Compatibility facade: return (ICS text, event count), duties off by default."""
    result = export_calendar(data, **options)
    return result.text, result.event_count
