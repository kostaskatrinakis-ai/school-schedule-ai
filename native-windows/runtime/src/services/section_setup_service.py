from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

from src.services.section_identity import generate_teaching_group_id, prepare_section_rows
from src.services.teaching_group_builder import (
    build_parallel_teaching_group_rows,
    build_second_language_group_rows,
    build_stem_split_group_rows,
)
from src.split_language_logic import is_two_lang_subject, two_lang_subject_id_for_language
from src.teaching_group_logic import (
    group_subject_ids_for_section,
    is_teaching_group_section,
    member_section_ids_for_section,
    section_allows_subject,
)
from src.utils import is_foreign_language_section

DEFAULT_MAX_STUDENTS_PER_SECTION = 27
GRADE_LETTER_BY_VALUE = {
    "1": "A",
    "A": "A",
    "Α": "A",
    "2": "B",
    "B": "B",
    "Β": "B",
    "3": "Γ",
    "Γ": "Γ",
    "G": "Γ",
    "C": "Γ",
}
LANGUAGE_LABEL_BY_SUFFIX = {
    "FR": "Γαλλικά",
    "DE": "Γερμανικά",
}


@dataclass
class LegacyLanguageSplit:
    base_section_id: str
    base_section_name: str
    grade: str
    legacy_section_ids_by_suffix: dict[str, str] = field(default_factory=dict)
    counts_by_suffix: dict[str, int] = field(default_factory=dict)
    blocked_assignment_ids: list[str] = field(default_factory=list)

    @property
    def safe_to_migrate(self) -> bool:
        return bool(self.legacy_section_ids_by_suffix) and not self.blocked_assignment_ids


def _clean_text(value: object) -> str:
    return str(value or "").strip()


def _safe_int(value: object) -> int:
    try:
        return max(int(value or 0), 0)
    except Exception:
        return 0


def normalize_grade_letter(grade_value: object) -> str:
    token = _clean_text(grade_value).upper()
    return GRADE_LETTER_BY_VALUE.get(token, token or "A")


def default_general_section_name(section_id: str) -> str:
    return f"{_clean_text(section_id)} ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ".strip()


def _section_row_from_object(section: object) -> dict:
    if isinstance(section, dict):
        return dict(section)
    if hasattr(section, "model_dump"):
        return dict(section.model_dump())
    return {
        "id": _clean_text(getattr(section, "id", "")),
        "name": _clean_text(getattr(section, "name", "")),
        "grade": _clean_text(getattr(section, "grade", "")),
        "count": _safe_int(getattr(section, "count", 0)),
        "is_teaching_group": bool(getattr(section, "is_teaching_group", False)),
        "member_section_ids": list(getattr(section, "member_section_ids", []) or []),
        "member_student_counts": dict(getattr(section, "member_student_counts", {}) or {}),
        "parallel_group_id": _clean_text(getattr(section, "parallel_group_id", "")),
        "group_subject_ids": list(getattr(section, "group_subject_ids", []) or []),
    }


def build_general_sections_for_grade(
    *,
    grade_num: str,
    total_students: int,
    existing_section_rows: Sequence[dict] | None = None,
    max_students_per_section: int = DEFAULT_MAX_STUDENTS_PER_SECTION,
) -> list[dict]:
    total = _safe_int(total_students)
    max_size = max(int(max_students_per_section or DEFAULT_MAX_STUDENTS_PER_SECTION), 1)
    if total <= 0:
        return []

    grade_letter = normalize_grade_letter(grade_num)
    num_sections = (total + max_size - 1) // max_size
    base_count = total // num_sections
    remainder = total % num_sections
    existing_rows_by_id = {
        _clean_text(row.get("id")): _section_row_from_object(row)
        for row in list(existing_section_rows or [])
        if _clean_text(_section_row_from_object(row).get("id"))
    }
    rows: list[dict] = []
    for index in range(1, num_sections + 1):
        section_id = f"{grade_letter}{index}"
        existing_row = existing_rows_by_id.get(section_id, {})
        rows.append(
            {
                "id": section_id,
                "name": _clean_text(existing_row.get("name")) or default_general_section_name(section_id),
                "grade": _clean_text(existing_row.get("grade")) or str(grade_num),
                "count": base_count + (1 if index <= remainder else 0),
            }
        )
    return prepare_section_rows(rows)


def upsert_section_rows(existing_rows: Sequence[dict], incoming_rows: Sequence[dict]) -> list[dict]:
    by_id: dict[str, dict] = {
        _clean_text(_section_row_from_object(row).get("id")): _section_row_from_object(row)
        for row in list(existing_rows or [])
        if _clean_text(_section_row_from_object(row).get("id"))
    }
    for row in list(incoming_rows or []):
        normalized = _section_row_from_object(row)
        section_id = _clean_text(normalized.get("id"))
        if not section_id:
            continue
        by_id[section_id] = normalized
    return prepare_section_rows(list(by_id.values()))


def _finalize_teaching_group_rows(
    rows: Sequence[dict],
    *,
    existing_section_rows: Sequence[dict] | None = None,
) -> list[dict]:
    existing_ids = {
        _clean_text(_section_row_from_object(section).get("id"))
        for section in list(existing_section_rows or [])
        if _clean_text(_section_row_from_object(section).get("id"))
    }
    reserved_ids = set(existing_ids)
    finalized_rows: list[dict] = []
    for row in list(rows or []):
        normalized = _section_row_from_object(row)
        if not _clean_text(normalized.get("id")):
            generated_id = generate_teaching_group_id(
                normalized.get("name"),
                normalized.get("grade"),
                member_section_ids=list(normalized.get("member_section_ids", []) or []),
                group_subject_ids=list(normalized.get("group_subject_ids", []) or []),
                existing_ids=reserved_ids,
            )
            normalized["id"] = generated_id
        reserved_ids.add(_clean_text(normalized.get("id")))
        finalized_rows.append(normalized)
    return prepare_section_rows(finalized_rows)


def build_language_teaching_groups(
    member_sections: Sequence[object],
    *,
    french_count: int,
    german_count: int,
    french_member_counts: Optional[dict[str, int]] = None,
    german_member_counts: Optional[dict[str, int]] = None,
    parallel_group_id: Optional[str] = None,
    existing_section_rows: Sequence[dict] | None = None,
) -> list[dict]:
    rows = build_second_language_group_rows(
        member_sections,
        parallel_group_id=parallel_group_id,
        count_overrides=[_safe_int(french_count), _safe_int(german_count)],
        member_count_overrides=[dict(french_member_counts or {}), dict(german_member_counts or {})],
    )
    return _finalize_teaching_group_rows(rows, existing_section_rows=existing_section_rows)


def build_stem_teaching_groups(
    member_sections: Sequence[object],
    *,
    technology_count: int,
    it_count: int,
    technology_member_counts: Optional[dict[str, int]] = None,
    it_member_counts: Optional[dict[str, int]] = None,
    parallel_group_id: Optional[str] = None,
    separate_primary_hours: bool = True,
    existing_section_rows: Sequence[dict] | None = None,
) -> list[dict]:
    rows = build_stem_split_group_rows(
        member_sections,
        parallel_group_id=parallel_group_id,
        count_overrides=[_safe_int(technology_count), _safe_int(it_count)],
        member_count_overrides=([dict(technology_member_counts or {}), dict(it_member_counts or {})]
                                if technology_member_counts is not None or it_member_counts is not None else None),
        separate_primary_hours=separate_primary_hours,
    )
    return _finalize_teaching_group_rows(rows, existing_section_rows=existing_section_rows)


def build_custom_teaching_groups(
    member_sections: Sequence[object],
    *,
    custom_group_specs: Sequence[dict],
    custom_counts: Sequence[int],
    custom_member_counts: Sequence[dict[str, int]] | None = None,
    parallel_group_id: Optional[str] = None,
    existing_section_rows: Sequence[dict] | None = None,
) -> list[dict]:
    rows = build_parallel_teaching_group_rows(
        member_sections,
        group_specs=list(custom_group_specs or []),
        parallel_group_id=parallel_group_id,
        count_overrides=[_safe_int(value) for value in list(custom_counts or [])],
        member_count_overrides=list(custom_member_counts or []),
        prefix="SPLIT",
    )
    return _finalize_teaching_group_rows(rows, existing_section_rows=existing_section_rows)


def find_related_teaching_groups(
    base_section_id: str,
    subject_id: Optional[str],
    sections: Sequence[object],
) -> list[object]:
    base_id = _clean_text(base_section_id)
    if not base_id:
        return []
    related = []
    for section in list(sections or []):
        if not is_teaching_group_section(section):
            continue
        if base_id not in member_section_ids_for_section(section):
            continue
        if subject_id and not section_allows_subject(section, _clean_text(subject_id)):
            continue
        related.append(section)
    return related


def detect_legacy_language_splits(
    sections: Sequence[object],
    assignments: Sequence[object] | None = None,
) -> list[LegacyLanguageSplit]:
    section_rows = [_section_row_from_object(section) for section in list(sections or [])]
    sections_by_id = {
        _clean_text(row.get("id")): row
        for row in section_rows
        if _clean_text(row.get("id"))
    }
    assignments = list(assignments or [])
    legacy_by_base: dict[str, LegacyLanguageSplit] = {}

    for row in section_rows:
        section_id = _clean_text(row.get("id"))
        section_name = _clean_text(row.get("name"))
        if not section_id or bool(row.get("is_teaching_group")):
            continue
        if not is_foreign_language_section(section_id, section_name) or "_" not in section_id:
            continue
        base_section_id, suffix = section_id.rsplit("_", 1)
        suffix = suffix.upper()
        if suffix not in LANGUAGE_LABEL_BY_SUFFIX:
            continue
        base_row = sections_by_id.get(base_section_id)
        detection = legacy_by_base.setdefault(
            base_section_id,
            LegacyLanguageSplit(
                base_section_id=base_section_id,
                base_section_name=_clean_text((base_row or {}).get("name")) or base_section_id,
                grade=_clean_text((base_row or {}).get("grade")) or _clean_text(row.get("grade")),
            ),
        )
        detection.legacy_section_ids_by_suffix[suffix] = section_id
        detection.counts_by_suffix[suffix] = _safe_int(row.get("count"))

    assignment_rows = list(assignments or [])
    for detection in legacy_by_base.values():
        for assignment in assignment_rows:
            assignment_section_id = _clean_text(getattr(assignment, "section_id", ""))
            if assignment_section_id not in detection.legacy_section_ids_by_suffix.values():
                continue
            if not is_two_lang_subject(_clean_text(getattr(assignment, "subject_id", ""))):
                detection.blocked_assignment_ids.append(_clean_text(getattr(assignment, "id", "")))

    return sorted(legacy_by_base.values(), key=lambda item: item.base_section_id)


def convert_legacy_language_sections(
    sections: Sequence[object],
    assignments: Sequence[object] | None = None,
) -> tuple[list[dict], dict[str, str], list[LegacyLanguageSplit]]:
    section_rows = [_section_row_from_object(section) for section in list(sections or [])]
    detections = detect_legacy_language_splits(section_rows, assignments=assignments)
    base_rows_by_id = {
        _clean_text(row.get("id")): row
        for row in section_rows
        if _clean_text(row.get("id"))
    }
    safe_detections = [
        detection
        for detection in detections
        if detection.safe_to_migrate and detection.base_section_id in base_rows_by_id
    ]
    if not safe_detections:
        return prepare_section_rows(section_rows), {}, detections

    rows_to_remove = {
        legacy_id
        for detection in safe_detections
        for legacy_id in detection.legacy_section_ids_by_suffix.values()
    }
    kept_rows = [row for row in section_rows if _clean_text(row.get("id")) not in rows_to_remove]
    remapped_section_ids: dict[str, str] = {}
    generated_rows: list[dict] = []

    for detection in safe_detections:
        base_row = base_rows_by_id.get(detection.base_section_id)
        if base_row is None:
            continue
        member_sections = [base_row]
        ordered_suffixes = [suffix for suffix in ("FR", "DE") if suffix in detection.legacy_section_ids_by_suffix]
        if len(ordered_suffixes) == 2:
            new_rows = build_language_teaching_groups(
                member_sections,
                french_count=detection.counts_by_suffix.get("FR", 0),
                german_count=detection.counts_by_suffix.get("DE", 0),
                existing_section_rows=kept_rows + generated_rows,
            )
        else:
            custom_specs = [
                {
                    "subject_id": two_lang_subject_id_for_language(suffix, fallback="2LANG_GYM"),
                    "label": LANGUAGE_LABEL_BY_SUFFIX[suffix],
                }
                for suffix in ordered_suffixes
            ]
            custom_counts = [detection.counts_by_suffix.get(suffix, 0) for suffix in ordered_suffixes]
            new_rows = build_custom_teaching_groups(
                member_sections,
                custom_group_specs=custom_specs,
                custom_counts=custom_counts,
                parallel_group_id=None,
                existing_section_rows=kept_rows + generated_rows,
            )
        for suffix, row in zip(ordered_suffixes, new_rows):
            legacy_id = detection.legacy_section_ids_by_suffix[suffix]
            remapped_section_ids[legacy_id] = _clean_text(row.get("id"))
        generated_rows.extend(new_rows)

    return prepare_section_rows(kept_rows + generated_rows), remapped_section_ids, detections
