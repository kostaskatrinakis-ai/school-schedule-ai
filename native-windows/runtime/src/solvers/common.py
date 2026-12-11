from __future__ import annotations

from collections import defaultdict
from statistics import mean
from typing import Optional

from src.data_models import (
    ConstraintViolation,
    ConstraintScope,
    ConstraintType,
    Day,
    PreferenceProfile,
    ReplanningMetrics,
    ReplanningRequest,
    Room,
    RoomUsageMode,
    RoomConstraint,
    ScheduleEntry,
    ScheduleMetrics,
    ScoreBreakdown,
    SchoolScheduleInput,
    SolveResult,
    TeacherConstraint,
    TimeSlot,
    ValidationSeverity,
    WeeklySchedule,
)
from src.services.preference_scorer import score_schedule_for_preferences
from src.domain.constraints import supported_constraint_types_for_scope
from src.split_language_logic import (
    build_split_groups,
    get_base_section_id,
    get_split_language_code,
    is_shadow_base_two_lang_assignment,
    is_two_lang_subject,
)
from src.teaching_group_logic import (
    build_section_name_by_id,
    build_sections_by_id,
    occupancy_token_for_requirement,
    occupied_section_ids_for_requirement,
    room_compatible_section_ids_for_requirement,
)

SLOT_AVAILABILITY_CONSTRAINT_TYPES = {
    ConstraintType.UNAVAILABLE,
    ConstraintType.MANDATORY_OFF,
    ConstraintType.SPECIFIC_PERIOD_OFF,
    ConstraintType.SUBJECT_UNAVAILABLE,
    ConstraintType.SECTION_UNAVAILABLE,
    ConstraintType.ROOM_UNAVAILABLE,
}


def is_slot_availability_constraint(constraint) -> bool:
    return getattr(constraint, "constraint_type", None) in SLOT_AVAILABILITY_CONSTRAINT_TYPES


def resolve_room_candidates(input_data: SchoolScheduleInput, requirement) -> list[Optional[str]]:
    from src.services.editable_schedule_rules import required_room_id
    rooms = list(input_data.rooms)
    forced = required_room_id(input_data, requirement)
    if forced:
        if requirement.room_id and requirement.room_id != forced:
            return []
        return [forced] if any(room.id == forced and room_candidate_cost(input_data, requirement, room) is not None for room in rooms) else []
    if not rooms:
        return [None]

    ranked_candidates = [
        (room_candidate_cost(input_data, requirement, room), room.id)
        for room in rooms
    ]
    compatible = [(cost, room_id) for cost, room_id in ranked_candidates if cost is not None]
    if compatible:
        compatible.sort(key=lambda item: (int(item[0]), str(item[1])))
        return [room_id for _cost, room_id in compatible]
    return []


def room_candidate_cost(input_data: SchoolScheduleInput, requirement, room: Room) -> Optional[int]:
    subject = next((subject for subject in input_data.subjects if subject.id == requirement.subject_id), None)
    requires_lab = bool(subject and subject.is_lab and input_data.solver_rules.enforce_lab_compatibility)
    room_type_value = room.room_type.value if hasattr(room.room_type, "value") else str(room.room_type)
    if requires_lab and not (room.is_lab or room_type_value == "lab"):
        return None

    sections_by_id = build_sections_by_id(input_data.sections)
    section_name_by_id = build_section_name_by_id(input_data.sections)
    compatible_section_ids = set(
        room_compatible_section_ids_for_requirement(
            requirement,
            sections_by_id,
            section_name_by_id=section_name_by_id,
        )
    )
    assigned_section_id = str(getattr(room, "assigned_section_id", "") or "").strip()
    if assigned_section_id and assigned_section_id not in compatible_section_ids:
        return None

    supported_subject_ids = list(getattr(room, "supported_subject_ids", []) or [])
    if supported_subject_ids and requirement.subject_id not in supported_subject_ids:
        return None

    usage_mode = getattr(getattr(room, "usage_mode", None), "value", getattr(room, "usage_mode", RoomUsageMode.GENERAL.value))
    if usage_mode == RoomUsageMode.MIXED.value and assigned_section_id:
        return 0
    if usage_mode == RoomUsageMode.SUBJECT_SPECIFIC.value:
        return 1
    if usage_mode == RoomUsageMode.SECTION_HOME.value and assigned_section_id:
        return 2
    if assigned_section_id and supported_subject_ids:
        return 0
    if supported_subject_ids:
        return 1
    if assigned_section_id:
        return 2
    return 3


def blocked_slots_for_constraint(input_data: SchoolScheduleInput, constraint) -> set[tuple[int, int]]:
    scope = getattr(constraint, "scope", None)
    if getattr(constraint, "constraint_type", None) not in supported_constraint_types_for_scope(scope):
        return set()

    days_index_by_value = {
        (day.value if isinstance(day, Day) else str(day)): index
        for index, day in enumerate(input_data.schedule_frame.days)
    }

    if getattr(constraint, "day", None):
        key = constraint.day.value if isinstance(constraint.day, Day) else str(constraint.day)
        day_indexes = [days_index_by_value.get(key)]
    else:
        day_indexes = list(range(len(input_data.schedule_frame.days)))
    day_indexes = [index for index in day_indexes if index is not None]
    if not day_indexes:
        return set()

    periods_raw: list[int] = []
    if getattr(constraint, "periods", None):
        periods_raw.extend(getattr(constraint, "periods"))
    if getattr(constraint, "period", None) is not None:
        periods_raw.append(getattr(constraint, "period"))
    if periods_raw:
        normalized = []
        for period in periods_raw:
            try:
                value = int(period)
            except Exception:
                continue
            if 1 <= value <= input_data.schedule_frame.periods_per_day:
                normalized.append(value - 1)
        period_indexes = sorted(set(normalized))
    else:
        period_indexes = list(range(input_data.schedule_frame.periods_per_day))
    return {(day_idx, period_idx) for day_idx in day_indexes for period_idx in period_indexes}


def room_unavailable_slots(input_data: SchoolScheduleInput) -> dict[str, set[tuple[int, int]]]:
    days_index_by_value = {
        (day.value if isinstance(day, Day) else str(day)): index
        for index, day in enumerate(input_data.schedule_frame.days)
    }
    result: dict[str, set[tuple[int, int]]] = defaultdict(set)
    for room in input_data.rooms:
        if not room.availability_enabled:
            continue
        for slot in room.unavailable_slots:
            day_idx = days_index_by_value.get(slot.day.value if isinstance(slot.day, Day) else str(slot.day))
            if day_idx is not None:
                result[room.id].add((day_idx, int(slot.period) - 1))
    return result


def assignment_shadow_ids(input_data: SchoolScheduleInput) -> set[str]:
    section_name_by_id = {str(section.id): str(section.name) for section in input_data.sections}
    return {
        requirement.id
        for requirement in input_data.teaching_requirements
        if is_shadow_base_two_lang_assignment(
            requirement,
            input_data.teaching_requirements,
            section_name_by_id=section_name_by_id,
        )
    }


def requirement_section_groups(input_data: SchoolScheduleInput) -> tuple[dict[str, str], dict[str, Optional[str]], dict[str, dict[str, list[str]]]]:
    section_name_by_id = {str(section.id): str(section.name) for section in input_data.sections}
    base_by_requirement: dict[str, str] = {}
    split_by_requirement: dict[str, Optional[str]] = {}
    groups: dict[str, dict[str, list[str]]] = {}
    for requirement in input_data.teaching_requirements:
        section_id = str(requirement.section_id)
        section_name = section_name_by_id.get(section_id, "")
        base_section_id = get_base_section_id(section_id, section_name)
        split_lang = get_split_language_code(section_id, section_name)
        base_by_requirement[requirement.id] = base_section_id
        split_by_requirement[requirement.id] = split_lang
        if split_lang is not None and is_two_lang_subject(requirement.subject_id):
            group_key = f"SPLIT_{split_lang}"
        else:
            group_key = "__BASE_ACTIVE__"
        groups.setdefault(base_section_id, {}).setdefault(group_key, []).append(requirement.id)
    return base_by_requirement, split_by_requirement, groups


def compute_schedule_metrics(input_data: SchoolScheduleInput, schedule: WeeklySchedule, unscheduled_ids: list[str]) -> tuple[ScheduleMetrics, ScoreBreakdown]:
    teacher_slots: dict[tuple[str, str, int], list[ScheduleEntry]] = defaultdict(list)
    section_slots: dict[tuple[str, str, int], list[ScheduleEntry]] = defaultdict(list)
    room_slots: dict[tuple[str, str, int], list[ScheduleEntry]] = defaultdict(list)
    teacher_daily_loads: dict[tuple[str, str], int] = defaultdict(int)
    section_daily_loads: dict[tuple[str, str], int] = defaultdict(int)
    teacher_periods_by_day: dict[tuple[str, str], list[int]] = defaultdict(list)
    section_periods_by_day: dict[tuple[str, str], list[int]] = defaultdict(list)
    requirements_by_id = {requirement.id: requirement for requirement in input_data.teaching_requirements}
    sections_by_id = build_sections_by_id(input_data.sections)
    section_name_by_id = build_section_name_by_id(input_data.sections)

    entries = schedule.entries()
    for entry in entries:
        day_value = entry.slot.day.value if isinstance(entry.slot.day, Day) else str(entry.slot.day)
        period = int(entry.slot.period)
        teacher_slots[(entry.teacher_id, day_value, period)].append(entry)
        if entry.co_teacher_id:
            teacher_slots[(entry.co_teacher_id, day_value, period)].append(entry)
        if entry.room_id:
            room_slots[(entry.room_id, day_value, period)].append(entry)

        teacher_daily_loads[(entry.teacher_id, day_value)] += 1
        teacher_periods_by_day[(entry.teacher_id, day_value)].append(period)
        if entry.co_teacher_id:
            teacher_daily_loads[(entry.co_teacher_id, day_value)] += 1
            teacher_periods_by_day[(entry.co_teacher_id, day_value)].append(period)

        requirement = requirements_by_id.get(entry.assignment_id)
        if requirement is None:
            continue
        occupied_section_ids = occupied_section_ids_for_requirement(
            requirement,
            sections_by_id,
            section_name_by_id=section_name_by_id,
        )
        for occupied_section_id in occupied_section_ids:
            section_slots[(occupied_section_id, day_value, period)].append(entry)

    teacher_conflicts = sum(max(0, len(bucket) - 1) for bucket in teacher_slots.values())
    section_conflicts = 0
    for (occupied_section_id, day_value, period), bucket in section_slots.items():
        token_to_raw_sections: dict[str, list[str]] = defaultdict(list)
        for entry in bucket:
            requirement = requirements_by_id.get(entry.assignment_id)
            if requirement is None:
                continue
            token = occupancy_token_for_requirement(
                requirement,
                sections_by_id,
                section_name_by_id=section_name_by_id,
            )
            token_to_raw_sections[token].append(str(requirement.section_id))
        distinct_tokens = set(token_to_raw_sections.keys())
        section_conflicts += max(0, len(distinct_tokens) - 1)
        for raw_section_ids in token_to_raw_sections.values():
            section_conflicts += max(0, len(raw_section_ids) - len(set(raw_section_ids)))
        if distinct_tokens:
            section_daily_loads[(occupied_section_id, day_value)] += 1
            section_periods_by_day[(occupied_section_id, day_value)].append(period)
    room_conflicts = sum(max(0, len(bucket) - 1) for bucket in room_slots.values())
    effective_teacher_conflicts = teacher_conflicts if input_data.solver_rules.enforce_teacher_conflicts else 0
    effective_section_conflicts = section_conflicts if input_data.solver_rules.enforce_section_conflicts else 0
    effective_room_conflicts = room_conflicts if input_data.solver_rules.enforce_room_conflicts else 0

    def gap_penalty(periods_by_day: dict[tuple[str, str], list[int]]) -> int:
        total = 0
        for periods in periods_by_day.values():
            if len(periods) < 2:
                continue
            ordered = sorted(set(periods))
            for index in range(1, len(ordered)):
                total += max(0, ordered[index] - ordered[index - 1] - 1)
        return total

    teacher_gap_penalty = gap_penalty(teacher_periods_by_day)
    section_gap_penalty = gap_penalty(section_periods_by_day)

    def load_variation(loads: dict[tuple[str, str], int], entity_ids, unavailable=None) -> float:
        grouped: dict[str, list[int]] = defaultdict(list)
        for entity_id in entity_ids:
            for day in input_data.schedule_frame.days:
                if unavailable and day.value in unavailable.get(entity_id,set()):
                    continue
                grouped[entity_id].append(loads.get((entity_id,day.value),0))
        if not grouped:
            return 0.0
        deviations = []
        for values in grouped.values():
            avg = mean(values)
            deviations.append(sum(abs(value - avg) for value in values) / max(1, len(values)))
        return round(sum(deviations) / max(1, len(deviations)), 4)

    unavailable=defaultdict(set)
    for constraint in input_data.constraints:
        if constraint.is_hard and getattr(constraint, "teacher_id", None):
            if constraint.constraint_type.value=="teacher_day_off" and constraint.day:
                unavailable[constraint.teacher_id].add(constraint.day.value)
            elif is_slot_availability_constraint(constraint):
                blocked=blocked_slots_for_constraint(input_data,constraint)
                for i,day in enumerate(input_data.schedule_frame.days):
                    if all((i,p) in blocked for p in range(input_data.schedule_frame.periods_per_day)):
                        unavailable[constraint.teacher_id].add(day.value)
    fairness_penalty = int(round(load_variation(teacher_daily_loads,[t.id for t in input_data.teachers],unavailable) * 10))
    load_balance_penalty = int(round(load_variation(section_daily_loads,{sid for sid,_ in section_daily_loads}) * 10))

    first_last_period_penalty = 0
    for entry in entries:
        if entry.slot.period in {1, input_data.schedule_frame.periods_per_day}:
            first_last_period_penalty += 1

    breakdown = ScoreBreakdown(
        hard_score=-(
            effective_teacher_conflicts
            + effective_section_conflicts
            + effective_room_conflicts
            + (len(unscheduled_ids) if input_data.solver_rules.enforce_assignment_coverage else 0)
        ) * 1000,
        soft_score=-(teacher_gap_penalty + section_gap_penalty + load_balance_penalty + fairness_penalty + first_last_period_penalty),
        teacher_gap_penalty=teacher_gap_penalty,
        section_gap_penalty=section_gap_penalty,
        load_balance_penalty=load_balance_penalty,
        fairness_penalty=fairness_penalty,
        room_penalty=effective_room_conflicts,
        first_last_period_penalty=first_last_period_penalty,
    )

    total_requirements = len(input_data.teaching_requirements)
    scheduled_requirements = 0
    entries_by_assignment = schedule.entries_by_assignment()
    shadow_ids = assignment_shadow_ids(input_data)
    for requirement in input_data.teaching_requirements:
        if requirement.id in shadow_ids or len(entries_by_assignment.get(requirement.id, [])) >= int(requirement.hours_per_week):
            scheduled_requirements += 1

    metrics = ScheduleMetrics(
        total_requirements=total_requirements,
        scheduled_requirements=scheduled_requirements,
        unscheduled_requirements=max(total_requirements - scheduled_requirements, len(unscheduled_ids)),
        teacher_conflicts=teacher_conflicts,
        section_conflicts=section_conflicts,
        room_conflicts=room_conflicts,
        fairness_score=round(1.0 / (1.0 + fairness_penalty), 4),
        gap_score=round(1.0 / (1.0 + teacher_gap_penalty + section_gap_penalty), 4),
        load_balance_score=round(1.0 / (1.0 + load_balance_penalty), 4),
    )
    return metrics, breakdown


def compute_replanning_metrics(base_schedule: WeeklySchedule, repaired_schedule: WeeklySchedule) -> ReplanningMetrics:
    base_entries = {
        (entry.assignment_id, entry.slot.day.value, entry.slot.period, entry.room_id)
        for entry in base_schedule.entries()
    }
    repaired_entries = {
        (entry.assignment_id, entry.slot.day.value, entry.slot.period, entry.room_id)
        for entry in repaired_schedule.entries()
    }
    preserved = len(base_entries.intersection(repaired_entries))
    changed = len(repaired_entries.symmetric_difference(base_entries))
    cancelled = len(base_entries - repaired_entries)
    added = len(repaired_entries - base_entries)
    return ReplanningMetrics(
        preserved_entries=preserved,
        changed_entries=changed,
        cancelled_entries=cancelled,
        added_entries=added,
        teacher_disruption_score=round(changed / max(1, len(base_entries)), 4),
        section_disruption_score=round((added + cancelled) / max(1, len(base_entries)), 4),
    )


def build_solve_result(
    input_data: SchoolScheduleInput,
    schedule: WeeklySchedule,
    diagnostics: list[str],
    status: str,
    feasible: bool,
    candidate_id: str,
    preference_profile: PreferenceProfile | None = None,
    replanning_request: ReplanningRequest | None = None,
) -> SolveResult:
    from src.services.editable_schedule_rules import extended_schedule_errors
    rule_errors = extended_schedule_errors(input_data,schedule) if feasible else []
    if rule_errors:
        feasible = False
        status = "INVALID_CANDIDATE"
        diagnostics = list(diagnostics) + rule_errors
    entries_by_assignment = schedule.entries_by_assignment()
    shadow_ids = assignment_shadow_ids(input_data)
    unscheduled_ids = [
        requirement.id
        for requirement in input_data.teaching_requirements
        if requirement.id not in shadow_ids and len(entries_by_assignment.get(requirement.id, [])) < int(requirement.hours_per_week)
    ]
    metrics, breakdown = compute_schedule_metrics(input_data, schedule, unscheduled_ids)
    diagnostics = list(diagnostics)
    preference_score = score_schedule_for_preferences(metrics, breakdown, preference_profile)
    diagnostics.append(f"Preference fit score: {preference_score:.4f}")
    coverage_enforced = bool(input_data.solver_rules.enforce_assignment_coverage)
    effective_teacher_conflicts = metrics.teacher_conflicts if input_data.solver_rules.enforce_teacher_conflicts else 0
    effective_section_conflicts = metrics.section_conflicts if input_data.solver_rules.enforce_section_conflicts else 0
    effective_room_conflicts = metrics.room_conflicts if input_data.solver_rules.enforce_room_conflicts else 0
    final_feasible = bool(
        feasible
        and (not coverage_enforced or not unscheduled_ids)
        and effective_teacher_conflicts == 0
        and effective_section_conflicts == 0
        and effective_room_conflicts == 0
    )
    replanning_metrics = None
    final_status = status
    if feasible and not final_feasible:
        diagnostics.append("Solver returned a candidate, but the final contract marks it as non-feasible due to remaining unscheduled items or conflicts.")
        final_status = "PARTIAL"
    elif feasible and unscheduled_ids and not coverage_enforced:
        diagnostics.append(
            "Assignment coverage is configured as a soft rule, so the result remains feasible despite unscheduled requirements."
        )
    violations: list[ConstraintViolation] = []
    for requirement_id in unscheduled_ids:
        violations.append(
            ConstraintViolation(
                related_entity_ids=[requirement_id],
                message=(
                    f"Η απαίτηση '{requirement_id}' δεν καλύφθηκε πλήρως."
                    if coverage_enforced
                    else f"Η απαίτηση '{requirement_id}' έμεινε ακάλυπτη αλλά η κάλυψη ωρών είναι soft rule."
                ),
                severity=ValidationSeverity.ERROR if coverage_enforced else ValidationSeverity.WARNING,
            )
        )
    if effective_teacher_conflicts:
        violations.append(
            ConstraintViolation(
                constraint_type=ConstraintType.UNAVAILABLE,
                scope=ConstraintScope.TEACHER,
                related_entity_ids=[],
                message=f"Εντοπίστηκαν {metrics.teacher_conflicts} teacher conflicts στο παραγόμενο πρόγραμμα.",
            )
        )
    if effective_section_conflicts:
        violations.append(
            ConstraintViolation(
                scope=ConstraintScope.SECTION,
                related_entity_ids=[],
                message=f"Εντοπίστηκαν {metrics.section_conflicts} section conflicts στο παραγόμενο πρόγραμμα.",
            )
        )
    if effective_room_conflicts:
        violations.append(
            ConstraintViolation(
                scope=ConstraintScope.ROOM,
                related_entity_ids=[],
                message=f"Εντοπίστηκαν {metrics.room_conflicts} room conflicts στο παραγόμενο πρόγραμμα.",
            )
        )
    result = SolveResult(
        status=final_status,
        feasible=final_feasible,
        schedule=schedule,
        unscheduled_requirement_ids=unscheduled_ids,
        violations=violations,
        diagnostics=diagnostics,
        metrics=metrics,
        score_breakdown=breakdown,
        replanning_metrics=replanning_metrics,
        candidate_id=candidate_id,
    )
    if replanning_request is not None:
        replanning_metrics = compute_replanning_metrics(replanning_request.base_schedule, schedule)
        result.replanning_metrics = replanning_metrics
        result.diagnostics.append(
            "Replanning disruption: "
            f"{replanning_metrics.model_dump(mode='json')}"
        )
    result.sync_legacy_from_core()
    for requirement in input_data.teaching_requirements:
        result.assignment_slots.setdefault(requirement.id, [])
    return result
