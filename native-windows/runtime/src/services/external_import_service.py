"""Reviewable, stale-safe import of external school teaching; no local lessons."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import re
import time
import uuid
from pathlib import Path

from src.services.external_import_extract import DAYS, extract, normalized
from src.services.external_school_service import apply_external_action
from src.services.external_school_calendar import external_overview, external_schedule_errors
from src.services.timetable_agent_context import revision
from src.services.school_data_store import SchoolDataError


def _directory(manager):
    path = Path(manager.file_path).resolve().parent / ".external-import-previews"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def _signature(snapshot, directory, *, create=False):
    key_path = directory / ".integrity-key"
    if create and not key_path.exists():
        try:
            with key_path.open("xb") as stream:
                stream.write(secrets.token_bytes(32))
            key_path.chmod(0o600)
        except FileExistsError:
            pass
    key = key_path.read_bytes()
    if len(key) != 32:
        raise ValueError("Η προεπισκόπηση δεν μπορεί να επαληθευτεί. Διάβασε ξανά την πηγή.")
    body = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(key, body, hashlib.sha256).hexdigest()


def _teacher_id(name, data, default):
    if not name.strip():
        return default if default in {t.id for t in data.teachers} else None
    token = normalized(name)
    matches = [t.id for t in data.teachers if token in {normalized(t.id), normalized(t.name)}]
    if not matches:
        matches = [t.id for t in data.teachers if token in normalized(t.name).split()]
    return matches[0] if len(matches) == 1 else None


def _same(row, commitment):
    return (not commitment.excluded_periods and row["teacher_id"] == commitment.teacher_id and row["school_id"] == commitment.school_id
            and row["day"] == commitment.day.value and row["periods"] == sorted(commitment.periods)
            and row["all_day"] == commitment.all_day
            and row["teaching_hours_known"] == commitment.teaching_hours_known
            and row.get("subject_name", "") == commitment.subject_name
            and row.get("section_name", "") == commitment.section_name)


def _commitment(row):
    result = {key: row[key] for key in ("id", "teacher_id", "school_id", "day", "periods", "all_day", "teaching_hours_known")}
    result.update(subject_name=row.get("subject_name", ""), section_name=row.get("section_name", ""))
    return result


def preview(payload, manager, *, engine=None):
    data = manager.data
    school = next((s for s in data.external_schools if s.id == payload.get("school_id")), None)
    if school is None:
        raise ValueError("Δημιούργησε και επίλεξε πρώτα το άλλο σχολείο.")
    observed = revision(data)
    extracted = extract(payload, data, engine=engine)
    names = {t.id: t.name for t in data.teachers}
    rows, questions = [], list(extracted.questions)
    staged = data.model_copy(deep=True)
    for source in extracted.rows:
        tid = _teacher_id(source.teacher, data, payload.get("teacher_id"))
        day = DAYS.get(normalized(source.day), source.day)
        row = {"id": "EXT_TEACH_"+uuid.uuid4().hex[:12], "teacher_id": tid or "",
               "teacher_name": names.get(tid, source.teacher or "Άγνωστος εκπαιδευτικός"),
               "school_id": school.id, "school_name": school.name, "day": day,
               "periods": sorted(set(source.periods)), "all_day": source.all_day,
               "subject_name": source.subject_name, "section_name": source.section_name,
               "teaching_hours_known": source.teaching_hours_known, "certain": source.certain,
               "evidence": source.evidence, "conflict": None, "duplicate": False}
        if tid is None:
            row["certain"] = False
            row["conflict"] = "Χρειάζεται μοναδική αντιστοίχιση εκπαιδευτικού."
        elif any(_same(row, c) for c in staged.external_teaching):
            row["duplicate"] = True
        else:
            try:
                candidate = staged.model_copy(deep=True)
                apply_external_action(candidate, "save-external-teaching", {"commitment": _commitment(row)})
                if row["certain"]:
                    staged = candidate
            except (ValueError, TypeError) as error:
                row["conflict"] = str(error)
        rows.append(row)
    if not rows:
        questions.append("Δεν αναγνωρίστηκε δήλωση διδασκαλίας. Πρόσθεσε καθηγητή, ημέρα και ώρες.")
    preview_id = uuid.uuid4().hex
    snapshot = {"preview_id": preview_id, "revision": observed, "created": time.time(), "rows": rows,
                "questions": questions}
    directory = _directory(manager)
    for old in directory.glob("*.json"):
        if time.time()-old.stat().st_mtime > 7*86400:
            old.unlink(missing_ok=True)
    snapshot["signature"] = _signature(snapshot, directory, create=True)
    destination = directory / (preview_id+".json")
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(snapshot, stream, ensure_ascii=False)
    destination.chmod(0o600)
    return {"status": "ok", "saved": False, "preview_id": preview_id, "rows": rows, "questions": questions,
            "warnings": external_schedule_errors(staged, staged.base_schedule),
            "message": "Έλεγξε τις δηλώσεις πριν την εισαγωγή. Οι ώρες στο σχολείο μας δεν αλλάζουν. Οι απαγορεύσεις διαθεσιμότητας διατηρούνται."}


def apply(payload, manager):
    preview_id = payload.get("preview_id", "")
    if not isinstance(preview_id, str) or not re.fullmatch(r"[0-9a-f]{32}", preview_id):
        raise ValueError("Η προεπισκόπηση δεν είναι διαθέσιμη. Διάβασε ξανά την πηγή.")
    source = _directory(manager) / (preview_id+".json")
    snapshot = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(snapshot, dict):
        raise ValueError("Η προεπισκόπηση δεν είναι έγκυρη. Διάβασε ξανά την πηγή.")
    signature = snapshot.pop("signature", "")
    if not isinstance(signature, str) or not hmac.compare_digest(signature, _signature(snapshot, source.parent)):
        raise ValueError("Η προεπισκόπηση τροποποιήθηκε και δεν μπορεί να χρησιμοποιηθεί. Διάβασε ξανά την πηγή.")
    if snapshot.get("preview_id") != preview_id:
        raise ValueError("Η προεπισκόπηση δεν αντιστοιχεί στην εισαγωγή.")
    current = manager.load_data()
    if time.time()-snapshot["created"] > 86400 or snapshot["revision"] != revision(current):
        raise ValueError("Τα στοιχεία άλλαξαν ή η προεπισκόπηση έληξε. Διάβασε ξανά την πηγή πριν την εισαγωγή.")
    selected = payload.get("selected_ids")
    if not isinstance(selected, list) or not selected or any(not isinstance(item, str) for item in selected):
        raise ValueError("Επίλεξε τουλάχιστον μία βέβαιη δήλωση.")
    if len(set(selected)) != len(selected):
        raise ValueError("Κάθε δήλωση μπορεί να εισαχθεί μόνο μία φορά.")
    rows = {row["id"]: row for row in snapshot["rows"]}
    candidate = current.model_copy(deep=True)
    for key in selected:
        row = rows.get(key)
        if not row or not row["certain"] or row["conflict"] or row["duplicate"]:
            raise ValueError("Επίλεξε μόνο βέβαιες δηλώσεις χωρίς σύγκρουση ή διπλοεγγραφή.")
        apply_external_action(candidate, "save-external-teaching", {"commitment": _commitment(row)})
    manager.save_data(candidate)
    try:
        source.unlink(missing_ok=True)
    except OSError:
        pass  # The committed school revision prevents replay even if cache cleanup fails.
    return {"status": "ok", "saved": True, "data": candidate.model_dump(mode="json"),
            "overview": external_overview(candidate), "errors": [],
            "warnings": external_schedule_errors(candidate, candidate.base_schedule),
            "message": f"Εισήχθησαν {len(selected)} δηλώσεις στο άλλο σχολείο. Οι τοπικές αναθέσεις και το αποθηκευμένο πρόγραμμα διατηρήθηκαν."}


def external_import_command(command, payload=None, *, state_manager=None, engine=None):
    from src.state_manager import StateManager
    manager = state_manager or StateManager()
    try:
        parsed = json.loads(payload) if isinstance(payload, str) else (payload or {})
        if not isinstance(parsed, dict):
            raise ValueError("Μη έγκυρα στοιχεία εισαγωγής.")
        if command == "external-import-preview":
            return preview(parsed, manager, engine=engine)
        if command == "external-import-apply":
            return apply(parsed, manager)
        raise ValueError("Άγνωστη ενέργεια εισαγωγής.")
    except (ValueError, TypeError, OSError, KeyError, SchoolDataError) as error:
        return {"status": "needs_attention", "saved": False, "errors": [str(error)], "message": str(error)}
