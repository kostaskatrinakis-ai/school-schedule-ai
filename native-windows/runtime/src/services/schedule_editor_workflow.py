"""Captured timetable drafts: pure moves/exports and revision-checked scoped saves."""
from copy import deepcopy
from collections import Counter
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile

from openpyxl import load_workbook
from src.data_models import Day, EmergencyPlan, SchoolScheduleInput
from src.services.school_data_store import SchoolDataStore, revision
from src.services.schedule_quality import normalize_schedule_payload, hard_schedule_errors
from src.services.schedule_entry_editor import apply_manual_schedule_move


def _source(value):
    raw = value.get("source_data")
    if not isinstance(raw, dict):
        raise ValueError("Λείπει το αρχικό στιγμιότυπο του προγράμματος.")
    data = SchoolScheduleInput.model_validate(raw)
    kind = value.get("source_kind", "base")
    plan = None
    if kind == "emergency":
        plan = next((p for p in data.emergency_plans if p.id == value.get("plan_id")), None)
        if plan is None:
            raise ValueError("Το επιλεγμένο έκτακτο δεν υπάρχει στο στιγμιότυπο.")
    elif kind != "base":
        raise ValueError("Άγνωστη πηγή προγράμματος.")
    original = plan.repaired_schedule if plan else data.base_schedule
    if "schedule" not in value:
        raise ValueError("Λείπει το πρόγραμμα που εμφανίζεται στην επεξεργασία.")
    supplied = deepcopy(value["schedule"])
    # Native slots omit nil fields. Restore their captured occurrence values
    # before normalization, rather than inventing requirement defaults on other days.
    for row in supplied.get("scheduled_assignments", []):
        captured = original.entries_for_assignment(str(row.get("requirement_id") or ""))
        requirement = next((r for r in data.teaching_requirements if r.id == row.get("requirement_id")), None)
        for index, entry in enumerate(row.get("entries", [])):
            if index < len(captured):
                co, room = captured[index].co_teacher_id, captured[index].room_id
                if plan and plan.format_version < 2 and requirement and captured[index].slot.day == plan.day:
                    co = co or requirement.co_teacher_id
                    co = None if co in plan.absent_teacher_ids else co
                    room = room or requirement.room_id
                entry.setdefault("co_teacher_id", co)
                entry.setdefault("room_id", room)
            elif plan and plan.format_version >= 2:
                entry.setdefault("co_teacher_id", None)
                entry.setdefault("room_id", None)
    schedule = normalize_schedule_payload(data, supplied)
    scope = value.get("edit_scope", "week")
    if scope not in {"week", "day"}:
        raise ValueError("Επίλεξε ημέρα ή εβδομάδα για τις αλλαγές.")
    day = str(value.get("day") or "") if scope == "day" else None
    if day is not None and day not in [d.value for d in data.schedule_frame.days]:
        raise ValueError("Η επιλεγμένη ημέρα δεν ανήκει στο πρόγραμμα.")
    if plan and (scope != "day" or day != plan.day.value):
        raise ValueError("Το έκτακτο αφορά αποκλειστικά τη δική του ημέρα.")
    _check_scope(original, schedule, day)
    return data, plan, original, schedule, day


def _outside(schedule, day):
    return sorted(json.dumps(e.model_dump(mode="json"), sort_keys=True)
                  for e in schedule.entries() if e.slot.day.value != day)


def _check_scope(original, schedule, day):
    if day is not None and _outside(original, day) != _outside(schedule, day):
        raise ValueError("Η ημερήσια αλλαγή επηρεάζει άλλη ημέρα. Η αποθήκευση και η εξαγωγή σταμάτησαν.")


def _validation(data, plan, schedule):
    if plan:
        from src.services.emergency_validation import validate_day_candidate
        return validate_day_candidate(data, plan.day.value, set(plan.absent_teacher_ids),
            set(plan.unavailable_room_ids), schedule, plan.source_digest,
            plan.absent_section_ids, plan.absent_teacher_periods, plan.allow_day_extension)["errors"]
    return hard_schedule_errors(data, schedule)


def _move(value, data, plan, schedule, day):
    move = value.get("move")
    if not isinstance(move, dict):
        raise ValueError("Λείπει η μετακίνηση μαθήματος.")
    rid, index = str(move.get("assignment_id") or ""), int(move.get("entry_index", -1))
    entries = schedule.entries_for_assignment(rid)
    target_day, period = str(move.get("day") or ""), int(move.get("period", 0))
    requirement = next((r for r in data.teaching_requirements if r.id == rid), None)
    placed = 0 <= index < len(entries)
    from src.services.teacher_schedule_locks import lock_errors
    locked_ids=value.get('locked_teacher_ids',[])
    if placed and set(locked_ids).intersection({entries[index].teacher_id,entries[index].co_teacher_id}):
        raise ValueError('Η διδασκαλία ανήκει σε κλειδωμένο εκπαιδευτικό. Αφαίρεσε πρώτα το κλείδωμα.')
    unplaced = (requirement is not None and plan is None and day is None
                and index == len(entries) and index < requirement.hours_per_week)
    if requirement is None or not (placed or unplaced):
        raise ValueError("Το μάθημα δεν ανήκει στο εμφανιζόμενο πρόγραμμα.")
    scope = str(move.get("scope") or "section").strip().lower()
    if scope not in {"section", "teacher"}:
        raise ValueError("Μη έγκυρο πεδίο ανταλλαγής.")
    if target_day not in [d.value for d in data.schedule_frame.days] or not 1 <= period <= data.schedule_frame.periods_per_day:
        raise ValueError("Η νέα ώρα είναι εκτός σχολικού πλαισίου.")
    if day is not None and (not placed or entries[index].slot.day.value != day or target_day != day):
        raise ValueError("Σε αλλαγή ημέρας επιτρέπονται μετακινήσεις μόνο μέσα στην επιλεγμένη ημέρα.")
    if placed and entries[index].slot.day.value == target_day and entries[index].slot.period == period:
        return schedule
    working = deepcopy(data)
    working.base_schedule = schedule.model_copy(deep=True)
    if plan:
        # Actual emergency participants belong to occurrences, including cancelled support.
        for requirement in working.teaching_requirements:
            requirement.co_teacher_id = None
            requirement.is_co_teaching = False
            requirement.room_id = None
    working.sync_legacy_from_core()
    visible = {s.id for s in data.sections if not s.is_teaching_group}
    if not apply_manual_schedule_move(working, rid, index, target_day, period,
                                     scope, visible,
                                     actual_participants=bool(plan), core_is_authoritative=True):
        raise ValueError("Δεν έγινε μετακίνηση στο πρόγραμμα.")
    _check_scope(schedule, working.base_schedule, day)
    errors=lock_errors(schedule,working.base_schedule,locked_ids)
    if errors:raise ValueError('\n'.join(errors))
    # Reject protected destinations on both sides of a swap immediately. Only
    # inspect changed occurrences so unrelated existing draft errors can be repaired.
    from src.services.emergency_occurrences import schedule_of
    from src.services.external_school_calendar import external_schedule_errors
    remaining = Counter(e.model_dump_json() for e in schedule.entries())
    changed = []
    for entry in working.base_schedule.entries():
        key = entry.model_dump_json()
        if remaining[key]:
            remaining[key] -= 1
        else:
            changed.append(entry)
    errors = external_schedule_errors(data, schedule_of(changed))
    if errors:
        raise ValueError("Η μετακίνηση ή ανταλλαγή απορρίφθηκε.\n" + "\n".join(errors))
    return working.base_schedule


def _unplace(value, data, plan, schedule, day):
    if plan or day:
        raise ValueError("Οι ώρες μεταφέρονται εκτός πλέγματος μόνο στο εβδομαδιαίο κανονικό προσχέδιο.")
    move = value.get("move") or {}
    rid, index = str(move.get("assignment_id") or ""), int(move.get("entry_index", -1))
    if not 0 <= index < len(schedule.entries_for_assignment(rid)):
        raise ValueError("Η ώρα δεν ανήκει στο εμφανιζόμενο πρόγραμμα.")
    entry=schedule.entries_for_assignment(rid)[index]
    if set(value.get('locked_teacher_ids',[])).intersection({entry.teacher_id,entry.co_teacher_id}):
        raise ValueError('Η διδασκαλία ανήκει σε κλειδωμένο εκπαιδευτικό. Αφαίρεσε πρώτα το κλείδωμα.')
    working = deepcopy(data)
    working.base_schedule = schedule.model_copy(deep=True)
    working.sync_legacy_from_core()
    if not apply_manual_schedule_move(working, rid, index, None, None, "section",
            {s.id for s in data.sections if not s.is_teaching_group}, core_is_authoritative=True):
        raise ValueError("Η ώρα δεν μεταφέρθηκε εκτός πλέγματος.")
    return working.base_schedule


def _export(value, data, plan, schedule, day, validation):
    from src.services.schedule_excel_views import export_schedule_views
    from src.services.emergency_excel import export_emergency_plan
    from src.services.schedule_excel_style import frame, text_cell, finish
    destination = Path(str(value.get("output_path") or "")).expanduser()
    if destination.suffix.lower() != ".xlsx":
        raise ValueError("Επίλεξε αρχείο προορισμού .xlsx.")
    if destination.resolve() == Path("school_data.json").resolve() or "schedule_archives" in destination.resolve().parts:
        raise ValueError("Επίλεξε φάκελο εξαγωγής έξω από τα δεδομένα και τα Αποθηκευμένα.")
    if plan:
        exported_plan = plan.model_copy(update={"repaired_schedule": schedule})
        from src.services.emergency_validation import validate_day_candidate
        audit = validate_day_candidate(data, day, set(plan.absent_teacher_ids),
            set(plan.unavailable_room_ids), schedule, plan.source_digest, plan.absent_section_ids, plan.absent_teacher_periods, plan.allow_day_extension)
        exported_plan.changes = audit.get("changes", [])
        exported_plan.pupil_coverage = audit.get("pupil_coverage", [])
        exported_plan.supervision_gaps = audit.get("supervision_gaps", [])
        contents = export_emergency_plan(data, exported_plan)
    else:
        view_data = deepcopy(data)
        view_data.base_schedule = schedule.model_copy(deep=True)
        view_data.sync_legacy_from_core()
        if day:
            view_data.schedule_frame.days = [Day(day)]
        contents = export_schedule_views(view_data, schedule, include_staffing_notes=day is None,
            overview_title="Συνολικό Ημέρας" if day else "Συνολικό Εβδομάδας")
    book = load_workbook(BytesIO(contents))
    sheet = book.create_sheet("Στοιχεία επεξεργασίας")
    frame(sheet, "Εξαγωγή από την επεξεργασία", 2)
    from src.services.schedule_excel_views import DAY_LABELS
    details = [("Πηγή", "Επιλεγμένο έκτακτο" if plan else "Κανονικό πρόγραμμα"),
        ("Πεδίο", DAY_LABELS.get(day, day) if day else "Ολόκληρη εβδομάδα"),
        ("Κατάσταση", "Μη αποθηκευμένο draft" if value.get("is_draft") else "Αποθηκευμένο στιγμιότυπο"),
        ("Περιεχόμενο", "Όλα τα τμήματα και οι εκπαιδευτικοί του επιλεγμένου πεδίου"),
        ("Έκδοση πηγής", str(value.get("expected_revision") or "")),
        ("Αποθήκευση", "Η εξαγωγή δεν αποθηκεύει αλλαγές στο σχολείο.")]
    if validation:
        details.append(("Έλεγχος", "Draft με παρατηρήσεις — απαιτεί έλεγχο πριν εφαρμοστεί."))
        details.extend(("Παρατήρηση", error) for error in validation)
    for row, (label, text) in enumerate(details, 3):
        text_cell(sheet, row, 1, label, header=True); text_cell(sheet, row, 2, text, left=True)
    sheet.column_dimensions["A"].width = 28
    sheet.column_dimensions["B"].width = 96
    finish(sheet, 2, len(details) + 2)
    output = BytesIO(); book.save(output); book.close()
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".editor-", delete=False) as stream:
            temporary = stream.name; stream.write(output.getvalue())
        os.replace(temporary, destination)
    finally:
        if temporary and os.path.exists(temporary): os.unlink(temporary)
    return str(destination)


def _save(value, data, plan, schedule, day):
    store = SchoolDataStore(Path("school_data.json"))
    current, current_revision = store.read()
    expected = value.get("expected_revision")
    if not expected or current_revision != expected:
        raise ValueError("Το πρόγραμμα ή τα στοιχεία άλλαξαν μετά το άνοιγμα. Κράτησε ή εξήγαγε το draft και άνοιξε ξανά την επεξεργασία.")
    current_data = SchoolScheduleInput.model_validate(current)
    # The revision and source snapshot must refer to the same school records.
    if current_data != data:
        raise ValueError("Η έκδοση πηγής δεν συμφωνεί με το αρχικό στιγμιότυπο.")
    errors = _validation(current_data, plan, schedule)
    if errors:
        raise ValueError("Η αλλαγή απορρίφθηκε· το draft διατηρείται.\n" + "\n".join(errors[:12]))
    if plan:
        from src.services.emergency_workflow import checked_plan
        proposed = plan.model_copy(deep=True)
        proposed.repaired_schedule = schedule
        # A manual edit is revalidated; the old solver objective receipt no longer describes it.
        proposed.validation.pop("optimization", None)
        updated = checked_plan(current_data, proposed)
        updated.validation["manual_edit"] = True
        current["emergency_plans"] = [updated.model_dump(mode="json") if p.get("id") == plan.id else p
                                      for p in current.get("emergency_plans", [])]
    else:
        current["base_schedule"] = schedule.model_dump(mode="json")
        # Update only the legacy schedule mirror; preserve assignment records/settings.
        mirrored = deepcopy(current_data); mirrored.base_schedule = schedule
        mirrored.sync_legacy_from_core()
        entries = {a.id: a.model_dump(mode="json")["schedule_entries"] for a in mirrored.assignments}
        for assignment in current.get("assignments", []):
            if assignment.get("id") in entries:
                assignment["schedule_entries"] = entries[assignment["id"]]
    next_revision = store.write(current, expected)
    restored, loaded_revision = store.read()
    if next_revision != loaded_revision:
        raise ValueError("Η επαναφόρτωση δεν επιβεβαίωσε την αποθηκευμένη έκδοση.")
    # Existing dated snapshots remain available through the same archive service.
    warnings = []
    try:
        from src.services.schedule_archive import archive_base_schedule, archive_emergency_plan
        if plan: archive_emergency_plan(SchoolScheduleInput.model_validate(restored), updated)
        else: archive_base_schedule(SchoolScheduleInput.model_validate(restored), schedule=schedule,
                                   action="manual_base_schedule_change")
    except Exception:
        warnings.append("Το πρόγραμμα αποθηκεύτηκε, αλλά δεν δημιουργήθηκε πρόσθετο snapshot.")
    return restored, next_revision, warnings


def editor_schedule_payload(payload):
    """Move/export never load StateManager, synchronize SQLite or invoke a solver."""
    try:
        value = json.loads(payload) if isinstance(payload, str) else payload
        if not isinstance(value, dict): raise ValueError("Μη έγκυρη αίτηση επεξεργασίας.")
        action = value.get("action")
        if action not in {"move", "unplace", "save", "export"}: raise ValueError("Άγνωστη ενέργεια επεξεργασίας.")
        data, plan, original, schedule, day = _source(value)
        if action == "move": schedule = _move(value, data, plan, schedule, day)
        if action == "unplace": schedule = _unplace(value, data, plan, schedule, day)
        validation = _validation(data, plan, schedule)
        result = {"status": "ok", "saved": False, "errors": [], "warnings": [],
                  "schedule": schedule.model_dump(mode="json"), "validation": validation}
        if action == "export":
            source_entries = sorted(json.dumps(e.model_dump(mode="json"), sort_keys=True) for e in original.entries())
            draft_entries = sorted(json.dumps(e.model_dump(mode="json"), sort_keys=True) for e in schedule.entries())
            export_value = dict(value, is_draft=source_entries != draft_entries)
            result["output_path"] = _export(export_value, data, plan, schedule, day, validation)
            result["applied"] = ["Εξήχθη το εμφανιζόμενο πρόγραμμα χωρίς αποθήκευση."]
        elif action == "save":
            restored, new_revision, warnings = _save(value, data, plan, schedule, day)
            result.update(saved=True, school_data=restored, expected_revision=new_revision, warnings=warnings,
                          applied=["Αποθηκεύτηκαν οι αλλαγές μόνο στο επιλεγμένο πεδίο."])
        return result
    except Exception as exc:
        return {"status": "error", "saved": False, "errors": [str(exc)], "warnings": []}
