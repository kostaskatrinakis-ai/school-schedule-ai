"""Local draft tokens, optimistic concurrency and atomic school-data commits."""
import hashlib
import json
import os
import tempfile
import time
import uuid
from pathlib import Path

from src.data_models import SchoolScheduleInput
from src.services.photo_import_extractor import extract_photo
from src.services.photo_import_models import PhotoExtraction
from src.services.photo_import_planner import plan_import
from src.services.photo_import_clarifications import clarifications, refine_current, validate_current


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_json(path: Path, value: dict):
    descriptor, temporary = tempfile.mkstemp(prefix=".photo-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class PhotoImportService:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.data_path = self.root / "school_data.json"
        self.drafts = self.root / ".photo-import"

    def _school(self):
        raw = self.data_path.read_bytes()
        school = json.loads(raw)
        SchoolScheduleInput.model_validate(school)
        return school, fingerprint(raw)

    def _draft_path(self, token):
        try:
            token = str(uuid.UUID(str(token)))
        except ValueError as error:
            raise ValueError("Η προεπισκόπηση δεν είναι έγκυρη. Δημιούργησέ την ξανά.") from error
        return self.drafts / (token + ".json")

    def _read_draft(self, token):
        path = self._draft_path(token)
        if not path.is_file():
            raise ValueError("Η προεπισκόπηση δεν είναι πλέον διαθέσιμη. Στείλε ξανά την πηγή εισαγωγής.")
        draft = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - draft["created_at"] > 86400:
            raise ValueError("Η προεπισκόπηση έληξε. Στείλε ξανά την πηγή εισαγωγής.")
        return draft

    def preview(self, extraction: PhotoExtraction, school=None, source_hash=None, deferred_ids=None, metadata=None):
        if school is None:
            school, source_hash = self._school()
        planned = plan_import(school, extraction)
        token = str(uuid.uuid4())
        draft = dict(planned, token=token, created_at=time.time(), source_hash=source_hash,
                     extraction=extraction.model_dump(mode="json"))
        draft["metadata"] = metadata or {"source_kind": "photo", "sources": [], "notices": []}
        draft["clarifications"] = clarifications(draft["extraction"], draft["rows"])
        draft["deferred_ids"] = [item for item in (deferred_ids or [])
                                 if any(c["id"] == item for c in draft["clarifications"])]
        self.drafts.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Only expired temporary previews are cleaned; school backups are retained.
        for path in self.drafts.glob("*.json"):
            if time.time() - path.stat().st_mtime > 86400:
                path.unlink(missing_ok=True)
        atomic_json(self._draft_path(token), draft)
        return self._response(draft)

    def _response(self, draft, message=None, stale=False):
        return {"status": "ok", "saved": False, "message": message or
                "Ελέγξτε την προεπισκόπηση. Καταχωρίζονται μόνο τα έτοιμα στοιχεία. "
                "Οι διευκρινίσεις εμφανίζονται μία κάθε φορά στην κάρτα.",
                "preview": dict({key: draft.get(key, []) for key in ("token", "rows", "counts", "ready_count", "review_count",
                                                                 "clarifications", "deferred_ids")}, **draft.get("metadata", {})),
                "stale": stale}

    def run(self, command: str, payload: dict, engine=None, *, local_desktop_owner: bool = False):
        if command == "website-preview":
            from src.services.school_website_import import extract_website
            school, source_hash = self._school()
            if not school.get("assistant_settings", {}).get("codex_allow_network", True):
                raise ValueError("Η ανάγνωση ιστοσελίδας είναι απενεργοποιημένη στις Ρυθμίσεις.")
            extraction, metadata = extract_website(engine, payload, school)
            return self.preview(extraction, school, source_hash, metadata=metadata)
        if command == "photo-preview":
            school, source_hash = self._school()
            extraction = extract_photo(engine, payload, school)
            metadata = {"source_kind": "photo", "sources": [], "notices": []}
            if payload.get("urls"):
                from src.services.school_website_import import extract_website
                from src.services.photo_import_merge import merge_sources
                if not school.get("assistant_settings", {}).get("codex_allow_network", True):
                    raise ValueError("Η ανάγνωση ιστοσελίδας είναι απενεργοποιημένη στις Ρυθμίσεις.")
                website, metadata = extract_website(engine, payload, school)
                extraction = merge_sources(extraction, website)
                metadata["source_kind"] = "combined"
            return self.preview(extraction, school, source_hash, metadata=metadata)
        token = payload.get("token")
        if command == "photo-cancel":
            self._draft_path(token).unlink(missing_ok=True)
            return {"status": "ok", "saved": False, "message": "Η εισαγωγή ακυρώθηκε."}
        draft = self._read_draft(token)
        if command in {"photo-defer", "photo-resume"}:
            if command == "photo-defer":
                current = validate_current(draft, payload.get("clarification_id"))
                draft.setdefault("deferred_ids", []).append(current["id"])
            else:
                draft["deferred_ids"] = []
            atomic_json(self._draft_path(token), draft)
            return self._response(draft, "Το στοιχείο έμεινε για αργότερα." if command == "photo-defer" else "Συνεχίζουμε με τις εκκρεμείς διευκρινίσεις.")
        if command in {"photo-refine", "photo-recheck"}:
            school, source_hash = self._school()
            if command == "photo-refine":
                extraction = (refine_current(engine, payload, school, draft) if draft.get("clarifications") else
                              extract_photo(engine, payload, school, draft["extraction"]))
            else:
                extraction = PhotoExtraction.model_validate(draft["extraction"])
            result = self.preview(extraction, school, source_hash, deferred_ids=draft.get("deferred_ids", []), metadata=draft.get("metadata"))
            self._draft_path(token).unlink(missing_ok=True)
            return result
        if command != "photo-apply":
            raise ValueError("Άγνωστη εντολή εισαγωγής φωτογραφίας.")
        school, source_hash = self._school()
        if not (local_desktop_owner is True or school.get("assistant_settings", {}).get("codex_admin_write", True)):
            raise ValueError("Η καταχώριση από τον assistant είναι απενεργοποιημένη στις Ρυθμίσεις.")
        if source_hash != draft["source_hash"]:
            return self._response(draft, "Τα δεδομένα του σχολείου άλλαξαν. Πάτησε «Επανέλεγχος» για ενημερωμένη προεπισκόπηση.", stale=True)
        if not draft["ready_count"]:
            return self._response(draft, "Δεν υπάρχουν νέα έτοιμα στοιχεία για καταχώριση.")
        SchoolScheduleInput.model_validate(draft["candidate"])
        backups = self.drafts / "backups"
        backups.mkdir(mode=0o700, exist_ok=True)
        atomic_json(backups / (str(token) + ".json"), school)
        if fingerprint(self.data_path.read_bytes()) != source_hash:
            return self._response(draft, "Τα δεδομένα άλλαξαν κατά την αποθήκευση. Πάτησε «Επανέλεγχος».", stale=True)
        from src.services.school_data_store import SchoolDataStore
        SchoolDataStore(self.data_path).write(draft["candidate"], source_hash)
        source_kind = draft.get("metadata", {}).get("source_kind")
        source = "τις φωτογραφίες και την ιστοσελίδα" if source_kind == "combined" else "την ιστοσελίδα" if source_kind == "website" else "τη φωτογραφία"
        message = f"Καταχωρίστηκαν {draft['ready_count']} στοιχεία από {source}."
        # A failure after the atomic commit must never be reported as a failed import.
        result = {}
        try:
            self._draft_path(token).unlink(missing_ok=True)
            # Keep unresolved records available for the next clarification, now deduplicated.
            if draft["review_count"]:
                result = self.preview(PhotoExtraction.model_validate(draft["extraction"]), deferred_ids=draft.get("deferred_ids", []), metadata=draft.get("metadata"))
        except Exception:
            message += " Για τα υπόλοιπα ασαφή στοιχεία στείλε ξανά την πηγή εισαγωγής."
        result.update(status="ok", saved=True, message=message, counts=draft["counts"])
        return result
