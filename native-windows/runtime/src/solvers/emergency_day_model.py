"""Original-occurrence day repair; all other weekdays are fixed model constants."""
from collections import defaultdict
from dataclasses import dataclass
from types import SimpleNamespace

from ortools.sat.python import cp_model
from src.domain.scheduling import PlanningLesson
from src.services.editable_schedule_rules import active_input, active_constraints, required_room_id
from src.services.emergency_occurrences import participants
from src.services.emergency_staffing import staffed_entry
from src.services.emergency_attendance import present_day_data, teachers_with_cancelled_day
from src.services.emergency_rule_projection import project_emergency_adjacency_rules
from src.services.emergency_fixed_availability import fixed_availability_evidence
from src.services.emergency_fixed_daily_rules import project_fixed_daily_rules
from src.services.emergency_preference_policy import teacher_absence_preferences
from src.services.emergency_pupil_coverage import build_pupil_coverage, emergency_minimum_overrides
from src.services.pupil_coverage import pupil_schedule_rows
from src.services.teacher_load_balance import available_teacher_days, assigned_teacher_hours
from src.solvers.common import blocked_slots_for_constraint, is_slot_availability_constraint, room_candidate_cost, room_unavailable_slots
from src.solvers.editable_rule_constraints import any_work
from src.solvers.quality_objective import interior_gap
from src.solvers.registered_rule_constraints import RegisteredRuleContext, add_registered_rules
from src.solvers.rotation_constraints import add_rotation_constraints
from src.teaching_group_logic import build_sections_by_id, occupied_section_ids_for_requirement, parallel_group_key_for_requirement


def fixed_bundles(data, entries):
    reqs = {r.id: r for r in data.teaching_requirements}
    sections = build_sections_by_id(data.sections)
    result = defaultdict(list)
    for i, entry in enumerate(entries):
        req = reqs.get(entry.assignment_id)
        parallel = parallel_group_key_for_requirement(req, sections) if req else None
        result[entry.slot.day.value, entry.slot.period, parallel or f"single:{i}"].append(i)
    return list(result.values())


@dataclass(frozen=True)
class OriginalHorizonResolution:
    bundle_horizons: dict[int, int]
    cross_family_fallbacks: tuple[dict, ...]


def cross_family_horizon_messages(resolution, sections):
    grouped = defaultdict(list)
    for row in resolution.cross_family_fallbacks:
        grouped[row['section_id']].append(row)
    messages = []
    for section_id, rows in sorted(grouped.items()):
        section_name = sections[section_id].name if section_id in sections else section_id
        limits = ", ".join(f"{safe_end}η" for safe_end in sorted({
            row['applied_safe_end'] for row in rows
        }))
        messages.append(
            f"{section_name}: οι διαφορετικοί χωρισμοί του τμήματος ελέγχθηκαν συντηρητικά, χωρίς κατάλογο μαθητών. Χρησιμοποιήθηκαν μόνο "
            f"αποδεδειγμένα ασφαλή όρια από τις αρχικές ώρες (έως {limits}).")
    return messages


def original_bundle_horizons(original_rows, coverage, day, bundle_original_periods):
    """Resolve a proven-safe original end period for every surviving bundle.

    An absence can remove one side of a declared teaching-group family. The
    remaining lessons may then make pupil coverage choose a different valid
    family from the one represented by the saved timetable rows. Exact cohort
    ids are preferred. Cross-family membership cannot be inferred from group
    sizes, so an unmatched cohort uses only two facts that hold for every
    possible membership mapping: every pupil in the bundle attended its saved
    original period, and every pupil in the base section stayed through the
    minimum original end of its recorded cohorts. The later of those two lower
    bounds is safe, preserves the original occurrence, and never extends any
    pupil's original school day.
    """
    if len(bundle_original_periods) != len(coverage.bundle_cohorts):
        raise ValueError("Ασυμφωνία ανάμεσα στις ομάδες μαθητών και στις αρχικές ώρες του έκτακτου.")
    exact = {}
    base_candidates = defaultdict(list)
    for row in original_rows:
        if row['day'] != day:
            continue
        horizon = max(row['periods'], default=0)
        if row.get('count', 1) <= 0:
            continue
        exact[row['cohort_id'], day] = horizon
        base_candidates[row['section_id'], day].append(horizon)
    base_minimum = {key: min(values) for key, values in base_candidates.items() if values}
    cohort_base = {}
    for base, cohorts in coverage.cohorts.items():
        for cohort in cohorts:
            previous = cohort_base.setdefault(cohort, base)
            if previous != base:
                raise ValueError("Μία μαθητική ομάδα αντιστοιχεί σε περισσότερα από ένα βασικά τμήματα.")
    result = {}
    fallbacks = []
    for bundle_index, cohorts in enumerate(coverage.bundle_cohorts):
        original_period = int(bundle_original_periods[bundle_index])
        if original_period <= 0:
            raise ValueError("Μη έγκυρη αρχική ώρα σε διαθέσιμο μάθημα του έκτακτου.")
        horizons = []
        if not cohorts:
            raise ValueError("Δεν προσδιορίστηκε μαθητική ομάδα για διαθέσιμο μάθημα του έκτακτου.")
        for cohort in sorted(cohorts):
            horizon = exact.get((cohort, day))
            if horizon is None:
                base = cohort_base.get(cohort)
                if base is None:
                    raise ValueError("Δεν προσδιορίστηκε το βασικό τμήμα της μαθητικής ομάδας " + cohort + ".")
                common_end = base_minimum.get((base, day), 0)
                horizon = max(original_period, common_end)
                fallbacks.append(dict(
                    bundle_index=bundle_index, cohort_id=cohort, section_id=base,
                    original_period=original_period, common_original_end=common_end,
                    applied_safe_end=horizon, reason='cross_family_membership_not_recorded'))
            elif horizon < original_period:
                raise ValueError("Το αρχικό ωράριο της μαθητικής ομάδας δεν περιλαμβάνει την αποθηκευμένη ώρα " + cohort + ".")
            horizons.append(horizon)
        result[bundle_index] = min(horizons)
    return OriginalHorizonResolution(result, tuple(fallbacks))


def build_day_model(data, snapshot, absent, closed, presence_data=None, priority_rule_ids=(), approved_exception_ids=()):
    data = active_input(data)
    data, ignored_preferences = teacher_absence_preferences(data, absent, snapshot.absent_teacher_periods, priority_rule_ids)
    days = [d.value for d in data.schedule_frame.days]
    n = data.schedule_frame.periods_per_day
    model = cp_model.CpModel()
    entries = snapshot.fixed + snapshot.surviving
    fixed_count = len(snapshot.fixed)
    bundles = fixed_bundles(data, snapshot.fixed) + [[fixed_count+i for i in rows] for rows in snapshot.bundles]
    # Fixed weekdays remain byte-for-byte unchanged; their partial pupil coverage
    # is assessed conservatively without asserting cross-partition identities.
    fixed_coverage = build_pupil_coverage(data, snapshot.fixed, fixed_bundles(data, snapshot.fixed), allow_ambiguous=True)
    day_data = present_day_data(data, snapshot.absent_section_ids)
    day_sections = build_sections_by_id(day_data.sections)
    day_coverage = build_pupil_coverage(day_data, snapshot.surviving, snapshot.bundles,
                                       absent_section_ids=snapshot.absent_section_ids)
    # A surviving lesson may move anywhere inside the original school-day
    # horizon shared by every pupil cohort that attends it. This permits a
    # necessary later move without extending any pupil's departure time.
    original_rows, original_row_errors = pupil_schedule_rows(data, data.base_schedule, allow_possible=True)
    if original_row_errors:
        raise ValueError("\n".join(original_row_errors))
    original_periods = []
    for indices in snapshot.bundles:
        periods = {snapshot.surviving[index].slot.period for index in indices}
        if len(periods) != 1:
            raise ValueError("Παράλληλα μαθήματα του ίδιου συνόλου έχουν διαφορετική αρχική ώρα.")
        original_periods.append(next(iter(periods)))
    horizon_resolution = original_bundle_horizons(
        original_rows, day_coverage, snapshot.day, original_periods)
    if snapshot.allow_day_extension:
        # Explicit emergency permission extends only this day, within school hours.
        horizon_resolution.bundle_horizons.update({i: n for i in range(len(snapshot.bundles))})
    surviving_horizons = {
        index: horizon_resolution.bundle_horizons[bundle_index]
        for bundle_index, indices in enumerate(snapshot.bundles)
        for index in indices
    }
    coverage_tokens = fixed_coverage.bundle_cohorts + day_coverage.bundle_cohorts
    occupied = fixed_coverage.bundle_sections + day_coverage.bundle_sections
    reqs = {r.id: r for r in data.teaching_requirements}
    rooms = {r.id: r for r in data.rooms}
    original_rooms = {r.id: r for r in (presence_data or data).rooms}
    approved_exception_ids = set(approved_exception_ids)
    sections = build_sections_by_id(data.sections)
    lessons, lesson_vars, lesson_options = [], {}, defaultdict(list)
    exception_costs = []
    option_by_index, costs = defaultdict(list), []
    option_entries = {}
    hourly_excused = defaultdict(list)
    horizon_warnings = cross_family_horizon_messages(horizon_resolution, sections)
    diagnostic = list(horizon_warnings)
    room_bans = room_unavailable_slots(data)
    fixed_exemptions, fixed_availability = fixed_availability_evidence(data, snapshot)
    availability = [(rule, blocked_slots_for_constraint(data, rule) - fixed_exemptions.get(rule.id, set()))
                    for rule in data.constraints if is_slot_availability_constraint(rule)]
    for i, entry in enumerate(entries):
        req = reqs[entry.assignment_id]
        lesson = PlanningLesson(id=f"emergency_occurrence_{i}", requirement_id=req.id,
            teacher_id=entry.teacher_id, subject_id=entry.subject_id, section_id=entry.section_id)
        lessons.append(lesson)
        di = days.index(entry.slot.day.value)
        periods = [entry.slot.period] if i < fixed_count else range(1, surviving_horizons[i-fixed_count]+1)
        forced = required_room_id(data, req)
        if forced and entry.room_id != forced:
            diagnostic.append("Η αποθηκευμένη ώρα δεν έχει την υποχρεωτική αίθουσα: " + req.id)
            periods = []
        if entry.room_id and (entry.room_id not in rooms or room_candidate_cost(data, req, rooms[entry.room_id]) is None):
            diagnostic.append("Ασύμβατη αποθηκευμένη αίθουσα: " + req.id)
            periods = []
        student_count = (sections if i < fixed_count else day_sections)[entry.section_id].count
        if entry.room_id in rooms and rooms[entry.room_id].capacity is not None and student_count > rooms[entry.room_id].capacity:
            diagnostic.append("Η χωρητικότητα της αίθουσας δεν καλύπτει τους μαθητές: " + req.id)
            periods = []
        if not entry.room_id and (forced or (data.solver_rules.enforce_lab_compatibility and any(s.id == req.subject_id and s.is_lab for s in data.subjects))):
            periods = []
        for period in periods:
            pi = period-1
            actual = entry if i < fixed_count else staffed_entry(entry, period, snapshot.absent_teacher_periods or {})
            if actual is None: continue
            scopes = {"teacher": participants(actual), "subject": {entry.subject_id},
                "section": {entry.section_id, *(set(occupied_section_ids_for_requirement(req, sections)) - (snapshot.absent_section_ids if i >= fixed_count else set()))}, "room": {entry.room_id}}
            forbidden, soft_cost, exception_cost = False, 0, 0
            if entry.room_id and (di, pi) in room_bans.get(entry.room_id, set()):
                forbidden = True
            from src.services.emergency_absence import unavailable_at
            if i >= fixed_count and (participants(actual) & set(absent) or entry.room_id in closed
                    or unavailable_at(actual, period, snapshot.absent_teacher_periods or {})):
                forbidden = True
            for rule, blocked in availability:
                scope = rule.scope.value
                if (di, pi) in blocked and getattr(rule, scope+"_id", None) in scopes[scope]:
                    if rule.is_hard: forbidden = True
                    else:
                        soft_cost += rule.weight
                        if rule.id in priority_rule_ids: exception_cost += rule.weight
            if forbidden: continue
            original_room = original_rooms.get(entry.room_id)
            if original_room and 'room:'+entry.room_id in approved_exception_ids and any(
                    slot.day.value == days[di] and slot.period == period for slot in original_room.unavailable_slots):
                exception_cost += 100
            var = model.NewBoolVar(f"occurrence_{i}_{di}_{pi}")
            if exception_cost: exception_costs.append(exception_cost * var)
            key = (lesson.id, di, pi, entry.room_id)
            lesson_vars[key] = var; lesson_options[lesson.id].append((di, pi, entry.room_id))
            option_by_index[i].append((di, pi, var))
            option_entries[i, pi] = actual
            if i >= fixed_count:
                for tid in participants(entry) - participants(actual): hourly_excused[tid].append(var)
            if soft_cost: costs.append(soft_cost*var)
        model.Add(sum(var for _, _, var in option_by_index[i]) == 1)
        if not option_by_index[i]: diagnostic.append(f"Καμία επιτρεπτή ώρα μέσα στο επιλεγμένο ημερήσιο όριο για την ανάθεση {req.id}.")
    teacher_cells, room_cells, raw_cells = defaultdict(list), defaultdict(list), defaultdict(list)
    requirement_cells = defaultdict(lambda: defaultdict(list))
    for i, entry in enumerate(entries):
        for di, pi, var in option_by_index[i]:
            for tid in participants(option_entries[i, pi]): teacher_cells[tid, di, pi].append(var)
            if entry.room_id: room_cells[entry.room_id, di, pi].append(var)
            raw_cells[entry.section_id, di, pi].append(var)
            requirement_cells[entry.assignment_id][di, pi].append(var)
    for cells in [teacher_cells, room_cells, raw_cells]:
        for values in cells.values(): model.Add(sum(values) <= 1)
    teacher_working = {(t.id, di, pi): any_work(model, teacher_cells[t.id, di, pi], f"teacher_{t.id}_{di}_{pi}")
        for t in data.teachers for di in range(len(days)) for pi in range(n)}
    from src.services.external_school_calendar import external_input_errors
    external_errors = external_input_errors(data)
    if external_errors:
        raise ValueError("\n".join(external_errors))
    from src.solvers.external_school_constraints import add_external_occupancy, add_workload_targets, add_teacher_transit
    local_teacher_working = teacher_working
    local_teacher_daily_loads = {(t.id, di): sum(teacher_working[t.id, di, pi] for pi in range(n)) for t in data.teachers for di in range(len(days))}
    teacher_working = add_external_occupancy(model, data, teacher_working, active_day=snapshot.day)
    teacher_transit = add_teacher_transit(model, data, teacher_working)
    teacher_loads = {(t.id, di): sum(teacher_working[t.id, di, pi] for pi in range(n)) for t in data.teachers for di in range(len(days))}
    base_cells, cohort_cells = defaultdict(list), defaultdict(list)
    for bundle_index, indices in enumerate(bundles):
        anchor = indices[0]
        anchor_options = {(di, pi): var for di, pi, var in option_by_index[anchor]}
        for other in indices[1:]:
            other_options = {(di, pi): var for di, pi, var in option_by_index[other]}
            for slot in set(anchor_options) | set(other_options): model.Add(anchor_options.get(slot, 0) == other_options.get(slot, 0))
        for (di, pi), var in anchor_options.items():
            for sid in occupied[bundle_index]: base_cells[sid, di, pi].append(var)
            for cohort in coverage_tokens[bundle_index]: cohort_cells[cohort, di, pi].append(var)
    exact_bases = fixed_coverage.exact_bases | day_coverage.exact_bases
    for (sid, _, _), values in base_cells.items():
        if sid not in exact_bases: model.Add(sum(values) <= 1)
    for values in cohort_cells.values(): model.Add(sum(values) <= 1)
    base_working = {(sid, di, pi): any_work(model, base_cells[sid, di, pi], f"base_{sid}_{di}_{pi}")
        for sid in set(fixed_coverage.cohorts) | set(day_coverage.cohorts) for di in range(len(days)) for pi in range(n)}
    section_working = dict(base_working)
    for section in data.sections:
        if section.is_teaching_group:
            for di in range(len(days)):
                for pi in range(n): section_working[section.id, di, pi] = any_work(model, raw_cells[section.id, di, pi], f"group_{section.id}_{di}_{pi}")
    cohort_working = {(cohort, di, pi): any_work(model, cohort_cells[cohort, di, pi], f"pupil_{cohort}_{di}_{pi}")
        for cohorts in day_coverage.cohorts.values() for cohort in cohorts for di in range(len(days)) for pi in range(n)}
    selected = days.index(snapshot.day)
    costs.extend(add_workload_targets(model, data, teacher_loads, active_day=snapshot.day, absent_teacher_ids=absent,
                                    include_preferences=not (absent or snapshot.absent_teacher_periods)))
    # Emergency pupil gaps are explicit optimization variables. A gap is any
    # empty period before a later actual lesson, including a late start. The
    # workflow minimizes these variables before every other soft objective.
    pupil_gap_vars = []
    pupil_last_periods = []
    for cohorts in day_coverage.cohorts.values():
        for cohort in cohorts:
            for pi in range(n-1):
                later = any_work(model, [cohort_working[cohort, selected, p] for p in range(pi+1, n)],
                                 f"pupil_later_{cohort}_{pi}")
                gap = model.NewBoolVar(f"pupil_gap_{cohort}_{pi}")
                current = cohort_working[cohort, selected, pi]
                model.Add(gap <= later)
                model.Add(gap + current <= 1)
                model.Add(gap >= later-current)
                pupil_gap_vars.append(gap)
            last = model.NewIntVar(0, n, f"pupil_last_{cohort}")
            for pi in range(n):
                model.Add(last >= (pi+1)*cohort_working[cohort, selected, pi])
            pupil_last_periods.append(last)
    # Minimums belong to each pupil path, including fixed weekdays. Counting
    # only simultaneously complete periods would reject staggered sixth hours.
    fixed_rows, fixed_errors = pupil_schedule_rows(data, SimpleNamespace(entries=lambda: snapshot.fixed), allow_possible=True)
    if fixed_errors:
        raise ValueError("\n".join(fixed_errors))
    pupil_daily_working = {(f"{cid}:{selected}", selected, pi): var
        for (cid, di, pi), var in cohort_working.items() if di == selected}
    for row in fixed_rows:
        di = days.index(row['day'])
        if di == selected: continue
        for pi in range(n):
            pupil_daily_working[f"{row['cohort_id']}:{di}", di, pi] = int(pi+1 in row['periods'])
    minimum_overrides, minimum_adjustments = emergency_minimum_overrides(data, snapshot, day_coverage)
    projected_rules_data, adjacency_adjustments = project_emergency_adjacency_rules(data, snapshot)
    projected_rules_data, fixed_daily_adjustments = project_fixed_daily_rules(projected_rules_data, snapshot)
    registered_data = projected_rules_data.model_copy(deep=True)
    for rule in registered_data.constraints:
        if rule.constraint_type.value != 'school_early_finish' or not rule.min_daily_periods:
            continue
        for cid, di in {(cid, di) for cid, di, _ in pupil_daily_working}:
            minimum = minimum_overrides.get((rule.id, cid.rsplit(':', 1)[0], days[di]), rule.min_daily_periods)
            load = sum(pupil_daily_working[cid, di, pi] for pi in range(n))
            if rule.is_hard:
                model.Add(load >= minimum)
            else:
                deficit = model.NewIntVar(0, minimum, f'emergency_min_{rule.id}_{cid}_{di}')
                model.Add(deficit >= minimum-load)
                costs.append(rule.weight*deficit)
                if rule.id in priority_rule_ids: exception_costs.append(rule.weight*deficit)
        # Its common early day stays registered; per-pupil minimums were applied
        # above with the exact selected-day exception and unchanged fixed days.
        rule.min_daily_periods = None
    if data.solver_rules.enforce_max_continuous:
        span = data.solver_rules.max_continuous_hours+1
        for teacher in data.teachers:
            for di in [selected]:
                for start in range(n-span+1): model.Add(sum(teacher_working[teacher.id, di, p] for p in range(start, start+span)) < span)
    if data.solver_rules.enforce_teacher_daily_presence:
        without_pupils = teachers_with_cancelled_day(snapshot)
        for teacher in data.teachers:
            available = available_teacher_days(presence_data or data, teacher.id)
            if assigned_teacher_hours(data, teacher.id) >= len(available):
                for day in available:
                    if day != snapshot.day: continue
                    if day == snapshot.day and teacher.id in set(absent) | without_pupils: continue
                    model.Add(teacher_loads[teacher.id, days.index(day)] + (sum(hourly_excused[teacher.id]) if day == snapshot.day else 0) >= 1)
    def req_period(rid, di, pi): return any_work(model, requirement_cells[rid][di, pi], f"req_{rid}_{di}_{pi}")
    def req_day(rid, di): return any_work(model, [req_period(rid, di, pi) for pi in range(n)], f"req_day_{rid}_{di}")
    context = RegisteredRuleContext(model=model, payload=registered_data, teacher_working=teacher_working, section_working=section_working,
        teacher_daily_loads=teacher_loads, local_teacher_working=local_teacher_working, local_teacher_daily_loads=local_teacher_daily_loads, teacher_transit=teacher_transit, lessons=lessons, lesson_vars=lesson_vars, lesson_options=lesson_options,
        requirement_slot_vars=requirement_cells, requirement_day_active=req_day, requirement_period_active=req_period,
        shadow_ids=set(), day_values=days, num_days=len(days), num_periods=n, teacher_ids=[t.id for t in data.teachers], pupil_daily_working=pupil_daily_working,
        distribution_diagnostics=diagnostic)
    from src.services.emergency_subject_distribution import project_emergency_distribution
    context.distribution_overrides, distribution_adjustments = project_emergency_distribution(data, snapshot)
    from src.services.emergency_cancelled_rules import cancelled_rule_policy
    context.consecutive_minimum_overrides, context.early_finish_empty_days, cancelled_adjustments = cancelled_rule_policy(data, snapshot)
    adjacency_adjustments.extend(cancelled_adjustments)
    context.gap_teacher_ids = {tid for entry in entries for tid in participants(entry)}
    from src.solvers.subject_distribution_constraints import add_subject_distribution
    _, distribution_diagnostics = add_subject_distribution(context)
    diagnostic.extend(distribution_diagnostics)
    costs.extend(add_registered_rules(context))
    if priority_rule_ids:
        from src.solvers.emergency_relaxation_objective import exception_preference_terms
        exception_costs.extend(exception_preference_terms(context, priority_rule_ids))
    if approved_exception_ids:
        from src.solvers.emergency_relaxation_objective import general_policy_exception_terms
        exception_costs.extend(general_policy_exception_terms(context, presence_data or data, snapshot, approved_exception_ids, absent, hourly_excused))
    add_rotation_constraints(model, data, lessons, lesson_vars, len(days), n)
    from src.solvers.emergency_teacher_gaps import teacher_gap_objectives
    teacher_gaps = teacher_gap_objectives(model, data.teachers, teacher_working, selected, n, teacher_transit)
    if data.solver_rules.optimize_first_last_period_distribution:
        costs.extend(teacher_working[t.id, selected, p] for t in data.teachers for p in [0, n-1])
    # Once actual pupil gaps and departure times are fixed by the workflow,
    # this term keeps the remaining lessons as early as the other preferences
    # allow. Registered hard rules remain constraints rather than costs.
    costs.extend(10*pi*var for i in range(fixed_count, len(entries)) for _, pi, var in option_by_index[i])
    movement_terms = []
    for i in range(fixed_count, len(entries)):
        original_pi = entries[i].slot.period-1
        original_vars = [var for _, pi, var in option_by_index[i] if pi == original_pi]
        if not original_vars:
            # A hard availability rule can force this occurrence away from its
            # original period. It is then unconditionally counted as moved;
            # an occurrence with no options still makes the model infeasible.
            movement_terms.append(1)
            continue
        moved = model.NewBoolVar(f"moved_{i}")
        model.Add(moved + original_vars[0] == 1)
        movement_terms.append(moved)
    model.Minimize(sum(costs))
    return SimpleNamespace(model=model, entries=entries, fixed_count=fixed_count, options=option_by_index, option_entries=option_entries,
        coverage=day_coverage, diagnostics=diagnostic, minimum_adjustments=minimum_adjustments,
        horizon_resolution=horizon_resolution, horizon_warnings=horizon_warnings,
        minimum_overrides=minimum_overrides, pupil_gap_total=sum(pupil_gap_vars),
        adjacency_adjustments=adjacency_adjustments,
        fixed_availability_adjustments=fixed_availability,
        fixed_daily_rule_adjustments=fixed_daily_adjustments,
        ignored_preferences=ignored_preferences,
        distribution_adjustments=distribution_adjustments,
        pupil_end_total=sum(pupil_last_periods), movement_total=sum(movement_terms),
        teacher_gap_total=teacher_gaps.total, teacher_gap_maximum=teacher_gaps.maximum,
        optimize_teacher_gaps=data.solver_rules.optimize_teacher_gaps,
        secondary_cost=sum(costs), exception_cost=sum(exception_costs) if priority_rule_ids or approved_exception_ids else None)


def read_day_solution(built, solver):
    result = []
    for i in range(built.fixed_count, len(built.entries)):
        period = next(pi+1 for _, pi, var in built.options[i] if solver.Value(var))
        entry = built.option_entries[i, period-1].model_copy(deep=True)
        entry.slot.period = period
        result.append(entry)
    return result
