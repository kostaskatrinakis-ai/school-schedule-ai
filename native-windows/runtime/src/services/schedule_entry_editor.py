from __future__ import annotations

from typing import Optional

from src.data_models import Day, ScheduleEntry, SchoolScheduleInput, ScheduledAssignment, TimeSlot, WeeklySchedule
from src.teaching_group_logic import build_section_name_by_id, build_sections_by_id, visible_section_ids_for_assignment


def _section_maps(input_data: SchoolScheduleInput) -> tuple[dict[str, object], dict[str, str]]:
    return build_sections_by_id(input_data.sections), build_section_name_by_id(input_data.sections)


def map_assignment_sections_for_view(
    input_data: SchoolScheduleInput,
    section_id: str,
    visible_section_ids: set[str],
) -> list[str]:
    sections_by_id, section_name_by_id = _section_maps(input_data)
    return visible_section_ids_for_assignment(
        section_id,
        sections_by_id,
        visible_section_ids,
        section_name_by_id=section_name_by_id,
    )


def map_assignment_section_for_view(
    input_data: SchoolScheduleInput,
    section_id: str,
    visible_section_ids: set[str],
) -> Optional[str]:
    mapped_ids = map_assignment_sections_for_view(input_data, section_id, visible_section_ids)
    return mapped_ids[0] if mapped_ids else None


def _entry_day_key(entry: Optional[ScheduleEntry]) -> Optional[str]:
    if entry is None or getattr(entry, "slot", None) is None:
        return None
    day = entry.slot.day
    return day.value if hasattr(day, "value") else str(day)


def _entry_period(entry: Optional[ScheduleEntry]) -> Optional[int]:
    if entry is None or getattr(entry, "slot", None) is None:
        return None
    try:
        return int(entry.slot.period)
    except Exception:
        return None


def _make_entry(
    assignment,
    day_key: Optional[str],
    period: Optional[int],
    existing_entry: Optional[ScheduleEntry] = None,
) -> Optional[ScheduleEntry]:
    if not day_key or period is None:
        return None
    try:
        period_value = int(period)
        day_value = day_key if isinstance(day_key, Day) else Day(str(day_key))
    except Exception:
        return None

    return ScheduleEntry(
        assignment_id=assignment.id,
        teacher_id=assignment.teacher_id,
        subject_id=assignment.subject_id,
        section_id=assignment.section_id,
        slot=TimeSlot(day=day_value, period=period_value),
        room_id=(existing_entry.room_id if existing_entry and existing_entry.room_id else assignment.room_id),
        co_teacher_id=assignment.co_teacher_id or (existing_entry.co_teacher_id if existing_entry else None),
    )


def _remove_matching_slot(entries: list[ScheduleEntry], day_key: str, period: int, keep_index: Optional[int] = None) -> None:
    kept: list[ScheduleEntry] = []
    for idx, entry in enumerate(entries):
        if keep_index is not None and idx == keep_index:
            kept.append(entry)
            continue
        if _entry_day_key(entry) == day_key and _entry_period(entry) == period:
            continue
        kept.append(entry)
    entries[:] = kept


def apply_manual_schedule_move(
    input_data: SchoolScheduleInput,
    assignment_id: str,
    entry_idx: int,
    day_key: Optional[str],
    period: Optional[int],
    scope: str,
    visible_section_ids: set[str],
    actual_participants: bool = False,
    core_is_authoritative: bool = False,
) -> bool:
    if not core_is_authoritative:
        input_data.sync_core_from_legacy()
    assignment_map = {assignment.id: assignment for assignment in input_data.teaching_requirements}
    target_assignment = assignment_map.get(assignment_id)
    if target_assignment is None:
        return False

    try:
        entry_idx = int(entry_idx)
    except Exception:
        return False
    if entry_idx < 0:
        return False

    period_value: Optional[int] = None
    if period is not None:
        try:
            period_value = int(period)
        except Exception:
            period_value = None

    entries_by_assignment = {
        assignment.id: list(input_data.base_schedule.entries_for_assignment(assignment.id))
        for assignment in input_data.teaching_requirements
    }
    target_entries = entries_by_assignment.setdefault(target_assignment.id, [])
    src_entry = target_entries[entry_idx] if 0 <= entry_idx < len(target_entries) else None
    src_day = _entry_day_key(src_entry)
    src_period = _entry_period(src_entry)

    occupied_assignment = None
    occupied_entry_idx = None
    normalized_scope = str(scope or "section").strip().lower()

    if day_key and period_value:

        def is_primary_conflict(other_assignment, other_entry) -> bool:
            if normalized_scope == "teacher":
                if actual_participants:
                    target_teachers = {target_assignment.teacher_id, src_entry.co_teacher_id if src_entry else None} - {None}
                    other_teachers = {other_assignment.teacher_id, other_entry.co_teacher_id} - {None}
                    return bool(target_teachers & other_teachers)
                return bool({other_assignment.teacher_id, other_assignment.co_teacher_id}-{None} & ({target_assignment.teacher_id, target_assignment.co_teacher_id}-{None}))
            target_mapped = set(
                map_assignment_sections_for_view(
                    input_data,
                    target_assignment.section_id,
                    visible_section_ids,
                )
            )
            other_mapped = set(
                map_assignment_sections_for_view(
                    input_data,
                    other_assignment.section_id,
                    visible_section_ids,
                )
            )
            return bool(target_mapped.intersection(other_mapped))

        def has_raw_or_visible_overlap(lhs_assignment, rhs_assignment) -> bool:
            if lhs_assignment.section_id == rhs_assignment.section_id:
                return True
            lhs_visible = set(
                map_assignment_sections_for_view(
                    input_data,
                    lhs_assignment.section_id,
                    visible_section_ids,
                )
            )
            rhs_visible = set(
                map_assignment_sections_for_view(
                    input_data,
                    rhs_assignment.section_id,
                    visible_section_ids,
                )
            )
            return bool(lhs_visible.intersection(rhs_visible))

        for other_assignment in input_data.teaching_requirements:
            if other_assignment.id == target_assignment.id:
                continue
            other_entries = entries_by_assignment.setdefault(other_assignment.id, [])
            for idx, other_entry in enumerate(other_entries):
                if _entry_day_key(other_entry) == day_key and _entry_period(other_entry) == period_value and is_primary_conflict(other_assignment, other_entry):
                    occupied_assignment = other_assignment
                    occupied_entry_idx = idx
                    break
            if occupied_assignment is not None:
                break

    if occupied_assignment is not None and occupied_entry_idx is not None:
        occupied_entries = entries_by_assignment.setdefault(occupied_assignment.id, [])
        previous_entry = occupied_entries[occupied_entry_idx]
        swapped_entry = _make_entry(occupied_assignment, src_day, src_period, existing_entry=previous_entry)
        if swapped_entry is not None:
            occupied_entries[occupied_entry_idx] = swapped_entry

    # Preserve every other lesson. A conflict is validated transactionally by
    # the save path, or repaired by the preview solver; never silently delete it.

    if day_key and period_value:
        new_entry = _make_entry(target_assignment, day_key, period_value, existing_entry=src_entry)
        if new_entry is None:
            return False
        if 0 <= entry_idx < len(target_entries):
            target_entries[entry_idx] = new_entry
        else:
            target_entries.append(new_entry)
    elif 0 <= entry_idx < len(target_entries):
        del target_entries[entry_idx]
    else:
        return False

    input_data.base_schedule = WeeklySchedule(
        scheduled_assignments=[
            ScheduledAssignment(
                requirement_id=assignment.id,
                entries=list(entries_by_assignment.get(assignment.id, [])),
            )
            for assignment in input_data.teaching_requirements
        ]
    )
    input_data.sync_legacy_from_core()
    return True
