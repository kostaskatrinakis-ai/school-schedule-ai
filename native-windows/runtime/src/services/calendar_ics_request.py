"""Validate an ICS request against the selected saved regular timetable."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from src.services.calendar_ics import CalendarExport, export_calendar


def _civil_date(value: Any, key: str) -> date | None:
    if value is None:
        return None
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        raise ValueError(f"{key} must be a YYYY-MM-DD civil date")
    return date.fromisoformat(value)


def _schedule_signature(payload: Any) -> tuple:
    # Native WeeklySchedule contains compact slots; Python also carries owners.
    if not isinstance(payload, dict) or not isinstance(payload.get("scheduled_assignments"), list):
        raise ValueError("expected_schedule must contain scheduled_assignments")
    assignments = []
    for row in payload["scheduled_assignments"]:
        if not isinstance(row, dict) or not isinstance(row.get("requirement_id"), str) or not isinstance(row.get("entries"), list):
            raise ValueError("Invalid selected schedule assignment")
        slots = []
        for entry in row["entries"]:
            slot = entry.get("slot") if isinstance(entry, dict) else None
            if not isinstance(slot, dict) or not isinstance(slot.get("day"), str) or type(slot.get("period")) is not int:
                raise ValueError("Invalid selected schedule slot")
            slots.append((slot["day"], slot["period"], entry.get("room_id") or "", entry.get("co_teacher_id") or ""))
        assignments.append((row["requirement_id"], tuple(sorted(slots))))
    return tuple(sorted(assignments))


def _requirement_signature(rows: list[dict[str, Any]]) -> tuple:
    return tuple(sorted((row["id"], row["teacher_id"], row["subject_id"], row["section_id"],
                         row.get("co_teacher_id") or "", row.get("room_id") or "") for row in rows))


def prepare_calendar_export(data: Any, payload: dict[str, Any]) -> CalendarExport:
    # An export never substitutes a Live emergency plan for the saved weekly view.
    if payload.get("schedule_kind", "base") != "base":
        raise ValueError("ICS export supports the saved regular timetable")
    expected = payload.get("expected_schedule")
    if expected is not None and _schedule_signature(expected) != _schedule_signature(data.base_schedule.model_dump(mode="json")):
        raise ValueError("Το επιλεγμένο πρόγραμμα άλλαξε. Ανανεώστε την προβολή πριν από την εξαγωγή.")
    requirements = payload.get("expected_teaching_requirements")
    if requirements is not None and _requirement_signature(requirements) != _requirement_signature([
            row.model_dump(mode="json") for row in data.teaching_requirements]):
        raise ValueError("Οι αναθέσεις διδασκαλίας άλλαξαν. Ανανεώστε την προβολή πριν από την εξαγωγή.")
    include = payload.get("include_duties", False)
    if not isinstance(include, bool):
        raise ValueError("include_duties must be a boolean")
    scope = str(payload.get("scope") or "all").strip().lower()
    target = str(payload.get("target_id") or "").strip() or None
    if include and scope == "teacher" and not any(teacher.id == target for teacher in data.teachers):
        raise ValueError("Δεν βρέθηκε ο επιλεγμένος εκπαιδευτικός.")
    return export_calendar(data, scope=scope, target_id=target,
                           date_from=_civil_date(payload.get("date_from"), "date_from"),
                           date_to=_civil_date(payload.get("date_to"), "date_to"),
                           include_duties=include)
