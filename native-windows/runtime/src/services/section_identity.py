import re
import unicodedata
from typing import Any, Optional

from src.teaching_group_logic import normalize_group_subject_ids, normalize_member_section_ids


LANGUAGE_SUFFIX_BY_KEYWORD = {
    "ΓΑΛΛ": "FR",
    "FRENCH": "FR",
    "FRANCAIS": "FR",
    "ΓΕΡΜ": "DE",
    "GERMAN": "DE",
    "DEUTSCH": "DE",
    "ΑΓΓΛ": "EN",
    "ENGLISH": "EN",
    "ΙΤΑΛ": "IT",
    "ITAL": "IT",
    "ΙΣΠΑΝ": "ES",
    "SPAN": "ES",
}

GRADE_PREFIX_MAP = {
    "1": "A",
    "A": "A",
    "Α": "A",
    "2": "B",
    "B": "B",
    "Β": "B",
    "3": "Γ",
    "G": "Γ",
    "C": "Γ",
    "Γ": "Γ",
    "4": "D",
    "D": "D",
    "Δ": "D",
    "5": "E",
    "E": "E",
    "Ε": "E",
    "6": "F",
    "F": "F",
    "ΣΤ": "F",
}

SECTION_CODE_PATTERN = re.compile(r"\b([A-ZΑ-Ω])\s*([0-9]{1,2})\b")
GENERATED_TEACHING_GROUP_PREFIXES = {"GRP", "SPLIT"}
GENERATED_TEACHING_GROUP_SUBJECT_MARKERS = [
    (("FR", "GYM"), "FR_GYM", "LANG"),
    (("DE", "GYM"), "DE_GYM", "LANG"),
    (("TECH", "GYM"), "TECH_GYM", "STEM"),
    (("IT", "GYM"), "IT_GYM", "STEM"),
]


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except Exception:
        pass
    return str(value).strip()


def _normalize_text(value: Any) -> str:
    raw = _clean_text(value)
    decomposed = unicodedata.normalize("NFD", raw.upper())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _clean_count(value: Any) -> int:
    text = _clean_text(value)
    if not text:
        return 0
    try:
        return int(float(text))
    except Exception:
        return 0


def _normalize_member_student_counts(value: Any) -> dict[str, int]:
    if value in (None, ""):
        return {}
    if isinstance(value, dict):
        return {
            _clean_text(section_id): max(_clean_count(count), 0)
            for section_id, count in value.items()
            if _clean_text(section_id)
        }
    if isinstance(value, (list, tuple, set)):
        result: dict[str, int] = {}
        for item in value:
            if not isinstance(item, dict):
                continue
            section_id = _clean_text(item.get("section_id") or item.get("id") or item.get("section"))
            if not section_id:
                continue
            result[section_id] = max(_clean_count(item.get("count") or item.get("students")), 0)
        return result

    text = _clean_text(value)
    if not text:
        return {}
    result: dict[str, int] = {}
    for chunk in re.split(r"[\n,;|]+", text):
        part = _clean_text(chunk)
        if not part:
            continue
        if ":" in part:
            section_id, count = part.split(":", 1)
        elif "=" in part:
            section_id, count = part.split("=", 1)
        else:
            bits = part.split()
            if len(bits) < 2:
                continue
            section_id, count = bits[0], bits[-1]
        section_id = _clean_text(section_id)
        if section_id:
            result[section_id] = max(_clean_count(count), 0)
    return result


def _generated_teaching_group_metadata(section_id: Any) -> tuple[list[str], list[str], str]:
    normalized_id = _normalize_text(section_id)
    tokens = [token for token in normalized_id.split("_") if token]
    if not tokens or tokens[0] not in GENERATED_TEACHING_GROUP_PREFIXES:
        return [], [], ""

    for marker_tokens, subject_id, parallel_prefix in GENERATED_TEACHING_GROUP_SUBJECT_MARKERS:
        marker_length = len(marker_tokens)
        for index in range(1, len(tokens) - marker_length + 1):
            if tuple(tokens[index : index + marker_length]) != marker_tokens:
                continue
            member_ids = tokens[1:index]
            parallel_group_id = f"{parallel_prefix}_{'_'.join(member_ids)}" if member_ids else ""
            return member_ids, [subject_id], parallel_group_id

    return [], [], ""


def _is_generated_teaching_group_id(section_id: Any) -> bool:
    normalized_id = _normalize_text(section_id)
    first_token = normalized_id.split("_", 1)[0]
    return first_token in GENERATED_TEACHING_GROUP_PREFIXES


def _clean_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    normalized = _normalize_text(value)
    if normalized in {"1", "TRUE", "YES", "NAI"}:
        return True
    if normalized in {"0", "FALSE", "NO", "OXI"}:
        return False
    return bool(value)


def _normalize_grade(grade: Any) -> str:
    raw = _clean_text(grade)
    if not raw:
        return ""
    normalized = _normalize_text(raw)
    if normalized in GRADE_PREFIX_MAP:
        return normalized if normalized.isdigit() else str(raw).strip().upper()
    if normalized.isdigit():
        return normalized
    return str(raw).strip().upper()


def _grade_prefix(grade: Any) -> str:
    normalized = _normalize_text(grade)
    if normalized in GRADE_PREFIX_MAP:
        return GRADE_PREFIX_MAP[normalized]
    if normalized.isdigit():
        return normalized
    return re.sub(r"[^A-ZΑ-Ω0-9]+", "", normalized)[:2] or "SEC"


def _normalize_section_letter(letter: str) -> str:
    mapping = {
        "A": "A",
        "Α": "A",
        "B": "B",
        "Β": "B",
        "G": "Γ",
        "C": "Γ",
        "Γ": "Γ",
        "D": "D",
        "Δ": "D",
        "E": "E",
        "Ε": "E",
        "F": "F",
    }
    return mapping.get(_normalize_text(letter), _clean_text(letter).upper())


def _extract_section_base_from_name(name: str) -> str:
    normalized_name = _normalize_text(name)
    match = SECTION_CODE_PATTERN.search(normalized_name)
    if not match:
        compact_match = re.search(r"([A-ZΑ-Ω])([0-9]{1,2})", normalized_name)
        if compact_match:
            match = compact_match
    if not match:
        return ""
    return f"{_normalize_section_letter(match.group(1))}{match.group(2)}"


def _extract_language_suffix(name: str) -> str:
    normalized_name = _normalize_text(name)
    for keyword, suffix in LANGUAGE_SUFFIX_BY_KEYWORD.items():
        if keyword in normalized_name:
            return suffix
    return ""


def _sanitize_fragment(value: Any, fallback: str = "") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9Α-Ω]+", "_", _normalize_text(value)).strip("_")
    return cleaned[:18] or fallback


def generate_section_id(
    name: Any,
    grade: Any,
    existing_ids: Optional[set[str]] = None,
    current_id: Any = None,
) -> str:
    existing_ids = {str(item).strip() for item in (existing_ids or set()) if str(item).strip()}
    current_id_value = _clean_text(current_id)
    if current_id_value:
        return current_id_value

    name_value = _clean_text(name)
    base_code = _extract_section_base_from_name(name_value)
    suffix = _extract_language_suffix(name_value)

    if base_code:
        candidate_base = f"{base_code}_{suffix}" if suffix and not base_code.endswith(f"_{suffix}") else base_code
        if candidate_base not in existing_ids:
            return candidate_base
        counter = 2
        while f"{candidate_base}_{counter}" in existing_ids:
            counter += 1
        return f"{candidate_base}_{counter}"

    prefix = _grade_prefix(grade)
    counter = 1
    while True:
        candidate = f"{prefix}{counter}"
        if suffix:
            candidate = f"{candidate}_{suffix}"
        if candidate not in existing_ids:
            return candidate
        counter += 1


def generate_teaching_group_id(
    name: Any,
    grade: Any,
    member_section_ids: list[str],
    group_subject_ids: list[str],
    existing_ids: Optional[set[str]] = None,
    current_id: Any = None,
) -> str:
    existing_ids = {str(item).strip() for item in (existing_ids or set()) if str(item).strip()}
    current_id_value = _clean_text(current_id)
    if current_id_value:
        return current_id_value

    member_fragment = "_".join(_sanitize_fragment(section_id) for section_id in member_section_ids[:3] if _sanitize_fragment(section_id))
    subject_fragment = "_".join(_sanitize_fragment(subject_id) for subject_id in group_subject_ids[:2] if _sanitize_fragment(subject_id))
    name_fragment = _sanitize_fragment(name)
    prefix = "GRP"
    base = "_".join(
        fragment
        for fragment in [
            prefix,
            member_fragment or _grade_prefix(grade),
            subject_fragment or name_fragment,
            name_fragment if subject_fragment and name_fragment else "",
        ]
        if fragment
    )
    if base not in existing_ids:
        return base
    counter = 2
    while f"{base}_{counter}" in existing_ids:
        counter += 1
    return f"{base}_{counter}"


def _normalize_section_row(row: dict[str, Any]) -> dict[str, Any]:
    raw_id = _clean_text(row.get("id"))
    generated_member_ids, generated_subject_ids, generated_parallel_group_id = _generated_teaching_group_metadata(raw_id)
    member_section_ids = normalize_member_section_ids(row.get("member_section_ids", [])) or generated_member_ids
    member_student_counts = _normalize_member_student_counts(row.get("member_student_counts", {}))
    parallel_group_id = _clean_text(row.get("parallel_group_id")) or generated_parallel_group_id
    group_subject_ids = normalize_group_subject_ids(row.get("group_subject_ids", [])) or generated_subject_ids
    inferred_teaching_group = bool(
        member_section_ids
        or member_student_counts
        or parallel_group_id
        or group_subject_ids
        or _is_generated_teaching_group_id(raw_id)
    )
    return {
        "id": raw_id,
        "name": _clean_text(row.get("name")),
        "grade": _normalize_grade(row.get("grade")),
        "count": _clean_count(row.get("count")),
        "is_teaching_group": _clean_bool(row.get("is_teaching_group", False)) or inferred_teaching_group,
        "member_section_ids": member_section_ids,
        "member_student_counts": member_student_counts,
        "member_student_numbers": row.get("member_student_numbers") or {},
        "parallel_group_id": parallel_group_id,
        "group_subject_ids": group_subject_ids,
        "rotation": row.get("rotation"),
        "responsible_teacher_id": _clean_text(row.get("responsible_teacher_id")) or None,
    }


def partition_section_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    general_rows: list[dict[str, Any]] = []
    teaching_group_rows: list[dict[str, Any]] = []
    for row in prepare_section_rows(rows):
        if bool(row.get("is_teaching_group")):
            teaching_group_rows.append(row)
        else:
            general_rows.append(row)
    return general_rows, teaching_group_rows


def merge_section_rows(
    general_rows: list[dict[str, Any]],
    teaching_group_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged = [dict(row) for row in list(general_rows or []) + list(teaching_group_rows or [])]
    return prepare_section_rows(merged)


def prepare_section_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    prepared: list[dict[str, Any]] = []
    reserved_ids = {
        _clean_text(row.get("id"))
        for row in rows
        if isinstance(row, dict) and _clean_text(row.get("id"))
    }
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_count = _clean_text(row.get("count"))
        prepared_row = _normalize_section_row(row)
        has_group_data = bool(
            prepared_row["member_section_ids"]
            or prepared_row["member_student_counts"]
            or prepared_row["parallel_group_id"]
            or prepared_row["group_subject_ids"]
            or prepared_row["is_teaching_group"]
        )
        is_blank_row = (
            not prepared_row["id"]
            and not prepared_row["name"]
            and not prepared_row["grade"]
            and not raw_count
            and not has_group_data
        )
        if is_blank_row:
            prepared.append(prepared_row)
            continue
        if not prepared_row["id"] and prepared_row["name"] and prepared_row["grade"]:
            if prepared_row["is_teaching_group"]:
                prepared_row["id"] = generate_teaching_group_id(
                    prepared_row["name"],
                    prepared_row["grade"],
                    member_section_ids=prepared_row["member_section_ids"],
                    group_subject_ids=prepared_row["group_subject_ids"],
                    existing_ids=reserved_ids,
                )
            else:
                prepared_row["id"] = generate_section_id(
                    prepared_row["name"],
                    prepared_row["grade"],
                    existing_ids=reserved_ids,
                )
        if prepared_row["id"]:
            reserved_ids.add(prepared_row["id"])
        prepared.append(prepared_row)
    return prepared
