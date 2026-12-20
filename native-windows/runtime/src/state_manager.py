import json
import os
from typing import List, Optional, Tuple

from src.data_models import Room, RoomUsageMode, SchoolScheduleInput, Section, Subject, Teacher
from src.services.input_validator import (
    build_validation_summary,
    get_pre_solve_diagnostics,
    validate_school_input,
    validation_issue_counts,
)
from src.services.app_database import sync_app_database
from src.services.preference_memory import (
    PreferenceMemory,
    load_preference_memory,
    record_schedule_review,
    save_preference_memory,
)
from src.services.program_memory import (
    ProgramMemory,
    load_program_memory,
    save_program_memory,
)
from src.services.room_name_sanitizer import sanitize_room_name
from src.services.section_setup_service import build_language_teaching_groups, find_related_teaching_groups
from src.services.section_identity import prepare_section_rows
from src.services.subject_identity import prepare_subject_rows
from src.services.teacher_identity import prepare_teacher_rows
from src.split_language_logic import (
    FRENCH_LANGUAGE_SUBJECT_ID,
    GERMAN_LANGUAGE_SUBJECT_ID,
    TWO_LANG_SUBJECT_ID,
    infer_specific_two_lang_subject_id,
    is_two_lang_subject,
)
from src.teaching_group_logic import is_teaching_group_section
from src.utils import is_foreign_language_section

DATA_FILE = "school_data.json"
MEMORY_FILE = "schedule_memory.json"
PROGRAM_MEMORY_FILE = "program_memory.json"
APP_DATABASE_FILE = "app_data.sqlite3"


def _strip_schedule_for_requirement_ids(schedule, requirement_ids: set[str]) -> bool:
    before = len(getattr(schedule, "scheduled_assignments", []) or [])
    schedule.scheduled_assignments = [
        scheduled
        for scheduled in getattr(schedule, "scheduled_assignments", []) or []
        if str(getattr(scheduled, "requirement_id", "") or "") in requirement_ids
    ]
    return before != len(schedule.scheduled_assignments)


def _cleanup_orphan_section_references(data: SchoolScheduleInput) -> bool:
    data.sync_legacy_from_core()

    changed = False
    valid_section_ids = {
        str(getattr(section, "id", "") or "").strip()
        for section in data.sections
        if str(getattr(section, "id", "") or "").strip()
    }

    original_assignment_count = len(data.assignments)
    data.assignments = [
        assignment
        for assignment in data.assignments
        if str(getattr(assignment, "section_id", "") or "").strip() in valid_section_ids
    ]
    changed = changed or (len(data.assignments) != original_assignment_count)

    original_requirement_count = len(data.teaching_requirements)
    data.teaching_requirements = [
        requirement
        for requirement in data.teaching_requirements
        if str(getattr(requirement, "section_id", "") or "").strip() in valid_section_ids
    ]
    changed = changed or (len(data.teaching_requirements) != original_requirement_count)

    requirement_ids = {
        str(getattr(requirement, "id", "") or "").strip()
        for requirement in data.teaching_requirements
        if str(getattr(requirement, "id", "") or "").strip()
    }
    legacy_requirement_ids = {
        str(getattr(assignment, "id", "") or "").strip()
        for assignment in data.assignments
        if str(getattr(assignment, "id", "") or "").strip()
    }
    requirement_ids.update(legacy_requirement_ids)

    changed = _strip_schedule_for_requirement_ids(data.base_schedule, requirement_ids) or changed

    for room in data.rooms:
        assigned_section_id = str(getattr(room, "assigned_section_id", "") or "").strip()
        if not assigned_section_id or assigned_section_id in valid_section_ids:
            continue
        changed = True
        room.assigned_section_id = None
        usage_mode = getattr(getattr(room, "usage_mode", None), "value", getattr(room, "usage_mode", RoomUsageMode.GENERAL.value))
        supported_subject_ids = list(getattr(room, "supported_subject_ids", []) or [])
        if usage_mode == RoomUsageMode.SECTION_HOME.value:
            room.usage_mode = RoomUsageMode.GENERAL
            room.supported_subject_ids = []
        elif usage_mode == RoomUsageMode.MIXED.value:
            room.usage_mode = RoomUsageMode.SUBJECT_SPECIFIC if supported_subject_ids else RoomUsageMode.GENERAL
        elif usage_mode == RoomUsageMode.SUBJECT_SPECIFIC.value:
            room.usage_mode = RoomUsageMode.SUBJECT_SPECIFIC
        else:
            room.usage_mode = RoomUsageMode.GENERAL

    original_constraints_count = len(data.constraints)
    data.constraints = [
        constraint
        for constraint in data.constraints
        if not (
            str(getattr(getattr(constraint, "scope", None), "value", getattr(constraint, "scope", ""))) == "section"
            and str(getattr(constraint, "section_id", "") or "").strip() not in valid_section_ids
        )
    ]
    changed = changed or (len(data.constraints) != original_constraints_count)

    for plan in data.emergency_plans:
        original_modified_sections = list(getattr(plan, "modified_sections", []) or [])
        plan.modified_sections = [
            section_id
            for section_id in original_modified_sections
            if str(section_id or "").strip() in valid_section_ids
        ]
        changed = changed or (plan.modified_sections != original_modified_sections)

        original_assignment_slots = dict(getattr(plan, "assignment_slots", {}) or {})
        plan.assignment_slots = {
            assignment_id: slots
            for assignment_id, slots in original_assignment_slots.items()
            if str(assignment_id or "").strip() in requirement_ids
        }
        changed = changed or (plan.assignment_slots != original_assignment_slots)
        changed = _strip_schedule_for_requirement_ids(plan.repaired_schedule, requirement_ids) or changed

    if changed:
        data.sync_legacy_from_core()

    return changed


def _cleanup_room_name_artifacts(data: SchoolScheduleInput) -> bool:
    changed = False
    for room in data.rooms:
        sanitized_name = sanitize_room_name(getattr(room, "name", None))
        if sanitized_name and sanitized_name != room.name:
            room.name = sanitized_name
            changed = True
    return changed


def _cleanup_two_lang_subjects(data: SchoolScheduleInput, *, ensure_catalog_subjects: bool = True) -> bool:
    school_type_value = getattr(getattr(data, "school_type", None), "value", getattr(data, "school_type", ""))
    has_two_lang_data = any(is_two_lang_subject(getattr(subject, "id", "")) for subject in getattr(data, "subjects", []) or [])
    has_two_lang_data = has_two_lang_data or any(
        is_two_lang_subject(getattr(requirement, "subject_id", ""))
        for requirement in getattr(data, "teaching_requirements", []) or []
    )
    has_two_lang_data = has_two_lang_data or any(
        any(is_two_lang_subject(subject_id) for subject_id in list(getattr(section, "group_subject_ids", []) or []))
        for section in getattr(data, "sections", []) or []
    )
    if str(school_type_value or "").lower() != "gymnasium" and not has_two_lang_data:
        return False

    changed = False
    teacher_by_id = {
        str(getattr(teacher, "id", "") or "").strip(): teacher
        for teacher in getattr(data, "teachers", []) or []
        if str(getattr(teacher, "id", "") or "").strip()
    }
    section_name_by_id = {
        str(getattr(section, "id", "") or "").strip(): str(getattr(section, "name", "") or "").strip()
        for section in getattr(data, "sections", []) or []
        if str(getattr(section, "id", "") or "").strip()
    }

    for section in getattr(data, "sections", []) or []:
        current_subject_ids = list(getattr(section, "group_subject_ids", []) or [])
        if not current_subject_ids:
            continue
        normalized_subject_ids = []
        for subject_id in current_subject_ids:
            normalized_subject_ids.append(
                infer_specific_two_lang_subject_id(
                    subject_id,
                    section_id=str(getattr(section, "id", "") or ""),
                    section_name=str(getattr(section, "name", "") or ""),
                )
                or str(subject_id or "")
            )
        if normalized_subject_ids != current_subject_ids:
            section.group_subject_ids = normalized_subject_ids
            changed = True

    for requirement in getattr(data, "teaching_requirements", []) or []:
        teacher = teacher_by_id.get(str(getattr(requirement, "teacher_id", "") or "").strip())
        normalized_subject_id = infer_specific_two_lang_subject_id(
            getattr(requirement, "subject_id", ""),
            section_id=str(getattr(requirement, "section_id", "") or ""),
            section_name=section_name_by_id.get(str(getattr(requirement, "section_id", "") or "").strip(), ""),
            teacher_specialty=getattr(teacher, "specialty", ""),
        )
        if normalized_subject_id and normalized_subject_id != getattr(requirement, "subject_id", ""):
            requirement.subject_id = normalized_subject_id
            changed = True

    subjects_by_id = {
        str(getattr(subject, "id", "") or "").strip(): subject
        for subject in getattr(data, "subjects", []) or []
        if str(getattr(subject, "id", "") or "").strip()
    }
    if ensure_catalog_subjects and has_two_lang_data:
        for subject_id, subject_name in (
            (FRENCH_LANGUAGE_SUBJECT_ID, "Γαλλικά"),
            (GERMAN_LANGUAGE_SUBJECT_ID, "Γερμανικά"),
        ):
            if subject_id not in subjects_by_id:
                data.subjects.append(Subject(id=subject_id, name=subject_name))
                changed = True

    active_subject_ids = {
        str(getattr(requirement, "subject_id", "") or "").strip()
        for requirement in getattr(data, "teaching_requirements", []) or []
        if str(getattr(requirement, "subject_id", "") or "").strip()
    }
    active_subject_ids.update(
        str(subject_id or "").strip()
        for section in getattr(data, "sections", []) or []
        for subject_id in list(getattr(section, "group_subject_ids", []) or [])
        if str(subject_id or "").strip()
    )
    filtered_subjects = [
        subject
        for subject in getattr(data, "subjects", []) or []
        if str(getattr(subject, "id", "") or "").strip() != TWO_LANG_SUBJECT_ID
        or TWO_LANG_SUBJECT_ID in active_subject_ids
    ]
    if len(filtered_subjects) != len(getattr(data, "subjects", []) or []):
        data.subjects = filtered_subjects
        changed = True

    if changed:
        data.sync_legacy_from_core()
        data.sync_core_from_legacy()

    return changed


def _split_counts_evenly(total_students: int, groups: int = 2) -> list[int]:
    safe_total = max(int(total_students or 0), 0)
    safe_groups = max(int(groups or 1), 1)
    base = safe_total // safe_groups
    remainder = safe_total % safe_groups
    return [base + (1 if index < remainder else 0) for index in range(safe_groups)]


def _retarget_schedule_entries(schedule, requirement_section_ids: dict[str, str]) -> bool:
    changed = False
    for scheduled_assignment in getattr(schedule, "scheduled_assignments", []) or []:
        requirement_id = str(getattr(scheduled_assignment, "requirement_id", "") or "").strip()
        next_section_id = requirement_section_ids.get(requirement_id)
        if not next_section_id:
            continue
        for entry in getattr(scheduled_assignment, "entries", []) or []:
            if str(getattr(entry, "section_id", "") or "").strip() == next_section_id:
                continue
            entry.section_id = next_section_id
            changed = True
    return changed


def _cleanup_base_assignments_to_existing_teaching_groups(data: SchoolScheduleInput) -> bool:
    sections_by_id = {
        str(getattr(section, "id", "") or "").strip(): section
        for section in getattr(data, "sections", []) or []
        if str(getattr(section, "id", "") or "").strip()
    }
    requirement_section_updates: dict[str, str] = {}
    changed = False

    for requirement in getattr(data, "teaching_requirements", []) or []:
        section_id = str(getattr(requirement, "section_id", "") or "").strip()
        if not section_id:
            continue
        section = sections_by_id.get(section_id)
        if section is None or is_teaching_group_section(section):
            continue
        related_groups = find_related_teaching_groups(
            section_id,
            str(getattr(requirement, "subject_id", "") or "").strip(),
            data.sections,
        )
        if len(related_groups) != 1:
            continue
        target_group_id = str(getattr(related_groups[0], "id", "") or "").strip()
        if not target_group_id or target_group_id == section_id:
            continue
        requirement.section_id = target_group_id
        requirement_section_updates[str(getattr(requirement, "id", "") or "").strip()] = target_group_id
        changed = True

    if requirement_section_updates:
        changed = _retarget_schedule_entries(data.base_schedule, requirement_section_updates) or changed
        for plan in getattr(data, "emergency_plans", []) or []:
            changed = _retarget_schedule_entries(getattr(plan, "repaired_schedule", None), requirement_section_updates) or changed

    if changed:
        data.sync_legacy_from_core()
        data.sync_core_from_legacy()

    return changed


def _cleanup_base_two_lang_assignments_to_teaching_groups(data: SchoolScheduleInput) -> bool:
    school_type_value = getattr(getattr(data, "school_type", None), "value", getattr(data, "school_type", ""))
    if str(school_type_value or "").lower() != "gymnasium":
        return False

    changed = False
    teacher_by_id = {
        str(getattr(teacher, "id", "") or "").strip(): teacher
        for teacher in getattr(data, "teachers", []) or []
        if str(getattr(teacher, "id", "") or "").strip()
    }
    sections_by_id = {
        str(getattr(section, "id", "") or "").strip(): section
        for section in getattr(data, "sections", []) or []
        if str(getattr(section, "id", "") or "").strip()
    }
    base_two_lang_requirements: dict[str, dict[str, list]] = {}

    for requirement in getattr(data, "teaching_requirements", []) or []:
        section_id = str(getattr(requirement, "section_id", "") or "").strip()
        section = sections_by_id.get(section_id)
        if section is None or is_teaching_group_section(section):
            continue
        teacher = teacher_by_id.get(str(getattr(requirement, "teacher_id", "") or "").strip())
        normalized_subject_id = infer_specific_two_lang_subject_id(
            getattr(requirement, "subject_id", ""),
            section_id=section_id,
            section_name=str(getattr(section, "name", "") or ""),
            teacher_specialty=getattr(teacher, "specialty", ""),
        )
        if normalized_subject_id not in {FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID}:
            continue
        base_two_lang_requirements.setdefault(section_id, {}).setdefault(normalized_subject_id, []).append(requirement)

    requirement_section_updates: dict[str, str] = {}
    existing_section_rows = [section.model_dump(mode="json") for section in getattr(data, "sections", []) or []]

    for base_section_id, assignments_by_subject in base_two_lang_requirements.items():
        base_section = sections_by_id.get(base_section_id)
        if base_section is None:
            continue

        target_group_id_by_subject: dict[str, str] = {}
        for subject_id in (FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID):
            if not assignments_by_subject.get(subject_id):
                continue
            related_groups = find_related_teaching_groups(base_section_id, subject_id, data.sections)
            if len(related_groups) == 1:
                target_group_id_by_subject[subject_id] = str(getattr(related_groups[0], "id", "") or "").strip()

        needs_group_creation = (
            set(assignments_by_subject.keys()) == {FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID}
            and set(target_group_id_by_subject.keys()) != {FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID}
        )
        if needs_group_creation:
            french_count, german_count = _split_counts_evenly(int(getattr(base_section, "count", 0) or 0), groups=2)
            generated_rows = build_language_teaching_groups(
                [base_section],
                french_count=french_count,
                german_count=german_count,
                existing_section_rows=existing_section_rows,
            )
            rows_to_append = []
            for row in generated_rows:
                group_subject_ids = list(row.get("group_subject_ids", []) or [])
                if group_subject_ids and str(group_subject_ids[0]) in target_group_id_by_subject:
                    continue
                rows_to_append.append(row)
            if rows_to_append:
                existing_section_rows.extend(rows_to_append)
                for row in rows_to_append:
                    group_subject_ids = list(row.get("group_subject_ids", []) or [])
                    if group_subject_ids:
                        target_group_id_by_subject[str(group_subject_ids[0])] = str(row.get("id", "") or "").strip()
                data.sections.extend(Section(**row) for row in rows_to_append)
                sections_by_id.update(
                    {
                        str(row.get("id", "") or "").strip(): next(
                            section for section in data.sections if str(getattr(section, "id", "") or "").strip() == str(row.get("id", "") or "").strip()
                        )
                        for row in rows_to_append
                        if str(row.get("id", "") or "").strip()
                    }
                )
                changed = True

        for subject_id, requirements in assignments_by_subject.items():
            target_group_id = target_group_id_by_subject.get(subject_id)
            if not target_group_id:
                continue
            for requirement in requirements:
                if str(getattr(requirement, "section_id", "") or "").strip() == target_group_id:
                    continue
                requirement.section_id = target_group_id
                requirement_section_updates[str(getattr(requirement, "id", "") or "").strip()] = target_group_id
                changed = True

    if requirement_section_updates:
        changed = _retarget_schedule_entries(data.base_schedule, requirement_section_updates) or changed
        for plan in getattr(data, "emergency_plans", []) or []:
            changed = _retarget_schedule_entries(getattr(plan, "repaired_schedule", None), requirement_section_updates) or changed

    if changed:
        data.sync_legacy_from_core()
        data.sync_core_from_legacy()

    return changed


def _cleanup_unscheduled_import_assignment_duplicates(data: SchoolScheduleInput) -> bool:
    scheduled_requirement_ids = {
        str(getattr(scheduled_assignment, "requirement_id", "") or "").strip()
        for scheduled_assignment in getattr(data.base_schedule, "scheduled_assignments", []) or []
        if list(getattr(scheduled_assignment, "entries", []) or [])
    }
    for plan in getattr(data, "emergency_plans", []) or []:
        scheduled_requirement_ids.update(
            str(getattr(scheduled_assignment, "requirement_id", "") or "").strip()
            for scheduled_assignment in getattr(getattr(plan, "repaired_schedule", None), "scheduled_assignments", []) or []
            if list(getattr(scheduled_assignment, "entries", []) or [])
        )

    grouped_requirements: dict[tuple[str, str, str, int, str, str], list] = {}
    for requirement in getattr(data, "teaching_requirements", []) or []:
        key = (
            str(getattr(requirement, "teacher_id", "") or "").strip(),
            str(getattr(requirement, "subject_id", "") or "").strip(),
            str(getattr(requirement, "section_id", "") or "").strip(),
            int(getattr(requirement, "hours_per_week", 0) or 0),
            str(getattr(requirement, "co_teacher_id", "") or "").strip(),
            str(getattr(requirement, "room_id", "") or "").strip(),
        )
        grouped_requirements.setdefault(key, []).append(requirement)

    removed_ids: set[str] = set()
    for requirements in grouped_requirements.values():
        if len(requirements) < 2:
            continue
        removable = [
            requirement
            for requirement in requirements
            if str(getattr(requirement, "id", "") or "").strip() not in scheduled_requirement_ids
        ]
        if len(removable) == len(requirements):
            removable = removable[1:]
        removable_ids = {
            str(getattr(requirement, "id", "") or "").strip()
            for requirement in removable
            if str(getattr(requirement, "id", "") or "").strip()
        }
        removed_ids.update(removable_ids)

    if not removed_ids:
        return False

    data.teaching_requirements = [
        requirement
        for requirement in getattr(data, "teaching_requirements", []) or []
        if str(getattr(requirement, "id", "") or "").strip() not in removed_ids
    ]
    _strip_schedule_for_requirement_ids(
        data.base_schedule,
        {
            str(getattr(requirement, "id", "") or "").strip()
            for requirement in getattr(data, "teaching_requirements", []) or []
            if str(getattr(requirement, "id", "") or "").strip()
        },
    )
    for plan in getattr(data, "emergency_plans", []) or []:
        _strip_schedule_for_requirement_ids(
            getattr(plan, "repaired_schedule", None),
            {
                str(getattr(requirement, "id", "") or "").strip()
                for requirement in getattr(data, "teaching_requirements", []) or []
                if str(getattr(requirement, "id", "") or "").strip()
            },
        )
    data.sync_legacy_from_core()
    data.sync_core_from_legacy()
    return True


def _new_legacy_split_section_ids(
    current_sections: list[Section],
    prepared_rows: list[dict],
) -> list[str]:
    existing_legacy_ids = {
        str(getattr(section, "id", "") or "").strip()
        for section in list(current_sections or [])
        if not bool(getattr(section, "is_teaching_group", False))
        and is_foreign_language_section(
            str(getattr(section, "id", "") or ""),
            str(getattr(section, "name", "") or ""),
        )
    }
    blocked_ids: list[str] = []
    for row in list(prepared_rows or []):
        section_id = str(row.get("id", "") or "").strip()
        section_name = str(row.get("name", "") or "").strip()
        if bool(row.get("is_teaching_group")):
            continue
        if not is_foreign_language_section(section_id, section_name):
            continue
        if section_id and section_id in existing_legacy_ids:
            continue
        blocked_ids.append(section_id or section_name or "(χωρίς αναγνωριστικό)")
    return blocked_ids


class StateManager:
    def __init__(self):
        self.file_path = DATA_FILE
        self.memory_path = MEMORY_FILE
        self.program_memory_path = PROGRAM_MEMORY_FILE
        self.data = self.load_data()
        self.preference_memory = self.load_preference_memory()
        self.program_memory = self.load_program_memory()

    def sync_app_database(self):
        from src.services.school_data_store import SchoolDataStore
        return SchoolDataStore(self.file_path).sync()

    def load_data(self) -> SchoolScheduleInput:
        from src.services.school_data_store import SchoolDataStore
        store = SchoolDataStore(self.file_path)
        # A failed reload also prevents saves through an already existing manager.
        self._data_revision = None
        raw, loaded_revision = store.read()
        data = SchoolScheduleInput(**raw)
        data.sync_legacy_from_core()
        changed = False
        # FET activities have explicit identities. Heuristic legacy repairs can merge them.
        if not data.fet_source:
            changed = _cleanup_two_lang_subjects(data)
            changed = _cleanup_base_two_lang_assignments_to_teaching_groups(data) or changed
            changed = _cleanup_base_assignments_to_existing_teaching_groups(data) or changed
            changed = _cleanup_unscheduled_import_assignment_duplicates(data) or changed
            changed = _cleanup_orphan_section_references(data) or changed
            changed = _cleanup_room_name_artifacts(data) or changed
        if changed and loaded_revision != "missing":
            loaded_revision = store.write({**raw, **data.model_dump(mode="json")}, loaded_revision)
        elif loaded_revision != "missing":
            store.sync()
        self._data_revision = loaded_revision
        return data

    def save_data(self, input_data: SchoolScheduleInput, *, ensure_catalog_subjects: bool = True):
        from src.services.school_data_store import SchoolDataStore, SchoolDataError
        if self._data_revision is None:
            raise SchoolDataError("Η φόρτωση απέτυχε. Η αποθήκευση είναι απενεργοποιημένη μέχρι την ανάκτηση των δεδομένων.")
        from src.services.external_school_calendar import external_input_errors
        external_errors = external_input_errors(input_data)
        if external_errors:
            raise ValueError("Δεν αποθηκεύτηκαν οι αλλαγές: " + " · ".join(external_errors))
        data = input_data.model_copy(deep=True)
        data.sync_core_from_legacy()
        # FET activities have explicit identities. Heuristic legacy repairs can merge them.
        if not data.fet_source:
            _cleanup_two_lang_subjects(data, ensure_catalog_subjects=ensure_catalog_subjects)
            _cleanup_base_two_lang_assignments_to_teaching_groups(data)
            _cleanup_base_assignments_to_existing_teaching_groups(data)
            _cleanup_unscheduled_import_assignment_duplicates(data)
            _cleanup_room_name_artifacts(data)
        store = SchoolDataStore(self.file_path)
        original, _ = store.read()
        self._data_revision = store.write({**original, **data.model_dump(mode="json")}, self._data_revision)
        data.sync_legacy_from_core()
        self.data = data

    def load_preference_memory(self) -> PreferenceMemory:
        return load_preference_memory(self.memory_path, school_name=self.data.school_name)

    def save_preference_memory(self):
        try:
            self.preference_memory.school_name = self.data.school_name
            save_preference_memory(self.memory_path, self.preference_memory)
        except Exception as exc:
            print(f"Error saving preference memory: {exc}")

    def load_program_memory(self) -> ProgramMemory:
        return load_program_memory(self.program_memory_path, school_name=self.data.school_name)

    def save_program_memory(self):
        try:
            self.program_memory.school_name = self.data.school_name
            save_program_memory(self.program_memory_path, self.program_memory)
        except Exception as exc:
            print(f"Error saving program memory: {exc}")

    def record_schedule_review(
        self,
        solve_result,
        rating: int,
        comment: str = "",
        schedule_kind: str = "base",
        input_data: Optional[SchoolScheduleInput] = None,
        feedback_intent=None,
    ):
        review = record_schedule_review(
            memory=self.preference_memory,
            input_data=input_data or self.data,
            solve_result=solve_result,
            schedule_kind=schedule_kind,
            rating=rating,
            comment=comment,
            schedule_id=getattr(solve_result, "candidate_id", None),
            feedback_intent=feedback_intent,
        )
        self.save_preference_memory()
        return review

    def get_teachers_df(self):
        return [teacher.model_dump() for teacher in self.data.teachers]

    def update_teachers_from_dicts(self, dicts: List[dict]):
        prepared_rows = prepare_teacher_rows(list(dicts or []))
        self.data.teachers = [Teacher(**row) for row in prepared_rows]
        teacher_ids = {teacher.id for teacher in self.data.teachers}
        for section in self.data.sections:
            if section.responsible_teacher_id not in teacher_ids:
                section.responsible_teacher_id = None
        self.save_data(self.data)

    def get_subjects_df(self):
        return [subject.model_dump() for subject in self.data.subjects]

    def update_subjects_from_dicts(self, dicts: List[dict]):
        prepared_rows = prepare_subject_rows(list(dicts or []), school_type=self.data.school_type)
        self.data.subjects = [Subject(**row) for row in prepared_rows]
        self.save_data(self.data, ensure_catalog_subjects=False)

    def get_sections_df(self):
        return [section.model_dump() for section in self.data.sections]

    def update_sections_from_dicts(self, dicts: List[dict]):
        prepared_rows = prepare_section_rows(list(dicts or []))
        blocked_legacy_ids = _new_legacy_split_section_ids(self.data.sections, prepared_rows)
        if blocked_legacy_ids:
            sample = ", ".join(blocked_legacy_ids[:5])
            if len(blocked_legacy_ids) > 5:
                sample += f", ... (+{len(blocked_legacy_ids) - 5})"
            raise ValueError(
                "Τα legacy `_FR/_DE` sections δεν είναι πλέον έγκυρο authoring target. "
                f"Χρησιμοποιήστε teaching groups αντί για: {sample}"
            )
        from src.services.rotation_setup import reconcile_rotation_assignments
        updated = self.data.model_copy(deep=True)
        updated.sections = [Section(**row) for row in prepared_rows]
        teacher_ids = {teacher.id for teacher in updated.teachers}
        for section in updated.sections:
            if section.responsible_teacher_id and section.responsible_teacher_id not in teacher_ids:
                raise ValueError(f"Δεν υπάρχει ο υπεύθυνος καθηγητής {section.responsible_teacher_id} για το τμήμα {section.name}.")
        from src.services.teaching_group_membership import teaching_group_membership_errors
        membership_errors = teaching_group_membership_errors(updated)
        if membership_errors:
            raise ValueError("\n".join(membership_errors))
        reconcile_rotation_assignments(self.data, updated)
        _cleanup_orphan_section_references(updated)
        self.save_data(updated)

    def get_rooms_df(self):
        return [room.model_dump(mode="json") for room in self.data.rooms]

    def update_rooms_from_dicts(self, dicts: List[dict]):
        self.data.rooms = [Room(**row) for row in dicts]
        self.save_data(self.data)

    def clear_all_data(self):
        self.data = SchoolScheduleInput()
        self.save_data(self.data)
        self.preference_memory = PreferenceMemory(school_name="")
        self.save_preference_memory()
        self.program_memory = ProgramMemory(school_name="")
        self.save_program_memory()

    def seed_defaults(self, school_type: str):
        from src.greek_curriculum import get_default_subjects

        type_key = str(school_type or "gymnasium").lower()
        if type_key == "gymnasium":
            legacy_ids = {"GLOS_GYM", "LIT_GYM", "HE_GYM", "FR_GER_GYM", "ANC_GYM", "MOD_GYM", "ECON_GYM"}
            active_subject_ids = {
                str(getattr(requirement, "subject_id", "") or "").strip()
                for requirement in getattr(self.data, "teaching_requirements", []) or []
            }
            active_subject_ids.update(
                str(getattr(assignment, "subject_id", "") or "").strip()
                for assignment in getattr(self.data, "assignments", []) or []
            )
            self.data.subjects = [
                subject
                for subject in self.data.subjects
                if subject.id not in legacy_ids or subject.id in active_subject_ids
            ]

        defaults = get_default_subjects(type_key)
        existing_ids = {subject.id for subject in self.data.subjects}
        for subject in defaults:
            if subject.id not in existing_ids:
                self.data.subjects.append(subject)
        self.save_data(self.data)

    def get_pre_solve_diagnostics(self, input_data: Optional[SchoolScheduleInput] = None) -> List[str]:
        data = input_data or self.data
        data.sync_core_from_legacy()
        return get_pre_solve_diagnostics(data)

    def get_validation_issues(self, input_data: Optional[SchoolScheduleInput] = None):
        data = input_data or self.data
        data.sync_core_from_legacy()
        return validate_school_input(data)

    def get_validation_summary(
        self,
        input_data: Optional[SchoolScheduleInput] = None,
        *,
        title: str = "### Έλεγχος δεδομένων",
        max_items_per_severity: int = 6,
        include_success_message: bool = False,
    ) -> str:
        data = input_data or self.data
        data.sync_core_from_legacy()
        return build_validation_summary(
            data,
            title=title,
            max_items_per_severity=max_items_per_severity,
            include_success_message=include_success_message,
        )

    def get_validation_issue_counts(self, input_data: Optional[SchoolScheduleInput] = None) -> dict[str, int]:
        return validation_issue_counts(self.get_validation_issues(input_data=input_data))

    def can_solve(self, input_data: Optional[SchoolScheduleInput] = None) -> Tuple[bool, List[str]]:
        data = input_data or self.data
        issues = validate_school_input(data)
        diagnostics = [issue.message for issue in issues]
        fatal = [issue for issue in issues if str(issue.severity.value if hasattr(issue.severity, "value") else issue.severity) == "error"]
        return len(fatal) == 0, diagnostics
