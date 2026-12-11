"""Readable exports from a selected archive, without restoring school state."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from src.data_models import EmergencyPlan, SchoolScheduleInput, WeeklySchedule
from src.services.schedule_archive import (
    ARCHIVE_ROOT, ScheduleArchiveError, read_archive_payload, resolve_archive_path,
)


def export_schedule_archive(path, output_path, *, kind, archive_root=None):
    root = (Path(archive_root) if archive_root is not None else ARCHIVE_ROOT).resolve()
    source = resolve_archive_path(path, archive_root=root)
    if kind not in {"base", "emergency"}:
        raise ScheduleArchiveError("Άγνωστος τύπος αποθηκευμένου προγράμματος.")
    if not str(output_path or "").strip():
        raise ScheduleArchiveError("Επίλεξε αρχείο προορισμού για την εξαγωγή.")
    destination = Path(output_path).expanduser().resolve()
    if destination.suffix.lower() != ".xlsx":
        raise ScheduleArchiveError("Η εξαγωγή πρέπει να αποθηκευτεί ως αρχείο .xlsx.")
    if destination.is_relative_to(root):
        raise ScheduleArchiveError("Επίλεξε φάκελο έξω από τα Αποθηκευμένα, ώστε να διατηρηθούν τα αρχικά snapshots.")
    payload = read_archive_payload(source)
    if payload.get("version") != 1:
        raise ScheduleArchiveError("Μη υποστηριζόμενη έκδοση αποθηκευμένου προγράμματος.")
    if payload.get("kind") != kind:
        raise ScheduleArchiveError("Ο τύπος του επιλεγμένου snapshot δεν συμφωνεί με την επιλογή.")
    if not isinstance(payload.get("school_data"), dict):
        raise ScheduleArchiveError("Το snapshot δεν περιέχει τα αποθηκευμένα ονόματα και δεδομένα του σχολείου.")
    # Names, groups, requirements and bell frame all belong to this snapshot.
    data = SchoolScheduleInput.model_validate(payload["school_data"])
    if kind == "base":
        if not isinstance(payload.get("schedule"), dict):
            raise ScheduleArchiveError("Το snapshot δεν περιέχει κανονικό πρόγραμμα.")
        from src.services.excel_export import export_schedule_full
        schedule = WeeklySchedule.model_validate(payload["schedule"])
        contents = export_schedule_full(data, schedule)
    else:
        if not isinstance(payload.get("emergency_plan"), dict):
            raise ScheduleArchiveError("Το snapshot δεν περιέχει έκτακτο πρόγραμμα.")
        from src.services.emergency_excel import export_emergency_plan
        plan = EmergencyPlan.model_validate(payload["emergency_plan"])
        contents = export_emergency_plan(data, plan)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix="." + destination.name + ".", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(contents)
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination


def export_schedule_archive_payload(payload):
    # Unlike a restore, this route never constructs StateManager or saves data.
    try:
        parsed = json.loads(payload) if isinstance(payload, str) else payload
        if not isinstance(parsed, dict) or not str(parsed.get("path") or "").strip():
            raise ScheduleArchiveError("Επίλεξε αποθηκευμένο πρόγραμμα για εξαγωγή.")
        destination = export_schedule_archive(parsed["path"], parsed.get("output_path"), kind=parsed.get("kind"))
    except Exception as exc:
        return {"status": "error", "saved": False, "applied": [], "warnings": [],
                "errors": [f"Αποτυχία εξαγωγής αποθηκευμένου προγράμματος: {exc}"]}
    return {"status": "ok", "saved": False, "errors": [], "warnings": [],
            "applied": [f"Εξήχθη το επιλεγμένο αποθηκευμένο πρόγραμμα: {destination}"],
            "output_path": str(destination), "archive_path": str(parsed["path"])}
