"""Application checkpoints, never serialized CP-SAT internal search state."""
from __future__ import annotations

import hashlib
from copy import deepcopy
import json
import os
import tempfile
import time
from pathlib import Path

from src.data_models import WeeklySchedule
from src.services.schedule_quality import (hard_schedule_errors, improves_incumbent,
                                          schedule_quality, quality_key)
from src.services.weekly_search_progress import publish_weekly_search_progress

FORMAT_VERSION = 1
INPUT_KEYS = ("school_type", "schedule_frame", "teachers", "subjects", "sections",
              "rooms", "teaching_requirements", "constraints", "solver_rules",
              "director_teacher_id", "deputy_teacher_id")


def improvement_quality(data, schedule):
    from src.services.constraint_compliance import evaluate_constraint_compliance
    from src.services.editable_schedule_rules import active_input
    from src.domain.constraints import unsupported_constraint_guidance
    snapshot = deepcopy(data)
    snapshot.sync_legacy_from_core()
    active = active_input(snapshot)
    weights = {constraint.id: constraint.weight for constraint in active.constraints
               if not constraint.is_hard and unsupported_constraint_guidance(constraint) is None}
    quality = schedule_quality(active, schedule)
    quality["soft_violation_cost"] = sum(weights.get(item.constraint_id, 0) * max(0, item.total-item.satisfied)
                                         for item in evaluate_constraint_compliance(active, schedule))
    if active.teacher_workload_targets:
        from src.services.external_school_calendar import workload_target_quality
        workload = workload_target_quality(active, schedule)
        quality.update(workload)
        quality["soft_violation_cost"] += workload["workload_target_cost"]
        if "weighted_preference_cost" in quality:
            quality["weighted_preference_cost"] += workload["workload_target_cost"]
    return quality


def improves_quality(before, after):
    if before.get('weight_aware_acceptance') or after.get('weight_aware_acceptance'):
        return improves_incumbent(before,after)
    if after.get("soft_violation_cost", 0) > before.get("soft_violation_cost", 0):
        return False
    if improves_incumbent(before, after):
        return True
    # A requested soft rule can improve without changing aggregate gap/load scores.
    cohort_shortfalls = {row["id"]: row["shortfall_squared"] for row in before.get("student_coverage_balance", [])}
    cohorts_preserved = all(row["shortfall_squared"] <= cohort_shortfalls.get(row["id"], row["shortfall_squared"])
                            for row in after.get("student_coverage_balance", []))
    return (quality_key(after) == quality_key(before) and
            cohorts_preserved and
            after.get("soft_violation_cost", 0) < before.get("soft_violation_cost", 0))


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()


def input_fingerprint(data, *, include_runtime=False):
    from src.services.editable_schedule_rules import active_input
    # SchoolScheduleInput.model_copy/model_dump reconcile legacy fields in place.
    # Fingerprinting must neither overwrite a core schedule nor mutate its caller.
    snapshot = deepcopy(data)
    snapshot.sync_legacy_from_core()
    raw = active_input(snapshot).model_dump(mode="json")
    value = {key: raw[key] for key in INPUT_KEYS}
    value.update({key: raw[key] for key in ("external_schools", "external_teaching", "teacher_workload_targets", "teacher_travel") if raw.get(key)})
    from src.services.subject_distribution import POLICY_VERSION
    value["subject_distribution_policy_version"] = POLICY_VERSION
    from src.services.automatic_workload_balance import POLICY_VERSION as BALANCE_POLICY_VERSION
    value["automatic_workload_balance_policy_version"] = BALANCE_POLICY_VERSION
    if not include_runtime:
        value["solver_rules"] = {key: item for key, item in value["solver_rules"].items()
                                 if key not in {"solver_workers", "solver_time_budget_seconds"}}
    return _digest(value)


def schedule_fingerprint(schedule):
    # Entry ordering does not change the timetable.
    return _digest(sorted((entry.model_dump(mode="json") for entry in schedule.entries()),
                          key=lambda entry: json.dumps(entry, sort_keys=True)))


def replanning_fingerprint(replanning_request):
    if replanning_request is None:
        return None
    return _digest({
        "affected_day": getattr(replanning_request.affected_day, "value", replanning_request.affected_day),
        "affected_day_only": bool(replanning_request.affected_day_only),
        "absent_teacher_ids": sorted(replanning_request.absent_teacher_ids),
        "unavailable_room_ids": sorted(replanning_request.unavailable_room_ids),
        "locked_entries": sorted(
            (entry.model_dump(mode="json") for entry in replanning_request.locked_entries),
            key=lambda entry: json.dumps(entry, sort_keys=True),
        ),
    })


def workflow_state(data):
    from src.domain.constraints import unsupported_constraint_guidance
    from src.services.input_validator import validate_school_input
    data = deepcopy(data)
    data.sync_legacy_from_core()
    entries = bool(data.base_schedule.entries())
    errors = hard_schedule_errors(data, data.base_schedule) if entries else []
    if entries:
        errors += [issue.message for issue in validate_school_input(data)
                   if str(getattr(issue.severity, "value", issue.severity)) == "error"]
        errors += [message for constraint in data.constraints
                   if constraint.is_enabled and constraint.is_hard
                   if (message := unsupported_constraint_guidance(constraint))]
    valid = entries and not errors
    return {"status": "ok", "saved": False, "has_schedule": entries,
            "has_valid_schedule": valid, "can_create": not valid,
            "can_improve": entries, "validation_errors": errors[:12],
            "input_fingerprint": input_fingerprint(data, include_runtime=True),
            "schedule_fingerprint": schedule_fingerprint(data.base_schedule)}


def _read(path):
    try:
        value = json.loads(Path(path).read_text())
        return value if isinstance(value, dict) and value.get("version") == FORMAT_VERSION else None
    except (ValueError, OSError):
        return None


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(handle, "w") as stream:
            json.dump(value, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def validated_checkpoint(path, data, *, accepted_schedule=None):
    data = deepcopy(data)
    data.sync_legacy_from_core()
    value = _read(path)
    if not value or value.get("input_fingerprint") != input_fingerprint(data):
        return None
    try:
        schedule = WeeklySchedule.model_validate(value["best_schedule"])
    except (KeyError, ValueError):
        return None
    accepted = accepted_schedule if accepted_schedule is not None else data.base_schedule
    if schedule_fingerprint(accepted) not in {
            value.get("origin_schedule_fingerprint"), schedule_fingerprint(schedule)}:
        return None
    if not schedule.entries() or hard_schedule_errors(data, schedule):
        return None
    return schedule


def record_incumbent(path, data, schedule, *, elapsed_seconds=None, stage_diagnostic=None):
    """Callbacks may only replace the checkpoint with an independently valid improvement."""
    data = deepcopy(data)
    data.sync_legacy_from_core()
    value = _read(path)
    if not value or value.get("input_fingerprint") != input_fingerprint(data):
        return
    if not schedule.entries() or hard_schedule_errors(data, schedule):
        return
    old = value.get("best_schedule")
    quality = improvement_quality(data, schedule)
    if old:
        try:
            previous = WeeklySchedule.model_validate(old)
            if not hard_schedule_errors(data, previous) and not improves_quality(
                    improvement_quality(data, previous), quality):
                return
        except ValueError:
            pass
    value.update(best_schedule=schedule.model_dump(mode="json"), best_quality=quality,
                 best_schedule_fingerprint=schedule_fingerprint(schedule), updated_at=time.time())
    if elapsed_seconds is not None:
        value["elapsed_seconds"] = max(value.get("elapsed_seconds", 0), float(elapsed_seconds))
    if stage_diagnostic:
        # These numbers belong to this stage's global objective, not teacher-level proof.
        value["stage_diagnostic"] = dict(stage_diagnostic, proof_scope="stage_only",
                                         usable_as_optimality_certificate=False)
    else:
        value.pop("stage_diagnostic", None)
    _write(path, value)
    publish_weekly_search_progress(value, has_new_solution=True)


class WeeklySearchJob:
    def __init__(self, manager, data, *, accepted_schedule=None, plan=None, replanning_request=None):
        replanning_key = replanning_fingerprint(replanning_request)
        name = "weekly.json" if replanning_key is None else f"weekly-{replanning_key[:16]}.json"
        self.path = Path(manager.file_path).resolve().parent / "solver_jobs" / name
        self.started = time.monotonic()
        accepted = accepted_schedule if accepted_schedule is not None else manager.data.base_schedule
        old = _read(self.path)
        checkpoint = validated_checkpoint(self.path, data, accepted_schedule=accepted)
        accepted_valid = workflow_state(data)["has_valid_schedule"]
        self.source = "accepted_schedule" if accepted_valid else "fresh"
        if checkpoint is not None and (not accepted_valid or improves_quality(
                improvement_quality(data, data.base_schedule), improvement_quality(data, checkpoint))):
            data.base_schedule = checkpoint
            self.source = "checkpoint"
        elif checkpoint is not None:
            self.source = "checkpoint"
        if not workflow_state(data)["has_valid_schedule"]:
            data.base_schedule = WeeklySchedule()
        data.sync_legacy_from_core()
        same_job = checkpoint is not None or bool(old and not old.get("best_schedule") and
                    old.get("input_fingerprint") == input_fingerprint(data) and
                    old.get("origin_schedule_fingerprint") == schedule_fingerprint(accepted) and
                    old.get("replanning_fingerprint") == replanning_key)
        self.attempts = int(old.get("attempts", 0)) + 1 if same_job else 1
        self.previous_status = old.get("status") if same_job else None
        self.seed = self.attempts
        from src.solvers.base import HAS_ORTOOLS
        hints_available = data.solver_rules.solver_engine == "ortools" and HAS_ORTOOLS and bool(data.base_schedule.entries())
        value = {"version": FORMAT_VERSION, "status": "running",
                 "search_mode": "fresh_hinted_run" if hints_available else "fresh_run",
                 "internal_search_resumed": False, "input_fingerprint": input_fingerprint(data),
                 "origin_schedule_fingerprint": schedule_fingerprint(accepted),
                 "replanning_fingerprint": replanning_key, "attempts": self.attempts,
                 "previous_status": self.previous_status, "source": self.source,
                 "configured_budget_seconds": data.solver_rules.solver_time_budget_seconds or 180,
                 "configured_workers": data.solver_rules.solver_workers, "random_seed": self.seed,
                 "configured_solver_engine": data.solver_rules.solver_engine,
                 "validated_incumbent_available": bool(data.base_schedule.entries()),
                 "elapsed_seconds": 0, "plan": plan or {}, "updated_at": time.time()}
        if data.base_schedule.entries():
            value.update(best_schedule=data.base_schedule.model_dump(mode="json"),
                         best_quality=improvement_quality(data, data.base_schedule),
                         best_schedule_fingerprint=schedule_fingerprint(data.base_schedule))
        _write(self.path, value)
        publish_weekly_search_progress(value)

    def finish(self, data, status):
        record_incumbent(self.path, data, data.base_schedule)
        value = _read(self.path)
        if value:
            value.update(status=status, elapsed_seconds=time.monotonic() - self.started)
            _write(self.path, value)
        return self.receipt()

    def receipt(self):
        value = _read(self.path) or {}
        keys = ("search_mode", "internal_search_resumed", "source", "input_fingerprint",
                "best_schedule_fingerprint", "attempts", "configured_budget_seconds",
                "configured_workers", "elapsed_seconds", "status", "previous_status")
        keys += ("configured_solver_engine", "validated_incumbent_available", "replanning_fingerprint")
        return {key: value.get(key) for key in keys}
