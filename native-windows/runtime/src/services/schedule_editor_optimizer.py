"""Atomic move/adjustment previews from the captured draft; no persistence boundary."""
from copy import deepcopy
import json

from src.data_models import ReplanningRequest,Day
from src.services.action_executor import ActionExecutionResult
from src.services.input_validator import validate_school_input, validation_issue_counts
from src.services.preference_memory import load_preference_memory
from src.services.schedule_editor_workflow import _source, _validation, _move, _check_scope


class EditorSnapshotContext:
    def __init__(self, data):
        self.data = data
        self.preference_memory = load_preference_memory("schedule_memory.json", school_name=data.school_name)

    def get_validation_issues(self, input_data=None):
        return validate_school_input(input_data or self.data)

    def get_validation_issue_counts(self, input_data=None):
        return validation_issue_counts(self.get_validation_issues(input_data))


def _preserve_occurrence_order(incumbent, candidate):
    """Keep retained/pinned occurrences at their editor indices across solver rebuilds."""
    by_id = {a.requirement_id: a for a in candidate.scheduled_assignments}
    ordered = []
    for before in incumbent.scheduled_assignments:
        after = by_id.pop(before.requirement_id, None)
        if after is None:
            continue
        remaining = list(after.entries)
        positions = [None] * len(before.entries)
        for index, entry in enumerate(before.entries):
            match = next((i for i, e in enumerate(remaining) if e.slot == entry.slot), None)
            if match is not None:
                positions[index] = remaining.pop(match)
        for index in range(len(positions)):
            if positions[index] is None and remaining:
                positions[index] = remaining.pop(0)
        after.entries = [e for e in positions if e is not None] + remaining
        ordered.append(after)
    candidate.scheduled_assignments = ordered + list(by_id.values())
    return candidate


def optimize_editor_payload(payload):
    from src.services.timetable_agent_control import _run_solver, _preference_fit_for_schedule
    try:
        value = json.loads(payload) if isinstance(payload, str) else payload
        if not isinstance(value, dict):
            raise ValueError("Μη έγκυρη αίτηση βελτιστοποίησης.")
        data, plan, _, schedule, day = _source(value)
        if plan or value.get("save"):
            raise ValueError("Η αυτόματη προσαρμογή αφορά μόνο προσχέδιο κανονικού προγράμματος.")
        if value.get("move") is not None:
            schedule = _move(value, data, plan, schedule, day)
        moves = value.get("moves") or []
        teacher_ids = value.get("locked_teacher_ids", [])
        from src.services.teacher_schedule_locks import locked_teacher_entries, lock_errors
        teacher_locked = locked_teacher_entries(data,schedule,teacher_ids)
        if not isinstance(moves, list) or (not moves and not teacher_locked):
            raise ValueError("Δεν υπάρχουν χειροκίνητες αλλαγές για κλείδωμα.")
        if value.get("lock_mode", "all") not in {"all", "last"}:
            raise ValueError("Μη έγκυρη επιλογή κλειδώματος αλλαγών.")
        moves = moves[-1:] if value.get("lock_mode") == "last" else moves
        for selected_move in moves:
            schedule = _move(dict(value, move=selected_move), data, plan, schedule, day)
        keys = {(str(m["assignment_id"]), str(m["day"]), int(m["period"])) for m in moves}
        locked = [e for e in schedule.entries() if (e.assignment_id, e.slot.day.value, e.slot.period) in keys]
        if len(locked) != len(keys):
            raise ValueError("Οι αλλαγές για κλείδωμα δεν συμφωνούν με το εμφανιζόμενο draft.")
        user_locked_count = len(locked)
        locked += teacher_locked
        if day:
            locked += [e for e in schedule.entries() if e.slot.day.value != day]
        locked = list({e.model_dump_json():e for e in locked}.values())
        working = deepcopy(data)
        working.base_schedule = schedule.model_copy(deep=True)
        working.sync_legacy_from_core()
        context = EditorSnapshotContext(working)
        request = ReplanningRequest(base_schedule=working.base_schedule,
            affected_day=Day(day) if day else locked[-1].slot.day,
            locked_entries=locked, affected_day_only=bool(day),
            absent_teacher_ids=[], unavailable_room_ids=[])
        updated, execution, generated = _run_solver(context, working,
            ActionExecutionResult(applied=["Αυτόματη προσαρμογή του προσχεδίου — " + (day or "ολόκληρη εβδομάδα") + "."]),
            replanning_request=request, preference_kind="weekly", allow_best_effort_fallback=False, locked_teacher_ids=teacher_ids)
        if not generated or execution.errors:
            raise ValueError("\n".join(execution.errors or ["Δεν βρέθηκε έγκυρη βελτιστοποίηση. Το draft διατηρείται."]))
        updated.base_schedule = _preserve_occurrence_order(schedule, updated.base_schedule)
        _check_scope(schedule, updated.base_schedule, day)
        errors = _validation(data, None, updated.base_schedule)
        errors.extend(lock_errors(schedule,updated.base_schedule,teacher_ids))
        resulting = {(e.assignment_id, e.slot.day.value, e.slot.period) for e in updated.base_schedule.entries()}
        if not keys.issubset(resulting):
            errors.append("Η πρόταση μετακίνησε κλειδωμένη αλλαγή. Το draft διατηρείται.")
        if errors:
            raise ValueError("\n".join(errors[:12]))
        return {"status": "ok", "saved": False, "errors": [], "warnings": execution.warnings,
            "applied": execution.applied, "schedule_generated": True,
            "base_schedule": updated.base_schedule.model_dump(mode="json"),
            "locked_count": user_locked_count, "edit_scope": "day" if day else "week",
            "locked_teacher_ids": teacher_ids, "locked_teacher_entry_count": len(teacher_locked),
            "day": day, "preference_fit": _preference_fit_for_schedule(
                context, updated, updated.base_schedule, candidate_id="editor_draft")}
    except Exception as exc:
        return {"status": "error", "saved": False, "errors": [str(exc)], "warnings": []}
