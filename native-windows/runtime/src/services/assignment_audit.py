from __future__ import annotations

from collections import defaultdict
from typing import Any

from src.greek_curriculum import get_default_hours
from src.split_language_logic import (
    FRENCH_LANGUAGE_SUBJECT_ID,
    GERMAN_LANGUAGE_SUBJECT_ID,
    TWO_LANG_SUBJECT_ID,
    is_two_lang_subject,
)
from src.teaching_group_logic import (
    build_section_name_by_id,
    build_sections_by_id,
    effective_section_hours,
    group_subject_ids_for_section,
    is_teaching_group_section,
)


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value or default)
    except Exception:
        return default


def _grade_key_for_section(section: Any) -> str:
    grade = _clean_text(getattr(section, "grade", "")).upper()
    name = _clean_text(getattr(section, "name", "")).upper()
    token = grade or name
    if token.startswith(("2", "B", "Β")):
        return "B"
    if token.startswith(("3", "C", "G", "Γ")):
        return "C"
    return "A"


def _school_type_value(data: Any) -> str:
    school_type = getattr(data, "school_type", "gymnasium") or "gymnasium"
    return getattr(school_type, "value", str(school_type))


def _target_hours_for_section(data: Any, section: Any) -> int:
    rotation = getattr(section, "rotation", None)
    if rotation is not None:
        return sum(rotation.subject_hours.values())
    school_type = _school_type_value(data)
    if school_type == "gel":
        from src.services.gel_validation import target_total
        return target_total(data, section)
    default_hours = get_default_hours(school_type, _grade_key_for_section(section))
    subject_ids = list(default_hours.keys())
    if is_teaching_group_section(section):
        group_subject_ids = [
            _clean_text(subject_id)
            for subject_id in list(getattr(section, "group_subject_ids", []) or [])
            if _clean_text(subject_id)
        ]
        if group_subject_ids:
            subject_ids = group_subject_ids

    non_language_total = 0
    language_targets: list[int] = []
    for subject_id in subject_ids:
        expanded_ids = (
            [FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID]
            if subject_id == TWO_LANG_SUBJECT_ID
            else [subject_id]
        )
        for expanded_subject_id in expanded_ids:
            if expanded_subject_id in default_hours:
                hours = _safe_int(default_hours.get(expanded_subject_id), 0)
            elif is_two_lang_subject(expanded_subject_id):
                hours = _safe_int(default_hours.get(TWO_LANG_SUBJECT_ID), 0)
            else:
                hours = 0
            if is_two_lang_subject(expanded_subject_id):
                language_targets.append(hours)
            else:
                non_language_total += hours
    return non_language_total + (max(language_targets) if language_targets else 0)


def _teacher_load_rows(data: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    teachers = list(getattr(data, "teachers", []) or [])
    teacher_name_by_id = {teacher.id: (teacher.name or teacher.id) for teacher in teachers}
    teacher_limit_by_id = {
        teacher.id: _safe_int(getattr(teacher, "max_weekly_hours", 0), 0)
        for teacher in teachers
    }
    assigned_by_teacher: dict[str, int] = defaultdict(int)
    for requirement in list(getattr(data, "teaching_requirements", []) or []):
        hours = max(_safe_int(getattr(requirement, "hours_per_week", 0), 0), 0)
        teacher_id = _clean_text(getattr(requirement, "teacher_id", ""))
        co_teacher_id = _clean_text(getattr(requirement, "co_teacher_id", ""))
        if teacher_id:
            assigned_by_teacher[teacher_id] += hours
        if co_teacher_id:
            assigned_by_teacher[co_teacher_id] += hours

    rows: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    all_teacher_ids = sorted(set(teacher_limit_by_id) | set(assigned_by_teacher))
    for teacher_id in all_teacher_ids:
        assigned = assigned_by_teacher.get(teacher_id, 0)
        max_hours = teacher_limit_by_id.get(teacher_id, 0)
        balance = max_hours - assigned if max_hours > 0 else None
        if max_hours <= 0:
            status = "no_limit"
        elif assigned > max_hours:
            status = "over"
        elif assigned < max_hours:
            status = "under"
        else:
            status = "ok"
        row = {
            "teacher_id": teacher_id,
            "teacher_name": teacher_name_by_id.get(teacher_id, teacher_id),
            "assigned_hours": assigned,
            "max_weekly_hours": max_hours,
            "balance": balance,
            "status": status,
        }
        rows.append(row)
        if status == "over":
            issues.append(
                {
                    "severity": "warning",
                    "code": "teacher_overload",
                    "message": f"Ο/Η {row['teacher_name']} έχει {assigned} ανατεθειμένες ώρες, πάνω από το όριο {max_hours} (+{assigned - max_hours}).",
                    "related_ids": [teacher_id],
                }
            )
        elif status == "under" and max_hours - assigned >= 3:
            issues.append(
                {
                    "severity": "info",
                    "code": "teacher_underload",
                    "message": f"Ο/Η {row['teacher_name']} έχει {assigned}/{max_hours} ώρες και υπόλοιπο {max_hours - assigned}.",
                    "related_ids": [teacher_id],
                }
            )
    rows.sort(key=lambda item: ({"over": 0, "under": 1, "ok": 2, "no_limit": 3}.get(item["status"], 9), item["teacher_name"]))
    return rows, issues


def _section_load_rows(data: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    sections = list(getattr(data, "sections", []) or [])
    sections_by_id = build_sections_by_id(sections)
    section_name_by_id = build_section_name_by_id(sections)
    days = list(getattr(getattr(data, "schedule_frame", None), "days", []) or [])
    periods_per_day = _safe_int(getattr(getattr(data, "schedule_frame", None), "periods_per_day", 0), 0)
    capacity_hours = len(days) * periods_per_day

    rows: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for section in sections:
        section_id = _clean_text(getattr(section, "id", ""))
        if not section_id:
            continue
        load_range = {}
        target = _target_hours_for_section(data, section)
        if _school_type_value(data) == "gel":
            from src.services.gel_validation import pupil_hour_range
            low, high = pupil_hour_range(data, section)
            load_range = {"min_pupil_hours": low, "max_pupil_hours": high}
            assigned = high if high > target or (capacity_hours and high > capacity_hours) else low
        elif is_teaching_group_section(section):
            assigned = sum(
                max(_safe_int(getattr(requirement, "hours_per_week", 0), 0), 0)
                for requirement in list(getattr(data, "teaching_requirements", []) or [])
                if _clean_text(getattr(requirement, "section_id", "")) == section_id
            )
        else:
            assigned = effective_section_hours(
                section_id,
                list(getattr(data, "teaching_requirements", []) or []),
                sections_by_id=sections_by_id,
                section_name_by_id=section_name_by_id,
            )
        balance_to_target = target - assigned
        capacity_balance = capacity_hours - assigned if capacity_hours > 0 else None
        if capacity_hours > 0 and assigned > capacity_hours:
            status = "over_capacity"
        elif target > 0 and assigned > target:
            status = "over_target"
        elif target > 0 and assigned < target:
            status = "under_target"
        else:
            status = "ok"
        row = {
            "section_id": section_id,
            "section_name": getattr(section, "name", None) or section_id,
            "assigned_hours": assigned,
            "target_hours": target,
            "capacity_hours": capacity_hours,
            **load_range,
            "balance_to_target": balance_to_target,
            "capacity_balance": capacity_balance,
            "status": status,
        }
        rows.append(row)
        if status == "over_capacity":
            issues.append(
                {
                    "severity": "error",
                    "code": "section_capacity_overload",
                    "message": f"Το τμήμα {row['section_name']} έχει {assigned} ώρες, πάνω από τις διαθέσιμες {capacity_hours}.",
                    "related_ids": [section_id],
                }
            )
        elif status == "over_target":
            issues.append(
                {
                    "severity": "warning",
                    "code": "section_target_overload",
                    "message": f"Το τμήμα {row['section_name']} έχει {assigned} ώρες, πάνω από τον στόχο {target} (+{assigned - target}).",
                    "related_ids": [section_id],
                }
            )
        elif status == "under_target":
            issues.append(
                {
                    "severity": "warning",
                    "code": "section_target_shortage",
                    "message": f"Το τμήμα {row['section_name']} έχει {assigned}/{target} ώρες και λείπουν {target - assigned}.",
                    "related_ids": [section_id],
                }
            )
    rows.sort(key=lambda item: ({"over_capacity": 0, "over_target": 1, "under_target": 2, "ok": 3}.get(item["status"], 9), item["section_name"]))
    return rows, issues


def build_assignment_audit(data: Any) -> dict[str, Any]:
    if hasattr(data, "sync_core_from_legacy"):
        data.sync_core_from_legacy()
    teacher_rows, teacher_issues = _teacher_load_rows(data)
    section_rows, section_issues = _section_load_rows(data)
    issues = teacher_issues + section_issues
    if _school_type_value(data) == "gel":
        from src.services.gel_validation import checks
        from src.gel_curriculum import gel_assignment_advisories
        issues.extend(dict(code=code, message=message, severity="error", related_ids=[])
                      for code, message in checks(data))
        issues.extend(dict(code="gel_advisory", message=message, severity="warning", related_ids=[])
                      for message in gel_assignment_advisories(data))
    summary = {
        "teacher_count": len(teacher_rows),
        "section_count": len(section_rows),
        "requirement_count": len(list(getattr(data, "teaching_requirements", []) or [])),
        "teacher_overload_count": sum(1 for row in teacher_rows if row["status"] == "over"),
        "teacher_underload_count": sum(1 for row in teacher_rows if row["status"] == "under"),
        "section_over_capacity_count": sum(1 for row in section_rows if row["status"] == "over_capacity"),
        "section_over_target_count": sum(1 for row in section_rows if row["status"] == "over_target"),
        "section_under_target_count": sum(1 for row in section_rows if row["status"] == "under_target"),
        "error_count": sum(1 for issue in issues if issue["severity"] == "error"),
        "warning_count": sum(1 for issue in issues if issue["severity"] == "warning"),
        "info_count": sum(1 for issue in issues if issue["severity"] == "info"),
    }
    from src.services.staffing_deficits import staffing_deficits
    return {
        "staffing_deficits": staffing_deficits(data),
        "summary": summary,
        "teacher_loads": teacher_rows,
        "section_loads": section_rows,
        "issues": issues,
        "messages": assignment_audit_messages(summary, issues),
    }


def assignment_audit_messages(summary: dict[str, Any], issues: list[dict[str, Any]]) -> list[str]:
    messages = [
        (
            "Προέλεγχος αναθέσεων: "
            f"{summary.get('requirement_count', 0)} αναθέσεις, "
            f"{summary.get('teacher_overload_count', 0)} υπερβάσεις καθηγητών, "
            f"{summary.get('section_under_target_count', 0)} ελλείψεις τμημάτων."
        )
    ]
    for issue in issues:
        if issue.get("severity") in {"error", "warning"}:
            messages.append(str(issue.get("message") or ""))
        if len(messages) >= 9:
            remaining = max(len(issues) - 8, 0)
            if remaining:
                messages.append(f"...και {remaining} ακόμη σημεία στον προέλεγχο αναθέσεων.")
            break
    return [message for message in messages if message]
