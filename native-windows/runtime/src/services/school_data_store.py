"""Single school-data commit boundary for native forms, imports and solver writes.

JSON is authoritative; SQLite is a checked mirror. All writers use one advisory
lock and an expected SHA-256 revision. Failed loads never become an empty school.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import uuid

if os.name == "nt":
    import msvcrt
else:
    import fcntl

from src.data_models import SchoolScheduleInput
from src.services.app_database import sync_app_database


class SchoolDataError(RuntimeError):
    pass


def revision(raw: bytes | None) -> str:
    return hashlib.sha256(raw).hexdigest() if raw is not None else "missing"


def validate(raw: bytes) -> dict:
    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("Expected a school object")
        SchoolScheduleInput.model_validate(value)
        return value
    except Exception as exc:
        raise SchoolDataError(
            "Το αρχείο του σχολείου δεν μπορεί να διαβαστεί. Η αποθήκευση έχει "
            "σταματήσει για να διατηρηθούν τα δεδομένα. Επαναφέρετε έγκυρο αντίγραφο ασφαλείας."
        ) from exc


def atomic_bytes(path: Path, raw: bytes) -> None:
    fd, name = tempfile.mkstemp(prefix=".school-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        # Windows cannot open a directory with os.open. The file was flushed
        # before the atomic replacement; POSIX additionally flushes its parent.
        if os.name != "nt":
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class SchoolDataStore:
    def __init__(self, path: str | Path):
        self.path = Path(path).resolve()
        self.database = self.path.with_name("app_data.sqlite3")
        self.backups = self.path.parent / ".school-backups"
        self.pending_sync = self.path.with_suffix(".sync-pending")

    @contextmanager
    def locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(".write.lock").open("a+b") as lock:
            if os.name == "nt" and lock.seek(0, os.SEEK_END) == 0:
                lock.write(b"\0")
                lock.flush()
            deadline = time.monotonic() + 10
            while True:
                try:
                    if os.name == "nt":
                        lock.seek(0)
                        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except (BlockingIOError, OSError):
                    if time.monotonic() >= deadline:
                        raise SchoolDataError("Μια άλλη αποθήκευση βρίσκεται σε εξέλιξη. Δοκιμάστε ξανά.")
                    time.sleep(0.025)
            try:
                yield
            finally:
                if os.name == "nt":
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lock, fcntl.LOCK_UN)

    def read(self) -> tuple[dict, str]:
        with self.locked():
            if not self.path.exists():
                return SchoolScheduleInput().model_dump(mode="json"), "missing"
            raw = self.path.read_bytes()
            return validate(raw), revision(raw)

    def _backup(self, raw: bytes, suffix: str = ".json") -> Path:
        self.backups.mkdir(mode=0o700, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = self.backups / (stamp + "-" + uuid.uuid4().hex[:8] + suffix)
        atomic_bytes(path, raw)
        # Keep 20 validated school revisions. Damaged originals remain recoverable.
        for old in sorted(self.backups.glob("*.json"), reverse=True)[20:]:
            old.unlink()
        return path

    def write(self, value: dict, expected_revision: str) -> str:
        raw = json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")
        validate(raw)
        from src.services.pupil_membership import explicit_membership_errors
        parsed = SchoolScheduleInput.model_validate(value)
        errors = explicit_membership_errors(parsed)
        from src.services.external_school_calendar import external_input_errors
        errors.extend(external_input_errors(parsed))
        from src.services.section_subject_sequence import sequence_input_errors
        errors.extend(issue['message'] for issue in sequence_input_errors(parsed, parsed.constraints))
        if errors: raise SchoolDataError('\n'.join(errors))
        with self.locked():
            before = self.path.read_bytes() if self.path.exists() else None
            if before is not None:
                validate(before)  # Never overwrite an unreadable existing school.
            if revision(before) != expected_revision:
                raise SchoolDataError("Τα δεδομένα άλλαξαν από άλλη ενέργεια. Φορτώστε τα ξανά πριν αποθηκεύσετε.")
            if before is not None and before != raw:
                self._backup(before)
            self._commit(raw, before)
        return revision(raw)

    def _commit(self, raw: bytes, before: bytes | None) -> None:
        atomic_bytes(self.pending_sync, b"pending")
        atomic_bytes(self.path, raw)
        try:
            sync_app_database(self.path, self.database)
        except Exception as exc:
            if before is None:
                self.path.unlink(missing_ok=True)
            else:
                atomic_bytes(self.path, before)
            # SQLite updates are transactional. The authoritative JSON is restored;
            # a subsequent checked refresh also repairs an interrupted mirror write.
            raise SchoolDataError(
                "Η αποθήκευση ακυρώθηκε επειδή απέτυχε ο συγχρονισμός της SQLite. "
                "Το προηγούμενο αρχείο του σχολείου διατηρήθηκε. Ελέγξτε χώρο και δικαιώματα."
            ) from exc
        self.pending_sync.unlink(missing_ok=True)

    def sync(self):
        with self.locked():
            validate(self.path.read_bytes())
            try:
                result = sync_app_database(self.path, self.database)
                self.pending_sync.unlink(missing_ok=True)
                return result
            except Exception as exc:
                raise SchoolDataError("Δεν ολοκληρώθηκε ο συγχρονισμός της SQLite. Τα δεδομένα του σχολείου διατηρήθηκαν.") from exc

    def recovery_status(self) -> dict:
        with self.locked():
            current = self.path.read_bytes() if self.path.exists() else None
            for candidate in sorted(self.backups.glob("*.json"), reverse=True):
                try:
                    validate(candidate.read_bytes())
                except SchoolDataError:
                    continue
                return {"status": "ok", "backup": candidate.name, "expected_revision": revision(current)}
            return {"status": "ok", "backup": None, "expected_revision": revision(current)}

    def restore(self, name: str, expected_revision: str) -> None:
        if Path(name).name != name or not name.endswith(".json"):
            raise SchoolDataError("Μη έγκυρο αντίγραφο ασφαλείας.")
        with self.locked():
            candidate = self.backups / name
            if candidate.is_symlink():
                raise SchoolDataError("Μη έγκυρο αντίγραφο ασφαλείας.")
            raw = candidate.read_bytes()
            validate(raw)
            before = self.path.read_bytes() if self.path.exists() else None
            if revision(before) != expected_revision:
                raise SchoolDataError("Τα δεδομένα άλλαξαν. Ελέγξτε ξανά πριν την επαναφορά.")
            if before is not None:
                self._backup(before, ".preserved")
            self._commit(raw, before)


def run_storage_command(command: str, payload: str) -> dict:
    from src.state_manager import DATA_FILE
    store = SchoolDataStore(DATA_FILE)
    if command == "school-recovery-status":
        return store.recovery_status()
    parsed = json.loads(payload)
    if command == "restore-school-backup":
        store.restore(parsed["backup"], parsed["expected_revision"])
    else:
        store.write(parsed["school"], parsed["expected_revision"])
    return {"status": "ok", "saved": True}
