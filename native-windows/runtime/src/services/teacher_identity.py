from typing import Any

from src.utils import generate_teacher_id


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except Exception:
        pass
    return str(value).strip()


def _clean_hours(value: Any, default: int = 23) -> int:
    text = _clean_text(value)
    if not text:
        return default
    try:
        hours = int(float(text))
    except Exception:
        return default
    return max(1, min(40, hours))


def prepare_teacher_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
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
            "specialty": _clean_text(row.get("specialty")),
            "max_weekly_hours": _clean_hours(row.get("max_weekly_hours")),
        }
        if "is_special_education" in row:
            prepared_row["is_special_education"] = row["is_special_education"]
        is_blank_row = not prepared_row["id"] and not prepared_row["name"] and not prepared_row["specialty"]
        if is_blank_row:
            prepared.append(prepared_row)
            continue
        if not prepared_row["id"] and prepared_row["name"]:
            prepared_row["id"] = generate_teacher_id(prepared_row["name"], reserved_ids)
        if prepared_row["id"]:
            reserved_ids.add(prepared_row["id"])
        prepared.append(prepared_row)

    return prepared
