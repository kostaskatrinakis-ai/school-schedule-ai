"""Timestamped Excel archive and restore helpers for schedules."""
from __future__ import annotations

import json
import re
import hashlib
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Optional

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from src.data_models import EmergencyPlan, SchoolScheduleInput, WeeklySchedule
from src.services.period_times import export_period_label, period_time_range


ARCHIVE_ROOT = Path("schedule_archives")
JSON_SHEET_NAME = "_snapshot_json"
JSON_CHUNK_SIZE = 30000

_DAY_LABELS = {
    "Monday": "Δευτέρα",
    "Tuesday": "Τρίτη",
    "Wednesday": "Τετάρτη",
    "Thursday": "Πέμπτη",
    "Friday": "Παρασκευή",
    "Saturday": "Σάββατο",
    "Sunday": "Κυριακή",
}

_ACTION_LABELS = {
    "generated_base_candidate": "Δημιουργία πρότασης κανονικού",
    "accepted_base_schedule": "Αποδοχή κανονικού",
    "manual_base_schedule_change": "Χειροκίνητη αλλαγή κανονικού",
    "before_delete_base_schedule": "Αρχειοθέτηση πριν τη διαγραφή κανονικού",
    "restored_base_schedule": "Επαναφορά κανονικού",
    "generated_emergency_candidate": "Δημιουργία πρότασης έκτακτου",
    "accepted_emergency_schedule": "Αποδοχή έκτακτου",
    "before_delete_emergency_schedule": "Αρχειοθέτηση πριν τη διαγραφή έκτακτου",
    "restored_emergency_schedule": "Επαναφορά έκτακτου",
}


@dataclass(frozen=True)
class ScheduleArchiveRecord:
    path: Path
    kind: str
    saved_at: str
    action: str
    action_label: str
    school_name: str
    entry_count: int
    plan_id: str = ""
    day: str = ""
    snapshot_id: str = ""

    @property
    def filename(self) -> str:
        return self.path.name

    @property
    def display_saved_at(self) -> str:
        return _display_datetime(self.saved_at)

    def display_label(self) -> str:
        kind_label = "Κανονικό" if self.kind == "base" else "Έκτακτο"
        details = [self.display_saved_at, kind_label, self.action_label]
        if self.day:
            details.append(_DAY_LABELS.get(self.day, self.day))
        if self.plan_id:
            details.append(self.plan_id)
        details.append(f"{self.entry_count} τοποθετήσεις")
        return " | ".join(str(item) for item in details if str(item or "").strip())


class ScheduleArchiveError(ValueError):
    pass


class ScheduleArchiveMissingError(ScheduleArchiveError):
    """A valid archive path whose file was already removed."""


def archive_base_schedule(
    data: SchoolScheduleInput,
    *,
    schedule: Optional[WeeklySchedule] = None,
    action: str = "accepted_base_schedule",
    action_label: str = "",
    archive_root: Path | str | None = None,
) -> Optional[ScheduleArchiveRecord]:
    snapshot_data = data.model_copy(deep=True)
    schedule_to_store = (schedule or snapshot_data.base_schedule).model_copy(deep=True)
    if not schedule_to_store.entries():
        return None

    snapshot_data.base_schedule = schedule_to_store
    snapshot_data.sync_legacy_from_core()
    metadata = _base_metadata(snapshot_data, schedule_to_store, action, action_label)
    payload = {
        "version": 1,
        "kind": "base",
        "metadata": metadata,
        "schedule": schedule_to_store.model_dump(mode="json"),
        "school_data": snapshot_data.model_dump(mode="json"),
    }
    path = _archive_path(metadata, archive_root)
    _write_workbook(path, metadata, _schedule_rows(snapshot_data, schedule_to_store), payload)
    return _record_from_metadata(path, metadata)


def archive_emergency_plan(
    data: SchoolScheduleInput,
    plan: EmergencyPlan,
    *,
    action: str = "accepted_emergency_schedule",
    action_label: str = "",
    archive_root: Path | str | None = None,
) -> Optional[ScheduleArchiveRecord]:
    plan_to_store = plan.model_copy(deep=True)
    if not plan_to_store.repaired_schedule.entries():
        return None

    snapshot_data = data.model_copy(deep=True)
    plan_to_store.sync_legacy_from_core()
    metadata = _emergency_metadata(snapshot_data, plan_to_store, action, action_label)
    payload = {
        "version": 1,
        "kind": "emergency",
        "metadata": metadata,
        "emergency_plan": plan_to_store.model_dump(mode="json"),
        "school_data": snapshot_data.model_dump(mode="json"),
    }
    path = _archive_path(metadata, archive_root)
    _write_workbook(path, metadata, _schedule_rows(snapshot_data, plan_to_store.repaired_schedule), payload)
    return _record_from_metadata(path, metadata)


def list_schedule_archives(
    *,
    kind: str | None = None,
    archive_root: Path | str | None = None,
    invalid_archives: list[str] | None = None,
) -> list[ScheduleArchiveRecord]:
    root = Path(archive_root) if archive_root is not None else ARCHIVE_ROOT
    if not root.exists():
        return []

    records: list[ScheduleArchiveRecord] = []
    for path in root.glob("**/*.xlsx"):
        try:
            verified_path = resolve_archive_path(path, root)
            raw = verified_path.read_bytes()
            payload = read_archive_bytes(raw)
            validate_archive_payload(payload)
            metadata = dict(payload.get("metadata") or {})
            record = _record_from_metadata(path, metadata, snapshot_id=hashlib.sha256(raw).hexdigest())
        except Exception:
            if invalid_archives is not None:
                invalid_archives.append(path.name)
            continue
        if kind and metadata.get("kind") != kind:
            continue
        records.append(record)
    return sorted(records, key=lambda record: (_parse_datetime(record.saved_at).timestamp(), str(record.path)), reverse=True)


def resolve_archive_path(path: Path | str, archive_root: Path | str | None = None) -> Path:
    root = (Path(archive_root) if archive_root is not None else ARCHIVE_ROOT).resolve()
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ScheduleArchiveError("Το αρχείο δεν ανήκει στον φάκελο αποθηκευμένων προγραμμάτων.") from exc
    if resolved.suffix.lower() != ".xlsx":
        raise ScheduleArchiveError("Το αποθηκευμένο πρόγραμμα πρέπει να είναι αρχείο Excel .xlsx.")
    if not resolved.exists():
        raise ScheduleArchiveMissingError("Το αποθηκευμένο πρόγραμμα δεν βρέθηκε.")
    return resolved


def delete_schedule_archive(path: Path | str, archive_root: Path | str | None = None) -> ScheduleArchiveRecord:
    resolved = resolve_archive_path(path, archive_root)
    try:
        payload = read_archive_payload(resolved)
        metadata = dict(payload.get("metadata") or {})
        record = _record_from_metadata(resolved, metadata)
        resolved.unlink()
    except FileNotFoundError as exc:
        # Another confirmed delete can finish between path validation and unlink.
        raise ScheduleArchiveMissingError("Το αποθηκευμένο πρόγραμμα δεν βρέθηκε.") from exc
    return record


def read_archive_payload(path: Path | str) -> dict[str, Any]:
    return read_archive_bytes(Path(path).read_bytes())


def read_archive_bytes(raw: bytes) -> dict[str, Any]:
    """Decode the same bytes whose fingerprint was selected, without rereading a path."""
    workbook = load_workbook(BytesIO(raw), data_only=True, read_only=True)
    try:
        if JSON_SHEET_NAME not in workbook.sheetnames:
            raise ScheduleArchiveError("Το Excel snapshot δεν περιέχει δεδομένα επαναφοράς.")
        sheet = workbook[JSON_SHEET_NAME]
        chunks = [
            str(row[0] or "")
            for row in sheet.iter_rows(min_row=1, max_col=1, values_only=True)
            if row and row[0]
        ]
        if not chunks:
            raise ScheduleArchiveError("Το Excel snapshot έχει κενό payload επαναφοράς.")
        payload = json.loads("".join(chunks))
        if not isinstance(payload, dict):
            raise ScheduleArchiveError("Το Excel snapshot έχει μη έγκυρο payload.")
        return payload
    finally:
        workbook.close()


def validate_archive_payload(payload: dict[str, Any]) -> None:
    metadata = payload.get("metadata")
    if payload.get("version") != 1 or not isinstance(metadata, dict):
        raise ScheduleArchiveError("Το αποθηκευμένο πρόγραμμα έχει μη υποστηριζόμενη μορφή.")
    kind = payload.get("kind")
    if kind not in {"base", "emergency"} or metadata.get("kind") != kind:
        raise ScheduleArchiveError("Το αποθηκευμένο πρόγραμμα έχει ασυνεπή τύπο.")
    if _parse_datetime(str(metadata.get("saved_at") or "")) is None:
        raise ScheduleArchiveError("Το αποθηκευμένο πρόγραμμα δεν έχει έγκυρη ημερομηνία και ώρα.")
    if kind == "base":
        schedule = WeeklySchedule.model_validate(payload.get("schedule"))
    else:
        plan = EmergencyPlan.model_validate(payload.get("emergency_plan"))
        if not str(plan.id).strip():
            raise ScheduleArchiveError("Το έκτακτο πρόγραμμα δεν έχει ταυτότητα.")
        schedule = plan.repaired_schedule
    if not schedule.entries():
        raise ScheduleArchiveError("Το αποθηκευμένο πρόγραμμα δεν περιέχει τοποθετήσεις.")


def restore_base_schedule_archive(
    data: SchoolScheduleInput,
    path: Path | str,
) -> SchoolScheduleInput:
    payload = read_archive_payload(path)
    if payload.get("kind") != "base":
        raise ScheduleArchiveError("Το επιλεγμένο Excel δεν είναι κανονικό πρόγραμμα.")
    schedule_payload = payload.get("schedule")
    if not schedule_payload:
        raise ScheduleArchiveError("Το Excel δεν περιέχει κανονικό πρόγραμμα για επαναφορά.")
    restored = data.model_copy(deep=True)
    restored.base_schedule = WeeklySchedule.model_validate(schedule_payload)
    restored.sync_legacy_from_core()
    return restored


def restore_emergency_plan_archive(
    data: SchoolScheduleInput,
    path: Path | str,
) -> tuple[SchoolScheduleInput, EmergencyPlan]:
    payload = read_archive_payload(path)
    if payload.get("kind") != "emergency":
        raise ScheduleArchiveError("Το επιλεγμένο Excel δεν είναι έκτακτο πρόγραμμα.")
    plan_payload = payload.get("emergency_plan")
    if not plan_payload:
        raise ScheduleArchiveError("Το Excel δεν περιέχει έκτακτο πρόγραμμα για επαναφορά.")
    plan = EmergencyPlan.model_validate(plan_payload)
    restored = data.model_copy(deep=True)
    replaced = False
    for index, existing in enumerate(restored.emergency_plans):
        if str(existing.id) == str(plan.id):
            restored.emergency_plans[index] = plan
            replaced = True
            break
    if not replaced:
        restored.emergency_plans.append(plan)
    restored.sync_legacy_from_core()
    return restored, plan


def _base_metadata(
    data: SchoolScheduleInput,
    schedule: WeeklySchedule,
    action: str,
    action_label: str,
) -> dict[str, Any]:
    saved_at = _now_iso()
    return {
        "kind": "base",
        "saved_at": saved_at,
        "action": action,
        "action_label": action_label or _ACTION_LABELS.get(action, action),
        "school_name": str(getattr(data, "school_name", "") or ""),
        "entry_count": len(schedule.entries()),
    }


def _emergency_metadata(
    data: SchoolScheduleInput,
    plan: EmergencyPlan,
    action: str,
    action_label: str,
) -> dict[str, Any]:
    day = plan.day.value if hasattr(plan.day, "value") else str(plan.day)
    return {
        "kind": "emergency",
        "saved_at": _now_iso(),
        "action": action,
        "action_label": action_label or _ACTION_LABELS.get(action, action),
        "school_name": str(getattr(data, "school_name", "") or ""),
        "entry_count": len(plan.repaired_schedule.entries()),
        "plan_id": str(plan.id),
        "day": day,
    }


def _archive_path(metadata: dict[str, Any], archive_root: Path | str | None) -> Path:
    root = Path(archive_root) if archive_root is not None else ARCHIVE_ROOT
    kind = str(metadata.get("kind") or "base")
    folder = root / ("regular" if kind == "base" else "emergency")
    folder.mkdir(parents=True, exist_ok=True)

    saved_at = _parse_datetime(str(metadata.get("saved_at") or "")) or datetime.now().astimezone()
    stamp = saved_at.strftime("%Y%m%d_%H%M%S")
    action_slug = _slug(str(metadata.get("action") or "snapshot"))
    if kind == "emergency" and metadata.get("plan_id"):
        stem = f"emergency_{stamp}_{_slug(str(metadata.get('plan_id')))}_{action_slug}"
    else:
        stem = f"regular_{stamp}_{action_slug}"
    candidate = folder / f"{stem}.xlsx"
    if not candidate.exists():
        return candidate

    suffix = 2
    while True:
        next_candidate = folder / f"{stem}_{suffix}.xlsx"
        if not next_candidate.exists():
            return next_candidate
        suffix += 1


def _write_workbook(path: Path, metadata: dict[str, Any], rows: list[dict[str, Any]], payload: dict[str, Any]) -> None:
    workbook = Workbook()
    meta_sheet = workbook.active
    meta_sheet.title = "Στοιχεία"
    _write_metadata_sheet(meta_sheet, metadata)

    schedule_sheet = workbook.create_sheet("Πρόγραμμα")
    _write_schedule_sheet(schedule_sheet, rows)

    payload_sheet = workbook.create_sheet(JSON_SHEET_NAME)
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    for index, chunk in enumerate(_chunks(payload_json), start=1):
        payload_sheet.cell(row=index, column=1, value=chunk)
    payload_sheet.sheet_state = "veryHidden"

    path.parent.mkdir(parents=True, exist_ok=True)
    # Finish and validate the ZIP before publishing it to the history list.
    # An interrupted save must not leave an apparently complete .xlsx archive.
    with BytesIO() as buffer:
        workbook.save(buffer)
        raw = buffer.getvalue()
    workbook.close()
    validate_archive_payload(read_archive_bytes(raw))
    from src.services.school_data_store import atomic_bytes
    atomic_bytes(path, raw)


def _write_metadata_sheet(sheet, metadata: dict[str, Any]) -> None:
    sheet.append(["Πεδίο", "Τιμή"])
    labels = {
        "kind": "Τύπος",
        "saved_at": "Ημερομηνία/Ώρα",
        "action_label": "Ενέργεια",
        "school_name": "Σχολείο",
        "entry_count": "Τοποθετήσεις",
        "plan_id": "ID έκτακτου",
        "day": "Ημέρα έκτακτου",
    }
    values = dict(metadata)
    values["saved_at"] = _display_datetime(str(metadata.get("saved_at") or ""))
    if values.get("kind") == "base":
        values["kind"] = "Κανονικό"
    elif values.get("kind") == "emergency":
        values["kind"] = "Έκτακτο"
    if values.get("day"):
        values["day"] = _DAY_LABELS.get(str(values["day"]), str(values["day"]))
    for key in ("kind", "saved_at", "action_label", "school_name", "entry_count", "day"):
        value = values.get(key)
        if value in (None, ""):
            continue
        sheet.append([labels.get(key, key), value])
    _style_table(sheet)


def _write_schedule_sheet(sheet, rows: list[dict[str, Any]]) -> None:
    if not rows:
        sheet.append(["Δεν υπάρχουν τοποθετήσεις"])
        sheet.column_dimensions["A"].width = 32
        return

    headers = list(rows[0].keys())
    sheet.append(headers)
    for row in rows:
        sheet.append([row.get(header, "") for header in headers])
    _style_table(sheet)
    for cell in sheet[1]:
        if cell.value == "ID": sheet.column_dimensions[cell.column_letter].hidden = True


def _style_table(sheet) -> None:
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")
    for column in sheet.columns:
        values = [str(cell.value or "") for cell in column]
        width = min(max(len(value) for value in values) + 2, 48)
        sheet.column_dimensions[column[0].column_letter].width = width
    sheet.freeze_panes = "A2"


def _schedule_rows(data: SchoolScheduleInput, schedule: WeeklySchedule) -> list[dict[str, Any]]:
    from src.services.display_names import name as display_name
    requirements_by_id = {str(req.id): req for req in data.teaching_requirements}
    teacher_names = {str(teacher.id): teacher.name for teacher in data.teachers}
    subject_names = {str(subject.id): subject.name for subject in data.subjects}

    rows: list[dict[str, Any]] = []
    for scheduled in schedule.scheduled_assignments:
        requirement = requirements_by_id.get(str(scheduled.requirement_id))
        for entry in scheduled.entries:
            day_value = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
            period = int(entry.slot.period)
            teacher_id = str(entry.teacher_id or getattr(requirement, "teacher_id", "") or "")
            subject_id = str(entry.subject_id or getattr(requirement, "subject_id", "") or "")
            section_id = str(entry.section_id or getattr(requirement, "section_id", "") or "")
            rows.append(
                {
                    "ID": str(scheduled.requirement_id),
                    "Ημέρα": _DAY_LABELS.get(day_value, day_value),
                    "Ώρα": period,
                    "Ετικέτα ώρας": export_period_label(period),
                    "Ωράριο": period_time_range(period),
                    "Τμήμα": display_name(data, "sections", section_id),
                    "Μάθημα": subject_names.get(subject_id, "Μάθημα που λείπει"),
                    "Καθηγητής": teacher_names.get(teacher_id, "Εκπαιδευτικός που λείπει"),
                    "Αίθουσα": display_name(data, "rooms", entry.room_id),
                    "Συνδιδασκαλία": display_name(data, "teachers", entry.co_teacher_id or getattr(requirement, "co_teacher_id", "")),
                }
            )
    return rows


def _record_from_metadata(path: Path, metadata: dict[str, Any], *, snapshot_id: str = "") -> ScheduleArchiveRecord:
    return ScheduleArchiveRecord(
        path=Path(path),
        kind=str(metadata.get("kind") or ""),
        saved_at=str(metadata.get("saved_at") or ""),
        action=str(metadata.get("action") or ""),
        action_label=str(metadata.get("action_label") or metadata.get("action") or ""),
        school_name=str(metadata.get("school_name") or ""),
        entry_count=int(metadata.get("entry_count") or 0),
        plan_id=str(metadata.get("plan_id") or ""),
        day=str(metadata.get("day") or ""),
        snapshot_id=snapshot_id or hashlib.sha256(Path(path).read_bytes()).hexdigest(),
    )


def _chunks(text: str) -> list[str]:
    return [text[index : index + JSON_CHUNK_SIZE] for index in range(0, len(text), JSON_CHUNK_SIZE)] or [""]


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _parse_datetime(value: str) -> Optional[datetime]:
    try:
        # Legacy values without an offset retain their original local-time meaning.
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone()
    except Exception:
        return None


def _display_datetime(value: str) -> str:
    parsed = _parse_datetime(value)
    if parsed is None:
        return value
    return parsed.strftime("%Y-%m-%d %H:%M:%S %Z (%z)")


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip()).strip("_").lower()
    return slug[:48] or "snapshot"
