import re
from typing import Any

from src.utils import transliterate_greek

SCHOOL_TYPE_SUFFIX = {
    "gymnasium": "GYM",
    "gel": "GEL",
    "epal": "EPAL",
    "other": "OTH",
}


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except Exception:
        pass
    return str(value).strip()


def _clean_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    text = _clean_text(value).lower()
    return text in {"1", "true", "yes", "ναι", "y"}


def generate_subject_id(name: Any, existing_ids: set[str], school_type: Any = "gymnasium") -> str:
    name_value = _clean_text(name)
    if not name_value:
        base = "SUBJECT"
    else:
        base = transliterate_greek(name_value)
        base = re.sub(r"[^A-Z0-9_]+", "", base).strip("_") or "SUBJECT"
    suffix = SCHOOL_TYPE_SUFFIX.get(str(getattr(school_type, "value", school_type) or "gymnasium").lower(), "SUBJ")
    candidate_base = f"{base[:18]}_{suffix}"
    candidate = candidate_base
    counter = 2
    while candidate in existing_ids:
        candidate = f"{candidate_base}_{counter}"
        counter += 1
    return candidate


def prepare_subject_rows(rows: list[dict[str, Any]], school_type: Any = "gymnasium") -> list[dict[str, Any]]:
    prepared: list[dict[str, Any]] = []
    reserved_ids = {
        _clean_text(row.get("id"))
        for row in rows
        if isinstance(row, dict) and _clean_text(row.get("id"))
    }

    for row in rows:
        if not isinstance(row, dict):
            continue
        prepared_row = {
            "id": _clean_text(row.get("id")),
            "name": _clean_text(row.get("name")),
            "is_lab": _clean_bool(row.get("is_lab")),
        }
        is_blank_row = not prepared_row["id"] and not prepared_row["name"] and not prepared_row["is_lab"]
        if is_blank_row:
            prepared.append(prepared_row)
            continue
        if not prepared_row["id"] and prepared_row["name"]:
            prepared_row["id"] = generate_subject_id(prepared_row["name"], reserved_ids, school_type=school_type)
        if prepared_row["id"]:
            reserved_ids.add(prepared_row["id"])
        prepared.append(prepared_row)

    return prepared
