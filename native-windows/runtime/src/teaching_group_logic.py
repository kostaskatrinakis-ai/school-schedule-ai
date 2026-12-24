from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Optional, Sequence

from src.split_language_logic import (
    get_base_section_id,
    get_split_language_code,
    is_two_lang_subject,
    two_lang_subject_matches,
)


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except Exception:
        pass
    return str(value).strip()


def _dedupe_preserve_order(values: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        token = _clean_text(value)
        if not token or token in seen:
            continue
        seen.add(token)
        result.append(token)
    return result


def _split_multi_value(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return _dedupe_preserve_order([_clean_text(item) for item in value])
    text = _clean_text(value)
    if not text:
        return []
    parts = re.split(r"[\n,;|]+", text)
    return _dedupe_preserve_order(parts)


def normalize_member_section_ids(value: Any) -> list[str]:
    return _split_multi_value(value)


def normalize_group_subject_ids(value: Any) -> list[str]:
    return _split_multi_value(value)


def build_sections_by_id(sections: Sequence[object]) -> dict[str, object]:
    return {
        str(getattr(section, "id", "") or "").strip(): section
        for section in sections
        if str(getattr(section, "id", "") or "").strip()
    }


def build_section_name_by_id(sections: Sequence[object]) -> dict[str, str]:
    return {
        str(getattr(section, "id", "") or "").strip(): str(getattr(section, "name", "") or "").strip()
        for section in sections
        if str(getattr(section, "id", "") or "").strip()
    }


def is_teaching_group_section(section: object | None) -> bool:
    return bool(getattr(section, "is_teaching_group", False)) if section is not None else False


def member_section_ids_for_section(section: object | None) -> list[str]:
    if section is None:
        return []
    return normalize_member_section_ids(getattr(section, "member_section_ids", []))


def group_subject_ids_for_section(section: object | None) -> list[str]:
    if section is None:
        return []
    return normalize_group_subject_ids(getattr(section, "group_subject_ids", []))


def parallel_group_id_for_section(section: object | None) -> Optional[str]:
    token = _clean_text(getattr(section, "parallel_group_id", None)) if section is not None else ""
    return token or None


def section_allows_subject(section: object | None, subject_id: str) -> bool:
    allowed_subject_ids = group_subject_ids_for_section(section)
    if not allowed_subject_ids:
        return True
    normalized_subject_id = str(subject_id or "")
    if normalized_subject_id in allowed_subject_ids:
        return True
    if not is_two_lang_subject(normalized_subject_id):
        return False
    return any(two_lang_subject_matches(allowed_subject_id, normalized_subject_id) for allowed_subject_id in allowed_subject_ids)


def occupied_section_ids_for_section(
    section_id: str,
    sections_by_id: dict[str, object],
    section_name_by_id: Optional[dict[str, str]] = None,
    _visited: Optional[set[str]] = None,
) -> list[str]:
    sid = _clean_text(section_id)
    if not sid:
        return []
    section_name_by_id = section_name_by_id or {}
    visited = _visited or set()
    if sid in visited:
        return []
    visited.add(sid)

    section = sections_by_id.get(sid)
    if is_teaching_group_section(section):
        resolved_members: list[str] = []
        for member_section_id in member_section_ids_for_section(section):
            resolved_members.extend(
                occupied_section_ids_for_section(
                    member_section_id,
                    sections_by_id,
                    section_name_by_id=section_name_by_id,
                    _visited=visited,
                )
            )
        if resolved_members:
            return _dedupe_preserve_order(resolved_members)
        return [sid]

    section_name = section_name_by_id.get(sid, str(getattr(section, "name", "") or ""))
    return [get_base_section_id(sid, section_name)]


def room_compatible_section_ids_for_section(
    section_id: str,
    sections_by_id: dict[str, object],
    section_name_by_id: Optional[dict[str, str]] = None,
) -> list[str]:
    sid = _clean_text(section_id)
    compatible = [sid] if sid else []
    compatible.extend(
        occupied_section_ids_for_section(
            sid,
            sections_by_id,
            section_name_by_id=section_name_by_id,
        )
    )
    return _dedupe_preserve_order(compatible)


def occupied_section_ids_for_requirement(
    requirement: object,
    sections_by_id: dict[str, object],
    section_name_by_id: Optional[dict[str, str]] = None,
) -> list[str]:
    return occupied_section_ids_for_section(
        str(getattr(requirement, "section_id", "") or ""),
        sections_by_id,
        section_name_by_id=section_name_by_id,
    )


def room_compatible_section_ids_for_requirement(
    requirement: object,
    sections_by_id: dict[str, object],
    section_name_by_id: Optional[dict[str, str]] = None,
) -> list[str]:
    return room_compatible_section_ids_for_section(
        str(getattr(requirement, "section_id", "") or ""),
        sections_by_id,
        section_name_by_id=section_name_by_id,
    )


def parallel_group_key_for_requirement(
    requirement: object,
    sections_by_id: dict[str, object],
    section_name_by_id: Optional[dict[str, str]] = None,
) -> Optional[str]:
    section_name_by_id = section_name_by_id or {}
    section_id = str(getattr(requirement, "section_id", "") or "")
    subject_id = str(getattr(requirement, "subject_id", "") or "")
    section = sections_by_id.get(section_id)
    parallel_group_id = parallel_group_id_for_section(section)
    if is_teaching_group_section(section):
        return f"GROUP::{parallel_group_id}" if parallel_group_id else None

    section_name = section_name_by_id.get(section_id, str(getattr(section, "name", "") or ""))
    split_language = get_split_language_code(section_id, section_name)
    if split_language and is_two_lang_subject(subject_id):
        base_section_id = get_base_section_id(section_id, section_name)
        return f"LEGACY_2LANG::{base_section_id}"
    return None


def occupancy_token_for_requirement(
    requirement: object,
    sections_by_id: dict[str, object],
    section_name_by_id: Optional[dict[str, str]] = None,
) -> str:
    parallel_key = parallel_group_key_for_requirement(
        requirement,
        sections_by_id,
        section_name_by_id=section_name_by_id,
    )
    if parallel_key:
        # The two administrative parts of a GEL orientation form one
        # occupancy window. Only the same pupils must follow the same path.
        if (parallel_key.startswith("GROUP::GEL_orientation_") and parallel_key.endswith("_core")
                and str(getattr(requirement, "subject_id", "")).endswith("_GEL")):
            return parallel_key.removesuffix("_core") + "_main"
        return parallel_key
    return f"SECTION::{str(getattr(requirement, 'section_id', '') or '')}"


def requirement_parallel_sections(
    requirements: Sequence[object],
    sections_by_id: dict[str, object],
    section_name_by_id: Optional[dict[str, str]] = None,
) -> dict[str, list[str]]:
    grouped: dict[str, set[str]] = defaultdict(set)
    for requirement in requirements:
        parallel_key = parallel_group_key_for_requirement(
            requirement,
            sections_by_id,
            section_name_by_id=section_name_by_id,
        )
        if not parallel_key:
            continue
        grouped[parallel_key].add(str(getattr(requirement, "section_id", "") or ""))
    return {
        parallel_key: sorted(section_ids)
        for parallel_key, section_ids in grouped.items()
        if section_ids
    }


def visible_section_ids_for_assignment(
    section_id: str,
    sections_by_id: dict[str, object],
    visible_section_ids: set[str],
    section_name_by_id: Optional[dict[str, str]] = None,
) -> list[str]:
    sid = _clean_text(section_id)
    
    # If the group itself is a visible column, display it there exclusively
    if sid in visible_section_ids:
        return [sid]

    mapped_ids = [
        occupied_section_id
        for occupied_section_id in occupied_section_ids_for_section(
            section_id,
            sections_by_id,
            section_name_by_id=section_name_by_id,
        )
        if occupied_section_id in visible_section_ids
    ]
    if mapped_ids:
        return _dedupe_preserve_order(mapped_ids)

    section_name = (section_name_by_id or {}).get(sid, "")
    base_section_id = get_base_section_id(sid, section_name)
    if base_section_id in visible_section_ids:
        return [base_section_id]
    return []


def display_section_label_for_assignment(
    section_id: str,
    sections_by_id: dict[str, object],
    mapped_section_ids: Sequence[str],
) -> str:
    section = sections_by_id.get(str(section_id or ""))
    if is_teaching_group_section(section):
        return str(getattr(section, "name", "") or section_id)
    if not mapped_section_ids:
        return str(section_id or "")
    return " + ".join(mapped_section_ids)


def effective_section_hours(
    base_section_id: str,
    assignments: Sequence[object],
    sections_by_id: dict[str, object],
    section_name_by_id: Optional[dict[str, str]] = None,
) -> int:
    base_id = _clean_text(base_section_id)
    if not base_id:
        return 0
    hours_by_token_and_section: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for assignment in assignments:
        occupied_section_ids = occupied_section_ids_for_requirement(
            assignment,
            sections_by_id,
            section_name_by_id=section_name_by_id,
        )
        if base_id not in occupied_section_ids:
            continue
        # Sum the 6h and 12h contributions separately even when their
        # combined 18h window is used for simultaneous occupancy.
        raw_section_id = str(getattr(assignment, "section_id", "") or "")
        token = parallel_group_key_for_requirement(
            assignment, sections_by_id, section_name_by_id=section_name_by_id,
        ) or f"SECTION::{raw_section_id}"
        try:
            hours = int(getattr(assignment, "hours_per_week", 0) or 0)
        except Exception:
            hours = 0
        hours_by_token_and_section[token][raw_section_id] += hours
    return sum(max(section_hours.values(), default=0) for section_hours in hours_by_token_and_section.values())
