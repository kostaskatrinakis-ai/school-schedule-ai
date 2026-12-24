"""Separate-day preview and verified acceptance; no regular timetable writes."""
import json
import math
import time
import uuid
import re
from types import SimpleNamespace
from ortools.sat.python import cp_model
from src.domain.constraints import is_supported_constraint
from src.data_models import EmergencyPlan
from src.services.editable_schedule_rules import active_constraints
from src.services.emergency_occurrences import schedule_of, snapshot_occurrences, source_digest
from src.services.emergency_rule_audit import rule_label, DAY_NAMES
from src.services.emergency_validation import validate_day_candidate
from src.solvers.emergency_day_model import build_day_model, read_day_solution
from src.services.emergency_diagnostics import infeasible_details
from src.services.school_data_store import SchoolDataError
from src.services.emergency_attendance import validate_absent_sections
from src.services.emergency_progress import publish_progress
from src.services.emergency_absence import emergency_options
from src.services.emergency_duties import attach_emergency_duties
from src.services.emergency_relaxation import approved_input, relaxation_proposal, append_exception_audit
from src.services.emergency_preference_policy import teacher_absence_preferences, preference_summary


def response(manager, *, status, errors=None, warnings=None, applied=None, saved=False, plan=None, **extra):
    from src.services.timetable_agent_control import _result_payload
    if plan:
        extra["emergency_plan"] = plan.model_dump(mode="json")
        duties = plan.validation.get("duty_changes", [])
        if duties:
            warnings = [change["message"] for change in duties] + list(warnings or [])
    return _result_payload(status=status, state_manager=manager, saved=saved, errors=errors, warnings=warnings, applied=applied, extra=extra)


def parse(payload):
    value = json.loads(payload) if isinstance(payload, str) else payload
    if not isinstance(value, dict): raise ValueError("Χρειάζεται έγκυρη επιλογή έκτακτου προγράμματος.")
    return value


def _integer_objective(solver):
    return int(round(solver.ObjectiveValue()))


def _integer_lower_bound(solver, objective):
    return min(objective, int(math.ceil(solver.BestObjectiveBound() - 1e-7)))


def optimize_day_model(built, budget, random_seed=0, workers=1, *, deadline=None):
    """Solve the emergency priorities in strict order within one time budget."""
    phase_specs = [
        ("minimize_actual_pupil_gap_periods", built.pupil_gap_total, 0.55),
        ("minimize_total_pupil_departure_periods", built.pupil_end_total, 0.20),
        ("minimize_moved_surviving_lessons", built.movement_total, 0.15),
        ("apply_remaining_registered_preferences", built.secondary_cost, 0.10),
    ]
    if getattr(built, 'optimize_teacher_gaps', False):
        phase_specs = [
            ("minimize_actual_pupil_gap_periods", built.pupil_gap_total, 0.35),
            ("minimize_total_pupil_departure_periods", built.pupil_end_total, 0.15),
            ("minimize_maximum_teacher_gaps", built.teacher_gap_maximum, 0.15),
            ("minimize_total_teacher_gaps", built.teacher_gap_total, 0.15),
            ("minimize_moved_surviving_lessons", built.movement_total, 0.10),
            ("apply_remaining_registered_preferences", built.secondary_cost, 0.10),
        ]
    if getattr(built, "exception_cost", None) is not None:
        phase_specs = [("minimize_approved_rule_exceptions", built.exception_cost, 0.25)] + [
            (name, objective, fraction * 0.75) for name, objective, fraction in phase_specs]
    started = time.monotonic()
    search_deadline = started + budget if deadline is None else deadline
    records = []
    best_solver = None
    first_failure = None

    for index, (name, objective, _) in enumerate(phase_specs):
        remaining = search_deadline - time.monotonic()
        if remaining <= 0:
            records.append({"name": name, "status": "NOT_RUN", "reason": "time_budget_exhausted"})
            break
        future_reserve = budget * sum(spec[2] for spec in phase_specs[index + 1:])
        phase_budget = min(remaining, max(0.001, remaining - future_reserve))
        built.model.Minimize(objective)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = phase_budget
        solver.parameters.num_search_workers = workers
        solver.parameters.random_seed = random_seed
        solver.parameters.log_search_progress = True
        solver.parameters.log_to_stdout = False
        search_log = []
        actual_workers = []
        def search_event(line):
            match = re.search(r'with (\d+) workers', line)
            if match:
                actual_workers.append(int(match.group(1)))
                publish_progress(state='solving', phase=name, phase_index=index+1, phase_count=len(phase_specs),
                                 workers=workers, reported_workers=int(match.group(1)),
                                 time_budget_seconds=budget)
            if ('num_search_workers:' in line or match) and len(search_log) < 3:
                search_log.append(line.strip())
        solver.log_callback = search_event
        phase_started = time.monotonic()
        publish_progress(state='solving', phase=name, phase_index=index+1, phase_count=len(phase_specs),
                         workers=workers, time_budget_seconds=budget)
        status = solver.Solve(built.model)
        record = {
            "name": name,
            "status": solver.StatusName(status),
            "elapsed_seconds": round(time.monotonic() - phase_started, 6),
            "time_limit_seconds": round(phase_budget, 6),
            "configured_search_workers": solver.parameters.num_search_workers,
            "reported_search_workers": actual_workers[-1] if actual_workers else None,
            "cp_sat_called": True,
            "worker_search_log": search_log,
        }
        if status not in [cp_model.OPTIMAL, cp_model.FEASIBLE]:
            records.append(record)
            if best_solver is None:
                first_failure = status
            break
        achieved = _integer_objective(solver)
        record["objective"] = achieved
        record["best_bound"] = _integer_lower_bound(solver, achieved)
        records.append(record)
        publish_progress(state='phase_completed', phase=name, phase_index=index+1, phase_count=len(phase_specs),
                         workers=workers, status=record['status'], objective=achieved,
                         time_budget_seconds=budget)
        best_solver = solver
        built.model.Add(objective == achieved)
        # Carry the feasible timetable into the next priority; otherwise each
        # phase spends its budget rediscovering an already verified solution.
        if index + 1 < len(phase_specs):
            built.model.ClearHints()
            for variable_index, value in enumerate(solver.ResponseProto().solution):
                built.model.AddHint(built.model.GetIntVarFromProtoIndex(variable_index), value)

    if best_solver is None:
        failure = first_failure if first_failure is not None else cp_model.UNKNOWN
        return SimpleNamespace(
            solver=None, status=failure, status_name=cp_model.CpSolver().StatusName(failure),
            phases=records, optimization={},
        )

    by_name = {row["name"]: row for row in records}
    gap = by_name.get("minimize_actual_pupil_gap_periods", {})
    departure = by_name.get("minimize_total_pupil_departure_periods", {})
    movement = by_name.get("minimize_moved_surviving_lessons", {})
    all_proven = len(records) == len(phase_specs) and all(row["status"] == "OPTIMAL" for row in records)
    optimization = {
        "phases": records,
        "exception_priority": "minimize_approved_rule_exceptions" in by_name,
        "achieved_pupil_gap_periods": gap.get("objective", int(best_solver.Value(built.pupil_gap_total))),
        "pupil_gap_lower_bound": gap.get("best_bound"),
        "pupil_gap_minimum_proven": gap.get("status") == "OPTIMAL",
        "pupil_departure_total": departure.get("objective", int(best_solver.Value(built.pupil_end_total))),
        "pupil_departure_minimum_proven": departure.get("status") == "OPTIMAL",
        "moved_surviving_lessons": movement.get("objective", int(best_solver.Value(built.movement_total))),
        "movement_minimum_proven": movement.get("status") == "OPTIMAL",
        "all_priority_phases_proven": all_proven,
    }
    if hasattr(built, 'teacher_gap_total'):
        for key, phase_name, objective in [
            ('teacher_gap_periods', 'minimize_total_teacher_gaps', built.teacher_gap_total),
            ('maximum_teacher_gap_periods', 'minimize_maximum_teacher_gaps', built.teacher_gap_maximum),
        ]:
            phase = by_name.get(phase_name, {})
            optimization[key] = int(best_solver.Value(objective))
            optimization[key + '_minimum_proven'] = phase.get('status') == 'OPTIMAL'
            optimization[key + '_lower_bound'] = phase.get('best_bound')
    return SimpleNamespace(
        solver=best_solver,
        status=cp_model.OPTIMAL if all_proven else cp_model.FEASIBLE,
        status_name="OPTIMAL" if all_proven else "FEASIBLE",
        phases=records,
        optimization=optimization,
    )


def gap_summary(optimization):
    count = optimization["achieved_pupil_gap_periods"]
    if optimization.get("conservative_pupil_paths"):
        proof = "Ελαχιστοποιήθηκαν" if optimization["pupil_gap_minimum_proven"] else "Περιορίστηκαν"
        return f"{proof} τα πιθανά κενά για όλους τους συνδυασμούς των δηλωμένων ομάδων ({count} περίοδοι πιθανών διαδρομών). Δεν απαιτείται κατάλογος μαθητών. Οι προειδοποιήσεις επίβλεψης αναφέρουν ασφαλή ανώτατα πλήθη."
    nominative = "1 κενή περίοδος μαθητικής ομάδας" if count == 1 else f"{count} κενές περίοδοι μαθητικών ομάδων"
    accusative = "1 κενή περίοδο μαθητικής ομάδας" if count == 1 else f"{count} κενές περιόδους μαθητικών ομάδων"
    if optimization["pupil_gap_minimum_proven"]:
        qualifier = " με προτεραιότητα στον περιορισμό των εγκεκριμένων αποκλίσεων" if optimization.get("exception_priority") else ""
        return f"Ο solver απέδειξε ότι το ελάχιστο είναι {nominative}{qualifier}."
    lower = optimization.get("pupil_gap_lower_bound")
    bound = f" (αποδεδειγμένο κατώτερο όριο {lower})" if lower is not None else ""
    return f"Βρέθηκε εφικτή πρόταση με {accusative}{bound}, χωρίς απόδειξη απόλυτου ελαχίστου εντός του χρόνου."


def generate_emergency(payload, manager, save=False):
    started = time.monotonic()
    try:
        value = parse(payload); day = str(value.get("day") or "")
        absent = sorted(set(value.get("absent_teacher_ids") or [])); closed = sorted(set(value.get("unavailable_room_ids") or []))
        absent_sections = sorted(set(value.get('absent_section_ids') or []))
        partial, extend, target_date = emergency_options(manager.data, value)
        validate_absent_sections(manager.data, absent_sections)
        raw_workers = value.get('solver_workers', 1)
        if isinstance(raw_workers, bool) or raw_workers not in [1, 2, 4, 8]:
            raise ValueError('Επίλεξε 1, 2, 4 ή 8 workers για το έκτακτο.')
        workers = int(raw_workers)
        raw_budget = value.get("time_budget_seconds")
        budget = float(raw_budget if raw_budget is not None else {1:60, 2:180, 4:300, 8:600}[workers])
        if not math.isfinite(budget) or not 0 < budget <= 3600: raise ValueError("Το χρονικό όριο πρέπει να είναι έως 3600 δευτερόλεπτα.")
        publish_progress(state='preparing', workers=workers)
        if set(absent)-{t.id for t in manager.data.teachers} or set(closed)-{r.id for r in manager.data.rooms}:
            raise ValueError("Κάποιος εκπαιδευτικός ή αίθουσα δεν υπάρχει πλέον. Επίλεξε ξανά τις απουσίες.")
        preference_data, _ = teacher_absence_preferences(manager.data, absent, partial)
        unsupported = [rule_label(manager.data, r) for r in active_constraints(preference_data) if not is_supported_constraint(r)]
        if unsupported: raise ValueError("Το έκτακτο δεν μπορεί να αγνοήσει ενεργούς μη υποστηριζόμενους κανόνες: " + "; ".join(unsupported))
        hard_only = [rule_label(manager.data, r) for r in active_constraints(preference_data) if r.constraint_type.value == "teacher_section_day" and not r.is_hard]
        if hard_only: raise ValueError("Αυτός ο τύπος υποστηρίζει μόνο υποχρεωτικό κανόνα: " + "; ".join(hard_only))
        working_data, approval = approved_input(manager.data, value)
        snapshot = snapshot_occurrences(working_data, day, absent, closed, absent_sections, partial, extend)
        built = build_day_model(working_data, snapshot, absent, closed, presence_data=manager.data,
            priority_rule_ids=[key[5:] for key in approval.get('selected_ids', []) if key.startswith('rule:')],
            approved_exception_ids=approval.get('selected_ids', []))
    except (ValueError, TypeError, KeyError) as exc:
        publish_progress(state='failed', status='INVALID_INPUT')
        return response(manager, status="needs_attention", errors=[str(exc)], solver_status="INVALID_INPUT")
    engine = value.get("solver_engine", "ortools")
    if engine not in ("fet", "ortools"):
        return response(manager, status="needs_attention", errors=["Άγνωστη μηχανή έκτακτου."], solver_status="INVALID_INPUT")
    if engine == "fet":
        from src.solvers.fet_periods import solve_day_periods
        if approval:
            return response(manager, status="needs_attention", errors=["Οι προσωρινές εξαιρέσεις απαιτούν OR-Tools."], solver_status="UNSUPPORTED")
        def validate_fet(candidate):
            return validate_day_candidate(working_data, day, absent, closed, candidate, None, absent_sections,
                                          partial, extend, presence_data=manager.data)
        try:
            entries, audit, execution = solve_day_periods(
                working_data, snapshot, built, started + budget, int(value.get("random_seed") or 0), validate_fet)
        except (OSError, ValueError) as exc:
            publish_progress(state="failed", status="NO_VALID_SOLUTION")
            from src.services.emergency_diagnostics import teacher_capacity_diagnostics
            capacity = teacher_capacity_diagnostics(working_data, built, day)
            return response(manager, status="needs_attention", errors=capacity or [str(exc)], solver_status="NO_VALID_SOLUTION",
                            solver_execution=dict(engine="FET", cp_sat_calls=0))
        schedule = schedule_of(entries)
        digest = source_digest(manager.data)
        workers = 1
        execution["time_budget_seconds"] = budget
        status_name = "FEASIBLE"
        phases = []
        optimization = dict(achieved_pupil_gap_periods=audit["pupil_gap_periods"],
            pupil_departure_total=audit["pupil_end_total"], pupil_gap_minimum_proven=False,
            conservative_pupil_paths=audit.get("conservative_pupil_paths", False),
            teacher_gap_periods=audit["teacher_gap_periods"],
            maximum_teacher_gap_periods=audit["maximum_teacher_gap_periods"],
            moved_surviving_lessons=audit["moved_surviving_lessons"], all_priority_phases_proven=False)
    else:
        solved = optimize_day_model(built, budget, int(value.get("random_seed") or 0), workers, deadline=started + budget)
        execution = dict(engine='CP-SAT', configured_workers=workers, time_budget_seconds=budget,
                         cp_sat_calls=sum(bool(p.get('cp_sat_called')) for p in solved.phases),
                         phases=solved.phases)
        solver = solved.solver
        status = solved.status
        status_name = solved.status_name
        if status not in [cp_model.OPTIMAL, cp_model.FEASIBLE]:
            publish_progress(state='failed', workers=workers, status=status_name, time_budget_seconds=budget)
            if status == cp_model.INFEASIBLE:
                horizon = f"έως την {working_data.schedule_frame.periods_per_day}η ώρα" if extend else "μέσα στα αρχικά όρια λήξης των μαθητικών ομάδων"
                diagnostics = [f"Δεν υπάρχει έκτακτο που να διατηρεί όλα τα διαθέσιμα μαθήματα {horizon} και να ικανοποιεί τους υποχρεωτικούς κανόνες. Το ημερήσιο ελάχιστο προσαρμόστηκε μόνο στις πραγματικές απουσίες ή ελλείψεις στελέχωσης."]
                if built.coverage.possible_rows:
                    diagnostics = [f"Δεν υπάρχει πρόταση που να είναι ασφαλής για όλους τους πιθανούς συνδυασμούς των δηλωμένων ομάδων {horizon}, διατηρώντας τα διαθέσιμα μαθήματα και τους υποχρεωτικούς κανόνες. Αυτό δεν αποδεικνύει ότι κάθε συγκεκριμένη σύνθεση μαθητών είναι ανέφικτη. Οι κανόνες των ομάδων παραμένουν υποχρεωτικοί."]
                diagnostics.extend(infeasible_details(working_data, snapshot, built, absent))
                diagnostics.extend(f"{row['label']}, {row['original_period']}η: {row['reason']}." for row in snapshot.changes if row["kind"] in ["cancelled", "support_lost"])
            elif status == cp_model.UNKNOWN:
                diagnostics = [f"Έληξε το όριο των {budget:g} δευτερολέπτων χωρίς εφικτή πρόταση. Αυτό δεν αποδεικνύει ότι η ημέρα είναι ανέφικτη."]
            else: diagnostics = ["Αποτυχία μοντέλου έκτακτου: " + status_name + ". Δεν δημιουργήθηκε πρόταση."]
            preserved_rules = [rule_label(working_data, rule) for rule in active_constraints(working_data) if rule.is_hard]
            return response(manager, status="needs_attention", errors=diagnostics, solver_status=status_name,
                warnings=[row['message'] for row in built.fixed_availability_adjustments + built.fixed_daily_rule_adjustments]
                         + preference_summary(built.ignored_preferences),
                elapsed_seconds=round(time.monotonic()-started, 3), changes=snapshot.changes,
                preserved_rules=preserved_rules, solver_phases=solved.phases, solver_execution=execution,
                relaxation_proposal=relaxation_proposal(manager.data, value) if status == cp_model.INFEASIBLE else None,
                inherited_deviations=[row for row in built.adjacency_adjustments + built.distribution_adjustments
                                      if row['reason'] in ['preexisting_adjacency', 'preexisting_distribution']]
                                      + built.fixed_availability_adjustments + built.fixed_daily_rule_adjustments)
        entries = read_day_solution(built, solver)
        schedule = schedule_of(entries)
        digest = source_digest(manager.data)
        publish_progress(state='validating', workers=workers, time_budget_seconds=budget)
        audit = validate_day_candidate(working_data, day, absent, closed, schedule, None, absent_sections, partial, extend, presence_data=manager.data,
            retained_soft_rule_ids=[key[5:] for key in approval.get('selected_ids', []) if key.startswith('rule:')])
        append_exception_audit(manager.data, value, schedule, audit, approval)
        if audit["errors"]:
            return response(manager, status="needs_attention", errors=audit["errors"], solver_status="VALIDATION_FAILED")
        optimization = dict(solved.optimization)
        optimization["conservative_pupil_paths"] = audit.get("conservative_pupil_paths", False)
        if optimization["achieved_pupil_gap_periods"] != audit["pupil_gap_periods"]:
            return response(manager, status="needs_attention", errors=["Ο έλεγχος των μαθητικών κενών δεν συμφωνεί με τη λύση του solver."], solver_status="VALIDATION_FAILED")
        if optimization.get("pupil_departure_total") is not None and optimization["pupil_departure_total"] != audit["pupil_end_total"]:
            return response(manager, status="needs_attention", errors=["Ο έλεγχος των ωρών λήξης δεν συμφωνεί με τη λύση του solver."], solver_status="VALIDATION_FAILED")
        # The solver labels each original occurrence. The independent audit finds
        # the minimum valid staffing match for repeated, indistinguishable lessons.
        # A time-limited solution may swap those labels without moving a real lesson.
        # First verify the solver's count against its original ordered occurrences;
        # only then report the independently validated, canonical movement count.
        occurrence_movements = sum(original.slot.period != actual.slot.period
                                  for original, actual in zip(snapshot.surviving, entries, strict=True))
        if (optimization.get("moved_surviving_lessons") != occurrence_movements
                or audit["moved_surviving_lessons"] > occurrence_movements):
            return response(manager, status="needs_attention", errors=["Ο έλεγχος των μετακινήσεων δεν συμφωνεί με τη λύση του solver."], solver_status="VALIDATION_FAILED")
        if occurrence_movements != audit["moved_surviving_lessons"]:
            optimization["solver_occurrence_movements"] = occurrence_movements
            optimization["moved_surviving_lessons"] = audit["moved_surviving_lessons"]
            optimization["movement_minimum_proven"] = False
            optimization["all_priority_phases_proven"] = False
            status_name = "FEASIBLE"
        if any(optimization.get(key) != audit[key] for key in ['teacher_gap_periods', 'maximum_teacher_gap_periods']):
            return response(manager, status="needs_attention", errors=["Ο έλεγχος των κενών εκπαιδευτικών δεν συμφωνεί με τη λύση του solver."], solver_status="VALIDATION_FAILED")
        phases = solved.phases
    ledger = audit["changes"]
    removed = sum(row["kind"] == "cancelled" for row in ledger)
    moved_earlier = audit["moved_earlier"]
    moved_later = audit["moved_later"]
    support = sum(row["kind"] == "support_lost" for row in ledger)
    optimization["moved_earlier"] = moved_earlier
    optimization["moved_later"] = moved_later
    proof_message = ("FET · " if engine == "fet" else "") + gap_summary(optimization)
    teacher_message = (f"Κενά εκπαιδευτικών: {audit['teacher_gap_periods']} συνολικά, "
                       f"έως {audit['maximum_teacher_gap_periods']} ανά εκπαιδευτικό. "
                       "Τα μαθητικά κενά και οι ώρες λήξης προηγούνται στη βελτιστοποίηση.")
    messages = [f"{DAY_NAMES.get(day, day)}: {removed} ακυρωμένες ώρες, {moved_earlier} μετακινήσεις νωρίτερα, {moved_later} αργότερα, {support} ώρες χωρίς συνδιδασκαλία ΕΑΕ.",
        proof_message, teacher_message,
        "Ελέγχθηκαν οι μαθητικές ομάδες και όλοι οι ενεργοί κανόνες με τις άλλες ημέρες σταθερές. Το κανονικό πρόγραμμα παραμένει ίδιο."]
    if audit["inherited_deviations"]:
        inherited_summary = f"Καταγεγραμμένες προϋπάρχουσες αποκλίσεις στο έκτακτο: {len(audit['inherited_deviations'])}. " \
            "Αναφέρονται χωριστά και δεν επιδεινώθηκαν. Ο κανόνας της κανονικής εβδομάδας παραμένει αυστηρός."
    soft = [r for r in audit["rules"] if not r["is_hard"] and r["violation_units"]]
    warnings = list(audit["pupil_gap_messages"]) + audit.get("exception_messages", [])
    messages.extend(preference_summary(audit['ignored_preferences']))
    if audit["inherited_deviations"]: warnings.insert(0, inherited_summary)
    warnings.extend(item['message'] for item in audit['adjacency_adjustments'])
    warnings.extend(item['message'] for item in audit['subject_distribution_adjustments'])
    warnings.extend(item['message'] for item in audit['fixed_availability_adjustments'])
    warnings.extend(item['message'] for item in audit['fixed_daily_rule_adjustments'])
    warnings.extend(built.horizon_warnings)
    warnings.extend(r["label"] + f": απόκλιση προτίμησης {r['violation_units']}, βαρύτητα {r['weight']}/100." for r in soft)
    warnings.extend(f"{row['label']}: {row['reason']}." for row in ledger if row["kind"] in {"support_lost", "primary_replaced"})
    for row in audit['daily_minimum_adjustments']:
        reasons = set(row.get('reasons') or ['cancelled_lessons'])
        if 'unfilled_complementary_staffing' in reasons:
            cause = "λόγω ελλιπούς στελέχωσης της συμπληρωματικής ομάδας"
        else:
            cause = "λόγω ακυρωμένων μαθημάτων"
        warnings.append(f"{row['name']}, {DAY_NAMES.get(row['day'], row['day'])}: {cause} το ημερήσιο ελάχιστο προσαρμόστηκε από {row['configured_minimum']} σε {row['effective_minimum']} ώρες.")
    note = str(value.get("note") or "").strip()
    plan = EmergencyPlan(relaxation_approval=approval or None, id="EMG_"+uuid.uuid4().hex[:10].upper(), day=day, absent_teacher_ids=absent,
        absent_section_ids=absent_sections, absent_teacher_periods=partial, allow_day_extension=extend,
        target_date=target_date, supervision_gaps=audit["supervision_gaps"], solver_workers=workers, time_budget_seconds=budget, solver_execution=execution,
        unavailable_room_ids=closed, modified_sections=sorted({row["section_id"] for row in ledger if row["kind"] != "unchanged"}),
        feedback_history=[note] if note else [], diagnostics=[proof_message, teacher_message] + warnings, repaired_schedule=schedule,
        format_version=5 if approval else (4 if partial or extend or target_date else (3 if absent_sections else 2)), source_digest=digest, solver_status=status_name, changes=ledger,
        pupil_coverage=audit["pupil_coverage"], validation={**{k: v for k, v in audit.items() if k not in ["changes", "pupil_coverage"]}, "optimization": optimization})
    attach_emergency_duties(manager.data, plan)
    warnings.extend(row["message"] for row in plan.validation.get("duty_changes", []))
    if save: return accept_emergency({"emergency_plan": plan.model_dump(mode="json")}, manager)
    publish_progress(state='completed', workers=workers, status=status_name, time_budget_seconds=budget)
    return response(manager, status="ok", applied=messages, warnings=warnings, plan=plan,
        solver_status=status_name, solver_phases=phases, optimization=optimization, solver_execution=execution,
        elapsed_seconds=round(time.monotonic()-started, 3), saved=False)


def checked_plan(data, plan):
    unsupported = [rule_label(data, r) for r in active_constraints(data) if not is_supported_constraint(r) or (r.constraint_type.value == "teacher_section_day" and not r.is_hard)]
    if unsupported: raise ValueError("Ενεργοί κανόνες που δεν μπορούν να εφαρμοστούν πιστά: " + "; ".join(unsupported))
    if plan.format_version < 2 or not plan.source_digest:
        raise ValueError("Η παλαιότερη πρόταση χρειάζεται νέα δημιουργία με τους τρέχοντες κανόνες πριν αποθηκευτεί.")
    if plan.solver_status not in ["OPTIMAL", "FEASIBLE"]: raise ValueError("Η πρόταση δεν έχει εφικτή ελεγμένη λύση.")
    if set(plan.absent_teacher_ids)-{t.id for t in data.teachers} or set(plan.unavailable_room_ids)-{r.id for r in data.rooms}:
        raise ValueError("Η πρόταση συνδέεται με εκπαιδευτικό ή αίθουσα που δεν υπάρχει πλέον.")
    validate_absent_sections(data, plan.absent_section_ids)
    partial, extend, _ = emergency_options(data, plan.model_dump(mode="json"))
    if plan.source_digest != source_digest(data):
        raise ValueError("Το κανονικό πρόγραμμα ή οι κανόνες άλλαξαν. Δημιούργησε νέα έκτακτη πρόταση.")
    working_data, approval = approved_input(data, plan.model_dump(mode="json"))
    audit = validate_day_candidate(working_data, plan.day.value, plan.absent_teacher_ids, plan.unavailable_room_ids,
        plan.repaired_schedule, None, plan.absent_section_ids, partial, extend, presence_data=data,
        retained_soft_rule_ids=[key[5:] for key in approval.get('selected_ids', []) if key.startswith('rule:')])
    append_exception_audit(data, plan.model_dump(mode="json"), plan.repaired_schedule, audit, approval)
    if audit["errors"]: raise ValueError("\n".join(audit["errors"]))
    # Receipts and diagnostics are recomputed; client-provided audit metadata is
    # never taken as proof of validity.
    plan = plan.model_copy(deep=True)
    old_optimization = plan.validation.get("optimization") if isinstance(plan.validation, dict) else None
    if isinstance(old_optimization, dict):
        checks = {
            "teacher_gap_periods": audit["teacher_gap_periods"],
            "maximum_teacher_gap_periods": audit["maximum_teacher_gap_periods"],
            "achieved_pupil_gap_periods": audit["pupil_gap_periods"],
            "pupil_departure_total": audit["pupil_end_total"],
            "moved_surviving_lessons": audit["moved_surviving_lessons"],
            "moved_earlier": audit["moved_earlier"],
            "moved_later": audit["moved_later"],
        }
        if any(old_optimization.get(key) is not None and old_optimization[key] != value for key, value in checks.items()):
            raise ValueError("Τα αποθηκευμένα στοιχεία βελτιστοποίησης δεν συμφωνούν με την πρόταση.")
    plan.changes = audit["changes"]; plan.pupil_coverage = audit["pupil_coverage"]
    plan.supervision_gaps = audit["supervision_gaps"]
    plan.validation = {k: v for k, v in audit.items() if k not in ["changes", "pupil_coverage"]}
    if isinstance(old_optimization, dict):
        plan.validation["optimization"] = old_optimization
    # Inherited departures from regular rules must remain visible even when a
    # submitted draft omits its display-only diagnostics.
    messages = [row['message'] for row in audit['adjacency_adjustments'] + audit['subject_distribution_adjustments']
                + audit['fixed_availability_adjustments'] + audit['fixed_daily_rule_adjustments']]
    if audit['inherited_deviations']:
        messages.insert(0, f"Καταγεγραμμένες προϋπάρχουσες αποκλίσεις στο έκτακτο: {len(audit['inherited_deviations'])}. "
                        "Αναφέρονται χωριστά και δεν επιδεινώθηκαν. Ο κανόνας της κανονικής εβδομάδας παραμένει αυστηρός.")
    plan.diagnostics = list(dict.fromkeys(plan.diagnostics + messages + audit.get("exception_messages", [])
                                       + preference_summary(audit['ignored_preferences'])))
    attach_emergency_duties(data, plan)
    return plan


def accept_emergency(payload, manager):
    try:
        value = parse(payload)
        submitted = EmergencyPlan.model_validate(value.get("emergency_plan"))
        plan = checked_plan(manager.data, submitted)
        if "duty_assignments" in submitted.validation and any(
            submitted.validation.get(key) != plan.validation.get(key)
            for key in ("duty_assignments", "duty_changes")
        ):
            raise ValueError("Οι εφημερίες άλλαξαν μετά την προεπισκόπηση. Δημιούργησε νέα έκτακτη πρόταση.")
        data = manager.data.model_copy(deep=True)
        original = value.get("original_plan")
        if original:
            from src.services.record_editing import _matches_snapshot
            existing = next((p for p in data.emergency_plans if p.id == original.get("id")), None)
            if existing is None or not _matches_snapshot(existing.model_dump(mode="json"), original):
                raise ValueError("Το αποθηκευμένο έκτακτο άλλαξε. Επίλεξέ το ξανά πριν αποθηκεύσεις.")
            plan.id = existing.id
            data.emergency_plans = [plan if p.id == existing.id else p for p in data.emergency_plans]
        elif any(p.id == plan.id for p in data.emergency_plans):
            existing = next(p for p in data.emergency_plans if p.id == plan.id)
            if existing != plan: raise ValueError("Υπάρχει διαφορετικό έκτακτο με το ίδιο αναγνωριστικό.")
            return response(manager, status="ok", saved=True, plan=existing, applied=["Το ίδιο έκτακτο είναι ήδη αποθηκευμένο."])
        else: data.emergency_plans.append(plan)
        base_before = manager.data.base_schedule.model_dump(mode="json")
        manager.save_data(data)
        restored = manager.load_data()
        if restored.base_schedule.model_dump(mode="json") != base_before or not any(p == plan for p in restored.emergency_plans):
            raise ValueError("Η επαναφόρτωση δεν επιβεβαίωσε το ξεχωριστό έκτακτο πρόγραμμα.")
        return response(manager, status="ok", saved=True, plan=plan,
            applied=["Το έκτακτο αποθηκεύτηκε χωριστά και επαληθεύτηκε μετά την επαναφόρτωση. Το κανονικό πρόγραμμα παραμένει ίδιο."])
    except (ValueError, TypeError, KeyError, SchoolDataError, OSError) as exc:
        return response(manager, status="error", errors=[str(exc)])


def refine_emergency(payload, manager):
    try:
        value = parse(payload); old = checked_plan(manager.data, EmergencyPlan.model_validate(value.get("emergency_plan")))
        note = str(value.get("feedback") or "").strip()
        if not note: raise ValueError("Συμπλήρωσε σημείωση για τη νέα αναζήτηση.")
        result = generate_emergency({"day": old.day.value, "absent_teacher_ids": old.absent_teacher_ids,
            "absent_section_ids": old.absent_section_ids, "absent_teacher_periods": old.absent_teacher_periods,
            "allow_day_extension": old.allow_day_extension, "target_date": old.target_date, "solver_workers": old.solver_workers,
            "time_budget_seconds": old.time_budget_seconds, "relaxation_approval": old.relaxation_approval,
            "unavailable_room_ids": old.unavailable_room_ids, "note": note, "random_seed": len(old.feedback_history)+1}, manager, save=False)
        if "emergency_plan" in result:
            result["emergency_plan"]["feedback_history"] = old.feedback_history+[note]
            result["applied"].append("Η σημείωση καταγράφηκε. Η νέα αναζήτηση διατηρεί τις ίδιες απουσίες και τους καταχωρημένους κανόνες.")
        return result
    except (ValueError, TypeError, KeyError) as exc:
        return response(manager, status="error", errors=[str(exc)])
