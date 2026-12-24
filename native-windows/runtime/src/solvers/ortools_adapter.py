from __future__ import annotations

from collections import defaultdict
import os
import time
import sys
from typing import Optional
from src.domain.enums import ConstraintType

from src.data_models import PreferenceProfile, ReplanningRequest, ScheduleEntry, SchoolScheduleInput, SolveResult, TimeSlot, WeeklySchedule, ScheduledAssignment
from src.services.planning_lesson_builder import build_planning_lessons
from src.services.preference_scorer import effective_objective_weights
from src.solvers.base import HAS_ORTOOLS
from src.solvers.quality_objective import interior_gap, student_balance_terms, prioritize_student_days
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
    requirement_parallel_sections,
)

if HAS_ORTOOLS:
    from ortools.sat.python import cp_model


def default_ortools_worker_count(
    *,
    env: Optional[dict[str, str]] = None,
    python_version: Optional[tuple[int, int]] = None,
    cpu_count: Optional[int] = None,
) -> int:
    values = env if env is not None else os.environ
    configured = values.get("SCHOOL_SCHEDULE_SOLVER_WORKERS")
    if configured:
        try:
            parsed = int(configured)
            if parsed > 0:
                return max(1, min(parsed, 8))
        except ValueError:
            pass

    version = python_version if python_version is not None else (sys.version_info.major, sys.version_info.minor)
    if version >= (3, 12):
        # Keep the implicit packaged-runtime default economical. Explicit saved
        # workers use the native-library preload in src.__init__ and supervision.
        return 1

    available_workers = cpu_count if cpu_count is not None else (os.cpu_count() or 8)
    return max(1, min(int(available_workers), 8))


class ORToolsSolverAdapter:
    name = "ortools"

    def solve(
        self,
        payload: SchoolScheduleInput,
        replanning_request: Optional[ReplanningRequest] = None,
        preference_profile: Optional[PreferenceProfile] = None,
        max_time_seconds: float = 20.0,
        random_seed: Optional[int] = None,
        checkpoint_path: Optional[str] = None,
    ) -> SolveResult:
        from src.solvers.fet_source import source_only
        if source_only(payload):
            return SolveResult(status="UNSUPPORTED", feasible=False,
                               diagnostics=["Οι ειδικοί περιορισμοί του αρχείου απαιτούν επίλυση με το FET."])
        if not HAS_ORTOOLS:
            return SolveResult(status="DEPENDENCY_MISSING", feasible=False, diagnostics=["OR-Tools is not installed."])

        requested_workers = default_ortools_worker_count() if os.environ.get("SCHOOL_SCHEDULE_SOLVER_WORKERS") else int(payload.solver_rules.solver_workers)
        if requested_workers > 1 and not os.environ.get("SCHOOL_SCHEDULE_WORKER_CHILD"):
            from src.solvers.parallel_worker_runner import solve_parallel
            return solve_parallel(payload, replanning_request, preference_profile, max_time_seconds, random_seed, requested_workers,
                                  checkpoint_path=checkpoint_path)
        solve_started = time.monotonic()
        solve_deadline = solve_started + max(0.0, float(max_time_seconds))
        def remaining_seconds():
            return max(0.0, solve_deadline - time.monotonic())
        from src.services.editable_schedule_rules import active_input, rule_input_errors
        payload = active_input(payload)
        payload.sync_core_from_legacy()
        from src.services.external_school_calendar import external_input_errors
        external_errors = external_input_errors(payload)
        if external_errors:
            return SolveResult(status="INVALID_INPUT", feasible=False, diagnostics=external_errors, candidate_id=self.name)
        new_rule_errors = rule_input_errors(payload)
        if new_rule_errors:
            return SolveResult(status="INVALID_INPUT", feasible=False, diagnostics=[e["message"] for e in new_rule_errors], candidate_id=self.name)
        from src.services.teaching_rotation import rotation_input_errors
        from src.services.teaching_group_membership import teaching_group_membership_errors
        rotation_errors = rotation_input_errors(payload) + teaching_group_membership_errors(payload)
        if rotation_errors:
            return SolveResult(status="INVALID_INPUT", feasible=False, diagnostics=rotation_errors, candidate_id=self.name)
        from src.solvers.pupil_constraints import regular_pupil_plan, add_pupil_working, add_pupil_prefix, add_unfilled_rotation_end
        try:
            pupil_partitions, pupil_plan = regular_pupil_plan(payload)
        except ValueError as exc:
            return SolveResult(status="INVALID_INPUT", feasible=False, diagnostics=str(exc).splitlines(), candidate_id=self.name)
        from src.solvers.pupil_constraints import pupil_weekly_capacity_errors
        pupil_shortfalls = pupil_weekly_capacity_errors(payload, pupil_partitions, pupil_plan)
        if pupil_shortfalls:
            return SolveResult(status="INFEASIBLE", feasible=False, diagnostics=pupil_shortfalls, candidate_id=self.name)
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
        parallel_sections = requirement_parallel_sections(
            payload.teaching_requirements,
            sections_by_id,
            section_name_by_id=section_name_by_id,
        )
        shadow_ids = assignment_shadow_ids(payload)
        day_values = [day.value for day in payload.schedule_frame.days]
        num_days = len(day_values)
        num_periods = int(payload.schedule_frame.periods_per_day)
        diagnostics: list[str] = []
        objective_weights = effective_objective_weights(preference_profile)
        locked_counts = defaultdict(int)
        locked_entries_by_assignment = defaultdict(list)
        locked_teacher_slots = set()
        locked_raw_section_slots = set()
        locked_occupied_section_tokens: dict[tuple[str, str, int], set[str]] = defaultdict(set)
        locked_room_slots = set()
        if replanning_request is not None:
            for entry in replanning_request.locked_entries:
                locked_counts[entry.assignment_id] += 1
                locked_entries_by_assignment[entry.assignment_id].append(entry)
                day_value = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
                locked_teacher_slots.add((entry.teacher_id, day_value, int(entry.slot.period)))
                if entry.co_teacher_id:
                    locked_teacher_slots.add((entry.co_teacher_id, day_value, int(entry.slot.period)))
                requirement = requirement_by_id.get(entry.assignment_id)
                raw_section_id = str(requirement.section_id if requirement is not None else entry.section_id)
                locked_raw_section_slots.add((raw_section_id, day_value, int(entry.slot.period)))
                if requirement is not None:
                    token = occupancy_token_by_requirement.get(requirement.id, f"SECTION::{raw_section_id}")
                    for occupied_section_id in occupied_section_ids_by_requirement.get(requirement.id, []):
                        locked_occupied_section_tokens[(occupied_section_id, day_value, int(entry.slot.period))].add(token)
                if entry.room_id:
                    locked_room_slots.add((entry.room_id, day_value, int(entry.slot.period)))

        room_blockers = room_unavailable_slots(payload)
        if replanning_request is not None:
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
                    for period_idx in range(num_periods):
                        room_blockers[room_id].add((affected_day_idx, period_idx))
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

        model = cp_model.CpModel()
        lesson_vars: dict[tuple[str, int, int, Optional[str]], "cp_model.IntVar"] = {}
        lesson_options: dict[str, list[tuple[int, int, Optional[str]]]] = defaultdict(list)
        room_option_costs: dict[tuple[str, int, int, Optional[str]], int] = {}
        soft_slot_costs: dict[tuple[str, int, int, Optional[str]], int] = {}
        teacher_ids = sorted(teacher.id for teacher in payload.teachers)
        section_ids = sorted(section.id for section in payload.sections)
        room_ids = sorted(room.id for room in payload.rooms)
        # Prepare remaining locked entries to be matched with lessons
        remaining_locked_entries = {req_id: list(entries) for req_id, entries in locked_entries_by_assignment.items()}
        coverage_reward_terms = []
        locked_lesson_ids: set[str] = set()
        
        for lesson in lessons:
            requirement = requirement_by_id[lesson.requirement_id]
            if requirement.id in shadow_ids:
                continue
            
            # If this requirement has locked entries, consume one and force it in the model
            req_locked = remaining_locked_entries.get(requirement.id, [])
            if req_locked:
                entry = req_locked.pop(0)
                day_val = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
                try:
                    d_idx = day_values.index(day_val)
                    p_idx = int(entry.slot.period) - 1
                    r_id = entry.room_id
                    if (not 0<=d_idx<num_days or not 0<=p_idx<num_periods
                            or any((d_idx,p_idx) in blocked_by_teacher.get(tid,set()) for tid in {requirement.teacher_id,requirement.co_teacher_id}-{None})
                            or (r_id and ((d_idx,p_idx) in blocked_by_room.get(r_id,set()) or (d_idx,p_idx) in room_blockers.get(r_id,set())))):
                        return SolveResult(status="INFEASIBLE",feasible=False,candidate_id=self.name,
                            diagnostics=["Κλειδωμένη αλλαγή σε υποχρεωτικά μη διαθέσιμη ώρα."])
                    
                    key = (lesson.id, d_idx, p_idx, r_id)
                    v = model.NewBoolVar(f"x_lock_{lesson.id}_{d_idx}_{p_idx}_{r_id or 'NONE'}")
                    model.Add(v == 1)
                    lesson_vars[key] = v
                    lesson_options[lesson.id].append((d_idx, p_idx, r_id))
                    locked_lesson_ids.add(lesson.id)
                    room_option_costs[key] = 0
                except (ValueError, IndexError):
                    diagnostics.append(f"Locked entry for {requirement.id} has invalid slot: {day_val} {entry.slot.period}")
                continue
            candidate_rooms = resolve_room_candidates(payload, requirement)
            if not candidate_rooms:
                diagnostics.append(f"No compatible room candidates found for requirement {requirement.id}.")
                continue
            for day_idx in range(num_days):
                if (replanning_request is not None and replanning_request.affected_day_only
                        and day_values[day_idx] != replanning_request.affected_day.value):
                    continue
                for period_idx in range(num_periods):
                    day_value = day_values[day_idx]
                    period = period_idx + 1
                    occupied_section_ids = occupied_section_ids_by_requirement.get(requirement.id, [])
                    constrained_section_ids = {str(requirement.section_id)}
                    constrained_section_ids.update(occupied_section_ids)
                    locked_tokens = {
                        token
                        for occupied_section_id in occupied_section_ids
                        for token in locked_occupied_section_tokens.get((occupied_section_id, day_value, period), set())
                    }
                    if (day_idx, period_idx) in blocked_by_teacher.get(requirement.teacher_id, set()):
                        continue
                    if requirement.co_teacher_id and (day_idx, period_idx) in blocked_by_teacher.get(requirement.co_teacher_id, set()):
                        continue
                    if any(
                        (day_idx, period_idx) in blocked_by_section.get(section_id, set())
                        for section_id in constrained_section_ids
                    ):
                        continue
                    if (day_idx, period_idx) in blocked_by_subject.get(requirement.subject_id, set()):
                        continue
                    if (requirement.teacher_id, day_value, period) in locked_teacher_slots:
                        continue
                    if requirement.co_teacher_id and (requirement.co_teacher_id, day_value, period) in locked_teacher_slots:
                        continue
                    if (str(requirement.section_id), day_value, period) in locked_raw_section_slots:
                        continue
                    if any(token != occupancy_token_by_requirement.get(requirement.id) for token in locked_tokens):
                        continue
                    for room_id in candidate_rooms:
                        if room_id and (day_idx, period_idx) in blocked_by_room.get(room_id, set()):
                            continue
                        if room_id and (day_idx, period_idx) in room_blockers.get(room_id, set()):
                            continue
                        if room_id and (room_id, day_value, period) in locked_room_slots:
                            continue
                        key = (lesson.id, day_idx, period_idx, room_id)
                        lesson_vars[key] = model.NewBoolVar(
                            f"x_{lesson.id}_{day_idx}_{period_idx}_{room_id or 'NONE'}"
                        )
                        lesson_options[lesson.id].append((day_idx, period_idx, room_id))
                        room = next((item for item in payload.rooms if item.id == room_id), None) if room_id else None
                        room_option_costs[key] = int(room_candidate_cost(payload, requirement, room)) if room is not None else 0
                        slot = (day_idx, period_idx)
                        soft_cost = soft_by_teacher.get(requirement.teacher_id, {}).get(slot, 0)
                        if requirement.co_teacher_id:
                            soft_cost += soft_by_teacher.get(requirement.co_teacher_id, {}).get(slot, 0)
                        soft_cost += soft_by_subject.get(requirement.subject_id, {}).get(slot, 0)
                        soft_cost += sum(
                            soft_by_section.get(section_id, {}).get(slot, 0)
                            for section_id in constrained_section_ids
                        )
                        if room_id:
                            soft_cost += soft_by_room.get(room_id, {}).get(slot, 0)
                        if soft_cost:
                            soft_slot_costs[key] = int(soft_cost)

        for lesson in lessons:
            requirement = requirement_by_id[lesson.requirement_id]
            option_vars = [
                lesson_vars[(lesson.id, day_idx, period_idx, room_id)]
                for day_idx, period_idx, room_id in lesson_options.get(lesson.id, [])
            ]
            if requirement.id in shadow_ids:
                if option_vars:
                    model.Add(sum(option_vars) == 0)
                continue
            if option_vars:
                if payload.solver_rules.enforce_assignment_coverage:
                    model.Add(sum(option_vars) == 1)
                else:
                    model.Add(sum(option_vars) <= 1)
                    coverage_reward_terms.extend(option_vars)
            else:
                diagnostics.append(f"Requirement {requirement.id} has a lesson with zero feasible slots.")

        # Συγκεντρωτικά slot vars ανά requirement για περιορισμούς που κοιτούν
        # «πότε πέφτει το συγκεκριμένο μάθημα» (consecutive, spread, spacing).
        requirement_slot_vars: dict[str, dict[tuple[int, int], list]] = defaultdict(lambda: defaultdict(list))
        for lesson in lessons:
            requirement = requirement_by_id[lesson.requirement_id]
            if requirement.id in shadow_ids:
                continue
            for day_idx, period_idx, room_id in lesson_options.get(lesson.id, []):
                requirement_slot_vars[requirement.id][(day_idx, period_idx)].append(
                    lesson_vars[(lesson.id, day_idx, period_idx, room_id)]
                )

        requirement_day_active_cache: dict[tuple[str, int], "cp_model.IntVar"] = {}

        def requirement_day_active(requirement_id: str, day_idx: int) -> "cp_model.IntVar":
            key = (requirement_id, day_idx)
            cached = requirement_day_active_cache.get(key)
            if cached is not None:
                return cached
            slot_vars = [
                var
                for (slot_day_idx, _slot_period_idx), vars_in_slot in requirement_slot_vars.get(requirement_id, {}).items()
                if slot_day_idx == day_idx
                for var in vars_in_slot
            ]
            active = model.NewBoolVar(f"req_day_{requirement_id}_{day_idx}")
            if slot_vars:
                model.Add(sum(slot_vars) >= active)
                model.Add(sum(slot_vars) <= len(slot_vars) * active)
            else:
                model.Add(active == 0)
            requirement_day_active_cache[key] = active
            return active

        requirement_period_active_cache: dict[tuple[str, int, int], "cp_model.IntVar"] = {}

        def requirement_period_active(requirement_id: str, day_idx: int, period_idx: int) -> "cp_model.IntVar":
            key = (requirement_id, day_idx, period_idx)
            cached = requirement_period_active_cache.get(key)
            if cached is not None:
                return cached
            slot_vars = list(requirement_slot_vars.get(requirement_id, {}).get((day_idx, period_idx), []))
            active = model.NewBoolVar(f"req_slot_{requirement_id}_{day_idx}_{period_idx}")
            if slot_vars:
                model.Add(sum(slot_vars) >= active)
                model.Add(sum(slot_vars) <= len(slot_vars) * active)
            else:
                model.Add(active == 0)
            requirement_period_active_cache[key] = active
            return active

        if payload.solver_rules.enforce_teacher_conflicts:
            for teacher_id in teacher_ids:
                for day_idx in range(num_days):
                    for period_idx in range(num_periods):
                        day_value = day_values[day_idx]
                        period = period_idx + 1
                        relevant = []
                        for lesson in lessons:
                            requirement = requirement_by_id[lesson.requirement_id]
                            if requirement.id in shadow_ids:
                                continue
                            if requirement.teacher_id != teacher_id and requirement.co_teacher_id != teacher_id:
                                continue
                            for room_id in [option[2] for option in lesson_options.get(lesson.id, []) if option[0] == day_idx and option[1] == period_idx]:
                                relevant.append(lesson_vars[(lesson.id, day_idx, period_idx, room_id)])
                        if relevant:
                            # Locked lessons are already forced placement variables;
                            # including them in a zero-sum made every pin infeasible.
                            model.Add(sum(relevant) <= 1)

        raw_section_active: dict[tuple[str, int, int], "cp_model.IntVar"] = {}
        for raw_section_id in sorted(section_ids):
            for day_idx in range(num_days):
                for period_idx in range(num_periods):
                    day_value = day_values[day_idx]
                    period = period_idx + 1
                    active_var = model.NewBoolVar(f"raw_section_work_{raw_section_id}_{day_idx}_{period_idx}")
                    raw_section_active[(raw_section_id, day_idx, period_idx)] = active_var
                    relevant = []
                    for lesson in lessons:
                        requirement = requirement_by_id[lesson.requirement_id]
                        if requirement.id in shadow_ids or str(requirement.section_id) != str(raw_section_id):
                            continue
                        for room_id in [
                            option[2]
                            for option in lesson_options.get(lesson.id, [])
                            if option[0] == day_idx and option[1] == period_idx
                        ]:
                            relevant.append(lesson_vars[(lesson.id, day_idx, period_idx, room_id)])
                    if (str(raw_section_id), day_value, period) in locked_raw_section_slots:
                        if relevant:
                            model.Add(sum(relevant) <= 1)
                        model.Add(active_var == 1)
                    elif relevant:
                        if payload.solver_rules.enforce_section_conflicts:
                            model.Add(sum(relevant) <= 1)
                            model.Add(active_var == sum(relevant))
                        else:
                            model.Add(sum(relevant) >= active_var)
                            for var in relevant:
                                model.Add(var <= active_var)
                    else:
                        model.Add(active_var == 0)



        synchronized_windows = set()
        if payload.school_type == "gel":
            from src.services.gel_validation import orientation_paths
            for band, paths in orientation_paths(payload).items():
                main_key = "GROUP::" + band
                core_key = main_key.removesuffix("_main") + "_core"
                members = parallel_sections.pop(core_key, []) + parallel_sections.pop(main_key, [])
                if not members:
                    continue
                # Link the occupied slots of the whole path, never force all
                # 6-hour courses to be simultaneous across unrelated tracks.
                parallel_sections[main_key] = members
                synchronized_windows.add(main_key)
                for di in range(num_days):
                    for pi in range(num_periods):
                        active = model.NewBoolVar(f"gel_window_{band}_{di}_{pi}")
                        for own, core in paths:
                            model.Add(raw_section_active[own, di, pi] + raw_section_active[core, di, pi] == active)
                diagnostics.append(f"Synchronized GEL orientation window for {len(paths)} pupil routes.")

        for parallel_key, raw_section_ids in parallel_sections.items():
            if parallel_key in synchronized_windows:
                continue
            if len(raw_section_ids) < 2:
                continue
            from src.services.teaching_rotation import rotation_assignment_deficits
            paired = [s for s in payload.sections if s.id in raw_section_ids]
            if rotation_assignment_deficits(payload, paired):
                diagnostics.append(f"Incomplete rotation {parallel_key}: only staffed lessons, empty partner positions permitted.")
                continue
            anchor_section_id = raw_section_ids[0]
            for day_idx in range(num_days):
                for period_idx in range(num_periods):
                    for raw_section_id in raw_section_ids[1:]:
                        model.Add(
                            raw_section_active[(raw_section_id, day_idx, period_idx)]
                            == raw_section_active[(anchor_section_id, day_idx, period_idx)]
                        )
            diagnostics.append(
                f"Applied parallel same-time sync on '{parallel_key}' ({len(raw_section_ids)} sections)."
            )

        from src.solvers.rotation_constraints import add_rotation_constraints
        add_rotation_constraints(model, payload, lessons, lesson_vars, num_days, num_periods)

        token_anchor_section_id: dict[str, str] = {
            f"SECTION::{str(raw_section_id)}": str(raw_section_id)
            for raw_section_id in section_ids
        }
        for parallel_key, raw_section_ids in parallel_sections.items():
            if raw_section_ids:
                token_anchor_section_id[parallel_key] = raw_section_ids[0]

        token_active = {}
        token_members = {f"SECTION::{sid}": [sid] for sid in section_ids}
        token_members.update(parallel_sections)
        for token, members in token_members.items():
            for day in range(num_days):
                for period in range(num_periods):
                    active = model.NewBoolVar(f"token_active_{token}_{day}_{period}")
                    model.AddMaxEquality(active, [raw_section_active[(sid, day, period)] for sid in members])
                    token_active[(token, day, period)] = active
        # An incomplete rotation may use its declared window with empty partner
        # positions, but never expands beyond the full declared pupil hours.
        from src.services.teaching_rotation import rotation_groups, rotation_assignment_deficits
        for key, groups in rotation_groups(payload).items():
            if rotation_assignment_deficits(payload, groups):
                token = next((token for token, members in token_members.items() if set(members) == {g.id for g in groups}), None)
                if token:
                    model.Add(sum(token_active[(token, day, period)] for day in range(num_days) for period in range(num_periods)) <= sum(groups[0].rotation.subject_hours.values()))

        tokens_by_occupied_section: dict[str, set[str]] = defaultdict(set)
        for requirement in payload.teaching_requirements:
            if requirement.id in shadow_ids:
                continue
            occupancy_token = occupancy_token_by_requirement.get(requirement.id, f"SECTION::{requirement.section_id}")
            for occupied_section_id in occupied_section_ids_by_requirement.get(requirement.id, []):
                tokens_by_occupied_section[str(occupied_section_id)].add(occupancy_token)

        for occupied_section_id, occupancy_tokens in tokens_by_occupied_section.items():
            for day_idx in range(num_days):
                period_active_exprs = []
                for period_idx in range(num_periods):
                    relevant = [token_active[(token, day_idx, period_idx)] for token in sorted(occupancy_tokens) if (token, day_idx, period_idx) in token_active]
                    if relevant:
                        if payload.solver_rules.enforce_section_conflicts:
                            model.Add(sum(relevant) <= 1)
                            student_active_expr = sum(relevant)
                        else:
                            student_active_expr = model.NewBoolVar(f"occ_active_{occupied_section_id}_{day_idx}_{period_idx}")
                            model.AddMaxEquality(student_active_expr, relevant)
                        period_active_exprs.append(student_active_expr)
                    else:
                        period_active_exprs.append(0)
                        
        pupil_working = add_pupil_working(model, payload, raw_section_active, pupil_partitions, pupil_plan)
        from src.services.pupil_coverage import unfilled_complementary_base_ids
        preference_bases = unfilled_complementary_base_ids(payload)
        continuity = pupil_working if payload.solver_rules.avoid_student_gaps else {
            key: value for key, value in pupil_working.items()
            if any(key[0] == base or key[0].startswith(base+':') for base in preference_bases)}
        add_pupil_prefix(model, continuity, num_periods)
        add_unfilled_rotation_end(model, payload, raw_section_active, pupil_working, pupil_partitions, pupil_plan)

        if payload.solver_rules.enforce_room_conflicts and room_ids:
            for room_id in room_ids:
                for day_idx in range(num_days):
                    for period_idx in range(num_periods):
                        relevant = [
                            lesson_vars[(lesson.id, day_idx, period_idx, room_id)]
                            for lesson in lessons
                            if (lesson.id, day_idx, period_idx, room_id) in lesson_vars
                        ]
                        if relevant:
                            model.Add(sum(relevant) <= 1)

        teacher_working: dict[tuple[str, int, int], "cp_model.IntVar"] = {}
        for teacher_id in teacher_ids:
            for day_idx in range(num_days):
                for period_idx in range(num_periods):
                    work_var = model.NewBoolVar(f"work_{teacher_id}_{day_idx}_{period_idx}")
                    teacher_working[(teacher_id, day_idx, period_idx)] = work_var
                    relevant = []
                    for lesson in lessons:
                        requirement = requirement_by_id[lesson.requirement_id]
                        if requirement.id in shadow_ids:
                            continue
                        if requirement.teacher_id != teacher_id and requirement.co_teacher_id != teacher_id:
                            continue
                        for room_id in [option[2] for option in lesson_options.get(lesson.id, []) if option[0] == day_idx and option[1] == period_idx]:
                            relevant.append(lesson_vars[(lesson.id, day_idx, period_idx, room_id)])
                    if (teacher_id, day_values[day_idx], period_idx + 1) in locked_teacher_slots:
                        model.Add(work_var == 1)
                    elif relevant:
                        if payload.solver_rules.enforce_teacher_conflicts:
                            model.Add(work_var == sum(relevant))
                        else:
                            model.Add(sum(relevant) >= work_var)
                            for var in relevant:
                                model.Add(var <= work_var)
                    else:
                        model.Add(work_var == 0)

        from src.solvers.external_school_constraints import add_external_occupancy, add_workload_targets, add_teacher_transit
        local_teacher_working = teacher_working
        local_teacher_daily_loads = {(tid, di): sum(local_teacher_working[tid, di, pi] for pi in range(num_periods)) for tid in teacher_ids for di in range(num_days)}
        teacher_working = add_external_occupancy(model, payload, teacher_working)
        teacher_transit = add_teacher_transit(model, payload, teacher_working)

        display_section_ids = sorted(tokens_by_occupied_section.keys())
        section_working: dict[tuple[str, int, int], "cp_model.IntVar"] = {}
        for section_id in display_section_ids:
            for day_idx in range(num_days):
                for period_idx in range(num_periods):
                    work_var = model.NewBoolVar(f"section_work_{section_id}_{day_idx}_{period_idx}")
                    section_working[(section_id, day_idx, period_idx)] = work_var
                    relevant = [token_active[(token, day_idx, period_idx)] for token in sorted(tokens_by_occupied_section.get(section_id, set())) if (token, day_idx, period_idx) in token_active]
                    if relevant:
                        if payload.solver_rules.enforce_section_conflicts:
                            model.Add(work_var == sum(relevant))
                        else:
                            model.AddMaxEquality(work_var, relevant)
                    else:
                        model.Add(work_var == 0)

        if payload.solver_rules.enforce_max_continuous and num_periods > int(payload.solver_rules.max_continuous_hours):
            window_size = int(payload.solver_rules.max_continuous_hours) + 1
            for teacher_id in teacher_ids:
                for day_idx in range(num_days):
                    for start in range(0, num_periods - window_size + 1):
                        model.Add(
                            sum(teacher_working[(teacher_id, day_idx, start + offset)] for offset in range(window_size))
                            <= int(payload.solver_rules.max_continuous_hours)
                        )

        teacher_daily_loads: dict[tuple[str, int], "cp_model.IntVar"] = {}
        for teacher_id in teacher_ids:
            for day_idx in range(num_days):
                load_var = model.NewIntVar(0, num_periods, f"teacher_load_{teacher_id}_{day_idx}")
                model.Add(load_var == sum(teacher_working[(teacher_id, day_idx, period_idx)] for period_idx in range(num_periods)))
                teacher_daily_loads[(teacher_id, day_idx)] = load_var

        section_daily_loads: dict[tuple[str, int], "cp_model.IntVar"] = {}
        for section_id in display_section_ids:
            for day_idx in range(num_days):
                load_var = model.NewIntVar(0, num_periods, f"section_load_{section_id}_{day_idx}")
                model.Add(load_var == sum(section_working[(section_id, day_idx, period_idx)] for period_idx in range(num_periods)))
                section_daily_loads[(section_id, day_idx)] = load_var

        # Daily presence applies only to days with declared teacher availability.
        # Full hard slot bans and pinned hard days off override the general rule;
        # soft preferences and partial-day bans do not waive daily attendance.
        if payload.solver_rules.enforce_teacher_daily_presence:
            from src.services.teacher_load_balance import available_teacher_days
            for teacher_id in teacher_ids:
                available_days = [day_values.index(day) for day in available_teacher_days(payload, teacher_id)]
                total_hours = sum(
                    requirement.hours_per_week
                    for requirement in payload.teaching_requirements
                    if (requirement.teacher_id == teacher_id or requirement.co_teacher_id == teacher_id)
                    and requirement.id not in shadow_ids
                )
                if total_hours >= len(available_days):
                    for day_idx in available_days:
                        model.Add(teacher_daily_loads[(teacher_id, day_idx)] >= 1)

        from src.solvers.registered_rule_constraints import RegisteredRuleContext, add_registered_rules
        rule_context = RegisteredRuleContext(
            model=model,
            payload=payload,
            teacher_working=teacher_working,
            section_working=section_working,
            teacher_daily_loads=teacher_daily_loads,
            local_teacher_working=local_teacher_working, local_teacher_daily_loads=local_teacher_daily_loads, teacher_transit=teacher_transit,
            lessons=lessons,
            lesson_vars=lesson_vars,
            lesson_options=lesson_options,
            requirement_slot_vars=requirement_slot_vars,
            requirement_day_active=requirement_day_active,
            requirement_period_active=requirement_period_active,
            shadow_ids=shadow_ids,
            day_values=day_values,
            num_days=num_days,
            num_periods=num_periods,
            teacher_ids=teacher_ids,
            locked_entries_by_assignment=locked_entries_by_assignment,
            pupil_daily_working=pupil_working, distribution_diagnostics=diagnostics)
        from src.solvers.subject_distribution_constraints import add_subject_distribution
        try:
            _, distribution_diagnostics = add_subject_distribution(rule_context)
            soft_max_period_terms = add_registered_rules(rule_context)
        except ValueError as exc:
            return SolveResult(status="INVALID_INPUT", feasible=False, diagnostics=str(exc).splitlines(), candidate_id=self.name)
        diagnostics.extend(distribution_diagnostics)

        automatic_terms = []
        objective_terms = add_workload_targets(model, payload, teacher_daily_loads, automatic_terms=automatic_terms)
        if soft_max_period_terms:
            objective_terms.extend(soft_max_period_terms)
        teacher_gap_weight = max(100, int(round(float(objective_weights.get("teacher_gap_penalty", 1.0)) * 10)))
        section_gap_weight = max(1, int(round(float(objective_weights.get("section_gap_penalty", 1.0)) * 10)))
        load_balance_weight = max(200, int(round(float(objective_weights.get("load_balance_penalty", 1.0)) * 10)))
        fairness_weight = max(1, int(round(float(objective_weights.get("fairness_penalty", 1.0)) * 10)))
        first_last_weight = max(1, int(round(float(objective_weights.get("first_last_period_penalty", 1.0)) * 10)))
        room_preference_weight = 5
        for key, cost in room_option_costs.items():
            if cost > 0:
                objective_terms.append(cost * room_preference_weight * lesson_vars[key])
        for key, cost in soft_slot_costs.items():
            if cost > 0:
                objective_terms.append(int(cost) * lesson_vars[key])
        if payload.solver_rules.optimize_first_last_period_distribution and num_periods >= 1:
            for teacher_id in teacher_ids:
                for day_idx in range(num_days):
                    objective_terms.append(first_last_weight * teacher_working[(teacher_id, day_idx, 0)])
                    objective_terms.append(first_last_weight * teacher_working[(teacher_id, day_idx, num_periods - 1)])

        if payload.solver_rules.optimize_teacher_gaps and num_periods >= 3:
            for teacher_id in teacher_ids:
                for day_idx in range(num_days):
                    for period_idx in range(1, num_periods - 1):
                        gap_var = interior_gap(model, [teacher_working[(teacher_id, day_idx, p)] for p in range(num_periods)], period_idx, f"teacher_gap_{teacher_id}_{day_idx}_{period_idx}") - teacher_transit.get((teacher_id, day_idx, period_idx), 0)
                        objective_terms.append(gap_var * teacher_gap_weight)

        if payload.solver_rules.optimize_section_gaps and num_periods >= 3:
            for section_id in display_section_ids:
                for day_idx in range(num_days):
                    for period_idx in range(1, num_periods - 1):
                        gap_var = interior_gap(model, [section_working[(section_id, day_idx, p)] for p in range(num_periods)], period_idx, f"section_gap_{section_id}_{day_idx}_{period_idx}")
                        objective_terms.append(gap_var * section_gap_weight)

        if payload.solver_rules.optimize_fair_distribution and num_days > 1:
            from src.services.teacher_load_balance import available_teacher_days, total_assigned_teacher_hours, teacher_balance_terms
            for teacher_id in teacher_ids:
                available = available_teacher_days(payload, teacher_id)
                load_vars = [teacher_daily_loads[(teacher_id, d)] for d in range(num_days) if day_values[d] in available]
                if not load_vars:
                    continue
                max_var = model.NewIntVar(0, num_periods, f"teacher_max_load_{teacher_id}")
                min_var = model.NewIntVar(0, num_periods, f"teacher_min_load_{teacher_id}")
                model.AddMaxEquality(max_var, load_vars)
                model.AddMinEquality(min_var, load_vars)
                objective_terms.append((max_var - min_var) * fairness_weight)
                objective_terms.extend(teacher_balance_terms(model, load_vars,
                    total_assigned_teacher_hours(payload, teacher_id), num_periods,
                    f"balanced_teacher_{teacher_id}", max(80, fairness_weight)))

        student_shortfalls = []
        from src.services.student_load_balance import student_daily_targets
        student_targets = student_daily_targets(payload)
        if payload.solver_rules.optimize_daily_load_balance and num_days > 1:
            for section_id in display_section_ids:
                load_vars = [section_daily_loads[(section_id, day_idx)] for day_idx in range(num_days)]
                max_var = model.NewIntVar(0, num_periods, f"section_max_load_{section_id}")
                min_var = model.NewIntVar(0, num_periods, f"section_min_load_{section_id}")
                model.AddMaxEquality(max_var, load_vars)
                model.AddMinEquality(min_var, load_vars)
                objective_terms.append((max_var - min_var) * load_balance_weight)
                # Base-class day length counts occupied tokens once; parallel groups
                # never count as two student periods or fabricated uncovered lessons.
                if not sections_by_id[section_id].is_teaching_group:
                    secondary, primary = student_balance_terms(model, load_vars, num_periods, f"student_{section_id}", load_balance_weight, student_targets[section_id])
                    objective_terms.extend(secondary)
                    student_shortfalls.extend(primary)

        if objective_terms and preference_profile and preference_profile.review_count > 0:
            diagnostics.append(
                "Applied learned preference weights to the OR-Tools objective: "
                f"teacher_gap={teacher_gap_weight}, section_gap={section_gap_weight}, "
                f"load_balance={load_balance_weight}, fairness={fairness_weight}, "
                f"first_last={first_last_weight}."
            )

        objective_terms = prioritize_student_days(model, objective_terms, student_shortfalls)
        if automatic_terms:
            from src.services.automatic_workload_balance import automatic_balance_profiles
            from src.solvers.quality_objective import prioritize_terms
            # Balance the combined teaching load alongside the teacher's own
            # weighted gap requests, before generic school-wide preferences.
            declared_gaps = [term for row in automatic_balance_profiles(payload)
                             for term in rule_context.declared_gap_terms.get(row["teacher_id"], [])]
            objective_terms = prioritize_terms(model, objective_terms, automatic_terms + declared_gaps)

        # Placement hints seed a NEW solve. They never restore worker search state;
        # CP-SAT may ignore them and the fixed-hint stage must validate them first.
        hinted_lessons = 0
        base_entries_by_requirement: dict[str, list[ScheduleEntry]] = defaultdict(list)
        for scheduled in payload.base_schedule.scheduled_assignments:
            base_entries_by_requirement[scheduled.requirement_id].extend(scheduled.entries)
        for requirement_id, base_entries in base_entries_by_requirement.items():
            if requirement_id in shadow_ids:
                continue
            requirement_lessons = [lesson for lesson in lessons if lesson.requirement_id == requirement_id]
            for lesson, entry in zip(requirement_lessons, base_entries):
                entry_day = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
                try:
                    hint_day_idx = day_values.index(entry_day)
                    hint_period_idx = int(entry.slot.period) - 1
                except (ValueError, TypeError):
                    continue
                hint_key = (lesson.id, hint_day_idx, hint_period_idx, entry.room_id)
                if hint_key in lesson_vars:
                    model.AddHint(lesson_vars[hint_key], 1)
                    hinted_lessons += 1
        if hinted_lessons:
            hinted_indices = {index:value for index,value in zip(model.Proto().solution_hint.vars, model.Proto().solution_hint.values)}
            model.ClearHints()
            for var in lesson_vars.values():
                model.AddHint(var, hinted_indices.get(var.Index(), 0))
            diagnostics.append(f"Applied warm-start hints from the existing schedule for {hinted_lessons} lessons.")

        def make_solver(time_budget: float) -> "cp_model.CpSolver":
            stage_solver = cp_model.CpSolver()
            stage_solver.parameters.max_time_in_seconds = min(max(0.0, float(time_budget)), remaining_seconds())
            stage_solver.parameters.num_workers = requested_workers
            # Let CP-SAT repair partial/incompatible hints rather than discard them outright.
            stage_solver.parameters.repair_hint = True
            if random_seed is not None:
                stage_solver.parameters.random_seed = int(random_seed)
            return stage_solver

        status_names = {
            cp_model.OPTIMAL: "OPTIMAL",
            cp_model.FEASIBLE: "FEASIBLE",
            cp_model.INFEASIBLE: "INFEASIBLE",
            cp_model.MODEL_INVALID: "MODEL_INVALID",
            cp_model.UNKNOWN: "UNKNOWN",
        }

        first_feasible = None
        durable_checkpoint_path = checkpoint_path
        class FirstSolution(cp_model.CpSolverSolutionCallback):
            def on_solution_callback(self):
                nonlocal first_feasible
                if first_feasible is None:
                    first_feasible = time.monotonic()-solve_started
                checkpoint_path = os.environ.get("SCHOOL_SCHEDULE_WORKER_CHECKPOINT")
                if (checkpoint_path or durable_checkpoint_path) and replanning_request is None:
                    from src.solvers.worker_process import save_checkpoint
                    save_checkpoint(checkpoint_path, payload, self, lessons, requirement_by_id,
                                    lesson_options, lesson_vars, locked_entries_by_assignment,
                                    shadow_ids, preference_profile, first_feasible, solve_started,
                                    durable_path=durable_checkpoint_path)
        def bounded_solve(stage_solver):
            stage_solver.parameters.max_time_in_seconds = min(stage_solver.parameters.max_time_in_seconds, remaining_seconds())
            return stage_solver.Solve(model, FirstSolution())
        remaining_budget = remaining_seconds()
        has_objective = False
        two_stage_coverage = bool(not payload.solver_rules.enforce_assignment_coverage and coverage_reward_terms)
        if two_stage_coverage:
            # Στάδιο 1: μεγιστοποίηση κάλυψης μαθημάτων ΠΡΙΝ από κάθε ποιοτικό
            # κριτήριο, ώστε σωρευμένα soft penalties να μην «αγοράζουν» ποτέ
            # ακάλυπτη ώρα. Το επίπεδο κάλυψης μετά κλειδώνει ως constraint.
            coverage_expr = sum(coverage_reward_terms)
            stage_budget = remaining_budget * 0.4
            model.Maximize(coverage_expr)
            stage_solver = make_solver(stage_budget)
            stage_status = bounded_solve(stage_solver)
            remaining_budget = remaining_seconds()
            if stage_status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                achieved_coverage = int(round(stage_solver.ObjectiveValue()))
                model.Add(coverage_expr >= achieved_coverage)
                diagnostics.append(
                    f"Στάδιο 1 (κάλυψη): κλειδώθηκαν {achieved_coverage} τοποθετήσεις ως ελάχιστη κάλυψη "
                    f"({status_names.get(stage_status, stage_status)})."
                )
                clear_hints = getattr(model, "clear_hints", None) or getattr(model, "ClearHints", None)
                if callable(clear_hints):
                    try:
                        clear_hints()
                        for key, var in lesson_vars.items():
                            model.AddHint(var, int(stage_solver.BooleanValue(var)))
                    except Exception:
                        pass
            else:
                diagnostics.append(
                    "Στάδιο 1 (κάλυψη): δεν βρέθηκε λύση μέσα στο χρονικό όριο· συνεχίζω σε ενιαία βελτιστοποίηση."
                )

        # Find a complete hard-feasible schedule before optimizing preferences.
        # A single worker can spend the whole budget exploring objective bounds
        # without producing its first incumbent on large school models.
        strict_feasibility_solver = None
        strict_feasibility_status = None
        if hinted_lessons:
            # Verify fixed lesson hints locally, fill every auxiliary variable and
            # keep this validated incumbent if optimization returns UNKNOWN.
            hint_solver = make_solver(min(5.0, remaining_budget))
            hint_solver.parameters.num_workers = 1
            hint_solver.parameters.fix_variables_to_their_hinted_value = True
            hint_status = bounded_solve(hint_solver)
            remaining_budget = remaining_seconds()
            if hint_status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                strict_feasibility_solver = hint_solver
                strict_feasibility_status = cp_model.FEASIBLE
                model.ClearHints()
                for index in range(len(model.Proto().variables)):
                    var = model.GetIntVarFromProtoIndex(index)
                    model.AddHint(var, int(hint_solver.Value(var)))
                if objective_terms:
                    incumbent_objective = int(hint_solver.Value(sum(objective_terms)))
                    model.Add(sum(objective_terms) <= incumbent_objective)
                diagnostics.append("Verified complete warm-start incumbent; full auxiliary hints applied.")
            else:
                hinted_lessons = 0
                model.ClearHints()
                diagnostics.append("Existing placement hints failed model validation; seeking a fresh feasible solution.")
        if (payload.solver_rules.enforce_assignment_coverage and objective_terms
                and requested_workers == 1 and not hinted_lessons):
            first_solver = make_solver(remaining_budget * 0.5)
            first_solver.parameters.stop_after_first_solution = True
            first_status = bounded_solve(first_solver)
            remaining_budget = remaining_seconds()
            diagnostics.append(f"Strict feasibility stage: {status_names.get(first_status, first_status)}.")
            if first_status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                strict_feasibility_solver = first_solver
                strict_feasibility_status = first_status
                model.ClearHints()
                for var in lesson_vars.values():
                    model.AddHint(var, int(first_solver.BooleanValue(var)))

        if objective_terms:
            model.Minimize(sum(objective_terms))
            has_objective = True
        elif two_stage_coverage:
            model.Maximize(sum(coverage_reward_terms))
            has_objective = True

        solver = make_solver(remaining_budget)
        status = bounded_solve(solver)
        if status == cp_model.UNKNOWN and strict_feasibility_solver is not None:
            solver = strict_feasibility_solver
            status = strict_feasibility_status
            has_objective = False
            diagnostics.append("Preference optimization timed out; retained the complete hard-feasible schedule.")
        status_name = status_names.get(status, f"STATUS_{status}")
        feasible = status in [cp_model.OPTIMAL, cp_model.FEASIBLE]
        diagnostics.append(f"Solver status: {status_name}")
        diagnostics.append(f"Search telemetry: workers={requested_workers}, seed={random_seed}, first_feasible_seconds={first_feasible}, elapsed_seconds={time.monotonic()-solve_started:.3f}.")
        if feasible and has_objective:
            try:
                objective_value = float(solver.ObjectiveValue())
                best_bound = float(solver.BestObjectiveBound())
                if abs(objective_value - best_bound) < 0.5:
                    diagnostics.append(
                        f"Ποιότητα λύσης: βέλτιστη (objective {objective_value:.0f}, χρόνος {solver.WallTime():.1f}s)."
                    )
                else:
                    denominator = max(1.0, abs(objective_value))
                    gap_percent = abs(objective_value - best_bound) / denominator * 100.0
                    diagnostics.append(
                        f"Ποιότητα λύσης: objective {objective_value:.0f}, καλύτερο θεωρητικό όριο {best_bound:.0f} "
                        f"(απόσταση {gap_percent:.1f}%). Μεγαλύτερο χρονικό όριο solver μπορεί να δώσει καλύτερη λύση."
                    )
            except Exception:
                pass

        schedule_entries_by_assignment: dict[str, list[ScheduleEntry]] = defaultdict(list)
        for assignment_id, entries in locked_entries_by_assignment.items():
            schedule_entries_by_assignment[assignment_id].extend(entries)
        if feasible:
            for lesson in lessons:
                requirement = requirement_by_id[lesson.requirement_id]
                if requirement.id in shadow_ids:
                    continue
                # Captured locked occurrences were appended above. Skip their
                # exact lesson variables, not the next unlocked lessons.
                if lesson.id in locked_lesson_ids:
                    continue
                for day_idx, period_idx, room_id in lesson_options.get(lesson.id, []):
                    var = lesson_vars[(lesson.id, day_idx, period_idx, room_id)]
                    if solver.BooleanValue(var):
                        schedule_entries_by_assignment[requirement.id].append(
                            ScheduleEntry(
                                assignment_id=requirement.id,
                                teacher_id=requirement.teacher_id,
                                subject_id=requirement.subject_id,
                                section_id=requirement.section_id,
                                slot=TimeSlot(day=payload.schedule_frame.days[day_idx], period=period_idx + 1),
                                room_id=room_id,
                                co_teacher_id=requirement.co_teacher_id,
                            )
                        )
                        break
            diagnostics.append("Βρέθηκε εφικτή λύση και έγινε εξαγωγή slots.")
        else:
            diagnostics.append("Δεν βρέθηκε εφικτή λύση.")

        schedule = WeeklySchedule(
            scheduled_assignments=[
                ScheduledAssignment(requirement_id=assignment_id, entries=sorted(entries, key=lambda entry: (entry.slot.day.value, entry.slot.period)))
                for assignment_id, entries in schedule_entries_by_assignment.items()
            ]
        )
        return build_solve_result(
            input_data=payload,
            schedule=schedule,
            diagnostics=diagnostics,
            status=status_name,
            feasible=feasible,
            candidate_id="ortools",
            preference_profile=preference_profile,
            replanning_request=replanning_request,
        )
