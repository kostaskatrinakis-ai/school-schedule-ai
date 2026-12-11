"""Preview improvements against a retained timetable; commit stays in app control."""
from __future__ import annotations

import json
from copy import deepcopy

from src.data_models import Day, ReplanningRequest, SchoolScheduleInput, WeeklySchedule
from src.services.action_executor import execute_assistant_intent
from src.services.improvement_report import evaluate_requests, plan_description
from src.services.solver_continuation import (WeeklySearchJob, input_fingerprint,
                                               schedule_fingerprint, workflow_state,
                                               improvement_quality, improves_quality)
from src.services.timetable_improvement_plan import plan_improvement, validate_improvement_intent


def _locked_teacher_context(parsed, data, schedule):
    ids = parsed.get("locked_teacher_ids")
    if not ids:
        return None
    if not isinstance(ids, list) or any(not isinstance(item, str) for item in ids):
        raise ValueError("Το κλείδωμα χρειάζεται λίστα πραγματικών ID εκπαιδευτικών.")
    from src.services.constraint_weight_recommendations import origin_digest
    expected_origin = parsed["origin_digest"] if "origin_digest" in parsed else origin_digest(data)
    if expected_origin != origin_digest(data):
        raise ValueError("Τα δεδομένα άλλαξαν μετά το κλείδωμα. Δημιούργησε νέα πρόταση.")
    reference = WeeklySchedule.model_validate(
        parsed["lock_reference_schedule"] if "lock_reference_schedule" in parsed else data.base_schedule.model_dump(mode="json")
    )
    from src.services.teacher_schedule_locks import locked_teacher_entries, lock_errors
    locked_entries = locked_teacher_entries(data, reference, ids)
    initial_errors = lock_errors(reference, schedule, ids)
    if initial_errors:
        raise ValueError("\n".join(initial_errors[:12]))
    if not locked_entries:
        raise ValueError("Δεν υπάρχουν τοποθετήσεις για κλείδωμα εκπαιδευτικών.")
    return {
        "locked_teacher_ids": list(ids),
        "origin_digest": expected_origin,
        "lock_reference_schedule": reference,
        "locked_entries": locked_entries,
    }


def _locked_replanning_request(context, schedule):
    if context is None:
        return None
    return ReplanningRequest(
        base_schedule=schedule.model_copy(deep=True),
        affected_day=Day(context["locked_entries"][0].slot.day.value),
        locked_entries=list(context["locked_entries"]),
        affected_day_only=False,
        absent_teacher_ids=[],
        unavailable_room_ids=[],
    )


def _preview_improvement_candidate(payload, manager, *, engine=None, planning_manager=None,
                               prior_actions=None, proposed_schedule=None):
    from src.services.timetable_agent_control import (_archive_base_schedule_safely,
                                                      _result_payload, _run_solver)
    original = manager.data.model_copy(deep=True)
    try:
        parsed = json.loads(payload or "{}") if isinstance(payload, str) else payload
        if not isinstance(parsed, dict):
            raise ValueError("Μη έγκυρο αίτημα βελτίωσης.")
        parsed = dict(parsed)
        if parsed.get("locked_teacher_ids"):
            from src.services.constraint_weight_recommendations import origin_digest
            parsed.setdefault("origin_digest", origin_digest(original))
            parsed.setdefault("lock_reference_schedule", original.base_schedule.model_dump(mode="json"))
            _locked_teacher_context(parsed, original, proposed_schedule if proposed_schedule is not None else original.base_schedule)
        prompt = str(parsed.get("prompt", parsed.get("instruction", "")) or "").strip()
        if not original.base_schedule.entries() and proposed_schedule is None:
            raise ValueError("Δημιούργησε πρώτα πρόγραμμα. Η Βελτίωση συνεχίζει ένα υπάρχον πρόγραμμα.")
        intent, agent_run = plan_improvement(planning_manager or manager, prompt, engine=engine)
        if input_fingerprint(original, include_runtime=True) != input_fingerprint(manager.data, include_runtime=True) or (
                schedule_fingerprint(original.base_schedule) != schedule_fingerprint(manager.data.base_schedule)):
            raise ValueError("Τα στοιχεία άλλαξαν κατά τον σχεδιασμό. Ζήτησε νέα πρόταση.")
        if intent.needs_clarification:
            return _result_payload(status="needs_attention", state_manager=manager, extra={
                "needs_clarification": True, "clarification_question": intent.clarification_question,
                "message": intent.clarification_question, "agent_run": agent_run})
        raw_intent = intent.model_dump(mode="json", exclude_none=True)
        raw_intent["actions"] = list(prior_actions or []) + raw_intent["actions"]
        intent = validate_improvement_intent(raw_intent, original)
        candidate, execution = execute_assistant_intent(original, intent)
        # An empty plan returns its input unchanged. Never let the solver or
        # checkpoint assignment mutate the captured origin used for acceptance.
        candidate = deepcopy(candidate)
        if proposed_schedule is not None:
            candidate.base_schedule = proposed_schedule.model_copy(deep=True)
            candidate.sync_legacy_from_core()
        lock_context = _locked_teacher_context(parsed, original, candidate.base_schedule)
        replanning_request = _locked_replanning_request(lock_context, candidate.base_schedule)
        plan = intent.model_dump(mode="json", exclude_none=True)
        if not str(plan.get("assistant_text") or "").strip():
            plan["assistant_text"] = plan_description(plan, candidate)
        job = WeeklySearchJob(manager, candidate, accepted_schedule=original.base_schedule, plan=plan,
                              replanning_request=replanning_request)
        candidate, execution, generated = _run_solver(manager, candidate, execution,
                                                       replanning_request=replanning_request,
                                                       allow_best_effort_fallback=False,
                                                       continuation_job=job,
                                                       locked_teacher_ids=(lock_context or {}).get("locked_teacher_ids"))
        if generated and not execution.errors and lock_context is not None:
            from src.services.teacher_schedule_locks import lock_errors
            execution.errors.extend(lock_errors(lock_context["lock_reference_schedule"], candidate.base_schedule,
                                               lock_context["locked_teacher_ids"]))
        continuation = job.finish(candidate, "completed" if generated and not execution.errors else "failed")
    except (ValueError, OSError) as exc:
        return _result_payload(status="needs_attention", state_manager=manager, errors=[str(exc)],
                               extra={"schedule_generated": False, "message": str(exc),
                                      "baseline_preserved": True})
    raw_candidate = candidate.model_dump(mode="json") if generated and not execution.errors else None
    extra = {"schedule_generated": raw_candidate is not None,
             "base_schedule": candidate.base_schedule.model_dump(mode="json") if raw_candidate else None,
             "candidate_data": raw_candidate, "baseline_preserved": True,
             "solver_plan": plan, "agent_run": agent_run,
             "request_evaluation": evaluate_requests(original, candidate, plan) if raw_candidate else [],
             "continuation": continuation,
             "best_quality": improvement_quality(candidate, candidate.base_schedule) if raw_candidate else None,
             "message": "Η αναζήτηση ολοκληρώθηκε. Το αποθηκευμένο πρόγραμμα διατηρείται μέχρι την αποδοχή.",
             "schedule_workflow": workflow_state(manager.data)}
    if raw_candidate is not None:
        raw_candidate["_improvement_proposal"] = {
            "origin_input_fingerprint": input_fingerprint(original, include_runtime=True),
            "origin_schedule_fingerprint": schedule_fingerprint(original.base_schedule),
            "proposed_input_fingerprint": input_fingerprint(candidate, include_runtime=True),
            "proposed_schedule_fingerprint": schedule_fingerprint(candidate.base_schedule),
            "plan": plan}
        _archive_base_schedule_safely(candidate, "generated_base_candidate", "Πρόταση βελτίωσης",
                                     schedule=candidate.base_schedule)
        if lock_context is not None:
            reference = lock_context["lock_reference_schedule"].model_dump(mode="json")
            extra.update(locked_teacher_ids=lock_context["locked_teacher_ids"],
                         origin_digest=lock_context["origin_digest"],
                         lock_reference_schedule=reference)
            extra["candidate"] = {
                "base_schedule": extra["base_schedule"],
                "candidate_data": raw_candidate,
                "locked_teacher_ids": lock_context["locked_teacher_ids"],
                "origin_digest": lock_context["origin_digest"],
                "lock_reference_schedule": reference,
            }
    return _result_payload(status="ok" if raw_candidate is not None else "needs_attention",
                           state_manager=manager, saved=False, applied=execution.applied,
                           warnings=execution.warnings, errors=execution.errors,
                           extra=extra)



def improve_schedule_candidate(payload, manager, *, engine=None, planning_manager=None,
                               prior_actions=None, proposed_schedule=None):
    """Legacy preview by default; the explicit native action may atomically activate."""
    from copy import deepcopy
    from src.services.schedule_quality import normalize_schedule_payload, hard_schedule_errors
    from src.services.timetable_agent_control import _result_payload, accept_schedule_candidate_payload
    from src.services.improvement_report import preference_comparison
    try:
        parsed = json.loads(payload or '{}') if isinstance(payload, str) else payload
        if not isinstance(parsed, dict):
            raise ValueError('Μη έγκυρο αίτημα βελτίωσης.')
        if 'auto_apply' in parsed and type(parsed['auto_apply']) is not bool:
            raise ValueError('Η αυτόματη αποθήκευση χρειάζεται ρητή επιλογή true ή false.')
        automatic = parsed.get('auto_apply') is True
        has_source = any(key in parsed for key in ('candidate_data', 'input_data', 'base_schedule', 'candidate'))
        if not automatic and not has_source:
            return _preview_improvement_candidate(payload, manager, engine=engine, planning_manager=planning_manager,
                                                   prior_actions=prior_actions, proposed_schedule=proposed_schedule)
        request = dict(parsed)
        nested = parsed.get('candidate')
        if isinstance(nested, dict):
            request = {**nested, **{key: value for key, value in parsed.items() if key != 'candidate'}}
        original = deepcopy(manager.data)
        original.sync_legacy_from_core()
        raw_source = request.get('candidate_data') or request.get('input_data')
        source_data = SchoolScheduleInput.model_validate(raw_source) if raw_source else deepcopy(original)
        schedule = normalize_schedule_payload(source_data, request['base_schedule']) if request.get('base_schedule') else source_data.base_schedule
        source_data.base_schedule = schedule
        source_data.sync_legacy_from_core()
        prior = list(prior_actions or [])
        if raw_source and isinstance(raw_source, dict) and raw_source.get('_improvement_proposal'):
            validate_proposal_origin(raw_source, source_data, original, proposed_schedule=schedule)
            prior = raw_source['_improvement_proposal']['plan'].get('actions', [])
        elif input_fingerprint(source_data, include_runtime=True) != input_fingerprint(original, include_runtime=True):
            raise ValueError('Τα στοιχεία άλλαξαν μετά την πρόταση. Δημιούργησε νέα προεπισκόπηση πριν τη βελτίωση.')
        if not schedule.entries() or hard_schedule_errors(source_data, schedule):
            raise ValueError('Δεν υπάρχει πλήρες έγκυρο πρόγραμμα για βελτίωση. Η τρέχουσα πρόταση διατηρείται χωρίς αλλαγή.')
        # A stale displayed proposal must never displace a better accepted result.
        if (original.base_schedule.entries() and not hard_schedule_errors(source_data, original.base_schedule)
                and improves_quality(improvement_quality(source_data, schedule), improvement_quality(source_data, original.base_schedule))):
            schedule = original.base_schedule.model_copy(deep=True)
            source_data.base_schedule = schedule
            source_data.sync_legacy_from_core()
        starting = schedule.model_copy(deep=True)
        origin_input = input_fingerprint(original, include_runtime=True)
        origin_schedule = schedule_fingerprint(original.base_schedule)
        if request.get('locked_teacher_ids'):
            from src.services.constraint_weight_recommendations import origin_digest
            request.setdefault('origin_digest', origin_digest(original))
            request.setdefault('lock_reference_schedule', starting.model_dump(mode='json'))
            _locked_teacher_context(request, original, starting)

        class PreviewManager:
            data = source_data
            def load_data(self):
                current = manager.load_data()
                if input_fingerprint(current, include_runtime=True) != origin_input or schedule_fingerprint(current.base_schedule) != origin_schedule:
                    raise ValueError('Τα στοιχεία άλλαξαν κατά τη βελτίωση. Η πρόταση παραμένει διαθέσιμη.')
                return deepcopy(self.data)

        result = _preview_improvement_candidate(request, manager, engine=engine,
                  planning_manager=planning_manager or PreviewManager(), prior_actions=prior, proposed_schedule=starting)
        result.update(saved=False, schedule_activated=False, improved=False)
        if not result.get('schedule_generated') or not result.get('candidate_data'):
            result.update(improvement_status='failed', candidate_recoverable=True,
                          base_schedule=starting.model_dump(mode='json'),
                          candidate_data=raw_source or source_data.model_dump(mode='json'),
                          message='Δεν ολοκληρώθηκε η βελτίωση. Δεν έγινε αποθήκευση· το αρχικό πρόγραμμα και η ανακτήσιμη πρόταση διατηρούνται.')
            return result
        candidate = SchoolScheduleInput.model_validate(result['candidate_data'])
        final = candidate.base_schedule
        errors = hard_schedule_errors(candidate, final)
        if errors:
            raise ValueError('Η νέα πρόταση παραβιάζει υποχρεωτικούς κανόνες: ' + '\n'.join(errors[:8]))
        improved = improves_quality(improvement_quality(candidate, starting), improvement_quality(candidate, final))
        if not improved and schedule_fingerprint(final) != schedule_fingerprint(starting):
            # Keep the exact selected incumbent on ties and regressions.
            if hard_schedule_errors(candidate, starting):
                raise ValueError('Δεν βρέθηκε βελτίωση που διατηρεί τους υποχρεωτικούς κανόνες.')
            candidate.base_schedule = starting.model_copy(deep=True)
            candidate.sync_legacy_from_core()
            final = candidate.base_schedule
        raw = candidate.model_dump(mode='json')
        metadata = dict(result['candidate_data']['_improvement_proposal'])
        metadata.update(proposed_schedule_fingerprint=schedule_fingerprint(final),
                        source_schedule=starting.model_dump(mode='json'),
                        source_schedule_fingerprint=schedule_fingerprint(starting))
        raw['_improvement_proposal'] = metadata
        report = preference_comparison(candidate, starting, final)
        result.update(candidate_data=raw, base_schedule=final.model_dump(mode='json'), candidate_recoverable=True,
                      improved=improved, improvement_status='improved' if improved else 'unchanged',
                      improvement_report=report)
        if isinstance(result.get('candidate'), dict):
            result['candidate'].update(candidate_data=raw, base_schedule=result['base_schedule'])
        before, after = report['before'], report['after']
        summary = (f" Προτιμήσεις που ικανοποιούνται πλήρως: {before['satisfied']}/{before['total']} → "
                   f"{after['satisfied']}/{after['total']}. Σταθμισμένο κόστος παραβιάσεων: "
                   f"{before['weighted_cost']:g} → {after['weighted_cost']:g}. Κενά εκπαιδευτικών: "
                   f"{before['teacher_gap_periods']} → {after['teacher_gap_periods']}.") if before['total'] else ''
        result['message'] = ('Βρέθηκε ελεγμένη βελτίωση.' if improved else 'Δεν βρέθηκε περαιτέρω βελτίωση· διατηρήθηκε το καλύτερο διαθέσιμο πρόγραμμα.') + summary
        if not automatic:
            return result
        # Re-read immediately before activation; StateManager.save_data retains
        # its revision CAS, so edits racing this check are rejected as well.
        current = manager.load_data()
        if input_fingerprint(current, include_runtime=True) != origin_input or schedule_fingerprint(current.base_schedule) != origin_schedule:
            result.update(status='needs_attention', improvement_status='stale',
                          message='Τα δεδομένα άλλαξαν κατά την αναζήτηση. Δεν έγινε αποθήκευση· η ελεγμένη πρόταση διατηρείται για ανάκτηση.' + summary)
            return result
        manager.data = current
        saved_valid = bool(current.base_schedule.entries()) and not hard_schedule_errors(candidate, current.base_schedule)
        should_save = (not saved_valid or improves_quality(improvement_quality(candidate, current.base_schedule),
                                                          improvement_quality(candidate, final)))
        if not should_save or schedule_fingerprint(current.base_schedule) == schedule_fingerprint(final):
            result['message'] += ' Το ήδη αποθηκευμένο πρόγραμμα παραμένει ενεργό.'
            return result
        if saved_valid:
            result['activation_report'] = preference_comparison(candidate, current.base_schedule, final)
        accepted = accept_schedule_candidate_payload({**request, 'candidate_data': raw,
                                                      'base_schedule': final.model_dump(mode='json')}, state_manager=manager)
        if accepted.get('saved') is True and accepted.get('schedule_activated') is True:
            result.update(status='ok', saved=True, schedule_activated=True, baseline_preserved=False,
                          previous_schedule_archive=accepted.get('previous_schedule_archive'))
            result['message'] = ('Η βελτίωση αποθηκεύτηκε και είναι ενεργή.' if improved else
                                 'Δεν βρέθηκε περαιτέρω βελτίωση. Η καλύτερη υπάρχουσα πρόταση αποθηκεύτηκε και είναι ενεργή.') + summary
            from src.services.improvement_report import persist_improvement_result
            try:
                persist_improvement_result(manager, result)
            except OSError:
                result.setdefault('warnings', []).append('Το πρόγραμμα αποθηκεύτηκε, αλλά η σύνοψη δεν μπόρεσε να διατηρηθεί για το επόμενο άνοιγμα.')
        else:
            result.update(status='needs_attention', improvement_status='save_failed',
                          errors=accepted.get('errors', []),
                          message='Η αποθήκευση δεν ολοκληρώθηκε. Η ελεγμένη πρόταση διατηρείται για ανάκτηση και το αποθηκευμένο πρόγραμμα δεν αντικαταστάθηκε.' + summary)
        return result
    except (ValueError, KeyError, TypeError, OSError) as exc:
        return _result_payload(status='needs_attention', state_manager=manager, errors=[str(exc)],
                extra={'schedule_generated': False, 'schedule_activated': False, 'improved': False,
                       'improvement_status': 'failed', 'baseline_preserved': True, 'message': str(exc)})


def validate_proposal_origin(raw, candidate, current, *, proposed_schedule=None):
    """Reject stale proposals and replay the restricted plan at acceptance."""
    metadata = raw.get("_improvement_proposal") if isinstance(raw, dict) else None
    if metadata is None:
        return False
    if not isinstance(metadata, dict) or (
            metadata.get("origin_input_fingerprint") != input_fingerprint(current, include_runtime=True) or
            metadata.get("origin_schedule_fingerprint") != schedule_fingerprint(current.base_schedule) or
            metadata.get("proposed_input_fingerprint") != input_fingerprint(candidate, include_runtime=True) or
            metadata.get("proposed_schedule_fingerprint") != schedule_fingerprint(
                proposed_schedule if proposed_schedule is not None else candidate.base_schedule)):
        raise ValueError("Τα στοιχεία ή το πρόγραμμα άλλαξαν μετά την πρόταση. Δεν αποθηκεύτηκε αλλαγή.")
    intent = validate_improvement_intent(metadata.get("plan"), current)
    expected, result = execute_assistant_intent(current, intent)
    if result.errors or result.needs_clarification or expected.solver_rules != candidate.solver_rules:
        raise ValueError("Η πρόταση δεν συμφωνεί με το ελεγμένο σχέδιο βελτίωσης.")
    immutable = set(type(expected).model_fields) - {"constraints", "base_schedule", "assignments"}
    for field in immutable:
        if getattr(expected, field) != getattr(candidate, field):
            raise ValueError("Η πρόταση αλλάζει στοιχεία πέρα από το ελεγμένο σχέδιο βελτίωσης.")
    existing = {constraint.id: constraint for constraint in current.constraints}
    if any(existing.get(constraint.id) != constraint for constraint in candidate.constraints if constraint.id in existing):
        raise ValueError("Η πρόταση αλλάζει υπάρχοντα περιορισμό.")
    if not set(existing) <= {constraint.id for constraint in candidate.constraints}:
        raise ValueError("Η πρόταση αφαιρεί υπάρχοντα περιορισμό.")
    def semantics(constraints):
        return sorted(json.dumps(item.model_dump(mode="json", exclude={"id"}), sort_keys=True)
                      for item in constraints)
    if semantics(expected.constraints) != semantics(candidate.constraints):
        raise ValueError("Οι νέοι περιορισμοί δεν συμφωνούν με το ελεγμένο σχέδιο.")
    from src.services.schedule_quality import hard_schedule_errors
    schedule = proposed_schedule if proposed_schedule is not None else candidate.base_schedule
    if metadata.get("source_schedule") is not None:
        source = WeeklySchedule.model_validate(metadata["source_schedule"])
        if (metadata.get("source_schedule_fingerprint") != schedule_fingerprint(source) or
                hard_schedule_errors(candidate, source)):
            raise ValueError("Η αφετηρία της βελτίωσης δεν είναι έγκυρη για τα τρέχοντα στοιχεία.")
        if (schedule_fingerprint(schedule) != schedule_fingerprint(source) and
                not improves_quality(improvement_quality(candidate, source), improvement_quality(candidate, schedule))):
            raise ValueError("Η πρόταση δεν βελτιώνει το αρχικό εμφανιζόμενο πρόγραμμα.")
    if (not hard_schedule_errors(candidate, current.base_schedule) and
            schedule_fingerprint(schedule) != schedule_fingerprint(current.base_schedule) and
            not improves_quality(improvement_quality(candidate, current.base_schedule), improvement_quality(candidate, schedule))):
        raise ValueError("Η πρόταση δεν βελτιώνει το έγκυρο πρόγραμμα χωρίς υποβάθμιση. Το αποθηκευμένο πρόγραμμα διατηρείται.")
    return True


def refine_improvement_candidate(payload, manager):
    from src.services.timetable_agent_control import _result_payload
    from src.services.schedule_quality import normalize_schedule_payload, hard_schedule_errors
    try:
        parsed = json.loads(payload or "{}") if isinstance(payload, str) else payload
        if not isinstance(parsed, dict):
            raise ValueError("Μη έγκυρη πρόταση για βελτίωση.")
        raw = parsed.get("candidate_data") or parsed.get("input_data")
        candidate = SchoolScheduleInput.model_validate(raw) if raw else manager.data.model_copy(deep=True)
        schedule = normalize_schedule_payload(candidate, parsed["base_schedule"]) if parsed.get("base_schedule") else candidate.base_schedule
        candidate.base_schedule = schedule
        candidate.sync_legacy_from_core()
        if raw and isinstance(raw, dict) and raw.get("_improvement_proposal"):
            validate_proposal_origin(raw, candidate, manager.data)
            prior = raw["_improvement_proposal"]["plan"].get("actions", [])
        else:
            if input_fingerprint(candidate, include_runtime=True) != input_fingerprint(manager.data, include_runtime=True):
                raise ValueError("Τα στοιχεία άλλαξαν μετά την πρόταση. Ζήτησε νέα προεπισκόπηση.")
            prior = []
        if not schedule.entries() or hard_schedule_errors(candidate, schedule):
            raise ValueError("Η πρόταση δεν είναι έγκυρη για τα τρέχοντα στοιχεία.")
        origin_input = input_fingerprint(manager.data, include_runtime=True)
        origin_schedule = schedule_fingerprint(manager.data.base_schedule)

        class PreviewManager:
            data = candidate
            def load_data(self):
                current = manager.load_data()
                if (input_fingerprint(current, include_runtime=True) != origin_input or
                        schedule_fingerprint(current.base_schedule) != origin_schedule):
                    raise ValueError("Τα στοιχεία άλλαξαν κατά τη βελτίωση της πρότασης.")
                return self.data.model_copy(deep=True)

        feedback = str(parsed.get("feedback", "") or "").strip()
        if not feedback:
            raise ValueError("Γράψε οδηγία για τη βελτίωση της πρότασης.")
        request = {"prompt": feedback}
        for key in ("locked_teacher_ids", "origin_digest", "lock_reference_schedule"):
            if parsed.get(key) is not None:
                request[key] = parsed[key]
        return improve_schedule_candidate(request, manager,
                                           planning_manager=PreviewManager(), prior_actions=prior,
                                           proposed_schedule=schedule)
    except (ValueError, KeyError, TypeError) as exc:
        return _result_payload(status="needs_attention", state_manager=manager, errors=[str(exc)],
                               extra={"schedule_generated": False, "baseline_preserved": True})


def activate_improvement_checkpoint(manager):
    """Activate an already completed, matching, better checkpoint; never solve."""
    from copy import deepcopy
    from pathlib import Path
    from src.services.solver_continuation import _read
    from src.services.schedule_quality import hard_schedule_errors
    from src.services.improvement_report import preference_comparison, persist_improvement_result
    from src.services.timetable_agent_control import accept_schedule_candidate_payload, _result_payload
    result = {'saved': False, 'schedule_activated': False, 'improved': False,
              'improvement_status': 'failed', 'baseline_preserved': True}
    try:
        original = deepcopy(manager.data); original.sync_legacy_from_core()
        path = Path(manager.file_path).resolve().parent / 'solver_jobs' / 'weekly.json'
        checkpoint = _read(path)
        if not checkpoint or checkpoint.get('status') != 'completed' or checkpoint.get('replanning_fingerprint'):
            raise ValueError('Δεν υπάρχει ολοκληρωμένη συμβατή βελτίωση για ενεργοποίηση.')
        plan = checkpoint.get('plan') or {'actions': []}
        intent = validate_improvement_intent(plan, original)
        candidate, execution = execute_assistant_intent(original, intent)
        # An empty plan returns its input unchanged. Never let the solver or
        # checkpoint assignment mutate the captured origin used for acceptance.
        candidate = deepcopy(candidate)
        # Validate the same captured snapshot whose completion and plan were checked.
        # A new search may atomically replace weekly.json while activation proceeds.
        schedule = WeeklySchedule.model_validate(checkpoint['best_schedule'])
        compatible_origin = schedule_fingerprint(original.base_schedule) in {
            checkpoint.get('origin_schedule_fingerprint'), schedule_fingerprint(schedule)}
        if (checkpoint.get('input_fingerprint') != input_fingerprint(candidate)
                or not compatible_origin or not schedule.entries()
                or execution.errors or hard_schedule_errors(candidate, schedule)):
            raise ValueError('Η αποθηκευμένη βελτίωση δεν συμφωνεί με τα τρέχοντα στοιχεία ή τους υποχρεωτικούς κανόνες.')
        saved_valid = bool(original.base_schedule.entries()) and not hard_schedule_errors(candidate, original.base_schedule)
        if saved_valid and not improves_quality(improvement_quality(candidate, original.base_schedule), improvement_quality(candidate, schedule)):
            return _result_payload(status='ok', state_manager=manager, extra={**result, 'improvement_status': 'unchanged',
                'message': 'Δεν υπάρχει καλύτερο ολοκληρωμένο αποτέλεσμα· το αποθηκευμένο πρόγραμμα παραμένει ενεργό.'})
        candidate.base_schedule = schedule; candidate.sync_legacy_from_core()
        raw = candidate.model_dump(mode='json')
        raw['_improvement_proposal'] = {
            'origin_input_fingerprint': input_fingerprint(original, include_runtime=True),
            'origin_schedule_fingerprint': schedule_fingerprint(original.base_schedule),
            'proposed_input_fingerprint': input_fingerprint(candidate, include_runtime=True),
            'proposed_schedule_fingerprint': schedule_fingerprint(schedule), 'plan': plan}
        report = preference_comparison(candidate, original.base_schedule, schedule)
        result.update(candidate_data=raw, base_schedule=schedule.model_dump(mode='json'), candidate_recoverable=True,
                      improvement_report=report, improved=True, improvement_status='improved',
                      schedule_generated=True)
        current = manager.load_data()
        if (input_fingerprint(current, include_runtime=True) != input_fingerprint(original, include_runtime=True)
                or schedule_fingerprint(current.base_schedule) != schedule_fingerprint(original.base_schedule)):
            return _result_payload(status='needs_attention', state_manager=manager, extra={**result,
                'improvement_status': 'stale', 'message': 'Τα στοιχεία άλλαξαν. Η βελτίωση διατηρείται χωρίς αποθήκευση.'})
        manager.data = current
        accepted = accept_schedule_candidate_payload({'candidate_data': raw, 'base_schedule': result['base_schedule']}, state_manager=manager)
        if accepted.get('saved') is not True or accepted.get('schedule_activated') is not True:
            return _result_payload(status='needs_attention', state_manager=manager, errors=accepted.get('errors', []),
                extra={**result, 'improvement_status': 'save_failed',
                       'message': 'Η ενεργοποίηση δεν ολοκληρώθηκε. Το αποτέλεσμα παραμένει διαθέσιμο για ανάκτηση.'})
        before, after = report['before'], report['after']
        result.update(saved=True, schedule_activated=True, baseline_preserved=False,
                      previous_schedule_archive=accepted.get('previous_schedule_archive'),
                      message=f"Η ολοκληρωμένη βελτίωση αποθηκεύτηκε και είναι το κύριο ενεργό πρόγραμμα. "
                              f"Προτιμήσεις που ικανοποιούνται πλήρως: {before['satisfied']}/{before['total']} → "
                              f"{after['satisfied']}/{after['total']}. Σταθμισμένο κόστος παραβιάσεων: "
                              f"{before['weighted_cost']:g} → {after['weighted_cost']:g}. Κενά εκπαιδευτικών: "
                              f"{before['teacher_gap_periods']} → {after['teacher_gap_periods']}.")
        try:
            persist_improvement_result(manager, result)
        except OSError:
            result['warnings'] = ['Το πρόγραμμα αποθηκεύτηκε, αλλά η σύνοψη δεν μπόρεσε να διατηρηθεί για το επόμενο άνοιγμα.']
        return _result_payload(status='ok', state_manager=manager, saved=True, extra=result)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        return _result_payload(status='needs_attention', state_manager=manager, errors=[str(exc)],
                               extra={**result, 'message': str(exc)})
