from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Optional

from src.utils import transliterate_greek


def normalize_match_text(value: str) -> str:
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(value))
    no_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    upper = no_marks.upper().strip()
    return re.sub(r"[^A-Z0-9Α-Ω]", "", upper)


def text_variants(value: str) -> list[str]:
    if not value:
        return []
    variants = {normalize_match_text(value), normalize_match_text(transliterate_greek(value))}
    return [variant for variant in variants if variant]


@dataclass
class EntityMatch:
    entity_id: str
    entity_name: str


def resolve_entity_id(value: Optional[str], id_to_name: dict[str, str]) -> tuple[Optional[str], list[str]]:
    if not value:
        return None, []
    value_str = str(value).strip()
    if not value_str:
        return None, []

    id_by_upper = {entity_id.upper(): entity_id for entity_id in id_to_name}
    if value_str.upper() in id_by_upper:
        entity_id = id_by_upper[value_str.upper()]
        return entity_id, [entity_id]

    query_variants = text_variants(value_str)
    if not query_variants:
        return None, []

    exact_matches: list[str] = []
    fuzzy_matches: list[str] = []
    for entity_id, entity_name in id_to_name.items():
        entity_variants = set(text_variants(entity_id) + text_variants(entity_name))
        if any(query_variant in entity_variants for query_variant in query_variants):
            exact_matches.append(entity_id)
            continue
        if any(
            any(query_variant and query_variant in entity_variant for entity_variant in entity_variants)
            for query_variant in query_variants
        ):
            fuzzy_matches.append(entity_id)

    if exact_matches:
        unique = list(dict.fromkeys(exact_matches))
        return (unique[0], unique) if len(unique) == 1 else (None, unique)
    if fuzzy_matches:
        unique = list(dict.fromkeys(fuzzy_matches))
        return (unique[0], unique) if len(unique) == 1 else (None, unique)
    return None, []


def resolve_entity_from_items(
    value: Optional[str],
    items: Iterable[object],
    *,
    id_attr: str = "id",
    name_attr: str = "name",
) -> tuple[Optional[object], list[EntityMatch]]:
    item_list = list(items)
    id_to_name = {
        str(getattr(item, id_attr, "") or ""): str(getattr(item, name_attr, "") or "")
        for item in item_list
        if str(getattr(item, id_attr, "") or "").strip()
    }
    resolved_id, matches = resolve_entity_id(value, id_to_name)
    if resolved_id:
        item = next((item for item in item_list if str(getattr(item, id_attr, "") or "") == resolved_id), None)
        return item, [EntityMatch(entity_id=resolved_id, entity_name=id_to_name.get(resolved_id, ""))]
    return None, [EntityMatch(entity_id=match_id, entity_name=id_to_name.get(match_id, "")) for match_id in matches]
