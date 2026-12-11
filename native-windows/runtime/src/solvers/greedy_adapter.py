from __future__ import annotations

from collections import defaultdict
import time
from typing import Optional

from src.data_models import PreferenceProfile, ReplanningRequest, ScheduleEntry, SchoolScheduleInput, SolveResult, TimeSlot, WeeklySchedule, ScheduledAssignment
from src.services.planning_lesson_builder import build_planning_lessons
from src.solvers.common import (
    assignment_shadow_ids,
    blocked_slots_for_constraint,
    build_solve_result,
    is_slot_availability_constraint,
    room_candidate_cost,
    resolve_room_candidates,
    room_unavailable_slots,
)
from src.teaching_group_logic import (
    build_section_name_by_id,
    build_sections_by_id,
    occupancy_token_for_requirement,
    occupied_section_ids_for_requirement,
    parallel_group_key_for_requirement,
)


class GreedySolverAdapter:
    name = "greedy"

    def solve(
        self,
        payload: SchoolScheduleInput,
        replanning_request: Optional[ReplanningRequest] = None,
        preference_profile: Optional[PreferenceProfile] = None,
        max_time_seconds: float = 20.0,
        random_seed: Optional[int] = None,
    ) -> SolveResult:
        del random_seed
        deadline = time.monotonic() + max(0.0, float(max_time_seconds))
        from src.services.editable_schedule_rules import active_input, rule_input_errors
        payload = active_input(payload)
        payload.sync_core_from_legacy()
        new_rule_errors = rule_input_errors(payload)
        if new_rule_errors:
            return SolveResult(status="INVALID_INPUT", feasible=False, diagnostics=[e["message"] for e in new_rule_errors], candidate_id=self.name)
        lessons = build_planning_lessons(payload)
        requirement_by_id = {requirement.id: requirement for requirement in payload.teaching_requirements}
        sections_by_id = build_sections_by_id(payload.sections)
        section_name_by_id = build_section_name_by_id(payload.sections)
        occupied_section_ids_by_requirement = {
            requirement.id: occupied_section_ids_for_requirement(
                requirement,
                sections_by_id,
                section_name_by_id=section_name_by_id,
            )
            for requirement in payload.teaching_requirements
        }
        occupancy_token_by_requirement = {
            requirement.id: occupancy_token_for_requirement(
                requirement,
                sections_by_id,
                section_name_by_id=section_name_by_id,
            )
            for requirement in payload.teaching_requirements
        }
        parallel_group_by_requirement = {
            requirement.id: parallel_group_key_for_requirement(
                requirement,
                sections_by_id,
                section_name_by_id=section_name_by_id,
            )
            for requirement in payload.teaching_requirements
        }
        shadow_ids = assignment_shadow_ids(payload)
        room_blockers = room_unavailable_slots(payload)
        rooms_by_id = {room.id: room for room in payload.rooms}
        diagnostics: list[str] = []
        day_values = [day.value for day in payload.schedule_frame.days]
        period_values = list(range(1, int(payload.schedule_frame.periods_per_day) + 1))

        locked_entries = {}
        locked_counts = defaultdict(int)
        if replanning_request is not None:
            for entry in replanning_request.locked_entries:
                locked_entries[(entry.assignment_id, entry.slot.day.value, entry.slot.period)] = entry
            affected_day_value = (
                replanning_request.affected_day.value
                if hasattr(replanning_request.affected_day, "value")
                else str(replanning_request.affected_day)
            )
            try:
                affected_day_idx = day_values.index(affected_day_value)
            except ValueError:
                affected_day_idx = None
            if affected_day_idx is not None:
                for room_id in replanning_request.unavailable_room_ids:
                    for period_idx in range(len(period_values)):
                        room_blockers[room_id].add((affected_day_idx, period_idx))

        teacher_busy: set[tuple[str, str, int]] = set()
        raw_section_busy: set[tuple[str, str, int]] = set()
        occupied_section_busy_tokens: dict[tuple[str, str, int], set[str]] = defaultdict(set)
        room_busy: set[tuple[str, str, int]] = set()
        schedule_entries_by_assignment: dict[str, list[ScheduleEntry]] = defaultdict(list)
        consumed_locked_counts = defaultdict(int)
        blocked_by_teacher = defaultdict(set)
        blocked_by_subject = defaultdict(set)
        blocked_by_section = defaultdict(set)
        blocked_by_room = defaultdict(set)
        soft_by_teacher = defaultdict(lambda: defaultdict(int))
        soft_by_subject = defaultdict(lambda: defaultdict(int))
        soft_by_section = defaultdict(lambda: defaultdict(int))
        soft_by_room = defaultdict(lambda: defaultdict(int))
        for constraint in payload.constraints:
            if not is_slot_availability_constraint(constraint):
                continue
            blocked_slots = blocked_slots_for_constraint(payload, constraint)
            scope_value = getattr(getattr(constraint, "scope", None), "value", getattr(constraint, "scope", None))
            target_id = (
                getattr(constraint, "teacher_id", None)
                or getattr(constraint, "subject_id", None)
                or getattr(constraint, "section_id", None)
                or getattr(constraint, "room_id", None)
            )
            if not target_id or not blocked_slots:
                continue
            if bool(getattr(constraint, "is_hard", True)):
                if scope_value == "teacher":
                    blocked_by_teacher[target_id].update(blocked_slots)
                elif scope_value == "subject":
                    blocked_by_subject[target_id].update(blocked_slots)
                elif scope_value == "section":
                    blocked_by_section[target_id].update(blocked_slots)
                elif scope_value == "room":
                    blocked_by_room[target_id].update(blocked_slots)
            else:
                weight = int(getattr(constraint, "weight", 10) or 10)
                if scope_value == "teacher":
                    target_map = soft_by_teacher[target_id]
                elif scope_value == "subject":
                    target_map = soft_by_subject[target_id]
                elif scope_value == "section":
                    target_map = soft_by_section[target_id]
                elif scope_value == "room":
                    target_map = soft_by_room[target_id]
                else:
                    continue
                for slot in blocked_slots:
                    target_map[slot] += weight

        for entry in locked_entries.values():
            day_value = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
            schedule_entries_by_assignment[entry.assignment_id].append(entry)
            locked_counts[entry.assignment_id] += 1
            teacher_busy.add((entry.teacher_id, day_value, int(entry.slot.period)))
            if entry.co_teacher_id:
                teacher_busy.add((entry.co_teacher_id, day_value, int(entry.slot.period)))
            requirement = requirement_by_id.get(entry.assignment_id)
            raw_section_id = str(requirement.section_id if requirement is not None else entry.section_id)
            raw_section_busy.add((raw_section_id, day_value, int(entry.slot.period)))
            if requirement is not None:
                token = occupancy_token_by_requirement.get(requirement.id, f"SECTION::{raw_section_id}")
                for occupied_section_id in occupied_section_ids_by_requirement.get(requirement.id, []):
                    occupied_section_busy_tokens[(occupied_section_id, day_value, int(entry.slot.period))].add(token)
            if entry.room_id:
                room_busy.add((entry.room_id, day_value, int(entry.slot.period)))

        parallel_slot_targets: dict[str, list[tuple[int, int]]] = defaultdict(list)
        parallel_slots_by_section: dict[str, dict[str, list[tuple[int, int]]]] = defaultdict(lambda: defaultdict(list))

        break_rules = [c for c in payload.constraints if c.constraint_type.value == 'teacher_break_after_consecutive']
        def break_cost(requirement, day_idx, period_idx):
            from src.services.teacher_break_rule import break_violation_periods
            day = day_values[day_idx]
            cost = 0
            for rule in break_rules:
                if rule.teacher_id not in {requirement.teacher_id, requirement.co_teacher_id} or (rule.day and rule.day.value != day):
                    continue
                occupied = {p for tid, d, p in teacher_busy if tid == rule.teacher_id and d == day}
                after = len(break_violation_periods(occupied | {period_idx + 1}, rule.min_consecutive_periods, len(period_values)))
                if rule.is_hard and after:
                    return None
                before = len(break_violation_periods(occupied, rule.min_consecutive_periods, len(period_values)))
                cost += rule.weight * (after - before)
            return cost

        def can_place(requirement, day_idx: int, period_idx: int, room_id: Optional[str]) -> bool:
            if break_cost(requirement, day_idx, period_idx) is None:
                return False
            day_value = day_values[day_idx]
            period = period_idx + 1
            teacher_key = (requirement.teacher_id, day_value, period)
            raw_section_key = (str(requirement.section_id), day_value, period)
            room_key = (room_id, day_value, period)
            occupied_section_ids = occupied_section_ids_by_requirement.get(requirement.id, [])
            occupied_tokens = {
                token
                for occupied_section_id in occupied_section_ids
                for token in occupied_section_busy_tokens.get((occupied_section_id, day_value, period), set())
            }
            constrained_section_ids = {str(requirement.section_id)}
            constrained_section_ids.update(occupied_section_ids)

            if payload.solver_rules.enforce_teacher_conflicts and teacher_key in teacher_busy:
                return False
            if requirement.co_teacher_id and payload.solver_rules.enforce_teacher_conflicts:
                if (requirement.co_teacher_id, day_value, period) in teacher_busy:
                    return False
            if raw_section_key in raw_section_busy:
                return False
            if payload.solver_rules.enforce_section_conflicts and any(
                token != occupancy_token_by_requirement.get(requirement.id)
                for token in occupied_tokens
            ):
                return False
            if payload.solver_rules.enforce_room_conflicts and room_id and room_key in room_busy:
                return False
            if (day_idx, period_idx) in blocked_by_teacher.get(requirement.teacher_id, set()):
                return False
            if requirement.co_teacher_id and (day_idx, period_idx) in blocked_by_teacher.get(requirement.co_teacher_id, set()):
                return False
            if any(
                (day_idx, period_idx) in blocked_by_section.get(section_id, set())
                for section_id in constrained_section_ids
            ):
                return False
            if (day_idx, period_idx) in blocked_by_subject.get(requirement.subject_id, set()):
                return False
            if room_id and (day_idx, period_idx) in blocked_by_room.get(room_id, set()):
                return False
            if room_id and (day_idx, period_idx) in room_blockers.get(room_id, set()):
                return False
            return True

        def soft_cost(requirement, day_idx: int, period_idx: int, room_id: Optional[str]) -> int:
            slot = (day_idx, period_idx)
            occupied_section_ids = occupied_section_ids_by_requirement.get(requirement.id, [])
            constrained_section_ids = {str(requirement.section_id)}
            constrained_section_ids.update(occupied_section_ids)
            cost = soft_by_teacher.get(requirement.teacher_id, {}).get(slot, 0)
            if requirement.co_teacher_id:
                cost += soft_by_teacher.get(requirement.co_teacher_id, {}).get(slot, 0)
            cost += soft_by_subject.get(requirement.subject_id, {}).get(slot, 0)
            cost += sum(soft_by_section.get(section_id, {}).get(slot, 0) for section_id in constrained_section_ids)
            if room_id:
                cost += soft_by_room.get(room_id, {}).get(slot, 0)
            return int(cost) + (break_cost(requirement, day_idx, period_idx) or 0)

        def room_preference_cost(requirement, room_id: Optional[str]) -> int:
            if not room_id:
                return 0
            room = rooms_by_id.get(room_id)
            if room is None:
                return 0
            cost = room_candidate_cost(payload, requirement, room)
            return int(cost) if cost is not None else 999

        def ordered_slot_candidates(requirement, candidate_rooms, preferred_slots=None):
            preferred = set(preferred_slots or [])
            candidates = []
            room_preference_weight = 5
            for day_idx in range(len(day_values)):
                if (replanning_request is not None and replanning_request.affected_day_only
                        and day_values[day_idx] != replanning_request.affected_day.value):
                    continue
                for period_idx in range(len(period_values)):
                    if preferred and (day_idx, period_idx) not in preferred:
                        continue
                    for room_id in candidate_rooms:
                        room_cost = room_preference_cost(requirement, room_id)
                        candidates.append(
                            (
                                soft_cost(requirement, day_idx, period_idx, room_id)
                                + (room_cost * room_preference_weight),
                                room_cost,
                                day_idx,
                                period_idx,
                                str(room_id or ""),
                                room_id,
                            )
                        )
            candidates.sort()
            for _cost, _room_cost, day_idx, period_idx, _room_sort, room_id in candidates:
                yield day_idx, period_idx, room_id

        def place_lesson(requirement, day_idx: int, period_idx: int, room_id: Optional[str], parallel_group_key: Optional[str]) -> None:
            day_value = day_values[day_idx]
            period = period_idx + 1
            entry = ScheduleEntry(
                assignment_id=requirement.id,
                teacher_id=requirement.teacher_id,
                subject_id=requirement.subject_id,
                section_id=requirement.section_id,
                slot=TimeSlot(day=payload.schedule_frame.days[day_idx], period=period),
                room_id=room_id,
                co_teacher_id=requirement.co_teacher_id,
            )
            schedule_entries_by_assignment[requirement.id].append(entry)
            teacher_busy.add((requirement.teacher_id, day_value, period))
            if requirement.co_teacher_id:
                teacher_busy.add((requirement.co_teacher_id, day_value, period))
            raw_section_busy.add((str(requirement.section_id), day_value, period))
            token = occupancy_token_by_requirement.get(requirement.id, f"SECTION::{requirement.section_id}")
            for occupied_section_id in occupied_section_ids_by_requirement.get(requirement.id, []):
                occupied_section_busy_tokens[(occupied_section_id, day_value, period)].add(token)
            if room_id:
                room_busy.add((room_id, day_value, period))
            if parallel_group_key:
                own_slots = parallel_slots_by_section[parallel_group_key][str(requirement.section_id)]
                own_slots.append((day_idx, period_idx))
                if len(parallel_slot_targets[parallel_group_key]) < len(own_slots):
                    parallel_slot_targets[parallel_group_key].append((day_idx, period_idx))

        for lesson in lessons:
            if time.monotonic() >= deadline:
                return SolveResult(status="UNKNOWN", feasible=False, candidate_id=self.name,
                                   diagnostics=diagnostics + ["Το κοινό χρονικό όριο αναζήτησης εξαντλήθηκε."])
            requirement = requirement_by_id[lesson.requirement_id]
            if requirement.id in shadow_ids:
                diagnostics.append(f"Shadow assignment skipped from coverage: {requirement.id}.")
                continue
            if consumed_locked_counts[requirement.id] < locked_counts.get(requirement.id, 0):
                consumed_locked_counts[requirement.id] += 1
                continue

            placed = False
            candidate_rooms = resolve_room_candidates(payload, requirement)
            if not candidate_rooms:
                diagnostics.append(f"No compatible room candidates found for requirement {requirement.id}.")
                continue
            parallel_group_key = parallel_group_by_requirement.get(requirement.id)
            preferred_slots = []
            if parallel_group_key:
                own_count = len(parallel_slots_by_section[parallel_group_key][str(requirement.section_id)])
                group_slots = parallel_slot_targets[parallel_group_key]
                if len(group_slots) > own_count:
                    preferred_slots = [group_slots[own_count]]
            for day_idx, period_idx, room_id in ordered_slot_candidates(requirement, candidate_rooms, preferred_slots):
                if not can_place(requirement, day_idx, period_idx, room_id):
                    continue
                place_lesson(requirement, day_idx, period_idx, room_id, parallel_group_key)
                placed = True
                break
            if not placed and preferred_slots:
                for day_idx, period_idx, room_id in ordered_slot_candidates(requirement, candidate_rooms):
                    if not can_place(requirement, day_idx, period_idx, room_id):
                        continue
                    place_lesson(requirement, day_idx, period_idx, room_id, parallel_group_key)
                    placed = True
                    break
            if not placed:
                diagnostics.append(f"Greedy could not place lesson {lesson.id}.")

        schedule = WeeklySchedule(
            scheduled_assignments=[
                ScheduledAssignment(requirement_id=assignment_id, entries=list(entries))
                for assignment_id, entries in schedule_entries_by_assignment.items()
            ]
        )
        full_coverage = all(
            len(schedule.entries_by_assignment().get(requirement.id, [])) >= int(requirement.hours_per_week)
            or requirement.id in shadow_ids
            for requirement in payload.teaching_requirements
        )
        coverage_enforced = bool(payload.solver_rules.enforce_assignment_coverage)
        feasible = full_coverage or not coverage_enforced
        from src.services.subject_distribution import distribution_errors
        distribution_failures = distribution_errors(payload, schedule)
        if distribution_failures:
            feasible = False
            diagnostics.extend(distribution_failures)
        status = "FEASIBLE" if feasible else "PARTIAL"
        if feasible and full_coverage:
            diagnostics.append("Greedy adapter found a feasible solution.")
        elif feasible:
            diagnostics.append("Greedy adapter produced a soft-coverage emergency solution.")
        else:
            diagnostics.append("Greedy adapter produced a partial solution.")
        return build_solve_result(
            input_data=payload,
            schedule=schedule,
            diagnostics=diagnostics,
            status=status,
            feasible=feasible,
            candidate_id="greedy",
            preference_profile=preference_profile,
            replanning_request=replanning_request,
        )
