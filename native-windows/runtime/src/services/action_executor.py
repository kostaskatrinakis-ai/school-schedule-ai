from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Optional

from pydantic import BaseModel, Field

from src.data_models import (
    ActionType,
    AssignmentType,
    AssistantAction,
    AssistantIntent,
    ConstraintActionPayload,
    ConstraintScope,
    Day,
    GlobalConstraint,
    Room,
    RoomActionPayload,
    RoomConstraint,
    RoomType,
    RoomUsageMode,
    SchoolConfigActionPayload,
    SchoolScheduleInput,
    SchoolType,
    Section,
    SectionActionPayload,
    SectionConstraint,
    SolverRulesActionPayload,
    Subject,
    SubjectActionPayload,
    Teacher,
    TeacherActionPayload,
    TeacherConstraint,
    TeachingRequirement,
    TeachingRequirementActionPayload,
    TimeSlot,
    ValidationSeverity,
)
from src.services.input_validator import validate_school_input
from src.services.room_name_sanitizer import sanitize_room_name
from src.services.section_identity import generate_section_id, prepare_section_rows
from src.services.subject_identity import generate_subject_id
from src.services.section_setup_service import find_related_teaching_groups
from src.teaching_group_logic import group_subject_ids_for_section, is_teaching_group_section, member_section_ids_for_section
from src.utils import is_foreign_language_section, transliterate_greek
from src.utils import generate_teacher_id


class ActionExecutionResult(BaseModel):
    applied: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    trigger_generate_schedule: bool = False
    needs_clarification: bool = False
    clarification_question: Optional[str] = None


def _normalize_token(value: str) -> str:
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(value))
    no_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    upper = no_marks.upper().strip()
    return re.sub(r"[^A-Z0-9Α-Ω]", "", upper)


def _variants(value: str) -> list[str]:
    if not value:
        return []
    options = {_normalize_token(value), _normalize_token(transliterate_greek(value))}
    return [item for item in options if item]


def _resolve_id_from_value(value: Optional[str], id_to_name: dict[str, str]) -> tuple[Optional[str], list[str]]:
    if not value:
        return None, []
    value_str = str(value).strip()
    if not value_str:
        return None, []
    id_by_upper = {entity_id.upper(): entity_id for entity_id in id_to_name.keys()}
    if value_str.upper() in id_by_upper:
        entity_id = id_by_upper[value_str.upper()]
        return entity_id, [entity_id]

    query_variants = _variants(value_str)
    if not query_variants:
        return None, []

    exact_matches: list[str] = []
    fuzzy_matches: list[str] = []
    for entity_id, entity_name in id_to_name.items():
        entity_variants = set(_variants(entity_id) + _variants(entity_name))
        if any(query_variant in entity_variants for query_variant in query_variants):
            exact_matches.append(entity_id)
            continue
        if any(any(query_variant and query_variant in entity_variant for entity_variant in entity_variants) for query_variant in query_variants):
            fuzzy_matches.append(entity_id)

    if exact_matches:
        unique = list(dict.fromkeys(exact_matches))
        return (unique[0], unique) if len(unique) == 1 else (None, unique)
    if fuzzy_matches:
        unique = list(dict.fromkeys(fuzzy_matches))
        return (unique[0], unique) if len(unique) == 1 else (None, unique)
    return None, []


def _parse_hours(value: Optional[int]) -> Optional[int]:
    if value is None:
        return None
    try:
        parsed = int(value)
    except Exception:
        return None
    return parsed if parsed > 0 else None


def _parse_assignment_type(value: Optional[str]) -> AssignmentType:
    normalized = str(value or "").strip().upper()
    if normalized in {"A", "Α"}:
        return AssignmentType.A
    if normalized in {"B", "Β"}:
        return AssignmentType.B
    if normalized in {"C", "Γ"}:
        return AssignmentType.C
    return AssignmentType.A_B


def _parse_room_type(value: Optional[object]) -> RoomType:
    if isinstance(value, RoomType):
        return value
    normalized = str(value or "").strip().lower()
    if normalized in {item.value for item in RoomType}:
        return RoomType(normalized)
    return RoomType.CLASSROOM


def _parse_room_usage_mode(
    value: Optional[object],
    *,
    has_section: bool,
    has_subjects: bool,
) -> RoomUsageMode:
    if isinstance(value, RoomUsageMode):
        return value
    normalized = str(value or "").strip().lower()
    if normalized in {item.value for item in RoomUsageMode}:
        return RoomUsageMode(normalized)
    if has_section and has_subjects:
        return RoomUsageMode.MIXED
    if has_section:
        return RoomUsageMode.SECTION_HOME
    if has_subjects:
        return RoomUsageMode.SUBJECT_SPECIFIC
    return RoomUsageMode.GENERAL


def _sanitize_room_code_fragment(value: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", str(value or "").upper()).strip("_")


def _room_prefix(room_type_value: RoomType, is_lab: bool) -> str:
    if is_lab or room_type_value == RoomType.LAB:
        return "LAB"
    if room_type_value == RoomType.GYM:
        return "GYM"
    if room_type_value == RoomType.MULTIPURPOSE:
        return "MPR"
    if room_type_value == RoomType.OTHER:
        return "RM"
    return "ROOM"


def _generate_room_id(
    data: SchoolScheduleInput,
    *,
    name: str,
    room_type: RoomType,
    is_lab: bool,
    assigned_section_id: Optional[str],
    supported_subject_ids: list[str],
    exclude_room_id: Optional[str] = None,
) -> str:
    section_fragment = _sanitize_room_code_fragment(assigned_section_id or "")
    subject_fragment = "_".join(
        [
            _sanitize_room_code_fragment(subject_id)
            for subject_id in supported_subject_ids[:2]
            if _sanitize_room_code_fragment(subject_id)
        ]
    )
    name_fragment = _sanitize_room_code_fragment(name)
    prefix = _room_prefix(room_type, is_lab)
    if section_fragment and subject_fragment:
        base = f"{prefix}_{section_fragment}_{subject_fragment}"
    elif section_fragment:
        base = f"{prefix}_{section_fragment}"
    elif subject_fragment:
        base = f"{prefix}_{subject_fragment}"
    elif name_fragment:
        base = f"{prefix}_{name_fragment}"
    else:
        base = prefix

    existing_ids = {room.id for room in data.rooms if room.id != exclude_room_id}
    candidate = base
    suffix = 2
    while candidate in existing_ids:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


def _resolve_subject_ids_list(
    data: SchoolScheduleInput,
    *,
    subject_ids: Optional[list[str]],
    subject_names: Optional[list[str]],
    result: ActionExecutionResult,
) -> list[str]:
    values = [item for item in list(subject_ids or []) + list(subject_names or []) if str(item or "").strip()]
    resolved: list[str] = []
    for value in values:
        subject_id = _resolve_subject_id(data, value, result)
        if result.errors or result.needs_clarification:
            return []
        if subject_id and subject_id not in resolved:
            resolved.append(subject_id)
    return resolved


def _parse_room_slots(values: Optional[list[str]], result: ActionExecutionResult) -> list[TimeSlot]:
    slots: list[TimeSlot] = []
    for raw_value in list(values or []):
        token = str(raw_value or "").strip()
        if not token:
            continue
        if ":" not in token:
            result.errors.append(f"Μη έγκυρο room slot '{token}'. Χρησιμοποίησε μορφή Day:Period.")
            return []
        day_value, period_value = token.split(":", 1)
        try:
            slots.append(TimeSlot(day=Day(day_value.strip()), period=int(period_value.strip())))
        except Exception:
            result.errors.append(f"Μη έγκυρο room slot '{token}'. Χρησιμοποίησε μορφή Monday:1.")
            return []
    return slots


def _section_map(data: SchoolScheduleInput) -> dict[str, str]:
    return {section.id: section.name for section in data.sections}


def _teacher_map(data: SchoolScheduleInput) -> dict[str, str]:
    return {teacher.id: teacher.name for teacher in data.teachers}


def _subject_map(data: SchoolScheduleInput) -> dict[str, str]:
    return {subject.id: subject.name for subject in data.subjects}


def _room_map(data: SchoolScheduleInput) -> dict[str, str]:
    return {room.id: room.name for room in data.rooms}


def _parse_school_type(value: Optional[object]) -> Optional[SchoolType]:
    if value is None:
        return None
    if isinstance(value, SchoolType):
        return value
    normalized = str(value or "").strip().lower()
    for candidate in SchoolType:
        if candidate.value == normalized:
            return candidate
    greek_aliases = {
        "γυμνασιο": SchoolType.GYMNASIUM,
        "γυμνάσιο": SchoolType.GYMNASIUM,
        "γελ": SchoolType.GEL,
        "λυκειο": SchoolType.GEL,
        "λύκειο": SchoolType.GEL,
        "γενικο λυκειο": SchoolType.GEL,
        "γενικό λύκειο": SchoolType.GEL,
        "επαλ": SchoolType.EPAL,
    }
    return greek_aliases.get(normalized)


def _find_teacher(data: SchoolScheduleInput, payload: TeacherActionPayload, result: ActionExecutionResult) -> Optional[Teacher]:
    teacher_id = _resolve_teacher_id(data, payload.id or payload.name, result)
    if result.errors or result.needs_clarification or not teacher_id:
        return None
    teacher = next((item for item in data.teachers if item.id == teacher_id), None)
    if teacher is None:
        result.errors.append(f"Δεν βρέθηκε καθηγητής '{teacher_id}'.")
        return None
    return teacher


def _find_subject(data: SchoolScheduleInput, payload: SubjectActionPayload, result: ActionExecutionResult) -> Optional[Subject]:
    subject_id = _resolve_subject_id(data, payload.id or payload.name, result)
    if result.errors or result.needs_clarification or not subject_id:
        return None
    subject = next((item for item in data.subjects if item.id == subject_id), None)
    if subject is None:
        result.errors.append(f"Δεν βρέθηκε μάθημα '{subject_id}'.")
        return None
    return subject


def _cleanup_orphan_references(data: SchoolScheduleInput) -> None:
    valid_teacher_ids = {teacher.id for teacher in data.teachers}
    valid_subject_ids = {subject.id for subject in data.subjects}
    valid_section_ids = {section.id for section in data.sections}
    valid_room_ids = {room.id for room in data.rooms}

    cleaned_requirements: list[TeachingRequirement] = []
    for requirement in data.teaching_requirements:
        if requirement.teacher_id not in valid_teacher_ids:
            continue
        if requirement.subject_id not in valid_subject_ids:
            continue
        if requirement.section_id not in valid_section_ids:
            continue
        if requirement.room_id and requirement.room_id not in valid_room_ids:
            requirement.room_id = None
        if requirement.co_teacher_id and requirement.co_teacher_id not in valid_teacher_ids:
            requirement.co_teacher_id = None
            requirement.is_co_teaching = False
        cleaned_requirements.append(requirement)
    data.teaching_requirements = cleaned_requirements

    requirement_ids = {requirement.id for requirement in data.teaching_requirements}
    _strip_schedule_for_missing_requirements(data)

    data.constraints = [
        constraint
        for constraint in data.constraints
        if not (
            getattr(constraint, "scope", None) == ConstraintScope.TEACHER
            and getattr(constraint, "teacher_id", None) not in valid_teacher_ids
        )
        and not (
            getattr(constraint, "scope", None) == ConstraintScope.SECTION
            and getattr(constraint, "section_id", None) not in valid_section_ids
        )
        and not (
            getattr(constraint, "scope", None) == ConstraintScope.ROOM
            and getattr(constraint, "room_id", None) not in valid_room_ids
        )
    ]

    for room in data.rooms:
        if room.assigned_section_id and room.assigned_section_id not in valid_section_ids:
            room.assigned_section_id = None
            if room.usage_mode == RoomUsageMode.SECTION_HOME:
                room.usage_mode = RoomUsageMode.GENERAL
            elif room.usage_mode == RoomUsageMode.MIXED:
                room.usage_mode = RoomUsageMode.SUBJECT_SPECIFIC if room.supported_subject_ids else RoomUsageMode.GENERAL
        room.supported_subject_ids = [
            subject_id for subject_id in list(room.supported_subject_ids or []) if subject_id in valid_subject_ids
        ]

    for plan in data.emergency_plans:
        plan.absent_teacher_ids = [teacher_id for teacher_id in plan.absent_teacher_ids if teacher_id in valid_teacher_ids]
        plan.unavailable_room_ids = [room_id for room_id in plan.unavailable_room_ids if room_id in valid_room_ids]
        plan.modified_sections = [section_id for section_id in plan.modified_sections if section_id in valid_section_ids]
        plan.assignment_slots = {
            assignment_id: slots
            for assignment_id, slots in (plan.assignment_slots or {}).items()
            if assignment_id in requirement_ids
        }
        plan.repaired_schedule.scheduled_assignments = [
            scheduled
            for scheduled in plan.repaired_schedule.scheduled_assignments
            if scheduled.requirement_id in requirement_ids
        ]


def _strip_schedule_for_missing_requirements(data: SchoolScheduleInput) -> None:
    requirement_ids = {requirement.id for requirement in data.teaching_requirements}
    data.base_schedule.scheduled_assignments = [
        scheduled
        for scheduled in data.base_schedule.scheduled_assignments
        if scheduled.requirement_id in requirement_ids
    ]
    for plan in data.emergency_plans:
        plan.repaired_schedule.scheduled_assignments = [
            scheduled
            for scheduled in plan.repaired_schedule.scheduled_assignments
            if scheduled.requirement_id in requirement_ids
        ]


def _resolve_teacher_id(data: SchoolScheduleInput, value: Optional[str], result: ActionExecutionResult) -> Optional[str]:
    teacher_id, matches = _resolve_id_from_value(value, _teacher_map(data))
    if teacher_id:
        return teacher_id
    if value and not matches:
        result.errors.append(f"Δεν βρέθηκε καθηγητής για '{value}'.")
    elif len(matches) > 1:
        result.needs_clarification = True
        result.clarification_question = f"Βρήκα πολλούς καθηγητές για '{value}': {', '.join(matches[:5])}. Ποιον θέλετε;"
    return None


def _resolve_subject_id(data: SchoolScheduleInput, value: Optional[str], result: ActionExecutionResult) -> Optional[str]:
    subject_id, matches = _resolve_id_from_value(value, _subject_map(data))
    if subject_id:
        return subject_id
    if value and not matches:
        result.errors.append(f"Δεν βρέθηκε μάθημα για '{value}'.")
    elif len(matches) > 1:
        result.needs_clarification = True
        result.clarification_question = f"Βρήκα πολλά μαθήματα για '{value}': {', '.join(matches[:5])}. Ποιο θέλετε;"
    return None


def _resolve_section_id(data: SchoolScheduleInput, value: Optional[str], result: ActionExecutionResult) -> Optional[str]:
    section_id, matches = _resolve_id_from_value(value, _section_map(data))
    if section_id:
        return section_id
    if value and not matches:
        result.errors.append(f"Δεν βρέθηκε τμήμα για '{value}'.")
    elif len(matches) > 1:
        result.needs_clarification = True
        result.clarification_question = f"Βρήκα πολλά τμήματα για '{value}': {', '.join(matches[:5])}. Ποιο θέλετε;"
    return None


def _resolve_room_id(data: SchoolScheduleInput, value: Optional[str], result: ActionExecutionResult) -> Optional[str]:
    room_id, matches = _resolve_id_from_value(value, _room_map(data))
    if room_id:
        return room_id
    if value and not matches:
        result.errors.append(f"Δεν βρέθηκε αίθουσα για '{value}'.")
    elif len(matches) > 1:
        result.needs_clarification = True
        result.clarification_question = f"Βρήκα πολλές αίθουσες για '{value}': {', '.join(matches[:5])}. Ποια θέλετε;"
    return None


def _find_assignment(
    data: SchoolScheduleInput,
    payload: TeachingRequirementActionPayload,
    result: ActionExecutionResult,
) -> Optional[TeachingRequirement]:
    if payload.id:
        assignment_id = str(payload.id).strip()
        for requirement in data.teaching_requirements:
            if requirement.id == assignment_id:
                return requirement
        result.errors.append(f"Δεν βρέθηκε ανάθεση με id '{assignment_id}'.")
        return None

    teacher_id = _resolve_teacher_id(data, payload.teacher_id or payload.teacher_name, result)
    subject_id = _resolve_subject_id(data, payload.subject_id or payload.subject_name, result)
    section_id = _resolve_section_id(data, payload.section_id or payload.section_name, result)

    if result.errors or result.needs_clarification:
        return None
    if not (teacher_id or subject_id or section_id):
        result.errors.append("Για εντοπισμό ανάθεσης απαιτείται id ή στοιχεία που αντιστοιχούν σε μία μοναδική ανάθεση.")
        return None

    matches = [
        requirement
        for requirement in data.teaching_requirements
        if (not teacher_id or requirement.teacher_id == teacher_id)
        and (not subject_id or requirement.subject_id == subject_id)
        and (not section_id or requirement.section_id == section_id)
    ]
    if not matches:
        result.errors.append("Δεν βρέθηκε ανάθεση με τα συγκεκριμένα κριτήρια.")
        return None
    if len(matches) > 1:
        result.needs_clarification = True
        result.clarification_question = "Βρέθηκαν πολλαπλές αναθέσεις. Δώστε το ακριβές id ανάθεσης για να συνεχίσω."
        return None
    return matches[0]


def _apply_create_teacher(data: SchoolScheduleInput, payload: TeacherActionPayload, result: ActionExecutionResult) -> None:
    teacher_name = str(payload.name or "").strip()
    if not teacher_name:
        result.errors.append("Για δημιουργία καθηγητή απαιτείται όνομα.")
        return
    teacher_id = str(payload.id or "").strip()
    if teacher_id and any(teacher.id == teacher_id for teacher in data.teachers):
        result.errors.append(f"Ο καθηγητής '{teacher_id}' υπάρχει ήδη.")
        return
    teacher_id = teacher_id or generate_teacher_id(teacher_name, {teacher.id for teacher in data.teachers})
    data.teachers.append(
        Teacher(
            id=teacher_id,
            name=teacher_name,
            specialty=str(payload.specialty or "").strip(),
            max_weekly_hours=int(payload.max_weekly_hours or 23),
            is_special_education=bool(payload.is_special_education),
        )
    )
    result.applied.append(f"Δημιουργήθηκε καθηγητής {teacher_id}.")


def _apply_update_teacher(data: SchoolScheduleInput, payload: TeacherActionPayload, result: ActionExecutionResult) -> None:
    teacher = _find_teacher(data, payload, result)
    if result.errors or result.needs_clarification or teacher is None:
        return
    if payload.name is not None and str(payload.name).strip():
        teacher.name = str(payload.name).strip()
    if payload.specialty is not None:
        teacher.specialty = str(payload.specialty).strip()
    if payload.max_weekly_hours is not None:
        teacher.max_weekly_hours = int(payload.max_weekly_hours)
    if payload.is_special_education is not None:
        teacher.is_special_education = payload.is_special_education
    result.applied.append(f"Ενημερώθηκε ο καθηγητής {teacher.id}.")


def _apply_delete_teacher(data: SchoolScheduleInput, payload: TeacherActionPayload, result: ActionExecutionResult) -> None:
    teacher = _find_teacher(data, payload, result)
    if result.errors or result.needs_clarification or teacher is None:
        return
    teacher_id = teacher.id
    data.teachers = [item for item in data.teachers if item.id != teacher_id]
    data.external_teaching = [item for item in data.external_teaching if item.teacher_id != teacher_id]
    data.teacher_workload_targets = [item for item in data.teacher_workload_targets if item.teacher_id != teacher_id]
    data.teacher_travel = [item for item in data.teacher_travel if item.teacher_id != teacher_id]
    for section in data.sections:
        if section.responsible_teacher_id == teacher_id:
            section.responsible_teacher_id = None
    removed_requirements = len(
        [requirement for requirement in data.teaching_requirements if requirement.teacher_id == teacher_id]
    )
    data.teaching_requirements = [
        requirement for requirement in data.teaching_requirements if requirement.teacher_id != teacher_id
    ]
    updated_coteaching = 0
    for requirement in data.teaching_requirements:
        if requirement.co_teacher_id == teacher_id:
            requirement.co_teacher_id = None
            requirement.is_co_teaching = False
            updated_coteaching += 1
    if removed_requirements:
        result.warnings.append(
            f"Διαγράφηκαν επίσης {removed_requirements} αναθέσεις όπου ο {teacher_id} ήταν ο βασικός διδάσκων."
        )
    if updated_coteaching:
        result.warnings.append(
            f"Αφαιρέθηκε ο {teacher_id} από {updated_coteaching} συνδιδασκαλίες."
        )
    result.applied.append(f"Διαγράφηκε ο καθηγητής {teacher_id}.")


def _apply_create_subject(data: SchoolScheduleInput, payload: SubjectActionPayload, result: ActionExecutionResult) -> None:
    subject_name = str(payload.name or "").strip()
    if not subject_name:
        result.errors.append("Για δημιουργία μαθήματος απαιτείται τίτλος.")
        return
    subject_id = str(payload.id or "").strip()
    if subject_id and any(subject.id == subject_id for subject in data.subjects):
        result.errors.append(f"Το μάθημα '{subject_id}' υπάρχει ήδη.")
        return
    subject_id = subject_id or generate_subject_id(
        subject_name,
        {subject.id for subject in data.subjects},
        school_type=data.school_type,
    )
    data.subjects.append(
        Subject(
            id=subject_id,
            name=subject_name,
            is_lab=bool(payload.is_lab) if payload.is_lab is not None else False,
            required_room_id=payload.required_room_id,
        )
    )
    result.applied.append(f"Δημιουργήθηκε μάθημα {subject_id}.")


def _apply_update_subject(data: SchoolScheduleInput, payload: SubjectActionPayload, result: ActionExecutionResult) -> None:
    subject = _find_subject(data, payload, result)
    if result.errors or result.needs_clarification or subject is None:
        return
    if payload.name is not None and str(payload.name).strip():
        subject.name = str(payload.name).strip()
    if payload.is_lab is not None:
        subject.is_lab = bool(payload.is_lab)
    if "required_room_id" in payload.model_fields_set:
        subject.required_room_id=_resolve_room_id(data,payload.required_room_id,result) if payload.required_room_id else None
    result.applied.append(f"Ενημερώθηκε το μάθημα {subject.id}.")


def _apply_delete_subject(data: SchoolScheduleInput, payload: SubjectActionPayload, result: ActionExecutionResult) -> None:
    subject = _find_subject(data, payload, result)
    if result.errors or result.needs_clarification or subject is None:
        return
    subject_id = subject.id
    data.subjects = [item for item in data.subjects if item.id != subject_id]
    removed_requirements = len(
        [requirement for requirement in data.teaching_requirements if requirement.subject_id == subject_id]
    )
    data.teaching_requirements = [
        requirement for requirement in data.teaching_requirements if requirement.subject_id != subject_id
    ]
    updated_rooms = 0
    for room in data.rooms:
        previous = list(room.supported_subject_ids or [])
        room.supported_subject_ids = [item for item in previous if item != subject_id]
        if previous != room.supported_subject_ids:
            updated_rooms += 1
    if removed_requirements:
        result.warnings.append(
            f"Διαγράφηκαν επίσης {removed_requirements} αναθέσεις που αφορούσαν το μάθημα {subject_id}."
        )
    if updated_rooms:
        result.warnings.append(
            f"Αφαιρέθηκε το μάθημα {subject_id} από {updated_rooms} αίθουσες."
        )
    result.applied.append(f"Διαγράφηκε το μάθημα {subject_id}.")


def _apply_update_school_config(
    data: SchoolScheduleInput,
    payload: SchoolConfigActionPayload,
    result: ActionExecutionResult,
) -> None:
    changed_fields: list[str] = []
    for field in ["director_teacher_id", "deputy_teacher_id"]:
        if field in payload.model_fields_set:
            value=getattr(payload,field)
            setattr(data,field,_resolve_teacher_id(data,value,result) if value else None)
            changed_fields.append("ρόλοι διεύθυνσης")
    if result.errors or result.needs_clarification:return
    if payload.school_name is not None:
        school_name = str(payload.school_name).strip()
        if not school_name:
            result.errors.append("Το όνομα σχολείου δεν μπορεί να είναι κενό.")
            return
        data.school_name = school_name
        changed_fields.append("όνομα σχολείου")
    if payload.school_type is not None:
        school_type = _parse_school_type(payload.school_type)
        if school_type is None:
            result.errors.append(f"Μη έγκυρος τύπος σχολείου: {payload.school_type}")
            return
        if SchoolType.GEL in (data.school_type, school_type):
            from src.services.gel_groups import set_school_type
            try:
                set_school_type(data, school_type)
            except ValueError as error:
                result.errors.append(str(error))
                return
        else:
            data.school_type = school_type
        changed_fields.append("τύπος σχολείου")
    if payload.schedule_days is not None:
        days = list(payload.schedule_days or [])
        if not days:
            result.errors.append("Το σχολείο πρέπει να έχει τουλάχιστον μία ημέρα λειτουργίας.")
            return
        data.schedule_frame.days = days
        changed_fields.append("ημέρες λειτουργίας")
    if payload.periods_per_day is not None:
        data.schedule_frame.periods_per_day = int(payload.periods_per_day)
        changed_fields.append("ώρες ανά ημέρα")
    if not changed_fields:
        result.errors.append("Δεν δόθηκαν αλλαγές για τα στοιχεία σχολείου.")
        return
    result.applied.append("Ενημερώθηκαν τα στοιχεία σχολείου: " + ", ".join(changed_fields) + ".")


def _apply_create_section(data: SchoolScheduleInput, payload: SectionActionPayload, result: ActionExecutionResult) -> None:
    section_name = (payload.name or "").strip()
    section_grade = (payload.grade or "").strip()
    if not section_name or not section_grade:
        result.errors.append("Για δημιουργία τμήματος απαιτούνται: name και grade.")
        return
    is_teaching_group = bool(payload.is_teaching_group)
    member_section_ids = [str(section_id).strip() for section_id in list(payload.member_section_ids or []) if str(section_id).strip()]
    group_subject_ids = [str(subject_id).strip() for subject_id in list(payload.group_subject_ids or []) if str(subject_id).strip()]
    if not is_teaching_group and is_foreign_language_section(str(payload.id or "").strip(), section_name):
        result.errors.append(
            "Τα legacy split sections τύπου `_FR/_DE` δεν είναι πλέον έγκυρο authoring target. "
            "Χρησιμοποίησε teaching group."
        )
        return
    if is_teaching_group and not member_section_ids:
        result.errors.append("Για δημιουργία teaching group απαιτούνται member_section_ids.")
        return
    raw_row = {
        "id": (payload.id or "").strip()
        or (
            ""
            if is_teaching_group
            else generate_section_id(
                section_name,
                section_grade,
                existing_ids={section.id for section in data.sections},
            )
        ),
        "name": section_name,
        "grade": section_grade,
        "count": max(int(payload.count or 0), 0),
        "is_teaching_group": is_teaching_group,
        "member_section_ids": member_section_ids,
        "parallel_group_id": str(payload.parallel_group_id or "").strip(),
        "group_subject_ids": group_subject_ids,
        "member_student_counts": payload.member_student_counts or {},
        "rotation": payload.rotation.model_dump() if payload.rotation else None,
        "responsible_teacher_id": _resolve_teacher_id(data, payload.responsible_teacher_id, result),
    }
    if result.errors or result.needs_clarification:
        return
    prepared_row = prepare_section_rows([raw_row])[0]
    section_id = str(prepared_row.get("id") or "").strip()
    if not section_id:
        result.errors.append("Δεν μπόρεσα να δημιουργήσω έγκυρο κωδικό τμήματος.")
        return
    if not bool(prepared_row.get("is_teaching_group")) and is_foreign_language_section(section_id, section_name):
        result.errors.append(
            "Τα legacy split sections τύπου `_FR/_DE` δεν είναι πλέον έγκυρο authoring target. "
            "Χρησιμοποίησε teaching group."
        )
        return
    if any(section.id == section_id for section in data.sections):
        result.errors.append(f"Το τμήμα '{section_id}' υπάρχει ήδη.")
        return
    data.sections.append(Section(**prepared_row))
    if bool(prepared_row.get("is_teaching_group")):
        result.applied.append(f"Δημιουργήθηκε teaching group {section_id}.")
    else:
        result.applied.append(f"Δημιουργήθηκε τμήμα {section_id}.")


def _apply_update_section(data: SchoolScheduleInput, payload: SectionActionPayload, result: ActionExecutionResult) -> None:
    section_id = _resolve_section_id(data, payload.id or payload.name, result)
    if result.errors or result.needs_clarification or not section_id:
        return
    section = next((item for item in data.sections if item.id == section_id), None)
    if section is None:
        result.errors.append(f"Δεν βρέθηκε τμήμα '{section_id}'.")
        return

    row = section.model_dump() if hasattr(section, "model_dump") else {
        "id": section.id,
        "name": section.name,
        "grade": section.grade,
        "count": section.count,
        "is_teaching_group": getattr(section, "is_teaching_group", False),
        "member_section_ids": list(getattr(section, "member_section_ids", []) or []),
        "parallel_group_id": getattr(section, "parallel_group_id", None),
        "group_subject_ids": list(getattr(section, "group_subject_ids", []) or []),
    }
    if payload.name is not None:
        row["name"] = payload.name.strip() or row.get("name")
    if payload.grade is not None:
        row["grade"] = str(payload.grade).strip() or row.get("grade")
    if payload.count is not None:
        row["count"] = max(int(payload.count), 0)
    if payload.is_teaching_group is not None:
        row["is_teaching_group"] = bool(payload.is_teaching_group)
    if payload.member_section_ids is not None:
        row["member_section_ids"] = [str(member_id).strip() for member_id in list(payload.member_section_ids or []) if str(member_id).strip()]
    if payload.parallel_group_id is not None:
        row["parallel_group_id"] = str(payload.parallel_group_id).strip()
    if payload.group_subject_ids is not None:
        row["group_subject_ids"] = [str(subject_id).strip() for subject_id in list(payload.group_subject_ids or []) if str(subject_id).strip()]
    if payload.member_student_counts is not None:
        row["member_student_counts"] = payload.member_student_counts
    if "rotation" in payload.model_fields_set:
        row["rotation"] = payload.rotation.model_dump() if payload.rotation else None
    if "responsible_teacher_id" in payload.model_fields_set:
        row["responsible_teacher_id"] = _resolve_teacher_id(data, payload.responsible_teacher_id, result)
        if result.errors or result.needs_clarification:
            return
    if bool(row.get("is_teaching_group")) and not list(row.get("member_section_ids", []) or []):
        result.errors.append("Κάθε teaching group πρέπει να έχει τουλάχιστον ένα member section.")
        return
    prepared_row = prepare_section_rows([row])[0]
    if not bool(prepared_row.get("is_teaching_group")) and is_foreign_language_section(
        str(prepared_row.get("id", "") or ""),
        str(prepared_row.get("name", "") or ""),
    ):
        result.errors.append(
            "Τα legacy split sections τύπου `_FR/_DE` δεν είναι πλέον έγκυρο authoring target. "
            "Χρησιμοποίησε teaching group."
        )
        return
    updated_section = Section(**prepared_row)
    for index, item in enumerate(data.sections):
        if item.id == section_id:
            data.sections[index] = updated_section
            break
    if is_teaching_group_section(updated_section):
        result.applied.append(f"Ενημερώθηκε το teaching group {updated_section.id}.")
    else:
        result.applied.append(f"Ενημερώθηκε το τμήμα {updated_section.id}.")


def _apply_delete_section(data: SchoolScheduleInput, payload: SectionActionPayload, result: ActionExecutionResult) -> None:
    section_id = _resolve_section_id(data, payload.id or payload.name, result)
    if result.errors or result.needs_clarification or not section_id:
        return
    deleted_section = next((section for section in data.sections if section.id == section_id), None)
    initial_len = len(data.sections)
    data.sections = [section for section in data.sections if section.id != section_id]
    if len(data.sections) == initial_len:
        result.errors.append(f"Δεν βρέθηκε τμήμα '{section_id}' για διαγραφή.")
        return
    removed_assignments = len([requirement for requirement in data.teaching_requirements if requirement.section_id == section_id])
    if removed_assignments:
        data.teaching_requirements = [
            requirement
            for requirement in data.teaching_requirements
            if requirement.section_id != section_id
        ]
        _strip_schedule_for_missing_requirements(data)
        result.warnings.append(f"Διαγράφηκαν επίσης {removed_assignments} αναθέσεις που ανήκαν στο τμήμα {section_id}.")
    if deleted_section is not None and is_teaching_group_section(deleted_section):
        result.applied.append(f"Διαγράφηκε το teaching group {section_id}.")
    else:
        result.applied.append(f"Διαγράφηκε το τμήμα {section_id}.")


def _teaching_group_assignment_conflicts(
    data: SchoolScheduleInput,
    *,
    section_id: str,
    subject_id: str,
) -> list[str]:
    section = next((item for item in data.sections if item.id == section_id), None)
    if section is None or is_teaching_group_section(section):
        return []
    related_groups = find_related_teaching_groups(section_id, subject_id, data.sections)
    return [str(getattr(group, "id", "") or "") for group in related_groups if str(getattr(group, "id", "") or "").strip()]


def _assignment_target_section_id(
    data: SchoolScheduleInput,
    *,
    section_id: str,
    subject_id: str,
    result: ActionExecutionResult,
) -> Optional[str]:
    section = next((item for item in data.sections if item.id == section_id), None)
    if section is None or is_teaching_group_section(section):
        return section_id

    related_groups = [
        group
        for group in find_related_teaching_groups(section_id, subject_id, data.sections)
        if str(getattr(group, "id", "") or "").strip()
    ]
    if not related_groups:
        return section_id
    if len(related_groups) == 1:
        group = related_groups[0]
        group_id = str(getattr(group, "id", "") or "").strip()
        group_name = str(getattr(group, "name", "") or group_id).strip()
        result.warnings.append(
            f"Η ανάθεση για {subject_id} αποθηκεύτηκε στην ομάδα διδασκαλίας {group_name} ({group_id})."
        )
        return group_id

    group_ids = [str(getattr(group, "id", "") or "").strip() for group in related_groups]
    result.errors.append(
        "Το μάθημα αυτό πρέπει να ανατεθεί σε teaching group και βρέθηκαν πολλαπλοί πιθανοί στόχοι. "
        f"Σχετικές ομάδες: {', '.join(group_ids[:8])}."
    )
    return None


def _assignment_signature(
    *,
    teacher_id: str,
    subject_id: str,
    section_id: str,
    co_teacher_id: Optional[str],
    room_id: Optional[str],
) -> tuple[str, str, str, str, str]:
    return (
        str(teacher_id or ""),
        str(subject_id or ""),
        str(section_id or ""),
        str(co_teacher_id or ""),
        str(room_id or ""),
    )


def _find_room(data: SchoolScheduleInput, payload: RoomActionPayload, result: ActionExecutionResult) -> Optional[Room]:
    room_id = _resolve_room_id(data, payload.id or payload.name, result)
    if result.errors or result.needs_clarification or not room_id:
        return None
    room = next((item for item in data.rooms if item.id == room_id), None)
    if room is None:
        result.errors.append(f"Δεν βρέθηκε αίθουσα '{room_id}'.")
        return None
    return room


def _apply_create_room(data: SchoolScheduleInput, payload: RoomActionPayload, result: ActionExecutionResult) -> None:
    section_id = None
    if payload.section_id or payload.section_name:
        section_id = _resolve_section_id(data, payload.section_id or payload.section_name, result)
        if result.errors or result.needs_clarification:
            return

    supported_subject_ids = _resolve_subject_ids_list(
        data,
        subject_ids=payload.subject_ids,
        subject_names=payload.subject_names,
        result=result,
    )
    if result.errors or result.needs_clarification:
        return

    usage_mode = _parse_room_usage_mode(
        payload.usage_mode,
        has_section=bool(section_id),
        has_subjects=bool(supported_subject_ids),
    )
    if usage_mode in {RoomUsageMode.SECTION_HOME, RoomUsageMode.MIXED} and not section_id:
        result.needs_clarification = True
        result.clarification_question = "Για ποιο τμήμα θέλετε να δημιουργήσω την αίθουσα;"
        return
    if usage_mode in {RoomUsageMode.SUBJECT_SPECIFIC, RoomUsageMode.MIXED} and not supported_subject_ids:
        result.needs_clarification = True
        result.clarification_question = "Ποια μαθήματα πρέπει να υποστηρίζει η αίθουσα;"
        return

    room_type = _parse_room_type(payload.room_type)
    is_lab = bool(payload.is_lab) if payload.is_lab is not None else bool(
        room_type == RoomType.LAB or any(subject.id in supported_subject_ids and subject.is_lab for subject in data.subjects)
    )
    room_name = sanitize_room_name(payload.name)
    if not room_name and section_id:
        room_name = section_id
    elif not room_name and len(supported_subject_ids) == 1:
        subject = next((item for item in data.subjects if item.id == supported_subject_ids[0]), None)
        room_name = str(subject.name if subject else supported_subject_ids[0])
    elif not room_name:
        result.needs_clarification = True
        result.clarification_question = "Πώς θέλετε να ονομάσω την αίθουσα;"
        return

    room_id = str(payload.id or "").strip()
    if room_id and any(room.id == room_id for room in data.rooms):
        result.errors.append(f"Η αίθουσα '{room_id}' υπάρχει ήδη.")
        return
    room_id = room_id or _generate_room_id(
        data,
        name=room_name,
        room_type=room_type,
        is_lab=is_lab,
        assigned_section_id=section_id,
        supported_subject_ids=supported_subject_ids,
    )
    unavailable_slots = _parse_room_slots(payload.unavailable_slots, result)
    if result.errors:
        return

    room = Room(
        id=room_id,
        name=room_name,
        room_type=room_type,
        capacity=payload.capacity,
        availability_enabled=payload.availability_enabled if payload.availability_enabled is not None else True,
        is_lab=is_lab,
        usage_mode=usage_mode,
        assigned_section_id=section_id,
        supported_subject_ids=supported_subject_ids,
        unavailable_slots=unavailable_slots,
    )
    data.rooms.append(room)
    summary = f"Δημιουργήθηκε αίθουσα {room.id}"
    if section_id:
        summary += f" για το τμήμα {section_id}"
    result.applied.append(summary + ".")


def _apply_update_room(data: SchoolScheduleInput, payload: RoomActionPayload, result: ActionExecutionResult) -> None:
    room = _find_room(data, payload, result)
    if result.errors or result.needs_clarification or room is None:
        return
    if payload.availability_enabled is not None:
        room.availability_enabled=payload.availability_enabled

    if payload.section_id or payload.section_name:
        section_id = _resolve_section_id(data, payload.section_id or payload.section_name, result)
    else:
        section_id = room.assigned_section_id
    if result.errors or result.needs_clarification:
        return

    supported_subject_ids = (
        _resolve_subject_ids_list(
            data,
            subject_ids=payload.subject_ids,
            subject_names=payload.subject_names,
            result=result,
        )
        if payload.subject_ids is not None or payload.subject_names is not None
        else list(room.supported_subject_ids)
    )
    if result.errors or result.needs_clarification:
        return

    room_type = _parse_room_type(payload.room_type or room.room_type)
    is_lab = room.is_lab if payload.is_lab is None else bool(payload.is_lab)
    usage_mode = _parse_room_usage_mode(
        payload.usage_mode or room.usage_mode,
        has_section=bool(section_id),
        has_subjects=bool(supported_subject_ids),
    )
    if usage_mode in {RoomUsageMode.SECTION_HOME, RoomUsageMode.MIXED} and not section_id:
        result.needs_clarification = True
        result.clarification_question = "Για ποιο τμήμα θέλετε να ισχύει η αίθουσα;"
        return
    if usage_mode in {RoomUsageMode.SUBJECT_SPECIFIC, RoomUsageMode.MIXED} and not supported_subject_ids:
        result.needs_clarification = True
        result.clarification_question = "Ποια μαθήματα πρέπει να υποστηρίζει η αίθουσα;"
        return

    if payload.name is not None:
        sanitized_name = sanitize_room_name(payload.name)
        if sanitized_name:
            room.name = sanitized_name
    room.room_type = room_type
    room.is_lab = is_lab
    if "capacity" in payload.model_fields_set:
        room.capacity = payload.capacity
    room.usage_mode = usage_mode
    room.assigned_section_id = section_id
    room.supported_subject_ids = supported_subject_ids
    if payload.unavailable_slots is not None:
        room.unavailable_slots = _parse_room_slots(payload.unavailable_slots, result)
        if result.errors:
            return

    result.applied.append(f"Ενημερώθηκε η αίθουσα {room.id}.")


def _apply_delete_room(data: SchoolScheduleInput, payload: RoomActionPayload, result: ActionExecutionResult) -> None:
    room = _find_room(data, payload, result)
    if result.errors or result.needs_clarification or room is None:
        return
    room_id = room.id
    data.rooms = [item for item in data.rooms if item.id != room_id]
    for subject in data.subjects:
        if subject.required_room_id==room_id:subject.required_room_id=None
    affected_requirements = 0
    for requirement in data.teaching_requirements:
        if requirement.room_id == room_id:
            requirement.room_id = None
            affected_requirements += 1
    for scheduled in data.base_schedule.scheduled_assignments:
        for entry in scheduled.entries:
            if entry.room_id == room_id:
                entry.room_id = None
    for plan in data.emergency_plans:
        plan.unavailable_room_ids = [item for item in plan.unavailable_room_ids if item != room_id]
        for scheduled in plan.repaired_schedule.scheduled_assignments:
            for entry in scheduled.entries:
                if entry.room_id == room_id:
                    entry.room_id = None
    if affected_requirements:
        result.warnings.append(
            f"Αφαιρέθηκε το required room από {affected_requirements} αναθέσεις που έδειχναν στην αίθουσα {room_id}."
        )
    result.applied.append(f"Διαγράφηκε η αίθουσα {room_id}.")


def _apply_create_assignment(
    data: SchoolScheduleInput,
    payload: TeachingRequirementActionPayload,
    result: ActionExecutionResult,
) -> None:
    teacher_id = _resolve_teacher_id(data, payload.teacher_id or payload.teacher_name, result)
    subject_id = _resolve_subject_id(data, payload.subject_id or payload.subject_name, result)
    section_id = _resolve_section_id(data, payload.section_id or payload.section_name, result)
    hours_per_week = _parse_hours(payload.hours_per_week)
    if result.errors or result.needs_clarification:
        return
    if not teacher_id or not subject_id or not section_id or not hours_per_week:
        result.errors.append("Για δημιουργία ανάθεσης απαιτούνται: teacher, subject, section και θετικές ώρες/εβδομάδα.")
        return
    target_section_id = _assignment_target_section_id(
        data,
        section_id=section_id,
        subject_id=subject_id,
        result=result,
    )
    if result.errors or result.needs_clarification or not target_section_id:
        return
    section_id = target_section_id
    assignment_id = (payload.id or "").strip() or f"ASN_{uuid.uuid4().hex[:10].upper()}"
    if any(requirement.id == assignment_id for requirement in data.teaching_requirements):
        result.errors.append(f"Το assignment id '{assignment_id}' υπάρχει ήδη.")
        return

    wants_co_teaching = bool(payload.is_co_teaching or payload.co_teacher_id or payload.co_teacher_name)
    co_teacher_id = None
    if wants_co_teaching:
        if not (payload.co_teacher_id or payload.co_teacher_name):
            result.errors.append("Για συνδιδασκαλία απαιτείται δεύτερος καθηγητής.")
            return
        co_teacher_id = _resolve_teacher_id(data, payload.co_teacher_id or payload.co_teacher_name, result)
        if result.errors or result.needs_clarification:
            return
        if co_teacher_id == teacher_id:
            result.errors.append("Ο συνδιδάσκων πρέπει να είναι διαφορετικός από τον βασικό καθηγητή.")
            return
    room_id = None
    if payload.room_id or payload.room_name:
        room_id = _resolve_room_id(data, payload.room_id or payload.room_name, result)
        if result.errors or result.needs_clarification:
            return

    parsed_assignment_type = _parse_assignment_type(payload.assignment_type)
    if not (payload.id or "").strip():
        new_signature = _assignment_signature(
            teacher_id=teacher_id,
            subject_id=subject_id,
            section_id=section_id,
            co_teacher_id=co_teacher_id,
            room_id=room_id,
        )
        for requirement in data.teaching_requirements:
            existing_signature = _assignment_signature(
                teacher_id=requirement.teacher_id,
                subject_id=requirement.subject_id,
                section_id=requirement.section_id,
                co_teacher_id=requirement.co_teacher_id,
                room_id=requirement.room_id,
            )
            if existing_signature != new_signature:
                continue
            changed_existing = False
            if requirement.hours_per_week != hours_per_week:
                requirement.hours_per_week = hours_per_week
                changed_existing = True
            if requirement.assignment_type != parsed_assignment_type:
                requirement.assignment_type = parsed_assignment_type
                changed_existing = True
            if changed_existing:
                result.applied.append(f"Ενημερώθηκε η υπάρχουσα ανάθεση {requirement.id}.")
            else:
                result.warnings.append(f"Η ίδια ανάθεση υπάρχει ήδη ({requirement.id}) και δεν δημιουργήθηκε διπλή γραμμή.")
            return

    data.teaching_requirements.append(
        TeachingRequirement(
            id=assignment_id,
            teacher_id=teacher_id,
            subject_id=subject_id,
            section_id=section_id,
            hours_per_week=hours_per_week,
            assignment_type=parsed_assignment_type,
            is_co_teaching=bool(co_teacher_id),
            co_teacher_id=co_teacher_id,
            room_id=room_id,
        )
    )
    result.applied.append(f"Δημιουργήθηκε ανάθεση {assignment_id}.")


def _apply_update_assignment(
    data: SchoolScheduleInput,
    payload: TeachingRequirementActionPayload,
    result: ActionExecutionResult,
) -> None:
    assignment = _find_assignment(data, payload, result)
    if result.errors or result.needs_clarification or assignment is None:
        return
    next_teacher_id = assignment.teacher_id
    if payload.teacher_id or payload.teacher_name:
        teacher_id = _resolve_teacher_id(data, payload.teacher_id or payload.teacher_name, result)
        if teacher_id:
            next_teacher_id = teacher_id
    next_subject_id = assignment.subject_id
    next_section_id = assignment.section_id
    if payload.subject_id or payload.subject_name:
        subject_id = _resolve_subject_id(data, payload.subject_id or payload.subject_name, result)
        if subject_id:
            next_subject_id = subject_id
    if payload.section_id or payload.section_name:
        section_id = _resolve_section_id(data, payload.section_id or payload.section_name, result)
        if section_id:
            next_section_id = section_id
    conflicting_group_ids = _teaching_group_assignment_conflicts(
        data,
        section_id=next_section_id,
        subject_id=next_subject_id,
    )
    if conflicting_group_ids:
        target_section_id = _assignment_target_section_id(
            data,
            section_id=next_section_id,
            subject_id=next_subject_id,
            result=result,
        )
        if result.errors or result.needs_clarification or not target_section_id:
            return
        next_section_id = target_section_id
    next_hours_per_week = assignment.hours_per_week
    if payload.hours_per_week is not None:
        hours = _parse_hours(payload.hours_per_week)
        if not hours:
            result.errors.append("Οι ώρες ανάθεσης πρέπει να είναι θετικός ακέραιος.")
            return
        next_hours_per_week = hours
    next_assignment_type = assignment.assignment_type
    if payload.assignment_type is not None:
        next_assignment_type = _parse_assignment_type(payload.assignment_type)
    next_is_co_teaching = bool(assignment.is_co_teaching or assignment.co_teacher_id)
    next_co_teacher_id = assignment.co_teacher_id
    if payload.is_co_teaching is not None or payload.co_teacher_id is not None or payload.co_teacher_name is not None:
        wants_co_teaching = bool(payload.is_co_teaching or payload.co_teacher_id or payload.co_teacher_name)
        if wants_co_teaching:
            co_teacher_id = next_co_teacher_id
            if payload.co_teacher_id or payload.co_teacher_name:
                co_teacher_id = _resolve_teacher_id(data, payload.co_teacher_id or payload.co_teacher_name, result)
            if result.errors or result.needs_clarification:
                return
            if not co_teacher_id:
                result.errors.append("Για συνδιδασκαλία απαιτείται δεύτερος καθηγητής.")
                return
            if co_teacher_id == next_teacher_id:
                result.errors.append("Ο συνδιδάσκων πρέπει να είναι διαφορετικός από τον βασικό καθηγητή.")
                return
            next_is_co_teaching = True
            next_co_teacher_id = co_teacher_id
        else:
            next_is_co_teaching = False
            next_co_teacher_id = None
    elif next_co_teacher_id == next_teacher_id:
        result.errors.append("Ο συνδιδάσκων πρέπει να είναι διαφορετικός από τον βασικό καθηγητή.")
        return
    next_room_id = assignment.room_id
    if payload.room_id is not None or payload.room_name is not None:
        if payload.room_id or payload.room_name:
            room_id = _resolve_room_id(data, payload.room_id or payload.room_name, result)
            if room_id:
                next_room_id = room_id
        else:
            next_room_id = None
    if result.errors or result.needs_clarification:
        return
    assignment.teacher_id = next_teacher_id
    assignment.subject_id = next_subject_id
    assignment.section_id = next_section_id
    assignment.hours_per_week = next_hours_per_week
    assignment.assignment_type = next_assignment_type
    assignment.is_co_teaching = next_is_co_teaching
    assignment.co_teacher_id = next_co_teacher_id
    assignment.room_id = next_room_id
    result.applied.append(f"Ενημερώθηκε η ανάθεση {assignment.id}.")


def _apply_delete_assignment(
    data: SchoolScheduleInput,
    payload: TeachingRequirementActionPayload,
    result: ActionExecutionResult,
) -> None:
    assignment = _find_assignment(data, payload, result)
    if result.errors or result.needs_clarification or assignment is None:
        return
    data.teaching_requirements = [item for item in data.teaching_requirements if item.id != assignment.id]
    _strip_schedule_for_missing_requirements(data)
    result.applied.append(f"Διαγράφηκε η ανάθεση {assignment.id}.")


def _rule_resolvers():
    return {"teacher":_resolve_teacher_id,"subject":_resolve_subject_id,"section":_resolve_section_id,"room":_resolve_room_id}


def _build_constraint_from_payload(data, payload, result):
    from src.services.editable_rule_actions import build_constraint
    return build_constraint(data,payload,result,_rule_resolvers())


def _constraint_matches(payload: ConstraintActionPayload, constraint: object, data: SchoolScheduleInput, result: ActionExecutionResult) -> bool:
    if payload.constraint_type and getattr(constraint, "constraint_type", None) != payload.constraint_type:
        return False
    if payload.day and getattr(constraint, "day", None) != payload.day:
        return False
    if payload.period and getattr(constraint, "period", None) != payload.period:
        return False
    if payload.periods:
        normalized = sorted({int(period) for period in payload.periods if int(period) > 0})
        current = sorted({int(period) for period in (getattr(constraint, "periods", None) or []) if int(period) > 0})
        if normalized != current:
            return False
    if getattr(constraint, "scope", None) == ConstraintScope.TEACHER and (payload.teacher_id or payload.teacher_name):
        teacher_id = _resolve_teacher_id(data, payload.teacher_id or payload.teacher_name, result)
        if not teacher_id or getattr(constraint, "teacher_id", None) != teacher_id:
            return False
    if getattr(constraint, "scope", None) == ConstraintScope.SECTION and payload.section_id:
        section_id = _resolve_section_id(data, payload.section_id, result)
        if not section_id or getattr(constraint, "section_id", None) != section_id:
            return False
    if getattr(constraint, "scope", None) == ConstraintScope.SUBJECT and payload.subject_id:
        subject_id = _resolve_subject_id(data, payload.subject_id, result)
        if not subject_id or getattr(constraint, "subject_id", None) != subject_id:
            return False
    if getattr(constraint, "scope", None) == ConstraintScope.ROOM and payload.room_id:
        room_id = _resolve_room_id(data, payload.room_id, result)
        if not room_id or getattr(constraint, "room_id", None) != room_id:
            return False
    return True


def _apply_create_constraint(data: SchoolScheduleInput, payload: ConstraintActionPayload, result: ActionExecutionResult) -> None:
    constraint = _build_constraint_from_payload(data, payload, result)
    if result.errors or result.needs_clarification or constraint is None:
        return
    semantic = constraint.model_dump(exclude={"id"})
    if any(c.model_dump(exclude={"id"}) == semantic for c in data.constraints):
        result.applied.append("Ο ίδιος περιορισμός είναι ήδη καταχωρημένος· δεν δημιουργήθηκε διπλότυπο.")
        return
    if any(c.id == constraint.id for c in data.constraints):
        result.errors.append("Το ID περιορισμού υπάρχει ήδη. Χρησιμοποίησε update_constraint.")
        return
    data.constraints.append(constraint)
    target_id = getattr(constraint, "teacher_id", None) or getattr(constraint, "section_id", None) or getattr(constraint, "room_id", None) or "GLOBAL"
    result.applied.append(f"Προστέθηκε περιορισμός για {target_id} ({constraint.constraint_type.value}).")


def _apply_delete_constraint(data: SchoolScheduleInput, payload: ConstraintActionPayload, result: ActionExecutionResult) -> None:
    if payload.id:
        matches=[c for c in data.constraints if c.id==payload.id]
        if len(matches)!=1:
            result.errors.append("Δεν βρέθηκε το συγκεκριμένο ID περιορισμού.")
            return
        data.constraints=[c for c in data.constraints if c.id!=payload.id]
        result.applied.append("Διαγράφηκε ο περιορισμός "+payload.id+".")
        return
    original_len = len(data.constraints)
    data.constraints = [
        constraint for constraint in data.constraints if not _constraint_matches(payload, constraint, data, result)
    ]
    removed = original_len - len(data.constraints)
    if removed == 0:
        result.errors.append("Δεν βρέθηκαν περιορισμοί που να ταιριάζουν για διαγραφή.")
        return
    result.applied.append(f"Διαγράφηκαν {removed} περιορισμοί.")


def _apply_update_solver_rules(data: SchoolScheduleInput, payload: SolverRulesActionPayload, result: ActionExecutionResult) -> None:
    rules = data.solver_rules
    for field_name, value in payload.model_dump(exclude_none=True).items():
        setattr(rules, field_name, value)
    result.applied.append("Ενημερώθηκαν οι κανόνες επίλυσης (solver rules).")


def execute_assistant_action(
    input_data: SchoolScheduleInput,
    action: AssistantAction,
    result: ActionExecutionResult,
) -> None:
    if action.action_type == ActionType.CREATE_TEACHER:
        _apply_create_teacher(input_data, action.teacher or TeacherActionPayload(), result)
    elif action.action_type == ActionType.UPDATE_TEACHER:
        _apply_update_teacher(input_data, action.teacher or TeacherActionPayload(), result)
    elif action.action_type == ActionType.DELETE_TEACHER:
        _apply_delete_teacher(input_data, action.teacher or TeacherActionPayload(), result)
    elif action.action_type == ActionType.CREATE_SUBJECT:
        _apply_create_subject(input_data, action.subject or SubjectActionPayload(), result)
    elif action.action_type == ActionType.UPDATE_SUBJECT:
        _apply_update_subject(input_data, action.subject or SubjectActionPayload(), result)
    elif action.action_type == ActionType.DELETE_SUBJECT:
        _apply_delete_subject(input_data, action.subject or SubjectActionPayload(), result)
    elif action.action_type == ActionType.UPDATE_SCHOOL_CONFIG:
        _apply_update_school_config(input_data, action.school_config or SchoolConfigActionPayload(), result)
    elif action.action_type == ActionType.CREATE_SECTION:
        _apply_create_section(input_data, action.section or SectionActionPayload(), result)
    elif action.action_type == ActionType.UPDATE_SECTION:
        _apply_update_section(input_data, action.section or SectionActionPayload(), result)
    elif action.action_type == ActionType.DELETE_SECTION:
        _apply_delete_section(input_data, action.section or SectionActionPayload(), result)
    elif action.action_type == ActionType.CREATE_ROOM:
        _apply_create_room(input_data, action.room or RoomActionPayload(), result)
    elif action.action_type == ActionType.UPDATE_ROOM:
        _apply_update_room(input_data, action.room or RoomActionPayload(), result)
    elif action.action_type == ActionType.DELETE_ROOM:
        _apply_delete_room(input_data, action.room or RoomActionPayload(), result)
    elif action.action_type == ActionType.CREATE_ASSIGNMENT:
        _apply_create_assignment(input_data, action.assignment or TeachingRequirementActionPayload(), result)
    elif action.action_type == ActionType.UPDATE_ASSIGNMENT:
        _apply_update_assignment(input_data, action.assignment or TeachingRequirementActionPayload(), result)
    elif action.action_type == ActionType.DELETE_ASSIGNMENT:
        _apply_delete_assignment(input_data, action.assignment or TeachingRequirementActionPayload(), result)
    elif action.action_type == ActionType.CREATE_CONSTRAINT:
        _apply_create_constraint(input_data, action.constraint or ConstraintActionPayload(), result)
    elif action.action_type == ActionType.UPDATE_CONSTRAINT:
        from src.services.editable_rule_actions import update_constraint
        update_constraint(input_data, action.constraint or ConstraintActionPayload(), result, _rule_resolvers())
    elif action.action_type == ActionType.DELETE_CONSTRAINT:
        _apply_delete_constraint(input_data, action.constraint or ConstraintActionPayload(), result)
    elif action.action_type == ActionType.UPDATE_SOLVER_RULES:
        _apply_update_solver_rules(input_data, action.solver_rules or SolverRulesActionPayload(), result)
    elif action.action_type == ActionType.SET_TEACHER_WORKLOAD_TARGET:
        from src.services.external_school_service import apply_external_action
        try:
            if action.teacher_workload_target is None:
                raise ValueError("Λείπει ο στόχος συνολικού διδακτικού ωραρίου.")
            apply_external_action(input_data, "set-teacher-workload-target", {
                "target": action.teacher_workload_target.model_dump(mode="json")})
            result.applied.append("Ορίστηκε στόχος συνολικής διδασκαλίας, χωρίς αλλαγή του τοπικού ωραρίου.")
        except ValueError as exc:
            result.errors.append(str(exc))
    elif action.action_type == ActionType.GENERATE_SCHEDULE:
        result.trigger_generate_schedule = True
        result.applied.append("Ζητήθηκε δημιουργία προγράμματος.")
    else:
        result.errors.append(f"Μη υποστηριζόμενη ενέργεια: {action.action_type}")


def execute_assistant_intent(
    input_data: SchoolScheduleInput,
    intent: AssistantIntent,
) -> tuple[SchoolScheduleInput, ActionExecutionResult]:
    result = ActionExecutionResult()
    if intent.needs_clarification:
        result.needs_clarification = True
        result.clarification_question = intent.clarification_question or "Χρειάζομαι διευκρίνιση για να συνεχίσω."
        return input_data, result
    if not intent.actions:
        return input_data, result

    working_data = input_data.model_copy(deep=True)
    working_data.sync_core_from_legacy()
    for action in intent.actions:
        execute_assistant_action(working_data, action, result)
        if result.errors or result.needs_clarification:
            return input_data, result

    _cleanup_orphan_references(working_data)
    from src.services.editable_rule_references import cleanup_deleted_rule_references
    cleanup_deleted_rule_references(input_data,working_data,result)
    _strip_schedule_for_missing_requirements(working_data)
    working_data.sync_legacy_from_core()
    ignorable_setup_codes = {
        "missing_teachers",
        "missing_subjects",
        "missing_sections",
        "missing_requirements",
        "gel_incomplete",  # Partial records may be saved during setup. Generation remains strict.
    }
    issues = [
        issue
        for issue in validate_school_input(working_data)
        if issue.severity == ValidationSeverity.ERROR and issue.code not in ignorable_setup_codes
    ]
    if issues:
        result.errors.extend(issue.message for issue in issues)
        return input_data, result
    return working_data, result
