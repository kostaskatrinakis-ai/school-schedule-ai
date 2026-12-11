"""Preserve a readable previous timetable before changing the active school."""
from pathlib import Path

from src.data_models import WeeklySchedule
from src.services.school_data_store import SchoolDataError


def replace_active_schedule(manager, data):
    from src.services.schedule_archive import archive_base_schedule, read_archive_payload, validate_archive_payload
    from src.services.solver_continuation import schedule_fingerprint

    previous = manager.data.model_copy(deep=True)
    archive = None
    if previous.base_schedule.entries() and (
        schedule_fingerprint(previous.base_schedule) != schedule_fingerprint(data.base_schedule)
    ):
        try:
            archive = archive_base_schedule(
                previous,
                action="before_schedule_replacement",
                action_label="Πριν από νέο πρόγραμμα",
                archive_root=Path(manager.file_path).resolve().parent / "schedule_archives",
            )
            if archive is None:
                raise ValueError("Missing previous timetable archive")
            payload = read_archive_payload(archive.path)
            validate_archive_payload(payload)
            restored = WeeklySchedule.model_validate(payload["schedule"])
            if schedule_fingerprint(restored) != schedule_fingerprint(previous.base_schedule):
                raise ValueError("Previous timetable archive verification failed")
        except Exception as exc:
            raise SchoolDataError(
                "Δεν αποθηκεύτηκε το νέο πρόγραμμα επειδή δεν μπόρεσε να διατηρηθεί "
                "έγκυρο αντίγραφο του προηγούμενου στο ιστορικό. "
                "Το προηγούμενο πρόγραμμα παραμένει ενεργό. Ελέγξτε χώρο και δικαιώματα."
            ) from exc
    manager.save_data(data)
    return archive
