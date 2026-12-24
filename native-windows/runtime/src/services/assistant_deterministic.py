from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Optional

from src.data_models import (
    ActionType,
    AssistantAction,
    AssistantIntent,
    ConstraintActionPayload,
    ConstraintType,
    Day,
    RoomActionPayload,
    RoomType,
    RoomUsageMode,
    SchoolConfigActionPayload,
    SchoolType,
    SectionActionPayload,
    SolverRulesActionPayload,
    SubjectActionPayload,
    TeacherActionPayload,
    TeachingRequirementActionPayload,
)
from src.services.action_executor import execute_assistant_intent
from src.services.entity_resolution import resolve_entity_from_items, text_variants
from src.services.room_name_sanitizer import sanitize_room_name
from src.utils import is_foreign_language_section


def _normalize_text(text: str) -> str:
    raw = (text or "").strip().lower()
    decomposed = unicodedata.normalize("NFD", raw)
    no_diacritics = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", no_diacritics)


def _has_any(text: str, parts: Iterable[str]) -> bool:
    return any(part in text for part in parts)


def _contains_query_shape(text: str) -> bool:
    normalized = _normalize_text(text)
    return any(
        token in normalized
        for token in [
            "ποσα",
            "ποσοι",
            "ποσες",
            "τι ",
            "ποια",
            "ποιος",
            "ποιο",
            "ποιες",
            "δειξε",
            "δωσε",
            "show",
            "list",
        ]
    )


def _detect_operation(text: str) -> str:
    normalized = _normalize_text(text)
    if _has_any(normalized, ["διαγραφ", "σβησ", "αφαιρεσ", "delete", "remove"]):
        return "delete"
    if _has_any(normalized, ["δημιουργ", "προσθεσ", "φτιαξ", "create", "add"]):
        return "create"
    if _has_any(normalized, ["ενημερω", "αλλαξ", "διορθω", "ορισε", "set", "βαλε", "βάλε"]):
        return "update"
    return ""


def _resolve_from_prompt(prompt: str, items: Iterable[object]):
    item_list = list(items)
    normalized_prompt = _normalize_text(prompt)
    prompt_variants = set(text_variants(prompt))
    exact_matches = []
    fuzzy_matches = []
    generic_tokens = {
        "αιθουσα",
        "αίθουσα",
        "τμημα",
        "τμήμα",
        "μαθημα",
        "μάθημα",
        "καθηγητης",
        "καθηγητή",
        "teacher",
        "subject",
        "section",
        "room",
        "γενικης",
        "γενική",
        "γενικης",
        "γενικου",
        "παιδειας",
        "παιδείας",
        "παιδεια",
        "γλωσσας",
        "γλώσσας",
        "γλωσσες",
        "γλώσσες",
    }
    for item in item_list:
        item_id = str(getattr(item, "id", "") or "")
        item_name = str(getattr(item, "name", "") or "")
        item_variants = set(text_variants(item_id) + text_variants(item_name))
        if item_id and _normalize_text(item_id) and _normalize_text(item_id) in normalized_prompt:
            exact_matches.append(item)
            continue
        if item_name and _normalize_text(item_name) and _normalize_text(item_name) in normalized_prompt:
            exact_matches.append(item)
            continue
        item_name_tokens = [
            token
            for token in re.findall(r"[a-zα-ω0-9]+", _normalize_text(item_name))
            if len(token) >= 3 and token not in generic_tokens
        ]
        if item_name_tokens:
            token_variants = {token[:-1] if token.endswith("ς") else token for token in item_name_tokens}
            if all(token and token in normalized_prompt for token in token_variants):
                fuzzy_matches.append(item)
                continue
        if item_variants and prompt_variants and any(variant and any(variant == prompt_variant or variant in prompt_variant for prompt_variant in prompt_variants) for variant in item_variants):
            fuzzy_matches.append(item)
    if len(exact_matches) == 1:
        return exact_matches[0], []
    if len(exact_matches) > 1:
        return None, exact_matches
    unique_fuzzy = []
    seen_fuzzy_keys: set[str] = set()
    for item in fuzzy_matches:
        item_key = str(getattr(item, "id", "") or getattr(item, "name", "") or id(item))
        if item_key in seen_fuzzy_keys:
            continue
        seen_fuzzy_keys.add(item_key)
        unique_fuzzy.append(item)
    if len(unique_fuzzy) == 1:
        return unique_fuzzy[0], []
    if len(unique_fuzzy) > 1:
        return None, unique_fuzzy

    # Fallback to single token unique matching (for last names)
    single_token_matches = []
    for item in item_list:
        item_name = str(getattr(item, "name", "") or "")
        item_name_tokens = [
            token
            for token in re.findall(r"[a-zα-ω0-9]+", _normalize_text(item_name))
            if len(token) >= 4 and token not in generic_tokens
        ]
        if any((token[:-1] if token.endswith("ς") else token) in normalized_prompt for token in item_name_tokens):
             single_token_matches.append(item)
    if len(single_token_matches) == 1:
        return single_token_matches[0], []

    item, matches = resolve_entity_from_items(prompt, item_list)
    matched_items = []
    for match in matches:
        resolved = next((candidate for candidate in item_list if str(getattr(candidate, "id", "")) == match.entity_id), None)
        if resolved is not None:
            matched_items.append(resolved)
    return item, matched_items


def _extract_hours_value(prompt: str) -> Optional[int]:
    patterns = [
        r"(\d+)\s*(?:ωρ(?:ες|ών|α|αριο|άριο)|ωρες|ώρες|ωραριο|ωράριο)",
        r"(?:ωρ(?:ες|ών|α|αριο|άριο)|ωρες|ώρες|ωραριο|ωράριο)\s*(\d+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, _normalize_text(prompt))
        if match:
            value = int(match.group(1))
            return value if value > 0 else None
    return None


def _extract_student_count(prompt: str) -> Optional[int]:
    normalized = _normalize_text(prompt)
    patterns = [
        r"(\d+)\s*(?:μαθητ(?:ες|ών|η|ης)?)",
        r"(?:ειναι|είναι|υπαρχ(?:ουν|ει)|βαλε|βάλε|στο)\s+(\d+)\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, normalized)
        if match:
            return max(int(match.group(1)), 0)
    return None


def _extract_specialty(prompt: str) -> Optional[str]:
    match = re.search(r"\b(ΠΕ\s*\d+(?:\.\d+)?)\b", prompt, flags=re.IGNORECASE)
    if match:
        return re.sub(r"\s+", "", match.group(1).upper())
    normalized = _normalize_text(prompt)
    match = re.search(r"\b(πε\s*\d+(?:\.\d+)?)\b", normalized)
    if match:
        return re.sub(r"\s+", "", match.group(1).upper())
    return None


def _extract_named_fragment(prompt: str, keyword_pattern: str, stop_pattern: str) -> Optional[str]:
    match = re.search(
        rf"(?:{keyword_pattern})\s+(.+?)(?=\s+(?:{stop_pattern})|$)",
        prompt,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    value = re.sub(r"\s+", " ", match.group(1)).strip(" ,.;:")
    return value or None


def _extract_teacher_name(prompt: str) -> Optional[str]:
    return _extract_named_fragment(
        prompt,
        keyword_pattern=r"καθηγητ(?:η|ή|ης|ής|ή|ες|ές|ων)?|εκπαιδευτικ(?:ο|ος|οί|ων|ό)",
        stop_pattern=r"ειδικ(?:οτητα|ότητα)|ΠΕ\s*\d+(?:\.\d+)?|ωρ(?:αριο|άριο|ες|ών)|ωρες|ώρες|με\b|που\b",
    )


def _extract_subject_name(prompt: str) -> Optional[str]:
    return _extract_named_fragment(
        prompt,
        keyword_pattern=r"μαθημα|μάθημα|subject",
        stop_pattern=r"εργαστ(?:ηριο|ήριο)|lab|ωρ(?:ες|ών)|ωρες|ώρες|στο\b|στη\b|για\b|με\b|που\b",
    )


def _extract_room_name(prompt: str) -> Optional[str]:
    return sanitize_room_name(
        _extract_named_fragment(
        prompt,
        keyword_pattern=r"αιθουσα|αίθουσα|room",
        stop_pattern=(
            r"για\b|στο\b|στη\b|στην\b|στον\b|στους\b|στις\b|"
            r"αποκλειστικ(?:α|ά)\b|μονο\b|μόνο\b|"
            r"το\s+τμημα|το\s+τμήμα|τμημα\b|τμήμα\b|section|"
            r"ειναι\b|είναι\b|σταθερ(?:η|ή)\b|"
            r"χωρητ(?:ικοτητα|ικότητα)|εργαστ(?:ηριο|ήριο)|"
            r"τυπ(?:ος|ό)|χρηση|χρήση|με\b|που\b|μη\b"
        ),
    ))


def _strip_clause_prefix(text: str) -> str:
    cleaned = re.sub(r"^\s*(?:[-*•]\s*|\d+[.)]\s*)", "", text or "")
    return re.sub(r"\s+", " ", cleaned).strip(" ,.;:")


def _extract_single_section_room_pair(fragment: str) -> Optional[tuple[str, str]]:
    text = _strip_clause_prefix(fragment)
    if not text:
        return None

    section_first_patterns = [
        re.compile(
            r"^(?:βαλε|βάλε|ορισε|όρισε|κανε|κάνε|καταχωρησε|καταχώρησε|το|το\s+τμημα|το\s+τμήμα|τμημα|τμήμα)?\s*"
            r"([AΑΒBΓG]\s*\d{1,2}(?:_(?:FR|DE))?)\s*(?:->|=>|=|:)\s*(?:αιθουσα|αίθουσα|room)?\s*(.+)$",
            flags=re.IGNORECASE,
        ),
        re.compile(
            r"^(?:βαλε|βάλε|ορισε|όρισε|κανε|κάνε|καταχωρησε|καταχώρησε|το|το\s+τμημα|το\s+τμήμα|τμημα|τμήμα)?\s*"
            r"([AΑΒBΓG]\s*\d{1,2}(?:_(?:FR|DE))?)\s+(?:στην|στη|στο)\s+(?:αιθουσα|αίθουσα|room)\s+(.+)$",
            flags=re.IGNORECASE,
        ),
    ]
    for pattern in section_first_patterns:
        match = pattern.search(text)
        if not match:
            continue
        section_code = _extract_section_code(match.group(1))
        room_name = sanitize_room_name(match.group(2))
        if section_code and room_name:
            return section_code, room_name

    room_first_match = re.search(
        r"^(?:βαλε|βάλε|ορισε|όρισε|κανε|κάνε|καταχωρησε|καταχώρησε)?\s*"
        r"(?:αιθουσα|αίθουσα|room)\s+(.+?)\s*(?:->|=>|=|:|για|στο|στη|στην)\s+"
        r"(?:το\s+τμημα|το\s+τμήμα|τμημα|τμήμα)?\s*([AΑΒBΓG]\s*\d{1,2}(?:_(?:FR|DE))?)$",
        text,
        flags=re.IGNORECASE,
    )
    if room_first_match:
        section_code = _extract_section_code(room_first_match.group(2))
        room_name = sanitize_room_name(room_first_match.group(1))
        if section_code and room_name:
            return section_code, room_name
    return None


def _rewrite_shorthand_clause(fragment: str) -> str:
    text = _strip_clause_prefix(fragment)
    pair = _extract_single_section_room_pair(text)
    if pair is None:
        return text
    section_code, room_name = pair
    return f"Βάλε το τμήμα {section_code} στην αίθουσα {room_name}"


def _extract_bulk_section_room_pairs(prompt: str) -> list[tuple[str, str]]:
    shorthand_fragments = [
        _strip_clause_prefix(fragment)
        for fragment in re.split(r"[\n,;]+", prompt or "")
        if _strip_clause_prefix(fragment)
    ]
    if len(shorthand_fragments) >= 2:
        shorthand_pairs: list[tuple[str, str]] = []
        seen_shorthand: set[tuple[str, str]] = set()
        for fragment in shorthand_fragments:
            pair = _extract_single_section_room_pair(fragment)
            if pair is None:
                shorthand_pairs = []
                break
            if pair in seen_shorthand:
                continue
            seen_shorthand.add(pair)
            shorthand_pairs.append(pair)
        if len(shorthand_pairs) >= 2:
            return shorthand_pairs

    pattern = re.compile(
        r"(?:^|[\s,;]|και\s+)(?:το\s+)?"
        r"([AΑΒBΓG]\s*\d{1,2}(?:_(?:FR|DE))?)"
        r"\s+(?:στην|στη|στο)\s+(?:αιθουσα|αίθουσα|room)\s+(.+?)"
        r"(?=(?:\s+(?:και\s+)?(?:το\s+)?[AΑΒBΓG]\s*\d{1,2}(?:_(?:FR|DE))?\s+(?:στην|στη|στο)\s+(?:αιθουσα|αίθουσα|room)\b)|$)",
        flags=re.IGNORECASE,
    )
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for match in pattern.finditer(prompt):
        section_code = _extract_section_code(match.group(1))
        room_name = sanitize_room_name(match.group(2))
        if not section_code or not room_name:
            continue
        key = (section_code, room_name)
        if key in seen:
            continue
        seen.add(key)
        pairs.append(key)
    return pairs


def _resolve_section_exact(section_code: str, state_data: Optional[Any]):
    if state_data is None:
        return None
    normalized_code = _normalize_text(section_code)
    for section in getattr(state_data, "sections", []) or []:
        if _normalize_text(getattr(section, "id", "")) == normalized_code:
            return section
    return None


def _resolve_room_exact(room_name: str, state_data: Optional[Any]) -> tuple[Optional[Any], list[Any]]:
    if state_data is None:
        return None, []
    normalized_name = _normalize_text(room_name)
    matches = [
        room
        for room in getattr(state_data, "rooms", []) or []
        if _normalize_text(getattr(room, "name", "")) == normalized_name
        or _normalize_text(getattr(room, "id", "")) == normalized_name
    ]
    if len(matches) == 1:
        return matches[0], []
    if len(matches) > 1:
        return None, matches
    return None, []


def _build_bulk_room_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    pairs = _extract_bulk_section_room_pairs(prompt)
    if len(pairs) < 2:
        return None

    actions: list[AssistantAction] = []
    missing_sections: list[str] = []
    ambiguous_rooms: list[str] = []

    for section_code, room_name in pairs:
        section = _resolve_section_exact(section_code, state_data)
        if section is None:
            missing_sections.append(section_code)
            continue

        room, room_matches = _resolve_room_exact(room_name, state_data)
        if room_matches:
            ambiguous_rooms.append(room_name)
            continue

        payload = RoomActionPayload(
            id=getattr(room, "id", None),
            name=room_name if room is None else None,
            usage_mode=RoomUsageMode.SECTION_HOME,
            section_id=section.id,
            section_name=section.name,
        )
        action_type = ActionType.UPDATE_ROOM if room is not None else ActionType.CREATE_ROOM
        actions.append(AssistantAction(action_type=action_type, room=payload))

    if missing_sections:
        missing_list = ", ".join(missing_sections[:6])
        return AssistantIntent(
            assistant_text="Δεν βρήκα όλα τα τμήματα που αναφέρεις στη μαζική αντιστοίχιση.",
            actions=[],
            needs_clarification=True,
            clarification_question=f"Δεν βρήκα τα τμήματα: {missing_list}. Μπορείς να τα ελέγξεις;",
        )

    if ambiguous_rooms:
        room_list = ", ".join(ambiguous_rooms[:4])
        return AssistantIntent(
            assistant_text="Βρήκα διφορούμενες αίθουσες στη μαζική αντιστοίχιση.",
            actions=[],
            needs_clarification=True,
            clarification_question=f"Υπάρχουν πολλαπλές αίθουσες που ταιριάζουν με: {room_list}.",
        )

    if not actions:
        return None

    return AssistantIntent(
        assistant_text="Ετοίμασα μαζική αντιστοίχιση τμημάτων σε αίθουσες με τη σειρά που τη ζήτησες.",
        actions=actions,
    )


def _extract_school_name(prompt: str) -> Optional[str]:
    patterns = [
        r"(?:ονομα σχολειου|όνομα σχολείου|σχολειο λεγεται|σχολείο λέγεται)\s+(.+?)(?=$|\s+και\b|\s+ειναι\b|\s+είναι\b)",
        r"(?:το σχολειο ειναι|το σχολείο είναι)\s+(.+?)(?=$|\s+και\b)",
    ]
    for pattern in patterns:
        match = re.search(pattern, prompt, flags=re.IGNORECASE)
        if match:
            value = re.sub(r"\s+", " ", match.group(1)).strip(" ,.;:")
            if value:
                return value
    return None


def _normalize_section_token(token: str) -> str:
    token = str(token or "").strip().upper()
    if not token:
        return ""
    token = token.replace("Α", "A").replace("Β", "B").replace("Γ", "Γ")
    token = token.replace("G", "Γ")
    return token


def _extract_section_code(prompt: str) -> Optional[str]:
    normalized = _normalize_text(prompt).upper().replace(" ", "")
    match = re.search(r"([AΑΒBΓG])([0-9]{1,2})(?:_(FR|DE))?", normalized)
    if not match:
        return None
    base = _normalize_section_token(match.group(1)) + match.group(2)
    suffix = match.group(3)
    return f"{base}_{suffix}" if suffix else base


def _extract_grade_value(prompt: str, fallback_section_code: Optional[str] = None) -> Optional[str]:
    normalized = _normalize_text(prompt)
    if _has_any(normalized, ["α ταξη", "α' ταξη", "a grade", "α γυμνασ", "a γυμνασ", "α λυκει", "a λυκει", "1η", "1η ταξη"]):
        return "1"
    if _has_any(normalized, ["β ταξη", "β' ταξη", "b grade", "β γυμνασ", "b γυμνασ", "β λυκει", "b λυκει", "2η", "2η ταξη"]):
        return "2"
    if _has_any(normalized, ["γ ταξη", "γ' ταξη", "c grade", "γ γυμνασ", "γ λυκει", "3η", "3η ταξη"]):
        return "3"
    if fallback_section_code:
        prefix = _normalize_section_token(str(fallback_section_code)[0])
        if prefix == "A":
            return "1"
        if prefix == "B":
            return "2"
        if prefix == "Γ":
            return "3"
    return None


def _extract_room_type(prompt: str) -> Optional[RoomType]:
    normalized = _normalize_text(prompt)
    if _has_any(normalized, ["lab", "εργαστ"]):
        return RoomType.LAB
    if _has_any(normalized, ["γυμναστηρ", "gym"]):
        return RoomType.GYM
    if _has_any(normalized, ["πολλαπλων", "multipurpose", "multi purpose"]):
        return RoomType.MULTIPURPOSE
    if _has_any(normalized, ["classroom", "ταξης", "τμήματος", "τμηματος"]):
        return RoomType.CLASSROOM
    if _has_any(normalized, ["other", "λοιπη", "λοιπή", "ειδικη", "ειδική"]):
        return RoomType.OTHER
    return None


def _extract_capacity(prompt: str) -> Optional[int]:
    normalized = _normalize_text(prompt)
    patterns = [
        r"χωρητ(?:ικοτητα|ικότητα)\s*(\d+)",
        r"(\d+)\s*(?:ατομα|άτομα|θεσεις|θέσεις)",
    ]
    for pattern in patterns:
        match = re.search(pattern, normalized)
        if match:
            return max(int(match.group(1)), 0)
    return None


def _extract_is_lab(prompt: str) -> Optional[bool]:
    normalized = _normalize_text(prompt)
    if "εργαστ" not in normalized and "lab" not in normalized:
        return None
    if _has_any(normalized, ["οχι εργαστ", "όχι εργαστ", "not lab"]):
        return False
    return True


def _extract_school_type(prompt: str) -> Optional[SchoolType]:
    normalized = _normalize_text(prompt)
    if "epal" in normalized:
        return SchoolType.EPAL
    if re.search(r"\b(?:γελ|gel)\b", normalized) or _has_any(normalized, ["γενικο λυκειο", "γενικο ενιαιο λυκειο"]):
        return SchoolType.GEL
    if "γυμνασ" in normalized:
        return SchoolType.GYMNASIUM
    if _has_any(normalized, ["other", "αλλο", "άλλο"]):
        return SchoolType.OTHER
    return None


def _extract_schedule_days(prompt: str) -> Optional[list[Day]]:
    normalized = _normalize_text(prompt)
    if _has_any(normalized, ["δευτερα εως παρασκευη", "δευτερα ως παρασκευη", "δευτερα μεχρι παρασκευη", "monday to friday"]):
        return [Day.MONDAY, Day.TUESDAY, Day.WEDNESDAY, Day.THURSDAY, Day.FRIDAY]
    mapping = [
        (Day.MONDAY, ["δευτερ", "monday"]),
        (Day.TUESDAY, ["τριτ", "tuesday"]),
        (Day.WEDNESDAY, ["τεταρτ", "wednesday"]),
        (Day.THURSDAY, ["πεμπτ", "thursday"]),
        (Day.FRIDAY, ["παρασκευ", "friday"]),
    ]
    days = []
    for day, aliases in mapping:
        if _has_any(normalized, aliases):
            days.append(day)
    return days or None


def _extract_periods(prompt: str) -> list[int]:
    normalized = _normalize_text(prompt)
    values = []
    for match in re.finditer(r"\b(\d{1,2})(?:η|ης|ην)?\b", normalized):
        value = int(match.group(1))
        if 1 <= value <= 12:
            values.append(value)
    unique = []
    for value in values:
        if value not in unique:
            unique.append(value)
    return unique


def _extract_day(prompt: str) -> Optional[Day]:
    normalized = _normalize_text(prompt)
    mapping = {
        Day.MONDAY: ["δευτερ", "monday"],
        Day.TUESDAY: ["τριτ", "tuesday"],
        Day.WEDNESDAY: ["τεταρτ", "wednesday"],
        Day.THURSDAY: ["πεμπτ", "thursday"],
        Day.FRIDAY: ["παρασκευ", "friday"],
    }
    for day, aliases in mapping.items():
        if _has_any(normalized, aliases):
            return day
    return None


def _extract_subjects_in_prompt(prompt: str, state_data: Optional[Any]) -> list[object]:
    if state_data is None:
        return []
    normalized = _normalize_text(prompt)
    matches = []
    for subject in list(getattr(state_data, "subjects", []) or []):
        subject_id = _normalize_text(getattr(subject, "id", ""))
        subject_name = _normalize_text(getattr(subject, "name", ""))
        if (subject_id and subject_id in normalized) or (subject_name and subject_name in normalized):
            matches.append(subject)
    return matches


def _build_school_config_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    normalized = _normalize_text(prompt)
    if not _has_any(
        normalized,
        ["σχολει", "schedule frame", "ωρες τη μερα", "ώρες τη μέρα", "periods per day", "ημερες λειτουργιας", "ημέρες λειτουργίας"],
    ):
        return None
    if _contains_query_shape(prompt):
        return None

    payload = SchoolConfigActionPayload()
    school_name = _extract_school_name(prompt)
    school_type = _extract_school_type(prompt)
    periods_per_day = _extract_hours_value(prompt)
    schedule_days = _extract_schedule_days(prompt)

    if school_name:
        payload.school_name = school_name
    if school_type is not None:
        payload.school_type = school_type
    if periods_per_day is not None:
        payload.periods_per_day = periods_per_day
    if schedule_days:
        payload.schedule_days = schedule_days

    if not payload.model_dump(exclude_none=True):
        return None

    changed = []
    if payload.school_name is not None:
        changed.append("όνομα σχολείου")
    if payload.school_type is not None:
        changed.append("τύπο σχολείου")
    if payload.schedule_days is not None:
        changed.append("ημέρες λειτουργίας")
    if payload.periods_per_day is not None:
        changed.append("ώρες ανά ημέρα")
    return AssistantIntent(
        assistant_text="Θα ενημερώσω τα στοιχεία σχολείου: " + ", ".join(changed) + ".",
        actions=[AssistantAction(action_type=ActionType.UPDATE_SCHOOL_CONFIG, school_config=payload)],
    )


def _build_teacher_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    normalized = _normalize_text(prompt)
    if not _has_any(normalized, ["καθηγητ", "εκπαιδευτικ", "teacher"]):
        return None
    if _contains_query_shape(prompt):
        return None

    operation = _detect_operation(prompt) or "update"
    teacher = None
    matches = []
    if state_data is not None:
        teacher, matches = _resolve_from_prompt(prompt, getattr(state_data, "teachers", []) or [])
    specialty = _extract_specialty(prompt)
    hours = _extract_hours_value(prompt)
    teacher_name = teacher.name if teacher is not None else _extract_teacher_name(prompt)

    if operation == "delete":
        if teacher is None and not teacher_name:
            return AssistantIntent(
                assistant_text="Δεν κατάλαβα ποιον καθηγητή θέλεις να διαγράψω.",
                actions=[],
                needs_clarification=True,
                clarification_question="Ποιον καθηγητή θέλεις να διαγράψω;",
            )
        payload = TeacherActionPayload(id=getattr(teacher, "id", None), name=teacher_name)
        return AssistantIntent(
            assistant_text=f"Θα διαγράψω τον/την {teacher_name or getattr(teacher, 'name', '')}.",
            actions=[AssistantAction(action_type=ActionType.DELETE_TEACHER, teacher=payload)],
        )

    if teacher is not None:
        payload = TeacherActionPayload(id=teacher.id)
        if specialty is not None:
            payload.specialty = specialty
        if hours is not None:
            payload.max_weekly_hours = hours
        if teacher_name and teacher_name != teacher.name and operation == "update":
            payload.name = teacher_name
        if payload.model_dump(exclude_none=True) == {"id": teacher.id} and operation != "create":
            return None
        return AssistantIntent(
            assistant_text=f"Θα ενημερώσω τον/την {teacher.name}.",
            actions=[AssistantAction(action_type=ActionType.UPDATE_TEACHER, teacher=payload)],
        )

    if matches:
        shortlist = ", ".join(getattr(item, "name", "") for item in matches[:4] if getattr(item, "name", ""))
        return AssistantIntent(
            assistant_text="Βρήκα περισσότερους από έναν καθηγητές που ταιριάζουν.",
            actions=[],
            needs_clarification=True,
            clarification_question=f"Ποιον καθηγητή εννοείς; Πιθανοί: {shortlist}",
        )

    if not teacher_name:
        return AssistantIntent(
            assistant_text="Χρειάζομαι το όνομα του καθηγητή.",
            actions=[],
            needs_clarification=True,
            clarification_question="Ποιο είναι το ονοματεπώνυμο του καθηγητή;",
        )

    payload = TeacherActionPayload(name=teacher_name, specialty=specialty, max_weekly_hours=hours)
    return AssistantIntent(
        assistant_text=f"Θα δημιουργήσω/καταχωρήσω τον/την {teacher_name}.",
        actions=[AssistantAction(action_type=ActionType.CREATE_TEACHER, teacher=payload)],
    )


def _build_subject_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    normalized = _normalize_text(prompt)
    if not _has_any(normalized, ["μαθημα", "μάθημα", "subject"]):
        return None
    if _contains_query_shape(prompt):
        return None
    if _has_any(normalized, ["τμημ", "section", "καθηγητ", "teacher", "αναθεσ", "assignment"]):
        return None

    operation = _detect_operation(prompt) or "update"
    subject = None
    matches = []
    if state_data is not None:
        subject, matches = _resolve_from_prompt(prompt, getattr(state_data, "subjects", []) or [])
    subject_name = subject.name if subject is not None else _extract_subject_name(prompt)
    is_lab = _extract_is_lab(prompt)

    if operation == "delete":
        if subject is None and not subject_name:
            return AssistantIntent(
                assistant_text="Δεν κατάλαβα ποιο μάθημα θέλεις να διαγράψω.",
                actions=[],
                needs_clarification=True,
                clarification_question="Ποιο μάθημα θέλεις να διαγράψω;",
            )
        payload = SubjectActionPayload(id=getattr(subject, "id", None), name=subject_name)
        return AssistantIntent(
            assistant_text=f"Θα διαγράψω το μάθημα {subject_name or getattr(subject, 'name', '')}.",
            actions=[AssistantAction(action_type=ActionType.DELETE_SUBJECT, subject=payload)],
        )

    if subject is not None:
        payload = SubjectActionPayload(id=subject.id)
        if subject_name and subject_name != subject.name and operation == "update":
            payload.name = subject_name
        if is_lab is not None:
            payload.is_lab = is_lab
        if payload.model_dump(exclude_none=True) == {"id": subject.id} and operation != "create":
            return None
        return AssistantIntent(
            assistant_text=f"Θα ενημερώσω το μάθημα {subject.name}.",
            actions=[AssistantAction(action_type=ActionType.UPDATE_SUBJECT, subject=payload)],
        )

    if matches:
        shortlist = ", ".join(getattr(item, "name", "") for item in matches[:4] if getattr(item, "name", ""))
        return AssistantIntent(
            assistant_text="Βρήκα περισσότερα από ένα μαθήματα που ταιριάζουν.",
            actions=[],
            needs_clarification=True,
            clarification_question=f"Ποιο μάθημα εννοείς; Πιθανά: {shortlist}",
        )

    if not subject_name:
        return AssistantIntent(
            assistant_text="Χρειάζομαι τον τίτλο του μαθήματος.",
            actions=[],
            needs_clarification=True,
            clarification_question="Ποιος είναι ο τίτλος του μαθήματος;",
        )

    payload = SubjectActionPayload(name=subject_name, is_lab=is_lab)
    return AssistantIntent(
        assistant_text=f"Θα καταχωρήσω το μάθημα {subject_name}.",
        actions=[AssistantAction(action_type=ActionType.CREATE_SUBJECT, subject=payload)],
    )


def _build_section_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    normalized = _normalize_text(prompt)
    if not _has_any(normalized, ["τμημ", "section", "μαθητ", "μαθητες", "μαθητές"]):
        return None
    if _contains_query_shape(prompt):
        return None
    if _has_any(normalized, ["γαλλ", "γερμ"]):
        return None

    operation = _detect_operation(prompt)
    raw_section_code = _extract_section_code(prompt)
    if raw_section_code and is_foreign_language_section(str(raw_section_code), str(raw_section_code)):
        return AssistantIntent(
            assistant_text=(
                "Τα legacy split sections τύπου `_FR/_DE` δεν είναι πλέον canonical authoring path. "
                "Χρησιμοποίησε teaching groups ή κάνε πρώτα migration από τα Στοιχεία Σχολείου."
            ),
            actions=[],
            needs_clarification=False,
        )

    section = None
    matches = []
    if state_data is not None:
        section, matches = _resolve_from_prompt(prompt, getattr(state_data, "sections", []) or [])
    section_code = getattr(section, "id", None) or raw_section_code
    student_count = _extract_student_count(prompt)
    grade = getattr(section, "grade", None) or _extract_grade_value(prompt, section_code)
    legacy_target_id = str(getattr(section, "id", None) or section_code or "").strip()
    legacy_target_name = str(getattr(section, "name", None) or section_code or "").strip()

    if legacy_target_id and is_foreign_language_section(legacy_target_id, legacy_target_name):
        return AssistantIntent(
            assistant_text=(
                "Τα legacy split sections τύπου `_FR/_DE` δεν είναι πλέον canonical authoring path. "
                "Χρησιμοποίησε teaching groups ή κάνε πρώτα migration από τα Στοιχεία Σχολείου."
            ),
            actions=[],
            needs_clarification=False,
        )

    if operation == "delete":
        if section is None and not section_code:
            return AssistantIntent(
                assistant_text="Δεν κατάλαβα ποιο τμήμα θέλεις να διαγράψω.",
                actions=[],
                needs_clarification=True,
                clarification_question="Ποιο τμήμα θέλεις να διαγράψω;",
            )
        payload = SectionActionPayload(id=getattr(section, "id", None) or section_code, name=getattr(section, "name", None))
        return AssistantIntent(
            assistant_text=f"Θα διαγράψω το τμήμα {payload.id or payload.name}.",
            actions=[AssistantAction(action_type=ActionType.DELETE_SECTION, section=payload)],
        )

    if section is not None and student_count is not None:
        payload = SectionActionPayload(id=section.id, count=student_count)
        return AssistantIntent(
            assistant_text=f"Θα ενημερώσω τον αριθμό μαθητών του {section.id}.",
            actions=[AssistantAction(action_type=ActionType.UPDATE_SECTION, section=payload)],
        )

    if section is not None and operation == "update" and grade is not None and grade != section.grade:
        payload = SectionActionPayload(id=section.id, grade=grade)
        return AssistantIntent(
            assistant_text=f"Θα ενημερώσω το τμήμα {section.id}.",
            actions=[AssistantAction(action_type=ActionType.UPDATE_SECTION, section=payload)],
        )

    if matches:
        shortlist = ", ".join(getattr(item, "id", "") for item in matches[:4] if getattr(item, "id", ""))
        return AssistantIntent(
            assistant_text="Βρήκα περισσότερα από ένα τμήματα που ταιριάζουν.",
            actions=[],
            needs_clarification=True,
            clarification_question=f"Ποιο τμήμα εννοείς; Πιθανά: {shortlist}",
        )

    if operation == "create" or (section is None and section_code and student_count is not None):
        if not section_code or not grade:
            return AssistantIntent(
                assistant_text="Για νέο τμήμα χρειάζομαι τάξη και όνομα/κωδικό.",
                actions=[],
                needs_clarification=True,
                clarification_question="Ποιο είναι το τμήμα και σε ποια τάξη ανήκει;",
            )
        payload = SectionActionPayload(name=section_code, grade=grade, count=student_count or 0)
        return AssistantIntent(
            assistant_text=f"Θα δημιουργήσω το τμήμα {section_code}.",
            actions=[AssistantAction(action_type=ActionType.CREATE_SECTION, section=payload)],
        )

    return None


def _build_room_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    normalized = _normalize_text(prompt)
    if not _has_any(normalized, ["αιθουσ", "αίθουσ", "room"]):
        return None
    if _contains_query_shape(prompt):
        return None
    if _has_any(normalized, ["δεν ειναι διαθεσι", "δεν είναι διαθέσι", "μη διαθεσι", "μη διαθέσι"]):
        return None

    bulk_intent = _build_bulk_room_intent(prompt, state_data)
    if bulk_intent is not None:
        return bulk_intent

    operation = _detect_operation(prompt) or "update"
    room = None
    matches = []
    if state_data is not None:
        room, matches = _resolve_from_prompt(prompt, getattr(state_data, "rooms", []) or [])

    section = None
    if state_data is not None:
        section, _ = _resolve_from_prompt(prompt, getattr(state_data, "sections", []) or [])
    subjects = _extract_subjects_in_prompt(prompt, state_data)

    room_name = getattr(room, "name", None) or _extract_room_name(prompt)
    room_type = _extract_room_type(prompt)
    capacity = _extract_capacity(prompt)
    is_lab = _extract_is_lab(prompt)
    usage_mode = None
    if section is not None and subjects:
        usage_mode = RoomUsageMode.MIXED
    elif section is not None:
        usage_mode = RoomUsageMode.SECTION_HOME
    elif subjects:
        usage_mode = RoomUsageMode.SUBJECT_SPECIFIC
    elif _has_any(normalized, ["γενικη χρηση", "γενικής χρήσης", "γενικης χρησης"]):
        usage_mode = RoomUsageMode.GENERAL

    if operation == "delete":
        if room is None and not room_name:
            return AssistantIntent(
                assistant_text="Δεν κατάλαβα ποια αίθουσα θέλεις να διαγράψω.",
                actions=[],
                needs_clarification=True,
                clarification_question="Ποια αίθουσα θέλεις να διαγράψω;",
            )
        payload = RoomActionPayload(id=getattr(room, "id", None), name=room_name)
        return AssistantIntent(
            assistant_text=f"Θα διαγράψω την αίθουσα {room_name or getattr(room, 'name', '')}.",
            actions=[AssistantAction(action_type=ActionType.DELETE_ROOM, room=payload)],
        )

    if room is not None:
        payload = RoomActionPayload(id=room.id)
        if room_name and room_name != room.name:
            payload.name = room_name
        if room_type is not None:
            payload.room_type = room_type
        if usage_mode is not None:
            payload.usage_mode = usage_mode
        if section is not None:
            payload.section_id = section.id
        if subjects:
            payload.subject_names = [subject.name for subject in subjects]
        if capacity is not None:
            payload.capacity = capacity
        if is_lab is not None:
            payload.is_lab = is_lab
        if payload.model_dump(exclude_none=True) == {"id": room.id} and operation != "create":
            return None
        return AssistantIntent(
            assistant_text=f"Θα ενημερώσω την αίθουσα {room.name}.",
            actions=[AssistantAction(action_type=ActionType.UPDATE_ROOM, room=payload)],
        )

    if matches:
        shortlist = ", ".join(getattr(item, "name", "") for item in matches[:4] if getattr(item, "name", ""))
        return AssistantIntent(
            assistant_text="Βρήκα περισσότερες από μία αίθουσες που ταιριάζουν.",
            actions=[],
            needs_clarification=True,
            clarification_question=f"Ποια αίθουσα εννοείς; Πιθανές: {shortlist}",
        )

    if operation == "create" or room_name or section is not None or subjects:
        payload = RoomActionPayload(
            name=room_name,
            room_type=room_type,
            usage_mode=usage_mode,
            section_id=getattr(section, "id", None),
            subject_names=[subject.name for subject in subjects] if subjects else None,
            capacity=capacity,
            is_lab=is_lab,
        )
        return AssistantIntent(
            assistant_text="Θα δημιουργήσω/καταχωρήσω την αίθουσα.",
            actions=[AssistantAction(action_type=ActionType.CREATE_ROOM, room=payload)],
        )

    return None


def _build_assignment_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    normalized = _normalize_text(prompt)
    if not _has_any(normalized, ["αναθεσ", "διδασκ", "ωρες στο", "ώρες στο", "ωρες για", "ώρες για"]):
        return None
    if _contains_query_shape(prompt):
        return None
    if state_data is None:
        return None

    teacher, teacher_matches = _resolve_from_prompt(prompt, getattr(state_data, "teachers", []) or [])
    subject, subject_matches = _resolve_from_prompt(prompt, getattr(state_data, "subjects", []) or [])
    section, section_matches = _resolve_from_prompt(prompt, getattr(state_data, "sections", []) or [])
    hours = _extract_hours_value(prompt)
    operation = _detect_operation(prompt) or "create"

    ambiguous = teacher_matches if len(teacher_matches) > 1 else subject_matches if len(subject_matches) > 1 else section_matches if len(section_matches) > 1 else []
    if ambiguous:
        shortlist = ", ".join(getattr(item, "name", getattr(item, "id", "")) for item in ambiguous[:4])
        return AssistantIntent(
            assistant_text="Βρήκα πολλαπλά πιθανά matches στην ανάθεση.",
            actions=[],
            needs_clarification=True,
            clarification_question=f"Μπορείς να γίνεις πιο συγκεκριμένος; Πιθανά matches: {shortlist}",
        )

    if teacher is None or subject is None or section is None or hours is None:
        return None

    payload = TeachingRequirementActionPayload(
        teacher_name=teacher.name,
        subject_name=subject.name,
        section_name=section.id,
        hours_per_week=hours,
    )
    if operation == "delete":
        action_type = ActionType.DELETE_ASSIGNMENT
        assistant_text = "Θα διαγράψω την ανάθεση."
    elif operation == "update":
        action_type = ActionType.UPDATE_ASSIGNMENT
        assistant_text = "Θα ενημερώσω την ανάθεση."
    else:
        action_type = ActionType.CREATE_ASSIGNMENT
        assistant_text = "Θα δημιουργήσω την ανάθεση."
    return AssistantIntent(
        assistant_text=assistant_text,
        actions=[AssistantAction(action_type=action_type, assignment=payload)],
    )


def _build_supported_constraint_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    normalized = _normalize_text(prompt)
    if _contains_query_shape(prompt):
        return None

    target_teacher = None
    target_section = None
    target_room = None
    if state_data is not None:
        target_teacher, _ = _resolve_from_prompt(prompt, getattr(state_data, "teachers", []) or [])
        target_section, _ = _resolve_from_prompt(prompt, getattr(state_data, "sections", []) or [])
        target_room, _ = _resolve_from_prompt(prompt, getattr(state_data, "rooms", []) or [])

    has_unavailable = _has_any(normalized, ["δεν ειναι διαθεσι", "δεν είναι διαθέσι", "μη διαθεσι", "μη διαθέσι", "unavailable"])
    has_day_off = _has_any(normalized, ["ρεπο", "ρεπό", "day off", "mandatory off"])
    has_no_lesson = _has_any(normalized, [
        "να μην εχει", "να μην έχει",
        "δεν θελει", "δεν θέλει",
        "δεν μπορει", "δεν μπορεί",
        "να μην κανει", "να μην κάνει",
        "χωρις μαθημα", "χωρίς μάθημα",
        "να μην διδα",
        "δεν θα ερθει", "δεν θα έρθει",
        "λειπει", "λείπει",
        "απουσιαζ", "απουσιάζ",
    ])
    has_max_period = _has_any(normalized, [
        "σχολαει", "σχολάει", "σχολα ", "τελειωνει", "τελειώνει",
        "φευγει", "φεύγει", "max period", "τελευταια ωρα", "τελευταία ώρα",
    ])
    has_no_gaps = _has_any(normalized, [
        "χωρις κενα", "χωρίς κενά", "χωρις κενο", "χωρίς κενό",
        "κανενα κενο", "κανένα κενό", "no gap", "no gaps",
        "μηδεν κενα", "μηδέν κενά", "δεν θελει κενα", "δεν θέλει κενά",
        "δεν θελει κενο", "δεν θέλει κενό",
    ])
    has_avoid_first = _has_any(normalized, [
        "να μην αρχιζει", "να μην αρχίζει",
        "να μην ερχεται πρωτ", "να μην έρχεται πρώτ",
        "οχι πρωτη ωρα", "όχι πρώτη ώρα",
        "avoid first",
    ])
    has_consecutive = _has_any(normalized, [
        "συνεχομεν", "συνεχόμεν",
        "μαζι τις ωρες", "μαζί τις ώρες",
        "back to back", "consecutive",
        "δυο ωρες μαζι", "δύο ώρες μαζί",
        "2 ωρες μαζι", "2 ώρες μαζί",
    ])
    has_section_day = _has_any(normalized, [
        "τμημα", "τμήμα",
    ]) and _has_any(normalized, [
        "συγκεκριμεν", "συγκεκριμέν",
        "μονο τη", "μόνο τη", "μονο την", "μόνο την",
    ])
    has_desired_gaps = _has_any(normalized, [
        "θελει κενο", "θέλει κενό",
        "θελει κενα", "θέλει κενά",
        "κενα τη μερα", "κενά τη μέρα",
        "κενο τη μερα", "κενό τη μέρα",
        "desired gap",
    ])

    has_constraint_context = (
        has_unavailable or has_day_off or has_no_lesson or has_max_period
        or has_no_gaps or has_avoid_first or has_consecutive or has_section_day
        or has_desired_gaps
        or _has_any(normalized, ["περιορισμ", "constraint"])
    )
    if not has_constraint_context:
        return None

    # TEACHER_NO_GAPS: "χωρίς κενά" or "δεν θέλει κενά" has precedence over has_no_lesson
    if has_no_gaps and target_teacher is not None:
        payload = ConstraintActionPayload(
            teacher_name=target_teacher.name,
            constraint_type=ConstraintType.TEACHER_NO_GAPS,
            is_hard=True,
        )
        return AssistantIntent(
            assistant_text=f"Θα προσθέσω περιορισμό: ο/η {target_teacher.name} να μην έχει κενά.",
            actions=[AssistantAction(action_type=ActionType.CREATE_CONSTRAINT, constraint=payload)],
        )

    day = _extract_day(prompt)
    periods = _extract_periods(prompt)
    period = periods[0] if len(periods) == 1 else None
    periods_value = periods if len(periods) > 1 else None

    if (has_day_off or has_no_lesson) and target_teacher is not None:
        day = _extract_day(prompt)
        periods = _extract_periods(prompt)
        period = periods[0] if len(periods) == 1 else None
        periods_value = periods if len(periods) > 1 else None
        # If no specific day or period, it means full unavailability
        constraint_type = ConstraintType.MANDATORY_OFF if has_day_off else ConstraintType.UNAVAILABLE
        payload = ConstraintActionPayload(
            teacher_name=target_teacher.name,
            constraint_type=constraint_type,
            day=day,
            period=period,
            periods=periods_value,
        )
        return AssistantIntent(
            assistant_text=f"Θα προσθέσω περιορισμό μη-διαθεσιμότητας για τον/την {target_teacher.name}.",
            actions=[AssistantAction(action_type=ActionType.CREATE_CONSTRAINT, constraint=payload)],
        )

    day = _extract_day(prompt)
    periods = _extract_periods(prompt)
    period = periods[0] if len(periods) == 1 else None
    periods_value = periods if len(periods) > 1 else None

    if has_unavailable and target_teacher is not None:
        payload = ConstraintActionPayload(
            teacher_name=target_teacher.name,
            constraint_type=ConstraintType.UNAVAILABLE,
            day=day,
            period=period,
            periods=periods_value,
        )
        return AssistantIntent(
            assistant_text=f"Θα προσθέσω unavailable περιορισμό για τον/την {target_teacher.name}.",
            actions=[AssistantAction(action_type=ActionType.CREATE_CONSTRAINT, constraint=payload)],
        )

    if has_unavailable and target_section is not None:
        payload = ConstraintActionPayload(
            section_id=target_section.id,
            constraint_type=ConstraintType.SECTION_UNAVAILABLE,
            day=day,
            period=period,
            periods=periods_value,
        )
        return AssistantIntent(
            assistant_text=f"Θα προσθέσω unavailable περιορισμό για το τμήμα {target_section.id}.",
            actions=[AssistantAction(action_type=ActionType.CREATE_CONSTRAINT, constraint=payload)],
        )

    if has_unavailable and target_room is not None:
        payload = ConstraintActionPayload(
            room_id=target_room.id,
            constraint_type=ConstraintType.ROOM_UNAVAILABLE,
            day=day,
            period=period,
            periods=periods_value,
        )
        return AssistantIntent(
            assistant_text=f"Θα προσθέσω unavailable περιορισμό για την αίθουσα {target_room.id}.",
            actions=[AssistantAction(action_type=ActionType.CREATE_CONSTRAINT, constraint=payload)],
        )
    # ── TEACHER_MAX_PERIOD: "να σχολάει/τελειώνει την Χη ώρα" ──
    if has_max_period and target_teacher is not None:
        max_p = period or (periods[0] if periods else None)
        if max_p:
            payload = ConstraintActionPayload(
                teacher_name=target_teacher.name,
                constraint_type=ConstraintType.TEACHER_MAX_PERIOD,
                period=max_p,
                is_hard=False,
                weight=20,
            )
            return AssistantIntent(
                assistant_text=f"Θα προσθέσω περιορισμό: ο/η {target_teacher.name} να σχολάει μέχρι την {max_p}η ώρα.",
                actions=[AssistantAction(action_type=ActionType.CREATE_CONSTRAINT, constraint=payload)],
            )

    # ── TEACHER_NO_GAPS: moved up to prevent overlapping with unavailable / no_lesson ──

    # ── TEACHER_AVOID_FIRST_PERIOD: "να μην αρχίζει πρώτη ώρα" ──
    if has_avoid_first and target_teacher is not None:
        payload = ConstraintActionPayload(
            teacher_name=target_teacher.name,
            constraint_type=ConstraintType.TEACHER_AVOID_FIRST_PERIOD,
            is_hard=False,
            weight=15,
        )
        return AssistantIntent(
            assistant_text=f"Θα προσθέσω περιορισμό: ο/η {target_teacher.name} να αποφεύγει την 1η ώρα.",
            actions=[AssistantAction(action_type=ActionType.CREATE_CONSTRAINT, constraint=payload)],
        )

    # ── TEACHER_CONSECUTIVE_SUBJECT: "τα Νέα Ελληνικά συνεχόμενα" ──
    if has_consecutive and target_teacher is not None:
        subjects = _extract_subjects_in_prompt(prompt, state_data)
        if subjects:
            payload = ConstraintActionPayload(
                teacher_name=target_teacher.name,
                constraint_type=ConstraintType.TEACHER_CONSECUTIVE_SUBJECT,
                subject_id=subjects[0].id,
                is_hard=False,
                weight=15,
            )
            return AssistantIntent(
                assistant_text=f"Θα προσθέσω περιορισμό: ο/η {target_teacher.name} να έχει συνεχόμενες ώρες {subjects[0].name}.",
                actions=[AssistantAction(action_type=ActionType.CREATE_CONSTRAINT, constraint=payload)],
            )

    # ── TEACHER_SECTION_DAY: "τμήμα Χ συγκεκριμένη μέρα" ──
    if has_section_day and target_teacher is not None and target_section is not None and day:
        payload = ConstraintActionPayload(
            teacher_name=target_teacher.name,
            section_id=target_section.id,
            constraint_type=ConstraintType.TEACHER_SECTION_DAY,
            day=day,
            is_hard=False,
            weight=15,
        )
        return AssistantIntent(
            assistant_text=f"Θα προσθέσω περιορισμό: ο/η {target_teacher.name} να έχει το {target_section.id} μόνο τη {day.value}.",
            actions=[AssistantAction(action_type=ActionType.CREATE_CONSTRAINT, constraint=payload)],
        )

    # ── TEACHER_DESIRED_GAPS: "θέλει 1 κενό τη μέρα" ──
    if has_desired_gaps and target_teacher is not None:
        import re as _re
        gap_num_match = _re.search(r'(\d+)\s*κεν', normalized)
        desired = int(gap_num_match.group(1)) if gap_num_match else 1
        payload = ConstraintActionPayload(
            teacher_name=target_teacher.name,
            constraint_type=ConstraintType.TEACHER_DESIRED_GAPS,
            desired_gaps=desired,
            is_hard=False,
            weight=10,
        )
        return AssistantIntent(
            assistant_text=f"Θα προσθέσω περιορισμό: ο/η {target_teacher.name} θέλει {desired} κενά τη μέρα.",
            actions=[AssistantAction(action_type=ActionType.CREATE_CONSTRAINT, constraint=payload)],
        )

    if has_constraint_context:
        return AssistantIntent(
            assistant_text=(
                "Αυτός ο περιορισμός δεν υποστηρίζεται ή δεν αναγνωρίζεται πλήρως ακόμη. "
                "Χρησιμοποίησε πλήρες ονοματεπώνυμο καθηγητή ή ID, "
                "και αν πρόκειται για ώρα, βάλε αριθμό (π.χ. 'σχολάει 6η ώρα')."
            ),
            actions=[],
            needs_clarification=True,
            clarification_question="Μπορείς να ξαναδιατυπώσεις τον περιορισμό πιο συγκεκριμένα;",
        )
    return None


def _extract_rule_boolean(prompt: str) -> Optional[bool]:
    normalized = _normalize_text(prompt)
    if _has_any(normalized, ["απενεργοποι", "κλεισε", "κλείσε", "disable", "off", "false"]):
        return False
    if _has_any(normalized, ["ενεργοποι", "ανοιξε", "άνοιξε", "enable", "on", "true", "βελτιστοποι", "optimize"]):
        return True
    return None


def _build_solver_rules_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    normalized = _normalize_text(prompt)
    if not _has_any(
        normalized,
        [
            "solver",
            "conflict",
            "συνεχομ",
            "continuous",
            "κενα καθηγητ",
            "κενά καθηγητ",
            "κενα τμημ",
            "κενά τμημ",
            "load balance",
            "ισορροπ",
            "εργαστ",
            "lab compatibility",
        ],
    ):
        return None
    if _contains_query_shape(prompt):
        return None

    enabled = _extract_rule_boolean(prompt)
    hours = _extract_hours_value(prompt)
    payload = SolverRulesActionPayload()

    if _has_any(normalized, ["teacher conflict", "καθηγητ", "teacher overlaps"]):
        if enabled is not None:
            payload.enforce_teacher_conflicts = enabled
    if _has_any(normalized, ["section conflict", "τμημ", "section overlaps"]):
        if enabled is not None:
            payload.enforce_section_conflicts = enabled
    if _has_any(normalized, ["room conflict", "αιθουσ", "room overlaps"]):
        if enabled is not None:
            payload.enforce_room_conflicts = enabled
    if _has_any(normalized, ["assignment coverage", "πληρη καλυψη", "πλήρη κάλυψη", "coverage"]):
        if enabled is not None:
            payload.enforce_assignment_coverage = enabled
    if _has_any(normalized, ["lab compatibility", "εργαστ", "εργαστηριακ"]):
        if enabled is not None:
            payload.enforce_lab_compatibility = enabled
    if _has_any(normalized, ["συνεχομ", "continuous"]):
        payload.enforce_max_continuous = True if enabled is None else enabled
        if hours is not None:
            payload.max_continuous_hours = hours
    if _has_any(normalized, ["κενα καθηγητ", "κενά καθηγητ", "teacher gaps"]):
        if enabled is not None:
            payload.optimize_teacher_gaps = enabled
    if _has_any(normalized, ["κενα τμημ", "κενά τμημ", "section gaps"]):
        if enabled is not None:
            payload.optimize_section_gaps = enabled
    if _has_any(normalized, ["ισορροπ", "load balance"]):
        if enabled is not None:
            payload.optimize_daily_load_balance = enabled

    if not payload.model_dump(exclude_none=True):
        return None
    return AssistantIntent(
        assistant_text="Θα ενημερώσω τους κανόνες επίλυσης.",
        actions=[AssistantAction(action_type=ActionType.UPDATE_SOLVER_RULES, solver_rules=payload)],
    )


def _build_generate_schedule_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    normalized = _normalize_text(prompt)
    if not _has_any(normalized, ["δημιουργησε προγραμμα", "φτιαξε προγραμμα", "generate schedule", "λυσε το προγραμμα", "solve schedule", "τρεξε solver", "τρέξε solver"]):
        return None
    return AssistantIntent(
        assistant_text="Θα τρέξω τη δημιουργία εβδομαδιαίου προγράμματος.",
        actions=[AssistantAction(action_type=ActionType.GENERATE_SCHEDULE)],
    )


def _single_deterministic_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    builders = [
        _build_school_config_intent,
        _build_generate_schedule_intent,
        _build_solver_rules_intent,
        _build_supported_constraint_intent,
        _build_assignment_intent,
        _build_room_intent,
        _build_teacher_intent,
        _build_section_intent,
        _build_subject_intent,
    ]
    for builder in builders:
        intent = builder(prompt, state_data)
        if intent is not None:
            return intent
    return None


def _split_compound_prompt(prompt: str) -> list[str]:
    shorthand_fragments = [
        _strip_clause_prefix(fragment)
        for fragment in re.split(r"[\n,;]+", prompt or "")
        if _strip_clause_prefix(fragment)
    ]
    if len(shorthand_fragments) >= 2 and all(_extract_single_section_room_pair(fragment) for fragment in shorthand_fragments):
        return shorthand_fragments

    segments = [
        _strip_clause_prefix(fragment)
        for fragment in re.split(r"[\n;]+", prompt or "")
        if _strip_clause_prefix(fragment)
    ]
    if len(segments) <= 1:
        segments = [_strip_clause_prefix(prompt)]

    verb_pattern = (
        r"(?:να\s+)?(?:προσθεσ|πρόσθεσ|δημιουργ|φτιαξ|φτιάξ|ενημερω|ενημέρω|"
        r"αλλαξ|άλλαξ|διορθω|διόρθω|ορισε|όρισε|βαλε|βάλε|καταχωρ|καταχώρ|"
        r"σβησ|σβήσ|διαγραψ|διαγράψ|αφαιρεσ|αφαίρεσ|τρεξε|τρέξε|εκτελεσ|εκτέλεσ)"
    )
    connector_pattern = re.compile(
        rf"\s+(?:και\s+μετα|και\s+μετά|μετα|μετά|επειτα|έπειτα|στη\s+συνεχεια|στη\s+συνέχεια|κατοπιν|κατόπιν)\s+|"
        rf",\s*(?=(?:και\s+)?{verb_pattern}\b)|"
        rf"\s+και\s+(?={verb_pattern}\b)",
        flags=re.IGNORECASE,
    )

    clauses: list[str] = []
    for segment in segments:
        parts = [part.strip(" ,.;:") for part in connector_pattern.split(segment) if part.strip(" ,.;:")]
        clauses.extend(parts if parts else [segment])
    return [clause for clause in clauses if clause]


def _build_compound_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    clauses = _split_compound_prompt(prompt)
    if len(clauses) < 2:
        return None

    working_state = state_data.model_copy(deep=True) if state_data is not None else None
    combined_actions: list[AssistantAction] = []

    for index, clause in enumerate(clauses, start=1):
        normalized_clause = _rewrite_shorthand_clause(clause)
        intent = _single_deterministic_intent(normalized_clause, working_state)
        if intent is None:
            return None
        if intent.needs_clarification:
            clarification = intent.clarification_question or "Χρειάζομαι διευκρίνιση για να συνεχίσω."
            return AssistantIntent(
                assistant_text=f"Σταμάτησα στο βήμα {index} γιατί χρειάζομαι διευκρίνιση.",
                actions=[],
                needs_clarification=True,
                clarification_question=f"Βήμα {index}: {clarification}",
            )
        if not intent.actions:
            return None

        combined_actions.extend(intent.actions)

        if working_state is not None:
            working_state, preview_result = execute_assistant_intent(working_state, intent)
            if preview_result.needs_clarification:
                clarification = preview_result.clarification_question or "Χρειάζομαι διευκρίνιση για να συνεχίσω."
                return AssistantIntent(
                    assistant_text=f"Σταμάτησα στο βήμα {index} γιατί χρειάζομαι διευκρίνιση.",
                    actions=[],
                    needs_clarification=True,
                    clarification_question=f"Βήμα {index}: {clarification}",
                )
            if preview_result.errors:
                return None

    if not combined_actions:
        return None

    return AssistantIntent(
        assistant_text=f"Ετοίμασα {len(combined_actions)} ενέργειες και θα τις εκτελέσω με τη σειρά που τις έδωσες.",
        actions=combined_actions,
    )


def build_deterministic_intent(prompt: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    from src.services.assistant_deterministic_workload import workload_intent, requires_external_planner
    external_workload = workload_intent(prompt, state_data)
    if external_workload is not None:
        return external_workload
    if requires_external_planner(prompt):
        return None
    from src.services.assistant_school_edits import build_school_edit_intent
    school_edit = build_school_edit_intent(prompt, state_data)
    if school_edit is not None:
        return school_edit
    bulk_room_intent = _build_bulk_room_intent(prompt, state_data)
    if bulk_room_intent is not None:
        return bulk_room_intent

    compound_intent = _build_compound_intent(prompt, state_data)
    if compound_intent is not None:
        return compound_intent
    intent = _single_deterministic_intent(prompt, state_data)
    if intent is not None:
        return intent
    rewritten_prompt = _rewrite_shorthand_clause(prompt)
    if rewritten_prompt != _strip_clause_prefix(prompt):
        return _single_deterministic_intent(rewritten_prompt, state_data)
    return None
