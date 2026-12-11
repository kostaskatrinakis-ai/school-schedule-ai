"""Validate one selected snapshot, preserve the current program, then commit once."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.data_models import EmergencyPlan, SchoolScheduleInput, WeeklySchedule
from src.services.schedule_archive import (
    ScheduleArchiveError, archive_base_schedule, archive_emergency_plan,
    read_archive_bytes, resolve_archive_path, validate_archive_payload,
)


@dataclass(frozen=True)
class ArchiveRestoreResult:
    path: Path
    kind: str
    snapshot_id: str
    changed: bool
    plan: EmergencyPlan | None = None


class ArchiveRestoreStore:
    """Read without StateManager cleanup writes; use the existing atomic store to save."""
    def __init__(self):
        from src.state_manager import DATA_FILE
        from src.services.school_data_store import SchoolDataStore
        self.store = SchoolDataStore(DATA_FILE)
        raw, self._data_revision = self.store.read()
        self.data = SchoolScheduleInput.model_validate(raw)
        self.data.sync_legacy_from_core()

    def save_data(self, data: SchoolScheduleInput) -> None:
        restored = data.model_copy(deep=True)
        restored.sync_legacy_from_core()
        self._data_revision = self.store.write(restored.model_dump(mode="json"), self._data_revision)
        self.data = restored

    def get_validation_issue_counts(self, *, input_data=None):
        from src.services.input_validator import validate_school_input
        counts = {"error": 0, "warning": 0, "info": 0}
        for issue in validate_school_input(input_data or self.data):
            severity = getattr(issue.severity, "value", issue.severity)
            if severity in counts:
                counts[severity] += 1
        return counts


def restore_selected_archive(manager: Any, request: dict[str, Any]) -> ArchiveRestoreResult:
    path = str(request.get("path") or "").strip()
    if not path:
        raise ScheduleArchiveError("Επίλεξε ένα αποθηκευμένο πρόγραμμα.")
    resolved = resolve_archive_path(path)
    raw = resolved.read_bytes()
    snapshot_id = hashlib.sha256(raw).hexdigest()
    expected = str(request.get("expected_snapshot_id") or "")
    if expected and expected != snapshot_id:
        raise ScheduleArchiveError("Το επιλεγμένο αρχείο άλλαξε. Ανανέωσε τη λίστα και επίλεξέ το ξανά.")
    revision = str(request.get("expected_source_revision") or "")
    if revision and revision != getattr(manager, "_data_revision", None):
        raise ScheduleArchiveError("Τα τρέχοντα δεδομένα άλλαξαν. Ανανέωσε τη λίστα πριν από την επαναφορά.")
    payload = read_archive_bytes(raw)
    validate_archive_payload(payload)
    kind = payload["kind"]
    requested_kind = str(request.get("kind") or "").strip().lower()
    if requested_kind and requested_kind != kind:
        raise ScheduleArchiveError("Το ζητούμενο είδος δεν ταιριάζει με το αρχείο.")

    restored = manager.data.model_copy(deep=True)
    plan = None
    if kind == "base":
        schedule = WeeklySchedule.model_validate(payload["schedule"])
        _validate_references(restored, schedule)
        if _schedule_value(schedule) == _schedule_value(restored.base_schedule):
            return ArchiveRestoreResult(resolved, kind, snapshot_id, False)
        restored.base_schedule = schedule
        # A failed backup is fatal. Never replace the current program without it.
        archive_base_schedule(manager.data, action="before_restore_base_schedule",
                              action_label="Αρχειοθέτηση πριν την επαναφορά κανονικού")
    else:
        plan = EmergencyPlan.model_validate(payload["emergency_plan"])
        _validate_references(restored, plan.repaired_schedule, emergency=True)
        existing = next((p for p in restored.emergency_plans if str(p.id) == str(plan.id)), None)
        if existing is not None and _plan_value(plan) == _plan_value(existing):
            return ArchiveRestoreResult(resolved, kind, snapshot_id, False, plan)
        if existing is not None:
            archive_emergency_plan(manager.data, existing, action="before_restore_emergency_schedule",
                                   action_label="Αρχειοθέτηση πριν την επαναφορά έκτακτου")
        restored.emergency_plans = [p for p in restored.emergency_plans if str(p.id) != str(plan.id)] + [plan]
    restored.sync_legacy_from_core()
    # StateManager / SchoolDataStore performs the existing compare-and-swap write.
    manager.save_data(restored)
    return ArchiveRestoreResult(resolved, kind, snapshot_id, True, plan)


def _schedule_value(schedule: WeeklySchedule) -> dict[str, Any]:
    # Input decoding adds empty scaffold rows for unscheduled requirements.
    # They do not constitute a different program or warrant another backup/write.
    value = schedule.model_dump(mode="json")
    value["scheduled_assignments"] = [r for r in value["scheduled_assignments"] if r["entries"]]
    return value


def _plan_value(plan: EmergencyPlan) -> dict[str, Any]:
    value = plan.model_dump(mode="json")
    value["repaired_schedule"] = _schedule_value(plan.repaired_schedule)
    return value


def _validate_references(data: Any, schedule: WeeklySchedule, *, emergency: bool = False) -> None:
    requirements = {str(r.id): r for r in data.teaching_requirements}
    teachers = {str(t.id) for t in data.teachers}
    subjects = {str(s.id) for s in data.subjects}
    sections = {str(s.id) for s in data.sections}
    rooms = {str(r.id) for r in data.rooms}
    days = {d.value if hasattr(d, "value") else str(d) for d in data.schedule_frame.days}
    for row in schedule.scheduled_assignments:
        if str(row.requirement_id) not in requirements:
            raise ScheduleArchiveError("Το πρόγραμμα αναφέρεται σε ανάθεση που δεν υπάρχει πλέον.")
        requirement = requirements[str(row.requirement_id)]
        for entry in row.entries:
            if str(entry.assignment_id) != str(row.requirement_id):
                raise ScheduleArchiveError("Το πρόγραμμα περιέχει ασυνεπή ταυτότητα ανάθεσης.")
            if (str(entry.teacher_id) not in teachers or str(entry.subject_id) not in subjects
                    or str(entry.section_id) not in sections
                    or (entry.co_teacher_id and str(entry.co_teacher_id) not in teachers)
                    or (entry.room_id and str(entry.room_id) not in rooms)):
                raise ScheduleArchiveError("Το πρόγραμμα αναφέρεται σε καταχωρίσεις που δεν υπάρχουν πλέον.")
            # Emergency replacements may intentionally use another teacher.
            if (str(entry.subject_id) != str(requirement.subject_id)
                    or str(entry.section_id) != str(requirement.section_id)
                    or (not emergency and str(entry.teacher_id) != str(requirement.teacher_id))):
                raise ScheduleArchiveError("Οι αναθέσεις έχουν αλλάξει από την αποθήκευση αυτού του προγράμματος.")
            day = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
            if day not in days or not 1 <= int(entry.slot.period) <= data.schedule_frame.periods_per_day:
                raise ScheduleArchiveError("Το ωράριο έχει αλλάξει από την αποθήκευση αυτού του προγράμματος.")
