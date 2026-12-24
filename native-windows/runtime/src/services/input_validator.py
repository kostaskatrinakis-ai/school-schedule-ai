from __future__ import annotations

from collections import Counter, defaultdict

from src.data_models import (
    ConstraintScope,
    ConstraintType,
    SchoolScheduleInput,
    ValidationIssue,
    ValidationSeverity,
)
from src.domain.constraints import supported_constraint_types_for_scope, unsupported_constraint_guidance
from src.greek_curriculum import get_default_hours
from src.services.section_setup_service import find_related_teaching_groups
from src.split_language_logic import (
    build_split_groups,
    get_base_section_id,
    is_shadow_base_two_lang_assignment,
    is_split_language_section,
)
from src.teaching_group_logic import (
    build_section_name_by_id,
    build_sections_by_id,
    group_subject_ids_for_section,
    is_teaching_group_section,
    member_section_ids_for_section,
    parallel_group_id_for_section,
    room_compatible_section_ids_for_requirement,
)


def _clean_text(value) -> str:
    return str(value or "").strip()


def _entity_ref(item, index: int) -> str:
    for attr in ("id", "name"):
        value = _clean_text(getattr(item, attr, ""))
        if value:
            return value
    return f"γραμμή {index}"


def _sample_refs(values: list[str], max_items: int = 8) -> str:
    cleaned = [str(value).strip() for value in values if str(value or "").strip()]
    if not cleaned:
        return ""
    sample = ", ".join(cleaned[:max_items])
    remaining = len(cleaned) - min(len(cleaned), max_items)
    if remaining > 0:
        sample += f", ... (+{remaining})"
    return sample


def _append_grouped_issue(
    issues: list[ValidationIssue],
    *,
    code: str,
    refs: list[str],
    message_prefix: str,
    severity: ValidationSeverity = ValidationSeverity.WARNING,
    related_ids: list[str] | None = None,
) -> None:
    cleaned_refs = [str(ref).strip() for ref in refs if str(ref or "").strip()]
    if not cleaned_refs:
        return
    sample = _sample_refs(cleaned_refs)
    suffix = f": {sample}" if sample else "."
    issues.append(
        ValidationIssue(
            code=code,
            severity=severity,
            message=f"{message_prefix}{suffix}",
            related_ids=list(related_ids or cleaned_refs),
        )
    )


def _append_duplicate_id_issue(
    issues: list[ValidationIssue],
    *,
    items: list,
    code: str,
    entity_label: str,
) -> None:
    duplicate_ids = sorted(
        id_value
        for id_value, count in Counter(_clean_text(getattr(item, "id", "")) for item in items).items()
        if id_value and count > 1
    )
    if not duplicate_ids:
        return
    sample = _sample_refs(duplicate_ids)
    issues.append(
        ValidationIssue(
            code=code,
            message=f"Υπάρχουν διπλοί κωδικοί στα {entity_label}: {sample}",
            related_ids=duplicate_ids,
        )
    )


def _effective_weekly_hours_by_base_section(
    input_data: SchoolScheduleInput,
    *,
    sections_by_id: dict[str, object],
    section_name_by_id: dict[str, str],
) -> tuple[dict[str, int], dict[str, dict[str, int]]]:
    base_hours_by_section: dict[str, int] = defaultdict(int)
    grouped_hours_by_section: dict[str, int] = defaultdict(int)
    parallel_hours_by_member: dict[str, dict[str, int]] = defaultdict(dict)

    for requirement in input_data.teaching_requirements:
        section_id = _clean_text(getattr(requirement, "section_id", ""))
        section = sections_by_id.get(section_id)
        if is_shadow_base_two_lang_assignment(
            requirement,
            input_data.teaching_requirements,
            section_name_by_id=section_name_by_id,
        ):
            continue
        if is_teaching_group_section(section):
            grouped_hours_by_section[section_id] += max(int(getattr(requirement, "hours_per_week", 0) or 0), 0)
        else:
            base_hours_by_section[section_id] += max(int(getattr(requirement, "hours_per_week", 0) or 0), 0)

    for section in input_data.sections:
        if not is_teaching_group_section(section):
            continue
        section_id = _clean_text(getattr(section, "id", ""))
        if not section_id:
            continue
        group_hours = grouped_hours_by_section.get(section_id, 0)
        if group_hours <= 0:
            continue
        group_key = _clean_text(parallel_group_id_for_section(section)) or f"GROUP::{section_id}"
        for member_section_id in member_section_ids_for_section(section):
            member_id = _clean_text(member_section_id)
            if not member_id or member_id not in sections_by_id:
                continue
            current_hours = parallel_hours_by_member[member_id].get(group_key, 0)
            parallel_hours_by_member[member_id][group_key] = max(current_hours, group_hours)

    return base_hours_by_section, parallel_hours_by_member


def validation_issue_counts(issues: list[ValidationIssue]) -> dict[str, int]:
    counts = {
        ValidationSeverity.ERROR.value: 0,
        ValidationSeverity.WARNING.value: 0,
        ValidationSeverity.INFO.value: 0,
    }
    for issue in issues:
        severity = issue.severity.value if hasattr(issue.severity, "value") else str(issue.severity)
        counts.setdefault(severity, 0)
        counts[severity] += 1
    return counts


def build_validation_summary(
    input_data: SchoolScheduleInput | None = None,
    *,
    issues: list[ValidationIssue] | None = None,
    title: str = "### Έλεγχος δεδομένων",
    max_items_per_severity: int = 6,
    include_success_message: bool = False,
) -> str:
    resolved_issues = list(issues if issues is not None else validate_school_input(input_data or SchoolScheduleInput()))
    if not resolved_issues:
        if include_success_message:
            return (
                f"{title}\n"
                "- Δεν βρήκα ελλείψεις ή ασυνέπειες στα στοιχεία σχολείου, τμημάτων, μαθημάτων, καθηγητών, αιθουσών και αναθέσεων."
            )
        return ""

    grouped: dict[str, list[ValidationIssue]] = {
        ValidationSeverity.ERROR.value: [],
        ValidationSeverity.WARNING.value: [],
        ValidationSeverity.INFO.value: [],
    }
    for issue in resolved_issues:
        severity = issue.severity.value if hasattr(issue.severity, "value") else str(issue.severity)
        grouped.setdefault(severity, [])
        grouped[severity].append(issue)

    section_titles = {
        ValidationSeverity.ERROR.value: "### Κρίσιμα προβλήματα",
        ValidationSeverity.WARNING.value: "### Ελλείψεις ή σημεία που θέλουν διόρθωση",
        ValidationSeverity.INFO.value: "### Προαιρετικές βελτιώσεις",
    }
    lines = [title, "- Έγινε έλεγχος πληρότητας σε στοιχεία σχολείου, τμήματα, καθηγητές, μαθήματα, αίθουσες, αναθέσεις και περιορισμούς."]
    for severity in (
        ValidationSeverity.ERROR.value,
        ValidationSeverity.WARNING.value,
        ValidationSeverity.INFO.value,
    ):
        severity_issues = grouped.get(severity) or []
        if not severity_issues:
            continue
        lines.append(f"{section_titles[severity]} ({len(severity_issues)})")
        for issue in severity_issues[:max_items_per_severity]:
            lines.append(f"- {issue.message}")
        remaining = len(severity_issues) - min(len(severity_issues), max_items_per_severity)
        if remaining > 0:
            lines.append(f"- ... και {remaining} ακόμη.")
    return "\n".join(lines)


def _verified_emergency_cover(data, plan, requirements_by_id):
    """An altered teacher is valid only for a matching, staffed original-day lesson.

    Reconstruct the allowed staff from the base occurrences and the actual
    absence periods. A change label or a claimed replacement ID is not proof.
    """
    from src.services.emergency_absence import emergency_options
    from src.services.emergency_occurrences import snapshot_occurrences
    from src.services.emergency_staffing import align_staffed_occurrences

    actual = plan.repaired_schedule.entries()
    replacements = [entry for entry in actual
                    if entry.assignment_id in requirements_by_id
                    and entry.teacher_id != requirements_by_id[entry.assignment_id].teacher_id]
    if not replacements:
        return False
    if any(entry.slot.day != plan.day or not 1 <= entry.slot.period <= data.schedule_frame.periods_per_day
           for entry in actual):
        return False
    occupied = Counter((teacher, entry.slot.period) for entry in actual
                       for teacher in (entry.teacher_id, entry.co_teacher_id) if teacher)
    for entry in replacements:
        requirement = requirements_by_id[entry.assignment_id]
        if (not requirement.is_co_teaching or entry.teacher_id != requirement.co_teacher_id
                or entry.co_teacher_id is not None or occupied[entry.teacher_id, entry.slot.period] != 1):
            return False
    try:
        partial, extend, _ = emergency_options(data, plan.model_dump(mode="json"))
        snapshot = snapshot_occurrences(data, plan.day.value, plan.absent_teacher_ids,
                                        plan.unavailable_room_ids, plan.absent_section_ids, partial, extend)
        return align_staffed_occurrences(snapshot, actual) is not None
    except (KeyError, ValueError):
        # Inconsistent source data must retain the regular mismatch error.
        return False


def validate_school_input(input_data: SchoolScheduleInput) -> list[ValidationIssue]:
    from src.services.editable_schedule_rules import active_input, rule_input_errors
    input_data = active_input(input_data)
    input_data.sync_core_from_legacy()
    issues: list[ValidationIssue] = [ValidationIssue(**e) for e in rule_input_errors(input_data)]

    from src.services.external_school_calendar import external_input_errors, external_schedule_errors
    issues.extend(ValidationIssue(code="external_school_input", severity=ValidationSeverity.ERROR, message=message)
                  for message in external_input_errors(input_data))
    issues.extend(ValidationIssue(code="external_school_schedule", severity=ValidationSeverity.WARNING, message=message)
                  for message in external_schedule_errors(input_data, input_data.base_schedule))

    school_name = _clean_text(getattr(input_data, "school_name", ""))
    if not school_name:
        issues.append(
            ValidationIssue(
                code="missing_school_name",
                severity=ValidationSeverity.WARNING,
                message="Λείπει το όνομα του σχολείου.",
            )
        )
    elif school_name.lower() == "my school":
        issues.append(
            ValidationIssue(
                code="default_school_name",
                severity=ValidationSeverity.INFO,
                message="Το όνομα σχολείου είναι ακόμη το default 'My School'.",
            )
        )

    if not input_data.teachers:
        issues.append(ValidationIssue(code="missing_teachers", message="Δεν υπάρχουν καθηγητές."))
    if not input_data.subjects:
        issues.append(ValidationIssue(code="missing_subjects", message="Δεν υπάρχουν μαθήματα."))
    if not input_data.sections:
        issues.append(ValidationIssue(code="missing_sections", message="Δεν υπάρχουν τμήματα."))
    if not input_data.teaching_requirements:
        issues.append(ValidationIssue(code="missing_requirements", message="Δεν υπάρχουν αναθέσεις."))

    if not input_data.schedule_frame.days:
        issues.append(ValidationIssue(code="missing_days", message="Δεν έχουν οριστεί ημέρες προγράμματος."))
    if int(input_data.schedule_frame.periods_per_day or 0) <= 0:
        issues.append(
            ValidationIssue(
                code="invalid_periods_per_day",
                message="Το periods_per_day πρέπει να είναι θετικός αριθμός.",
            )
        )
    if input_data.solver_rules.enforce_max_continuous and int(input_data.solver_rules.max_continuous_hours or 0) <= 0:
        issues.append(
            ValidationIssue(
                code="invalid_max_continuous",
                message="Ο κανόνας max_continuous_hours πρέπει να είναι θετικός αριθμός.",
            )
        )

    _append_duplicate_id_issue(
        issues,
        items=input_data.teachers,
        code="duplicate_teacher_ids",
        entity_label="καθηγητές",
    )
    _append_duplicate_id_issue(
        issues,
        items=input_data.subjects,
        code="duplicate_subject_ids",
        entity_label="μαθήματα",
    )
    _append_duplicate_id_issue(
        issues,
        items=input_data.sections,
        code="duplicate_section_ids",
        entity_label="τμήματα",
    )
    _append_duplicate_id_issue(
        issues,
        items=input_data.rooms,
        code="duplicate_room_ids",
        entity_label="αίθουσες",
    )
    _append_duplicate_id_issue(
        issues,
        items=input_data.teaching_requirements,
        code="duplicate_requirement_ids",
        entity_label="αναθέσεις",
    )

    teachers_missing_id = []
    teachers_missing_name = []
    teachers_missing_specialty = []
    for index, teacher in enumerate(input_data.teachers, start=1):
        ref = _entity_ref(teacher, index)
        if not _clean_text(getattr(teacher, "id", "")):
            teachers_missing_id.append(ref)
        if not _clean_text(getattr(teacher, "name", "")):
            teachers_missing_name.append(ref)
        if not _clean_text(getattr(teacher, "specialty", "")):
            teachers_missing_specialty.append(ref)
    _append_grouped_issue(
        issues,
        code="teachers_missing_id",
        refs=teachers_missing_id,
        message_prefix="Υπάρχουν καθηγητές χωρίς κωδικό",
        severity=ValidationSeverity.ERROR,
    )
    _append_grouped_issue(
        issues,
        code="teachers_missing_name",
        refs=teachers_missing_name,
        message_prefix="Υπάρχουν καθηγητές χωρίς ονοματεπώνυμο",
        severity=ValidationSeverity.ERROR,
    )
    _append_grouped_issue(
        issues,
        code="teachers_missing_specialty",
        refs=teachers_missing_specialty,
        message_prefix="Λείπει η ειδικότητα από καθηγητές",
        severity=ValidationSeverity.INFO,
    )

    subjects_missing_id = []
    subjects_missing_name = []
    for index, subject in enumerate(input_data.subjects, start=1):
        ref = _entity_ref(subject, index)
        if not _clean_text(getattr(subject, "id", "")):
            subjects_missing_id.append(ref)
        if not _clean_text(getattr(subject, "name", "")):
            subjects_missing_name.append(ref)
    _append_grouped_issue(
        issues,
        code="subjects_missing_id",
        refs=subjects_missing_id,
        message_prefix="Υπάρχουν μαθήματα χωρίς κωδικό",
        severity=ValidationSeverity.ERROR,
    )
    _append_grouped_issue(
        issues,
        code="subjects_missing_name",
        refs=subjects_missing_name,
        message_prefix="Υπάρχουν μαθήματα χωρίς όνομα",
        severity=ValidationSeverity.ERROR,
    )

    sections_missing_id = []
    sections_missing_name = []
    sections_missing_grade = []
    sections_missing_count = []
    for index, section in enumerate(input_data.sections, start=1):
        ref = _entity_ref(section, index)
        if not _clean_text(getattr(section, "id", "")):
            sections_missing_id.append(ref)
        if not _clean_text(getattr(section, "name", "")):
            sections_missing_name.append(ref)
        if not _clean_text(getattr(section, "grade", "")):
            sections_missing_grade.append(ref)
        if int(getattr(section, "count", 0) or 0) <= 0:
            sections_missing_count.append(ref)
    _append_grouped_issue(
        issues,
        code="sections_missing_id",
        refs=sections_missing_id,
        message_prefix="Υπάρχουν τμήματα χωρίς κωδικό",
        severity=ValidationSeverity.ERROR,
    )
    _append_grouped_issue(
        issues,
        code="sections_missing_name",
        refs=sections_missing_name,
        message_prefix="Υπάρχουν τμήματα χωρίς όνομα",
        severity=ValidationSeverity.ERROR,
    )
    _append_grouped_issue(
        issues,
        code="sections_missing_grade",
        refs=sections_missing_grade,
        message_prefix="Υπάρχουν τμήματα χωρίς τάξη",
        severity=ValidationSeverity.ERROR,
    )
    _append_grouped_issue(
        issues,
        code="sections_missing_student_count",
        refs=sections_missing_count,
        message_prefix="Λείπει ή είναι μηδενικός ο αριθμός μαθητών στα τμήματα",
        severity=ValidationSeverity.WARNING,
    )

    rooms_missing_id = []
    rooms_missing_name = []
    for index, room in enumerate(input_data.rooms, start=1):
        ref = _entity_ref(room, index)
        if not _clean_text(getattr(room, "id", "")):
            rooms_missing_id.append(ref)
        if not _clean_text(getattr(room, "name", "")):
            rooms_missing_name.append(ref)
    _append_grouped_issue(
        issues,
        code="rooms_missing_id",
        refs=rooms_missing_id,
        message_prefix="Υπάρχουν αίθουσες χωρίς κωδικό",
        severity=ValidationSeverity.ERROR,
    )
    _append_grouped_issue(
        issues,
        code="rooms_missing_name",
        refs=rooms_missing_name,
        message_prefix="Υπάρχουν αίθουσες χωρίς όνομα",
        severity=ValidationSeverity.ERROR,
    )

    requirements_missing_id = []
    for index, requirement in enumerate(input_data.teaching_requirements, start=1):
        ref = _entity_ref(requirement, index)
        if not _clean_text(getattr(requirement, "id", "")):
            requirements_missing_id.append(ref)
    _append_grouped_issue(
        issues,
        code="requirements_missing_id",
        refs=requirements_missing_id,
        message_prefix="Υπάρχουν αναθέσεις χωρίς κωδικό",
        severity=ValidationSeverity.ERROR,
    )

    teacher_ids = {teacher.id for teacher in input_data.teachers}
    subject_ids = {subject.id for subject in input_data.subjects}
    section_ids = {section.id for section in input_data.sections}
    room_ids = {room.id for room in input_data.rooms}
    subjects_by_id = {subject.id: subject for subject in input_data.subjects}
    rooms_by_id = {room.id: room for room in input_data.rooms}
    requirements_by_id = {requirement.id: requirement for requirement in input_data.teaching_requirements}
    sections_by_id = build_sections_by_id(input_data.sections)
    section_name_by_id = build_section_name_by_id(input_data.sections)
    section_requirement_counts = defaultdict(int)
    room_unavailable = defaultdict(set)
    for room in input_data.rooms:
        for slot in room.unavailable_slots:
            room_unavailable[room.id].add(
                (
                    slot.day.value if hasattr(slot.day, "value") else str(slot.day),
                    int(slot.period),
                )
            )
        assigned_section_id = str(getattr(room, "assigned_section_id", "") or "").strip()
        if assigned_section_id and assigned_section_id not in section_ids:
            issues.append(
                ValidationIssue(
                    code="unknown_room_section",
                    message=f"Η αίθουσα '{room.id}' αναφέρεται σε άγνωστο τμήμα '{assigned_section_id}'.",
                    related_ids=[room.id, assigned_section_id],
                )
            )
        for subject_id in list(getattr(room, "supported_subject_ids", []) or []):
            if subject_id not in subject_ids:
                issues.append(
                    ValidationIssue(
                        code="unknown_room_subject",
                        message=f"Η αίθουσα '{room.id}' αναφέρεται σε άγνωστο μάθημα '{subject_id}'.",
                        related_ids=[room.id, subject_id],
                    )
                )
            if assigned_section_id:
                room_section = next((section for section in input_data.sections if section.id == assigned_section_id), None)
                if room_section is not None:
                    school_type_value = input_data.school_type.value if hasattr(input_data.school_type, "value") else str(input_data.school_type)
                    grade_subject_ids = set(get_default_hours(school_type_value, room_section.grade).keys())
                    if grade_subject_ids and subject_id not in grade_subject_ids:
                        issues.append(
                            ValidationIssue(
                                code="room_subject_outside_section_grade",
                                severity=ValidationSeverity.WARNING,
                                message=(
                                    f"Η αίθουσα '{room.id}' είναι δεμένη με το τμήμα '{assigned_section_id}' "
                                    f"αλλά δηλώνει μάθημα '{subject_id}' που δεν ανήκει συνήθως στην τάξη του."
                                ),
                                related_ids=[room.id, assigned_section_id, subject_id],
                            )
                        )

    for section in input_data.sections:
        section_id = str(section.id or "")
        section_name = str(section.name or "")
        if section.responsible_teacher_id and section.responsible_teacher_id not in teacher_ids:
            issues.append(ValidationIssue(code="unknown_responsible_teacher",
                message=f"Ο υπεύθυνος καθηγητής του τμήματος {section_name} δεν υπάρχει.",
                related_ids=[section_id, section.responsible_teacher_id]))
        if not is_teaching_group_section(section) and is_split_language_section(section_id, section_name):
            base_section_id = get_base_section_id(section_id, section_name)
            if base_section_id not in section_ids:
                issues.append(
                    ValidationIssue(
                        code="split_section_without_base",
                        message=f"Το split τμήμα '{section_id}' δεν έχει βασικό τμήμα '{base_section_id}'.",
                        related_ids=[section_id, base_section_id],
                    )
                )
        if is_teaching_group_section(section):
            member_section_ids = member_section_ids_for_section(section)
            member_grades: set[str] = set()
            if not member_section_ids:
                issues.append(
                    ValidationIssue(
                        code="teaching_group_missing_members",
                        message=f"Η teaching group '{section_id}' δεν έχει member sections.",
                        related_ids=[section_id],
                    )
                )
            for member_section_id in member_section_ids:
                if member_section_id not in section_ids:
                    issues.append(
                        ValidationIssue(
                            code="teaching_group_unknown_member",
                            message=(
                                f"Η teaching group '{section_id}' αναφέρεται σε άγνωστο member section "
                                f"'{member_section_id}'."
                            ),
                            related_ids=[section_id, member_section_id],
                        )
                    )
                elif is_teaching_group_section(sections_by_id.get(member_section_id)):
                    issues.append(
                        ValidationIssue(
                            code="teaching_group_nested_member",
                            severity=ValidationSeverity.WARNING,
                            message=(
                                f"Η teaching group '{section_id}' χρησιμοποιεί ως μέλος άλλη teaching group "
                                f"'{member_section_id}'. Προτιμήστε βασικά τμήματα."
                            ),
                            related_ids=[section_id, member_section_id],
                        )
                    )
                else:
                    member_grade = str(getattr(sections_by_id.get(member_section_id), "grade", "") or "").strip()
                    if member_grade:
                        member_grades.add(member_grade)
            for subject_id in group_subject_ids_for_section(section):
                if subject_id not in subject_ids:
                    issues.append(
                        ValidationIssue(
                            code="teaching_group_unknown_subject",
                            message=f"Η teaching group '{section_id}' αναφέρεται σε άγνωστο μάθημα '{subject_id}'.",
                            related_ids=[section_id, subject_id],
                        )
                    )
            if len(member_grades) > 1:
                issues.append(
                    ValidationIssue(
                        code="teaching_group_mixed_member_grades",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            f"Η teaching group '{section_id}' χρησιμοποιεί member sections από διαφορετικές τάξεις: "
                            f"{', '.join(sorted(member_grades))}."
                        ),
                        related_ids=[section_id] + member_section_ids,
                    )
                )
            section_grade = str(getattr(section, "grade", "") or "").strip()
            if section_grade and len(member_grades) == 1 and section_grade not in member_grades:
                issues.append(
                    ValidationIssue(
                        code="teaching_group_grade_mismatch",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            f"Η teaching group '{section_id}' έχει τάξη '{section_grade}' "
                            f"αλλά τα member sections ανήκουν στην τάξη '{next(iter(member_grades))}'."
                        ),
                        related_ids=[section_id] + member_section_ids,
                    )
                )

    split_sections_missing_count_by_base: dict[str, list[str]] = defaultdict(list)
    for section in input_data.sections:
        section_id = str(getattr(section, "id", "") or "").strip()
        section_name = str(getattr(section, "name", "") or "").strip()
        if (
            not is_teaching_group_section(section)
            and is_split_language_section(section_id, section_name)
            and int(getattr(section, "count", 0) or 0) <= 0
        ):
            split_sections_missing_count_by_base[get_base_section_id(section_id, section_name)].append(section_id)
    for base_section_id, missing_section_ids in sorted(split_sections_missing_count_by_base.items()):
        sample = _sample_refs(missing_section_ids)
        issues.append(
            ValidationIssue(
                code="split_sections_missing_student_count",
                severity=ValidationSeverity.WARNING,
                message=(
                    f"Τα ξενόγλωσσα/split τμήματα του '{base_section_id}' δεν έχουν συμπληρωμένο αριθμό μαθητών: {sample}"
                ),
                related_ids=missing_section_ids,
            )
        )

    for requirement in input_data.teaching_requirements:
        section_requirement_counts[requirement.section_id] += 1
        if requirement.teacher_id not in teacher_ids:
            issues.append(
                ValidationIssue(
                    code="unknown_teacher",
                    message=f"Η ανάθεση '{requirement.id}' αναφέρεται σε άγνωστο καθηγητή '{requirement.teacher_id}'.",
                    related_ids=[requirement.id, requirement.teacher_id],
                )
            )
        if requirement.subject_id not in subject_ids:
            issues.append(
                ValidationIssue(
                    code="unknown_subject",
                    message=f"Η ανάθεση '{requirement.id}' αναφέρεται σε άγνωστο μάθημα '{requirement.subject_id}'.",
                    related_ids=[requirement.id, requirement.subject_id],
                )
            )
        if requirement.section_id not in section_ids:
            issues.append(
                ValidationIssue(
                    code="unknown_section",
                    message=f"Η ανάθεση '{requirement.id}' αναφέρεται σε άγνωστο τμήμα '{requirement.section_id}'.",
                    related_ids=[requirement.id, requirement.section_id],
                )
            )
        if requirement.co_teacher_id and requirement.co_teacher_id not in teacher_ids:
            issues.append(
                ValidationIssue(
                    code="unknown_co_teacher",
                    message=f"Η ανάθεση '{requirement.id}' αναφέρεται σε άγνωστο συνδιδάσκοντα '{requirement.co_teacher_id}'.",
                    related_ids=[requirement.id, requirement.co_teacher_id],
                )
            )
        if getattr(requirement, "is_co_teaching", False) and not requirement.co_teacher_id:
            issues.append(
                ValidationIssue(
                    code="missing_co_teacher",
                    message=f"Η ανάθεση '{requirement.id}' είναι συνδιδασκαλία αλλά δεν έχει δεύτερο καθηγητή.",
                    related_ids=[requirement.id],
                )
            )
        if requirement.co_teacher_id and requirement.co_teacher_id == requirement.teacher_id:
            issues.append(
                ValidationIssue(
                    code="same_teacher_and_co_teacher",
                    message=f"Η ανάθεση '{requirement.id}' έχει τον ίδιο καθηγητή ως βασικό και συνδιδάσκοντα.",
                    related_ids=[requirement.id, requirement.teacher_id],
                )
            )
        if requirement.room_id and requirement.room_id not in room_ids:
            issues.append(
                ValidationIssue(
                    code="unknown_room",
                    message=f"Η ανάθεση '{requirement.id}' αναφέρεται σε άγνωστη αίθουσα '{requirement.room_id}'.",
                    related_ids=[requirement.id, requirement.room_id],
                )
            )
        if requirement.room_id and requirement.room_id in rooms_by_id:
            room = rooms_by_id[requirement.room_id]
            compatible_section_ids = set(
                room_compatible_section_ids_for_requirement(
                    requirement,
                    sections_by_id,
                    section_name_by_id=section_name_by_id,
                )
            )
            assigned_section_id = str(getattr(room, "assigned_section_id", "") or "").strip()
            if assigned_section_id and assigned_section_id not in compatible_section_ids:
                issues.append(
                    ValidationIssue(
                        code="required_room_section_mismatch",
                        message=(
                            f"Η ανάθεση '{requirement.id}' ζητά την αίθουσα '{requirement.room_id}', "
                            f"αλλά η αίθουσα είναι δεμένη με το τμήμα '{assigned_section_id}'."
                        ),
                        related_ids=[requirement.id, requirement.room_id, assigned_section_id],
                    )
                )
            supported_subject_ids = list(getattr(room, "supported_subject_ids", []) or [])
            if supported_subject_ids and requirement.subject_id not in supported_subject_ids:
                issues.append(
                    ValidationIssue(
                        code="required_room_subject_mismatch",
                        message=(
                            f"Η ανάθεση '{requirement.id}' ζητά την αίθουσα '{requirement.room_id}', "
                            f"αλλά η αίθουσα δεν υποστηρίζει το μάθημα '{requirement.subject_id}'."
                        ),
                        related_ids=[requirement.id, requirement.room_id, requirement.subject_id],
                    )
                )
        section = sections_by_id.get(str(requirement.section_id))
        if is_teaching_group_section(section):
            allowed_subject_ids = group_subject_ids_for_section(section)
            if allowed_subject_ids and requirement.subject_id not in allowed_subject_ids:
                issues.append(
                    ValidationIssue(
                        code="teaching_group_subject_mismatch",
                        severity=ValidationSeverity.WARNING,
                        message=(
                            f"Η ανάθεση '{requirement.id}' χρησιμοποιεί το μάθημα '{requirement.subject_id}' "
                            f"σε teaching group '{requirement.section_id}' που έχει ορισμένα μαθήματα: "
                            f"{', '.join(allowed_subject_ids)}."
                        ),
                        related_ids=[requirement.id, requirement.section_id, requirement.subject_id],
                    )
                )
        elif section is not None:
            related_groups = find_related_teaching_groups(
                str(requirement.section_id),
                str(requirement.subject_id),
                input_data.sections,
            )
            if related_groups:
                related_group_ids = [
                    str(getattr(group, "id", "") or "")
                    for group in related_groups
                    if str(getattr(group, "id", "") or "").strip()
                ]
                issues.append(
                    ValidationIssue(
                        code="base_section_split_assignment",
                        severity=ValidationSeverity.WARNING,
                        message=(
                            f"Η ανάθεση '{requirement.id}' έχει περαστεί στο βασικό τμήμα '{requirement.section_id}' "
                            f"ενώ υπάρχουν teaching groups για το μάθημα '{requirement.subject_id}': "
                            f"{', '.join(related_group_ids)}."
                        ),
                        related_ids=[requirement.id, requirement.section_id, requirement.subject_id] + related_group_ids,
                    )
                )
        if int(requirement.hours_per_week or 0) <= 0:
            issues.append(
                ValidationIssue(
                    code="invalid_hours",
                    message=f"Η ανάθεση '{requirement.id}' έχει μη έγκυρες ώρες/εβδομάδα ({requirement.hours_per_week}).",
                    related_ids=[requirement.id],
                )
            )

    def validate_schedule_entries(schedule, source_label: str, *, verified_cover: bool = False):
        for entry in schedule.entries():
            requirement = requirements_by_id.get(entry.assignment_id)
            if requirement is None:
                issues.append(
                    ValidationIssue(
                        code="unknown_schedule_assignment",
                        message=f"Το schedule entry στο '{source_label}' αναφέρεται σε άγνωστη απαίτηση '{entry.assignment_id}'.",
                        related_ids=[entry.assignment_id],
                    )
                )
                continue
            if ((entry.teacher_id != requirement.teacher_id and not verified_cover)
                    or entry.subject_id != requirement.subject_id or entry.section_id != requirement.section_id):
                issues.append(
                    ValidationIssue(
                        code="schedule_entry_requirement_mismatch",
                        message=(
                            f"Το schedule entry της απαίτησης '{entry.assignment_id}' στο '{source_label}' "
                            "δεν ταιριάζει με teacher/subject/section του requirement."
                        ),
                        related_ids=[entry.assignment_id],
                    )
                )
            day_value = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
            if day_value not in {day.value if hasattr(day, "value") else str(day) for day in input_data.schedule_frame.days}:
                issues.append(
                    ValidationIssue(
                        code="schedule_entry_unknown_day",
                        message=f"Το schedule entry της απαίτησης '{entry.assignment_id}' στο '{source_label}' έχει μη έγκυρη ημέρα '{day_value}'.",
                        related_ids=[entry.assignment_id],
                    )
                )
            if not (1 <= int(entry.slot.period) <= int(input_data.schedule_frame.periods_per_day)):
                issues.append(
                    ValidationIssue(
                        code="schedule_entry_invalid_period",
                        message=(
                            f"Το schedule entry της απαίτησης '{entry.assignment_id}' στο '{source_label}' "
                            f"έχει μη έγκυρη περίοδο '{entry.slot.period}'."
                        ),
                        related_ids=[entry.assignment_id],
                    )
                )
            if entry.room_id:
                if entry.room_id not in room_ids:
                    issues.append(
                        ValidationIssue(
                            code="schedule_entry_unknown_room",
                            message=f"Το schedule entry της απαίτησης '{entry.assignment_id}' στο '{source_label}' αναφέρεται σε άγνωστη αίθουσα '{entry.room_id}'.",
                            related_ids=[entry.assignment_id, entry.room_id],
                        )
                    )
                elif (day_value, int(entry.slot.period)) in room_unavailable.get(entry.room_id, set()):
                    issues.append(
                        ValidationIssue(
                            code="schedule_entry_room_unavailable",
                            message=(
                                f"Το schedule entry της απαίτησης '{entry.assignment_id}' στο '{source_label}' "
                                f"τοποθετείται σε μη διαθέσιμη αίθουσα '{entry.room_id}'."
                            ),
                            related_ids=[entry.assignment_id, entry.room_id],
                        )
                    )
            if requirement.room_id and entry.room_id != requirement.room_id:
                issues.append(
                    ValidationIssue(
                        code="schedule_entry_required_room_mismatch",
                        message=(
                            f"Το schedule entry της απαίτησης '{entry.assignment_id}' στο '{source_label}' "
                            f"δεν τηρεί το required room '{requirement.room_id}'."
                        ),
                        related_ids=[entry.assignment_id, requirement.room_id],
                    )
                )
            subject = subjects_by_id.get(requirement.subject_id)
            room = rooms_by_id.get(entry.room_id) if entry.room_id else None
            if input_data.solver_rules.enforce_lab_compatibility and subject and subject.is_lab:
                if input_data.rooms and room is None:
                    issues.append(
                        ValidationIssue(
                            code="schedule_entry_missing_lab_room",
                            message=(
                                f"Το schedule entry της απαίτησης '{entry.assignment_id}' στο '{source_label}' "
                                "χρειάζεται εργαστήριο αλλά δεν έχει room_id."
                            ),
                            related_ids=[entry.assignment_id],
                        )
                    )
                elif room and not (room.is_lab or str(getattr(room.room_type, 'value', room.room_type)) == "lab"):
                    issues.append(
                        ValidationIssue(
                            code="schedule_entry_lab_room_mismatch",
                            message=(
                                f"Το schedule entry της απαίτησης '{entry.assignment_id}' στο '{source_label}' "
                                f"τοποθετείται σε μη εργαστηριακή αίθουσα '{entry.room_id}'."
                            ),
                            related_ids=[entry.assignment_id, entry.room_id],
                        )
                    )
            if room and room.supported_subject_ids and requirement.subject_id not in room.supported_subject_ids:
                issues.append(
                    ValidationIssue(
                        code="schedule_entry_room_subject_mismatch",
                        message=(
                            f"Το schedule entry της απαίτησης '{entry.assignment_id}' στο '{source_label}' "
                            f"τοποθετείται σε αίθουσα '{entry.room_id}' που δεν υποστηρίζει το μάθημα '{requirement.subject_id}'."
                        ),
                        related_ids=[entry.assignment_id, entry.room_id, requirement.subject_id],
                    )
                )
            compatible_section_ids = set(
                room_compatible_section_ids_for_requirement(
                    requirement,
                    sections_by_id,
                    section_name_by_id=section_name_by_id,
                )
            )
            if room and getattr(room, "assigned_section_id", None) and str(room.assigned_section_id) not in compatible_section_ids:
                issues.append(
                    ValidationIssue(
                        code="schedule_entry_room_section_mismatch",
                        message=(
                            f"Το schedule entry της απαίτησης '{entry.assignment_id}' στο '{source_label}' "
                            f"τοποθετείται σε αίθουσα '{entry.room_id}' που ανήκει στο τμήμα '{room.assigned_section_id}'."
                        ),
                        related_ids=[entry.assignment_id, entry.room_id, str(room.assigned_section_id)],
                    )
                )

    validate_schedule_entries(input_data.base_schedule, "base_schedule")
    from src.services.pupil_coverage import saved_pupil_messages
    issues.extend(ValidationIssue(code="saved_pupil_schedule", severity=ValidationSeverity.WARNING,
                                  message=message) for message in saved_pupil_messages(input_data))

    for plan in input_data.emergency_plans:
        validate_schedule_entries(plan.repaired_schedule, f"emergency_plan:{plan.id}",
                                  verified_cover=_verified_emergency_cover(input_data, plan, requirements_by_id))
        day_value = plan.day.value if hasattr(plan.day, "value") else str(plan.day)
        for entry in plan.repaired_schedule.entries():
            entry_day = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
            if entry_day == day_value and entry.room_id in set(plan.unavailable_room_ids or []):
                issues.append(
                    ValidationIssue(
                        code="emergency_plan_uses_unavailable_room",
                        message=(
                            f"Το emergency plan '{plan.id}' χρησιμοποιεί μη διαθέσιμη αίθουσα '{entry.room_id}' "
                            f"την ημέρα '{day_value}'."
                        ),
                        related_ids=[plan.id, entry.room_id],
                    )
                )

    legacy_split_requirements = [
        requirement
        for requirement in input_data.teaching_requirements
        if not is_teaching_group_section(sections_by_id.get(str(requirement.section_id)))
    ]
    split_groups = build_split_groups(legacy_split_requirements, section_name_by_id=section_name_by_id)
    for base_section_id, language_groups in split_groups.items():
        fr_requirements = language_groups.get("FR", [])
        de_requirements = language_groups.get("DE", [])
        if not fr_requirements or not de_requirements:
            continue
        fr_hours = sum(int(requirement.hours_per_week or 0) for requirement in fr_requirements)
        de_hours = sum(int(requirement.hours_per_week or 0) for requirement in de_requirements)
        if fr_hours != de_hours:
            issues.append(
                ValidationIssue(
                    code="inconsistent_split_hours",
                    message=(
                        f"Ασυνεπής split 2LANG στο '{base_section_id}': "
                        f"FR={fr_hours} ώρες, DE={de_hours} ώρες. Απαιτούνται ίσες ώρες για hard sync."
                    ),
                    related_ids=[base_section_id],
                )
            )
        fr_teachers = {str(requirement.teacher_id) for requirement in fr_requirements}
        de_teachers = {str(requirement.teacher_id) for requirement in de_requirements}
        overlapping_teachers = sorted(fr_teachers.intersection(de_teachers))
        if overlapping_teachers:
            issues.append(
                ValidationIssue(
                    code="split_teacher_overlap",
                    message=(
                        f"Ασυνεπής split 2LANG στο '{base_section_id}': ο ίδιος καθηγητής "
                        f"διδάσκει και FR και DE ({', '.join(overlapping_teachers)})."
                    ),
                    related_ids=[base_section_id] + overlapping_teachers,
                )
            )

    teaching_groups_by_parallel_id: dict[str, list] = defaultdict(list)
    for section in input_data.sections:
        parallel_group_id = parallel_group_id_for_section(section)
        if is_teaching_group_section(section) and parallel_group_id:
            teaching_groups_by_parallel_id[parallel_group_id].append(section)

    for parallel_group_id, grouped_sections in teaching_groups_by_parallel_id.items():
        if len(grouped_sections) < 2:
            issues.append(
                ValidationIssue(
                    code="parallel_group_single_section",
                    severity=ValidationSeverity.INFO,
                    message=(
                        f"Το parallel group '{parallel_group_id}' έχει μόνο μία teaching group. "
                        "Δεν θα προκύψει ουσιαστικό same-time split."
                    ),
                    related_ids=[parallel_group_id],
                )
            )
            continue

        member_sets = {
            tuple(member_section_ids_for_section(section))
            for section in grouped_sections
        }
        grouped_section_grades = {
            str(getattr(section, "grade", "") or "").strip()
            for section in grouped_sections
            if str(getattr(section, "grade", "") or "").strip()
        }
        if len(grouped_section_grades) > 1:
            issues.append(
                ValidationIssue(
                    code="parallel_group_grade_mismatch",
                    severity=ValidationSeverity.ERROR,
                    message=(
                        f"Οι teaching groups του parallel group '{parallel_group_id}' ανήκουν σε διαφορετικές τάξεις: "
                        f"{', '.join(sorted(grouped_section_grades))}."
                    ),
                    related_ids=[parallel_group_id] + [str(section.id) for section in grouped_sections],
                )
            )
        if len(member_sets) > 1:
            issues.append(
                ValidationIssue(
                    code="parallel_group_member_mismatch",
                    severity=ValidationSeverity.ERROR,
                    message=(
                        f"Οι teaching groups του parallel group '{parallel_group_id}' δεν έχουν τα ίδια member sections."
                    ),
                    related_ids=[parallel_group_id] + [str(section.id) for section in grouped_sections],
                )
            )
        elif member_sets:
            member_ids = list(next(iter(member_sets)))
            member_grades = {
                str(getattr(sections_by_id.get(member_id), "grade", "") or "").strip()
                for member_id in member_ids
                if sections_by_id.get(member_id) is not None and str(getattr(sections_by_id.get(member_id), "grade", "") or "").strip()
            }
            if len(member_grades) > 1:
                issues.append(
                    ValidationIssue(
                        code="parallel_group_member_grade_mismatch",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            f"Το parallel group '{parallel_group_id}' χρησιμοποιεί member sections από διαφορετικές τάξεις: "
                            f"{', '.join(sorted(member_grades))}."
                        ),
                        related_ids=[parallel_group_id] + member_ids,
                    )
                )

        hours_by_group_section: dict[str, int] = {}
        teacher_sets_by_group_section: dict[str, set[str]] = {}
        for section in grouped_sections:
            requirements = [
                requirement
                for requirement in input_data.teaching_requirements
                if str(requirement.section_id) == str(section.id)
            ]
            hours_by_group_section[str(section.id)] = sum(int(requirement.hours_per_week or 0) for requirement in requirements)
            teacher_sets: set[str] = set()
            for requirement in requirements:
                teacher_sets.add(str(requirement.teacher_id))
                if requirement.co_teacher_id:
                    teacher_sets.add(str(requirement.co_teacher_id))
            teacher_sets_by_group_section[str(section.id)] = teacher_sets

        distinct_hours = {hours for hours in hours_by_group_section.values()}
        if len(distinct_hours) > 1:
            formatted = ", ".join(
                f"{section_id}={hours}"
                for section_id, hours in sorted(hours_by_group_section.items())
            )
            issues.append(
                ValidationIssue(
                    code="parallel_group_hour_mismatch",
                    severity=ValidationSeverity.WARNING,
                    message=(
                        f"Το parallel group '{parallel_group_id}' έχει άνισες ώρες ανά teaching group: {formatted}."
                    ),
                    related_ids=[parallel_group_id] + sorted(hours_by_group_section.keys()),
                )
            )
        if len(member_sets) == 1:
            member_ids = list(next(iter(member_sets)))
            member_total_students = sum(
                max(int(getattr(sections_by_id.get(member_id), "count", 0) or 0), 0)
                for member_id in member_ids
                if sections_by_id.get(member_id) is not None
            )
            split_total_students = sum(
                max(int(getattr(section, "count", 0) or 0), 0)
                for section in grouped_sections
            )
            if member_total_students > 0 and split_total_students != member_total_students:
                issues.append(
                    ValidationIssue(
                        code="parallel_group_student_count_mismatch",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            f"Το parallel group '{parallel_group_id}' έχει συνολικά {split_total_students} μαθητές "
                            f"στις teaching groups ενώ τα member sections έχουν {member_total_students}."
                        ),
                        related_ids=[parallel_group_id] + [str(section.id) for section in grouped_sections] + member_ids,
                    )
                )

        # A shared teacher can rotate between groups. Only a workload greater
        # than the common activity window proves a resource conflict here.
        group_ids = {str(section.id) for section in grouped_sections}
        combined_window = False
        if (input_data.school_type == "gel" and parallel_group_id.startswith("GEL_orientation_")
                and parallel_group_id.endswith(("_main", "_core"))):
            prefix, part = parallel_group_id.rsplit("_", 1)
            if part == "core":
                continue  # Check both parts together on the main pass.
            other = teaching_groups_by_parallel_id.get(prefix + "_core", ())
            if other:
                combined_window = True
                group_ids.update(s.id for s in other)
        teacher_hours = defaultdict(int)
        for requirement in input_data.teaching_requirements:
            if requirement.section_id in group_ids:
                for teacher_id in {requirement.teacher_id, requirement.co_teacher_id} - {None}:
                    teacher_hours[teacher_id] += requirement.hours_per_week
        activity_hours = max(hours_by_group_section.values(), default=0)
        if input_data.school_type == "gel":
            # During setup a teacher may already cover two groups while the
            # complementary lessons of the common window are still unassigned.
            from src.services.gel_validation import target_total
            planned = max((target_total(input_data, s) for s in grouped_sections), default=0)
            activity_hours = 18 if combined_window else max(activity_hours, planned)
        from src.services.teaching_rotation import rotation_assignment_deficits, rotation_group_label
        # Incomplete explicit rotations already produce fatal, actionable errors below.
        # Do not obscure the missing complementary subject with a consequential overlap.
        incomplete_rotation = bool(rotation_assignment_deficits(input_data, grouped_sections))
        teachers_by_id = {teacher.id: teacher for teacher in input_data.teachers}
        group_label = rotation_group_label(input_data, grouped_sections)
        for teacher_id, hours in teacher_hours.items():
            if hours > activity_hours and not incomplete_rotation:
                teacher = teachers_by_id.get(teacher_id)
                teacher_name = teacher.name if teacher else teacher_id
                issues.append(ValidationIssue(
                    code="parallel_group_teacher_overlap",
                    severity=ValidationSeverity.ERROR,
                    message=f"Ο εκπαιδευτικός {teacher_name} χρειάζεται {hours} ώρες στις ομάδες του {group_label}, αλλά ο κοινός χρόνος τους είναι {activity_hours} ώρες.",
                    related_ids=[parallel_group_id, teacher_id],
                ))

    from src.services.teaching_group_membership import teaching_group_membership_errors
    for message in teaching_group_membership_errors(input_data):
        issues.append(ValidationIssue(code="teaching_group_membership", severity=ValidationSeverity.ERROR,
                                      message=message, related_ids=[]))

    shadow_requirements = [
        requirement
        for requirement in input_data.teaching_requirements
        if is_shadow_base_two_lang_assignment(
            requirement,
            input_data.teaching_requirements,
            section_name_by_id=section_name_by_id,
        )
    ]
    if shadow_requirements:
        sample = ", ".join(requirement.id for requirement in shadow_requirements[:10])
        if len(shadow_requirements) > 10:
            sample += f", ... (+{len(shadow_requirements) - 10})"
        issues.append(
            ValidationIssue(
                code="shadow_base_two_lang",
                severity=ValidationSeverity.WARNING,
                message=(
                    "Προειδοποίηση: Βρέθηκαν base 2LANG αναθέσεις που γίνονται shadow λόγω split FR/DE "
                    f"και θα αγνοηθούν: {sample}"
                ),
                related_ids=[requirement.id for requirement in shadow_requirements],
            )
        )

    available_weekly_slots = len(input_data.schedule_frame.days) * int(input_data.schedule_frame.periods_per_day or 0)
    if available_weekly_slots > 0:
        base_hours_by_section, parallel_hours_by_member = _effective_weekly_hours_by_base_section(
            input_data,
            sections_by_id=sections_by_id,
            section_name_by_id=section_name_by_id,
        )
        for section in input_data.sections:
            if is_teaching_group_section(section):
                continue
            section_id = _clean_text(getattr(section, "id", ""))
            if not section_id:
                continue
            base_hours = base_hours_by_section.get(section_id, 0)
            parallel_breakdown = parallel_hours_by_member.get(section_id, {})
            parallel_hours = sum(int(hours or 0) for hours in parallel_breakdown.values())
            effective_hours = base_hours + parallel_hours
            if effective_hours <= available_weekly_slots:
                continue
            breakdown_parts = [f"{base_hours} βασικές"]
            if parallel_hours:
                breakdown_parts.append(f"{parallel_hours} από split/teaching groups")
            breakdown_text = " + ".join(breakdown_parts)
            parallel_text = ""
            if parallel_breakdown:
                parallel_text = " Συνεισφορά parallel groups: " + ", ".join(
                    f"{group_id}={hours}"
                    for group_id, hours in sorted(parallel_breakdown.items())
                )
            issues.append(
                ValidationIssue(
                    code="section_weekly_slot_overload",
                    severity=ValidationSeverity.ERROR,
                    message=(
                        f"Το τμήμα '{section_id}' απαιτεί {effective_hours} ώρες/εβδομάδα "
                        f"({breakdown_text}) αλλά υπάρχουν μόνο {available_weekly_slots} διαθέσιμες ώρες "
                        f"στο εβδομαδιαίο πλέγμα.{parallel_text}"
                    ),
                    related_ids=[section_id] + sorted(parallel_breakdown.keys()),
                )
            )

    from src.services.consecutive_constraint import consecutive_error
    block_school = input_data.model_dump(mode="json") if any(
        getattr(item, "min_consecutive_periods", None) for item in input_data.constraints
    ) else {}
    for constraint in input_data.constraints:
        from src.services.teacher_daily_hours_target import target_hours_error
        target_error = target_hours_error(constraint.model_dump(mode="json"), {"schedule_frame": input_data.schedule_frame.model_dump(mode="json")})
        if target_error:
            issues.append(ValidationIssue(code="invalid_teacher_daily_hours_target", severity=ValidationSeverity.ERROR, message=target_error, related_ids=[constraint.id]))
        block_error = consecutive_error(constraint.model_dump(mode="json"), block_school)
        if block_error:
            issues.append(ValidationIssue(code="invalid_consecutive_block", message=block_error, related_ids=[constraint.id]))
        scope = getattr(constraint, "scope", None)
        supported_types = supported_constraint_types_for_scope(scope)
        if getattr(constraint, "constraint_type", None) not in supported_types:
            supported_values = ", ".join(sorted(item.value for item in supported_types)) or "κανένα"
            guidance = unsupported_constraint_guidance(constraint)
            guidance_text = f" {guidance}" if guidance else ""
            issues.append(
                ValidationIssue(
                    code="unsupported_constraint_type",
                    message=(
                        f"Ο περιορισμός '{constraint.id}' δεν υποστηρίζεται ακόμη για scope "
                        f"'{scope.value if hasattr(scope, 'value') else scope}' και θα αγνοηθεί από τον solver."
                        f"{guidance_text} Επιτρεπτοί τύποι: {supported_values}."
                    ),
                    related_ids=[constraint.id],
                )
            )
            continue
        if scope == ConstraintScope.TEACHER and getattr(constraint, "teacher_id", None) not in teacher_ids:
            issues.append(
                ValidationIssue(
                    code="constraint_unknown_teacher",
                    severity=ValidationSeverity.WARNING,
                    message=f"Προειδοποίηση: Υπάρχει περιορισμός για άγνωστο καθηγητή '{constraint.teacher_id}'.",
                    related_ids=[getattr(constraint, "teacher_id", "")],
                )
            )
        if scope == ConstraintScope.SUBJECT and getattr(constraint, "subject_id", None) not in subject_ids:
            issues.append(
                ValidationIssue(
                    code="constraint_unknown_subject",
                    severity=ValidationSeverity.WARNING,
                    message=f"Προειδοποίηση: Υπάρχει περιορισμός για άγνωστο μάθημα '{constraint.subject_id}'.",
                    related_ids=[getattr(constraint, "subject_id", "")],
                )
            )
        if scope == ConstraintScope.SECTION and getattr(constraint, "section_id", None) not in section_ids:
            issues.append(
                ValidationIssue(
                    code="constraint_unknown_section",
                    severity=ValidationSeverity.WARNING,
                    message=f"Προειδοποίηση: Υπάρχει περιορισμός για άγνωστο τμήμα '{constraint.section_id}'.",
                    related_ids=[getattr(constraint, "section_id", "")],
                )
            )
        if scope == ConstraintScope.ROOM and getattr(constraint, "room_id", None) not in room_ids:
            issues.append(
                ValidationIssue(
                    code="constraint_unknown_room",
                    severity=ValidationSeverity.WARNING,
                    message=f"Προειδοποίηση: Υπάρχει περιορισμός για άγνωστη αίθουσα '{constraint.room_id}'.",
                    related_ids=[getattr(constraint, "room_id", "")],
                )
            )
    sections_without_requirements = sorted(
        section_id for section_id in section_ids if section_requirement_counts.get(section_id, 0) == 0
    )
    if sections_without_requirements:
        sample = ", ".join(sections_without_requirements[:12])
        if len(sections_without_requirements) > 12:
            sample += f", ... (+{len(sections_without_requirements) - 12})"
        issues.append(
            ValidationIssue(
                code="sections_without_requirements",
                severity=ValidationSeverity.WARNING,
                message=f"Προειδοποίηση: Τα παρακάτω τμήματα δεν έχουν αναθέσεις και θα μείνουν κενά: {sample}",
                related_ids=sections_without_requirements,
            )
        )

    from src.services.teaching_rotation import rotation_input_errors
    for message in rotation_input_errors(input_data):
        issues.append(ValidationIssue(code="teaching_rotation", severity=ValidationSeverity.ERROR, message=message))

    if input_data.school_type == "gel":
        from src.services.gel_validation import checks
        from src.gel_curriculum import gel_assignment_advisories
        issues.extend(ValidationIssue(code=code, severity=ValidationSeverity.ERROR, message=message)
                      for code, message in checks(input_data))
        issues.extend(ValidationIssue(code="gel_advisory", severity=ValidationSeverity.WARNING, message=message)
                      for message in gel_assignment_advisories(input_data))
    else:
        from src.services.staffing_deficits import staffing_deficits
        for deficit in staffing_deficits(input_data):
            issues.append(ValidationIssue(code="staffing_missing", severity=ValidationSeverity.WARNING, message=deficit["message"]))
    if input_data.base_schedule.entries():
        from src.services.subject_distribution import distribution_errors
        issues.extend(ValidationIssue(code="saved_subject_distribution", severity=ValidationSeverity.WARNING,
                                      message=message) for message in distribution_errors(input_data, input_data.base_schedule))
    return issues


def get_pre_solve_diagnostics(input_data: SchoolScheduleInput) -> list[str]:
    return [issue.message for issue in validate_school_input(input_data)]
