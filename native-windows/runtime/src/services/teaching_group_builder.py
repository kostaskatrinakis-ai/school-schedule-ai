from __future__ import annotations

from typing import Optional, Sequence
import re

from src.split_language_logic import FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID


def _clean_text(value: object) -> str:
    return str(value or "").strip()


def _field_value(section: object, key: str, default: object = "") -> object:
    if isinstance(section, dict):
        return section.get(key, default)
    return getattr(section, key, default)


def split_student_counts_evenly(total_students: int, group_count: int) -> list[int]:
    total = max(int(total_students or 0), 0)
    groups = max(int(group_count or 0), 0)
    if groups <= 0:
        return []
    base = total // groups
    remainder = total % groups
    return [base + (1 if index < remainder else 0) for index in range(groups)]


def teaching_group_member_ids(member_sections: Sequence[object]) -> list[str]:
    return [
        _clean_text(_field_value(section, "id", ""))
        for section in member_sections
        if _clean_text(_field_value(section, "id", ""))
    ]


def teaching_group_member_labels(member_sections: Sequence[object]) -> list[str]:
    labels = []
    for section in member_sections:
        name = _clean_text(_field_value(section, "name")) or _clean_text(_field_value(section, "id"))
        match = re.match(r"^[A-Za-zΑ-Ωα-ω]+\d+", name)
        labels.append(match.group(0) if match else name)
    return labels


def teaching_group_grade(member_sections: Sequence[object]) -> Optional[str]:
    grades = {
        _clean_text(_field_value(section, "grade", ""))
        for section in member_sections
        if _clean_text(_field_value(section, "grade", ""))
    }
    if not grades:
        return None
    if len(grades) == 1:
        return next(iter(grades))
    return None


def default_parallel_group_id(prefix: str, member_section_ids: Sequence[str]) -> str:
    cleaned_prefix = _clean_text(prefix).upper() or "GROUP"
    cleaned_members = [member_id.upper() for member_id in member_section_ids if _clean_text(member_id)]
    suffix = "_".join(cleaned_members) or "SET"
    return f"{cleaned_prefix}_{suffix}"


def default_teaching_group_name(member_section_ids: Sequence[str], label: str) -> str:
    joined_members = "+".join([member_id for member_id in member_section_ids if _clean_text(member_id)])
    if joined_members:
        return f"{joined_members} ({label})".strip()
    return _clean_text(label)


def build_single_teaching_group_row(
    member_sections: Sequence[object],
    *,
    subject_id: str,
    subject_label: str,
    student_count: Optional[int] = None,
    name: Optional[str] = None,
) -> dict:
    member_section_ids = teaching_group_member_ids(member_sections)
    grade = teaching_group_grade(member_sections) or _clean_text(_field_value(member_sections[0], "grade", "")) if member_sections else ""
    total_students = sum(max(int(_field_value(section, "count", 0) or 0), 0) for section in member_sections)
    return {
        "id": "",
        "name": _clean_text(name) or default_teaching_group_name(teaching_group_member_labels(member_sections), subject_label),
        "grade": _clean_text(grade),
        "count": max(int(student_count if student_count is not None else total_students), 0),
        "is_teaching_group": True,
        "member_section_ids": list(member_section_ids),
        "parallel_group_id": "",
        "group_subject_ids": [_clean_text(subject_id)],
    }


def build_parallel_teaching_group_rows(
    member_sections: Sequence[object],
    *,
    group_specs: Sequence[dict[str, object]],
    parallel_group_id: Optional[str] = None,
    count_overrides: Optional[Sequence[int]] = None,
    member_count_overrides: Optional[Sequence[dict[str, int]]] = None,
    prefix: str = "GROUP",
) -> list[dict]:
    member_section_ids = teaching_group_member_ids(member_sections)
    if not member_section_ids:
        return []

    grade = teaching_group_grade(member_sections) or _clean_text(_field_value(member_sections[0], "grade", "")) if member_sections else ""
    total_students = sum(max(int(_field_value(section, "count", 0) or 0), 0) for section in member_sections)
    specs = list(group_specs or [])
    defaults = split_student_counts_evenly(total_students, len(specs))
    normalized_parallel_group_id = _clean_text(parallel_group_id) or default_parallel_group_id(prefix, member_section_ids)
    rows: list[dict] = []

    for index, spec in enumerate(specs):
        subject_id = _clean_text(spec.get("subject_id"))
        label = _clean_text(spec.get("label")) or subject_id
        if not subject_id:
            continue
        member_counts: dict[str, int] = {}
        if member_count_overrides is not None and index < len(list(member_count_overrides)):
            member_counts = {
                _clean_text(section_id): max(int(count or 0), 0)
                for section_id, count in dict(list(member_count_overrides)[index] or {}).items()
                if _clean_text(section_id)
            }
        override_count = None
        if count_overrides is not None and index < len(list(count_overrides)):
            try:
                override_count = int(list(count_overrides)[index])
            except Exception:
                override_count = None
        resolved_count = override_count if override_count is not None else defaults[index]
        if override_count is None and member_counts:
            resolved_count = sum(member_counts.values())
        rows.append(
            {
                "id": "",
                "name": _clean_text(spec.get("name")) or default_teaching_group_name(teaching_group_member_labels(member_sections), label),
                "grade": _clean_text(grade),
                "count": max(int(resolved_count), 0),
                "is_teaching_group": True,
                "member_section_ids": list(member_section_ids),
                "member_student_counts": member_counts,
                "parallel_group_id": normalized_parallel_group_id,
                "group_subject_ids": [subject_id],
            }
        )
    return rows


def build_second_language_group_rows(
    member_sections: Sequence[object],
    *,
    parallel_group_id: Optional[str] = None,
    count_overrides: Optional[Sequence[int]] = None,
    member_count_overrides: Optional[Sequence[dict[str, int]]] = None,
    french_subject_id: str = FRENCH_LANGUAGE_SUBJECT_ID,
    german_subject_id: str = GERMAN_LANGUAGE_SUBJECT_ID,
    french_label: str = "Γαλλικά",
    german_label: str = "Γερμανικά",
) -> list[dict]:
    return build_parallel_teaching_group_rows(
        member_sections,
        group_specs=[
            {"subject_id": french_subject_id, "label": french_label},
            {"subject_id": german_subject_id, "label": german_label},
        ],
        parallel_group_id=parallel_group_id,
        count_overrides=count_overrides,
        member_count_overrides=member_count_overrides,
        prefix="LANG",
    )


def build_stem_split_group_rows(
    member_sections: Sequence[object],
    *,
    parallel_group_id: Optional[str] = None,
    count_overrides: Optional[Sequence[int]] = None,
    member_count_overrides: Optional[Sequence[dict[str, int]]] = None,
    technology_subject_id: str = "TECH_GYM",
    technology_label: str = "Α ομάδα",
    it_subject_id: str = "IT_GYM",
    it_label: str = "Β ομάδα",
    home_economics_subject_id: str = "HOME_ECON_GYM",
    separate_primary_hours: bool = True,
) -> list[dict]:
    """Explicit Gymnasium split: both physical groups attend every subject."""
    raw_grade = _clean_text(teaching_group_grade(member_sections)).upper()
    grade = {"1": "1", "A": "1", "Α": "1", "2": "2", "B": "2", "Β": "2",
             "3": "3", "Γ": "3", "G": "3", "C": "3"}.get(raw_grade)
    if grade is None:
        raise ValueError("Επίλεξε τμήματα της ίδιας τάξης Γυμνασίου (Α, Β ή Γ).")
    if member_count_overrides is None:
        member_count_overrides = [{}, {}]
        for section in member_sections:
            sid = _clean_text(_field_value(section, "id"))
            counts = split_student_counts_evenly(int(_field_value(section, "count", 0)), 2)
            if len(member_sections) == 1 and count_overrides is not None and len(count_overrides) == 2:
                counts = list(count_overrides)
            for index, count in enumerate(counts):
                member_count_overrides[index][sid] = count
    rows = build_parallel_teaching_group_rows(
        member_sections,
        group_specs=[
            {"subject_id": technology_subject_id, "label": technology_label},
            {"subject_id": it_subject_id, "label": it_label},
        ],
        parallel_group_id=parallel_group_id,
        count_overrides=count_overrides,
        member_count_overrides=member_count_overrides,
        prefix="STEM",
    )
    hours = {it_subject_id: 2 if grade == "1" else 1, technology_subject_id: 1}
    if grade == "1":
        hours[home_economics_subject_id] = 1
    from src.domain.rotations import TeachingRotation
    rotation = TeachingRotation(primary_subject_id=it_subject_id, subject_hours=hours,
                                separate_primary_hours=separate_primary_hours)
    for row in rows:
        row["group_subject_ids"] = list(hours)
        row["rotation"] = rotation.model_dump()
    return rows
