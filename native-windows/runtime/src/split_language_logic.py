import unicodedata
from typing import Dict, List, Optional, Sequence

from src.utils import is_foreign_language_section


SPLIT_LANGUAGE_CODES = {"FR", "DE", "EN", "IT", "ES"}
TWO_LANG_SUBJECT_ID = "2LANG_GYM"
FRENCH_LANGUAGE_SUBJECT_ID = "FR_GYM"
GERMAN_LANGUAGE_SUBJECT_ID = "DE_GYM"
TWO_LANG_SUBJECT_IDS = {
    TWO_LANG_SUBJECT_ID,
    FRENCH_LANGUAGE_SUBJECT_ID,
    GERMAN_LANGUAGE_SUBJECT_ID,
}
TWO_LANG_SUBJECT_ID_BY_LANGUAGE = {
    "FR": FRENCH_LANGUAGE_SUBJECT_ID,
    "DE": GERMAN_LANGUAGE_SUBJECT_ID,
}
TWO_LANG_LANGUAGE_BY_SUBJECT_ID = {
    FRENCH_LANGUAGE_SUBJECT_ID: "FR",
    GERMAN_LANGUAGE_SUBJECT_ID: "DE",
}
LANGUAGE_CODE_BY_SPECIALTY_PREFIX = {
    "ΠΕ05": "FR",
    "ΠΕ07": "DE",
    "PE05": "FR",
    "PE07": "DE",
}
LANGUAGE_KEYWORDS_BY_CODE = {
    "FR": ("ΓΑΛΛ", "FRENCH", "FRANCAIS"),
    "DE": ("ΓΕΡΜ", "GERMAN", "DEUTSCH"),
}


def _normalize_text(value: object) -> str:
    raw = str(value or "").strip().upper()
    decomposed = unicodedata.normalize("NFD", raw)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def is_split_language_section(section_id: str, section_name: str = "") -> bool:
    return is_foreign_language_section(section_id, section_name)


def is_two_lang_subject(subject_id: Optional[str]) -> bool:
    return str(subject_id or "").upper() in TWO_LANG_SUBJECT_IDS


def two_lang_language_code_for_subject(subject_id: Optional[str]) -> Optional[str]:
    return TWO_LANG_LANGUAGE_BY_SUBJECT_ID.get(str(subject_id or "").upper())


def two_lang_subject_id_for_language(language_code: Optional[str], fallback: Optional[str] = None) -> Optional[str]:
    normalized_code = str(language_code or "").upper()
    return TWO_LANG_SUBJECT_ID_BY_LANGUAGE.get(normalized_code, fallback)


def two_lang_subject_matches(candidate_subject_id: Optional[str], required_subject_id: Optional[str]) -> bool:
    candidate = str(candidate_subject_id or "").upper()
    required = str(required_subject_id or "").upper()
    if not candidate or not required:
        return False
    if candidate == required:
        return True
    if not is_two_lang_subject(candidate) or not is_two_lang_subject(required):
        return False
    candidate_language = two_lang_language_code_for_subject(candidate)
    required_language = two_lang_language_code_for_subject(required)
    return candidate_language is None or required_language is None or candidate_language == required_language


def two_lang_language_code_from_teacher_specialty(teacher_specialty: object) -> Optional[str]:
    specialty = _normalize_text(teacher_specialty)
    for prefix, language_code in LANGUAGE_CODE_BY_SPECIALTY_PREFIX.items():
        if specialty.startswith(_normalize_text(prefix)):
            return language_code
    return None


def infer_two_lang_language_code(
    *,
    subject_id: Optional[str] = None,
    section_id: str = "",
    section_name: str = "",
    teacher_specialty: object = "",
) -> Optional[str]:
    subject_language = two_lang_language_code_for_subject(subject_id)
    if subject_language is not None:
        return subject_language

    split_language = get_split_language_code(section_id, section_name)
    if split_language in TWO_LANG_SUBJECT_ID_BY_LANGUAGE:
        return split_language

    specialty_language = two_lang_language_code_from_teacher_specialty(teacher_specialty)
    if specialty_language is not None:
        return specialty_language

    normalized_text = _normalize_text(f"{section_id} {section_name}")
    for language_code, keywords in LANGUAGE_KEYWORDS_BY_CODE.items():
        if any(keyword in normalized_text for keyword in keywords):
            return language_code
    return None


def infer_specific_two_lang_subject_id(
    subject_id: Optional[str],
    *,
    section_id: str = "",
    section_name: str = "",
    teacher_specialty: object = "",
) -> Optional[str]:
    subject_token = str(subject_id or "").upper()
    if not is_two_lang_subject(subject_token):
        return subject_token or None
    language_code = infer_two_lang_language_code(
        subject_id=subject_token,
        section_id=section_id,
        section_name=section_name,
        teacher_specialty=teacher_specialty,
    )
    if language_code is None:
        return subject_token
    return two_lang_subject_id_for_language(language_code, fallback=subject_token)


def get_split_language_code(section_id: str, section_name: str = "") -> Optional[str]:
    sid = str(section_id or "")
    if not is_split_language_section(sid, section_name):
        return None
    if "_" not in sid:
        return None
    suffix = sid.rsplit("_", 1)[-1].upper()
    if suffix in SPLIT_LANGUAGE_CODES:
        return suffix
    return None


def get_base_section_id(section_id: str, section_name: str = "") -> str:
    sid = str(section_id or "")
    if is_split_language_section(sid, section_name) and "_" in sid:
        return sid.rsplit("_", 1)[0]
    return sid


def build_split_groups(
    assignments: Sequence[object],
    section_name_by_id: Optional[Dict[str, str]] = None,
) -> Dict[str, Dict[str, List[object]]]:
    section_name_by_id = section_name_by_id or {}
    groups: Dict[str, Dict[str, List[object]]] = {}

    for assignment in assignments:
        section_id = str(getattr(assignment, "section_id", "") or "")
        section_name = section_name_by_id.get(section_id, "")
        split_lang = get_split_language_code(section_id, section_name)
        if split_lang is None:
            continue
        if not is_two_lang_subject(getattr(assignment, "subject_id", None)):
            continue

        base_id = get_base_section_id(section_id, section_name)
        groups.setdefault(base_id, {}).setdefault(split_lang, []).append(assignment)

    return groups


def is_shadow_base_two_lang_assignment(
    assignment: object,
    assignments: Sequence[object],
    section_name_by_id: Optional[Dict[str, str]] = None,
) -> bool:
    if not is_two_lang_subject(getattr(assignment, "subject_id", None)):
        return False

    section_id = str(getattr(assignment, "section_id", "") or "")
    section_name_by_id = section_name_by_id or {}
    section_name = section_name_by_id.get(section_id, "")
    split_lang = get_split_language_code(section_id, section_name)
    if split_lang is not None:
        return False

    base_id = get_base_section_id(section_id, section_name)
    groups = build_split_groups(assignments, section_name_by_id=section_name_by_id)
    return base_id in groups and any(groups[base_id].values())


def _safe_int(value: object) -> int:
    try:
        return int(value or 0)
    except Exception:
        return 0


def effective_section_hours(
    base_section_id: str,
    assignments: Sequence[object],
    section_name_by_id: Optional[Dict[str, str]] = None,
    policy: str = "max_split",
) -> int:
    section_name_by_id = section_name_by_id or {}
    base_id = str(base_section_id or "")

    non_two_lang_hours = 0
    base_two_lang_hours = 0
    split_hours_by_lang: Dict[str, int] = {}

    for assignment in assignments:
        section_id = str(getattr(assignment, "section_id", "") or "")
        section_name = section_name_by_id.get(section_id, "")
        assignment_base_id = get_base_section_id(section_id, section_name)
        if assignment_base_id != base_id:
            continue

        hours = _safe_int(getattr(assignment, "hours_per_week", 0))
        subject_id = getattr(assignment, "subject_id", None)
        split_lang = get_split_language_code(section_id, section_name)

        if not is_two_lang_subject(subject_id):
            non_two_lang_hours += hours
            continue

        if split_lang is None:
            base_two_lang_hours += hours
        else:
            split_hours_by_lang[split_lang] = split_hours_by_lang.get(split_lang, 0) + hours

    if split_hours_by_lang:
        if policy == "sum_split":
            effective_two_lang_hours = sum(split_hours_by_lang.values())
        else:
            effective_two_lang_hours = max(split_hours_by_lang.values())
    else:
        effective_two_lang_hours = base_two_lang_hours

    return non_two_lang_hours + effective_two_lang_hours
