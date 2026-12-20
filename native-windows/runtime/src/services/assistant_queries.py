from __future__ import annotations

import re
import unicodedata
from typing import Optional

from src.services.entity_resolution import normalize_match_text, resolve_entity_from_items, text_variants
from src.services.section_setup_service import find_related_teaching_groups
from src.teaching_group_logic import is_teaching_group_section, member_section_ids_for_section
from src.utils import is_foreign_language_section


def normalize_query_text(text: str) -> str:
    raw = (text or "").strip().lower()
    decomposed = unicodedata.normalize("NFD", raw)
    no_diacritics = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", no_diacritics)


def _bulleted_preview(items: list[str], max_items: int = 8) -> str:
    shown = items[:max_items]
    lines = [f"- {item}" for item in shown]
    remaining = len(items) - len(shown)
    if remaining > 0:
        lines.append(f"- ... και {remaining} ακόμη.")
    return "\n".join(lines)


def looks_like_validation_query(text: str) -> bool:
    normalized = normalize_query_text(text)
    return any(
        token in normalized
        for token in [
            "τι λειπ",
            "τι λείπ",
            "λειπει",
            "λείπει",
            "ελλειψ",
            "έλλειψ",
            "ελεγξ",
            "έλεγξ",
            "check",
            "audit",
            "validate",
            "validation",
            "ειναι σωστα",
            "είναι σωστά",
            "εχει μπει",
            "έχει μπει",
            "complet",
            "missing",
        ]
    )


def looks_like_data_query(text: str) -> bool:
    if looks_like_validation_query(text):
        return True
    normalized = normalize_query_text(text)
    has_explicit_entity = any(
        token in normalized
        for token in [
            "τμημ",
            "section",
            "καθηγητ",
            "teacher",
            "μαθημα",
            "subject",
            "αιθουσ",
            "room",
            "αναθεσ",
            "assignment",
            "περιορισμ",
            "constraint",
            "ομαδ",
            "group",
            "ωραριο",
            "ωρες",
            "ώρες",
            "υπολοιπ",
            "υπόλοιπ",
            "στοιχεια σχολειου",
            "στοιχεία σχολείου",
        ]
    )
    has_query_shape = any(
        token in normalized
        for token in [
            "ποσα",
            "ποσοι",
            "ποσες",
            "ποια",
            "ποιοι",
            "ποιες",
            "τι ",
            "list",
            "show",
            "δειξε",
            "δωσε",
            "εχει",
            "έχει",
            "ωρες",
            "ώρες",
            "υπολοιπο",
            "υπόλοιπο",
            "ποιο",
            "ποιο",
            "ποιος",
            "ποια",
        ]
    )
    if not has_query_shape:
        return False
    if has_explicit_entity:
        return True
    return any(
        token in normalized
        for token in [
            "ωραριο",
            "ωράριο",
            "ωρες",
            "ώρες",
            "υπολοιπο",
            "υπόλοιπο",
            "απομεν",
            "απομέν",
            "στοιχει",
            "στοιχεί",
            "μαθητ",
            "μαθητές",
            "ειδικοτ",
            "ειδικότ",
        ]
    )


def _find_entity_by_prompt(prompt: str, items: list[object]):
    normalized_prompt = normalize_match_text(prompt)
    prompt_variants = set(text_variants(prompt))
    prompt_variant_tokens = {
        token
        for variant in prompt_variants
        for token in re.findall(r"[A-Z0-9Α-Ω]+", variant)
        if token
    }
    exact_matches = []
    fuzzy_matches = []
    generic_tokens = {
        "αιθουσα",
        "τμημα",
        "μαθημα",
        "καθηγητης",
        "teacher",
        "subject",
        "section",
        "room",
        "γενικης",
        "γενική",
        "γενικου",
        "παιδειας",
        "παιδείας",
        "παιδεια",
        "γλωσσας",
        "γλώσσας",
        "γλωσσες",
        "γλώσσες",
    }
    for item in items:
        item_id = str(getattr(item, "id", "") or "")
        item_name = str(getattr(item, "name", "") or "")
        item_variants = set(text_variants(item_id) + text_variants(item_name))
        if item_id and normalize_match_text(item_id) in normalized_prompt:
            exact_matches.append(item)
            continue
        if item_name and normalize_match_text(item_name) in normalized_prompt:
            exact_matches.append(item)
            continue
        if item_variants and prompt_variants:
            if any(
                item_variant
                and any(item_variant in prompt_variant for prompt_variant in prompt_variants)
                for item_variant in item_variants
            ):
                fuzzy_matches.append(item)
                continue
            if any(item_variant and item_variant in prompt_variant_tokens for item_variant in item_variants):
                fuzzy_matches.append(item)
                continue
        normalized_name = normalize_query_text(item_name)
        name_tokens = [
            token
            for token in re.findall(r"[a-zα-ω0-9]+", normalized_name)
            if len(token) >= 3 and token not in generic_tokens
        ]
        if name_tokens:
            token_variants = {token[:-1] if token.endswith("ς") else token for token in name_tokens}
            normalized_prompt_words = normalize_query_text(prompt)
            if all(token and token in normalized_prompt_words for token in token_variants):
                fuzzy_matches.append(item)
    if len(exact_matches) == 1:
        item = exact_matches[0]
        return item, []
    if len(exact_matches) > 1:
        return None, []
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
        return None, []
    return resolve_entity_from_items(prompt, items)


def _find_teacher_blob(prompt: str, teachers: list[object]):
    return _find_entity_by_prompt(prompt, teachers)


def _find_section_blob(prompt: str, sections: list[object]):
    return _find_entity_by_prompt(prompt, sections)


def _find_subject_blob(prompt: str, subjects: list[object]):
    return _find_entity_by_prompt(prompt, subjects)


def _find_room_blob(prompt: str, rooms: list[object]):
    return _find_entity_by_prompt(prompt, rooms)


def _partition_sections(sections: list[object]) -> tuple[list[object], list[object], list[object]]:
    basic_sections = []
    teaching_groups = []
    legacy_split_sections = []
    for section in list(sections or []):
        section_id = str(getattr(section, "id", "") or "")
        section_name = str(getattr(section, "name", "") or "")
        if is_teaching_group_section(section):
            teaching_groups.append(section)
        elif is_foreign_language_section(section_id, section_name):
            legacy_split_sections.append(section)
        else:
            basic_sections.append(section)
    return basic_sections, teaching_groups, legacy_split_sections


DAY_ALIASES = {
    "Monday": ["δευτερα", "monday", "mon"],
    "Tuesday": ["τριτη", "tuesday", "tue"],
    "Wednesday": ["τεταρτη", "wednesday", "wed"],
    "Thursday": ["πεμπτη", "thursday", "thu"],
    "Friday": ["παρασκευη", "friday", "fri"],
}

DAY_LABELS = {
    "Monday": "Δευτέρα",
    "Tuesday": "Τρίτη",
    "Wednesday": "Τετάρτη",
    "Thursday": "Πέμπτη",
    "Friday": "Παρασκευή",
}

PERIOD_ALIASES = {
    1: ["πρωτη", "1η", "1η", "first"],
    2: ["δευτερη", "2η", "2η", "second"],
    3: ["τριτη", "3η", "3η", "third"],
    4: ["τεταρτη", "4η", "4η", "fourth"],
    5: ["πεμπτη", "5η", "5η", "fifth"],
    6: ["εκτη", "6η", "6η", "sixth"],
    7: ["εβδομη", "7η", "7η", "seventh"],
    8: ["ογδοη", "8η", "8η", "eighth"],
    9: ["ενατη", "9η", "9η", "ninth"],
}


def _extract_query_day(normalized: str) -> Optional[str]:
    for day, aliases in DAY_ALIASES.items():
        for alias in aliases:
            if re.search(rf"\b{re.escape(alias)}\b", normalized):
                return day
    return None


def _extract_query_period(normalized: str) -> Optional[int]:
    numeric_patterns = [
        r"\b(\d{1,2})\s*(?:η|η)?\s*(?:ωρα|ωρες|περιοδος|περιοδο|period|hour)\b",
        r"\b(?:ωρα|περιοδος|περιοδο|period|hour)\s*(\d{1,2})\b",
    ]
    for pattern in numeric_patterns:
        match = re.search(pattern, normalized)
        if match:
            value = int(match.group(1))
            return value if value > 0 else None

    for period, aliases in PERIOD_ALIASES.items():
        for alias in aliases:
            escaped = re.escape(alias)
            if re.search(rf"\b{escaped}\b\s*(?:ωρα|ωρες|περιοδος|περιοδο|period|hour)\b", normalized):
                return period
            if re.search(rf"\b(?:ωρα|περιοδος|περιοδο|period|hour)\s*\b{escaped}\b", normalized):
                return period
    return None


def _looks_like_schedule_slot_query(normalized: str) -> bool:
    has_query_shape = any(
        token in normalized
        for token in [
            "ποιοι",
            "ποιες",
            "ποια",
            "ποιος",
            "τι ",
            "δειξε",
            "δωσε",
            "show",
            "list",
            "who",
            "which",
        ]
    )
    has_schedule_terms = any(
        token in normalized
        for token in [
            "προγραμμα",
            "ωραριο",
            "ωρα",
            "περιοδο",
            "μαθημα",
            "διδασκ",
            "καθηγητ",
            "τμημ",
            "schedule",
            "lesson",
            "class",
            "period",
            "hour",
            "teacher",
            "section",
        ]
    )
    has_slot_reference = _extract_query_day(normalized) is not None or _extract_query_period(normalized) is not None
    return has_query_shape and has_schedule_terms and has_slot_reference


def _entry_day_period(entry: object) -> tuple[str, Optional[int]]:
    slot = getattr(entry, "slot", None)
    raw_day = getattr(slot, "day", "") or getattr(entry, "day", "") or ""
    day = str(getattr(raw_day, "value", raw_day) or "")
    try:
        period = int(getattr(slot, "period", getattr(entry, "period", 0)) or 0)
    except (TypeError, ValueError):
        period = None
    return day, period


def _answer_schedule_slot_query(
    prompt: str,
    data,
    teacher_name_by_id: dict[str, str],
    subject_name_by_id: dict[str, str],
    section_name_by_id: dict[str, str],
    room_name_by_id: dict[str, str],
) -> Optional[str]:
    normalized = normalize_query_text(prompt)
    if not _looks_like_schedule_slot_query(normalized):
        return None

    day = _extract_query_day(normalized)
    period = _extract_query_period(normalized)
    if not day or period is None:
        return "Για να κοιτάξω το αποθηκευμένο πρόγραμμα, χρειάζομαι συγκεκριμένη ημέρα και ώρα."

    scheduled_assignments = list(getattr(getattr(data, "base_schedule", None), "scheduled_assignments", []) or [])
    if not scheduled_assignments:
        return "Δεν υπάρχει ακόμη αποθηκευμένο εβδομαδιαίο πρόγραμμα."

    matching_entries = []
    for scheduled in scheduled_assignments:
        requirement_id = str(getattr(scheduled, "requirement_id", "") or "")
        for entry in list(getattr(scheduled, "entries", []) or []):
            entry_day, entry_period = _entry_day_period(entry)
            if entry_day == day and entry_period == period:
                matching_entries.append((requirement_id, entry))

    slot_label = f"{DAY_LABELS.get(day, day)} {period}η ώρα"
    if not matching_entries:
        return f"Δεν βρήκα αποθηκευμένο μάθημα για {slot_label}."

    asks_free_teachers = (
        any(token in normalized for token in ["κενο", "κενοι", "κενη", "ελευθερ", "διαθεσιμ", "free", "available"])
        and any(token in normalized for token in ["καθηγητ", "teacher"])
    )
    if asks_free_teachers:
        busy_teacher_ids = {
            str(getattr(entry, "teacher_id", "") or "")
            for _, entry in matching_entries
            if str(getattr(entry, "teacher_id", "") or "")
        }
        busy_teacher_ids.update(
            str(getattr(entry, "co_teacher_id", "") or "")
            for _, entry in matching_entries
            if str(getattr(entry, "co_teacher_id", "") or "")
        )
        free_teachers = [
            teacher
            for teacher in list(getattr(data, "teachers", []) or [])
            if str(getattr(teacher, "id", "") or "") not in busy_teacher_ids
        ]
        if not free_teachers:
            return f"Για {slot_label} δεν βρήκα ελεύθερους καθηγητές."
        items = [f"{teacher.name} ({teacher.id})" for teacher in sorted(free_teachers, key=lambda item: str(item.name))]
        return f"Για {slot_label} είναι ελεύθεροι {len(items)} καθηγητές:\n{_bulleted_preview(items, max_items=16)}"

    items = []
    seen = set()
    for requirement_id, entry in sorted(
        matching_entries,
        key=lambda item: (
            section_name_by_id.get(str(getattr(item[1], "section_id", "") or ""), str(getattr(item[1], "section_id", "") or "")),
            teacher_name_by_id.get(str(getattr(item[1], "teacher_id", "") or ""), str(getattr(item[1], "teacher_id", "") or "")),
        ),
    ):
        teacher_id = str(getattr(entry, "teacher_id", "") or "")
        co_teacher_id = str(getattr(entry, "co_teacher_id", "") or "")
        subject_id = str(getattr(entry, "subject_id", "") or "")
        section_id = str(getattr(entry, "section_id", "") or "")
        room_id = str(getattr(entry, "room_id", "") or "")
        teacher_label = teacher_name_by_id.get(teacher_id, teacher_id or "-")
        if co_teacher_id:
            teacher_label += f" + {teacher_name_by_id.get(co_teacher_id, co_teacher_id)}"
        subject_label = subject_name_by_id.get(subject_id, subject_id or "-")
        section_label = section_name_by_id.get(section_id, section_id or "-")
        room_label = room_name_by_id.get(room_id, room_id or "")
        line = f"{teacher_label}: {subject_label} στο {section_label}"
        if room_label:
            line += f", αίθουσα {room_label}"
        key = (teacher_id, co_teacher_id, subject_id, section_id, room_id, requirement_id)
        if key in seen:
            continue
        seen.add(key)
        items.append(line)

    return f"Για {slot_label} βρήκα {len(items)} μάθημα/μαθήματα:\n{_bulleted_preview(items, max_items=20)}"


def answer_data_query(prompt: str, state_manager) -> Optional[str]:
    normalized = normalize_query_text(prompt)
    if ("fet" in normalized and any(k in normalized for k in
            ("συγκρι", "εξηγ", "καλυτερ", "τι να κρατησ", "να προτιμησ", "ποια λυση", "compare", "explain"))):
        from src.services.fet_comparison import explain_latest
        return explain_latest(getattr(state_manager, "file_path", None))
    if not looks_like_data_query(prompt):
        return None

    if looks_like_validation_query(prompt):
        return state_manager.get_validation_summary(
            title="### Έλεγχος πληρότητας και ορθότητας δεδομένων",
            max_items_per_severity=8,
            include_success_message=True,
        )

    data = state_manager.data
    wants_count = any(token in normalized for token in ["ποσα", "ποσοι", "ποσες", "count", "how many", "πληθος"])
    wants_list = any(token in normalized for token in ["ποια", "ποιοι", "ποιες", "τι ", "list", "show", "δειξε", "δωσε"])
    if not wants_count and not wants_list:
        wants_count = True

    requirements = list(getattr(data, "teaching_requirements", None) or getattr(data, "assignments", []) or [])
    teacher_name_by_id = {teacher.id: teacher.name for teacher in data.teachers}
    subject_name_by_id = {subject.id: subject.name for subject in data.subjects}
    section_name_by_id = {section.id: section.name for section in data.sections}
    room_name_by_id = {room.id: room.name for room in data.rooms}

    schedule_reply = _answer_schedule_slot_query(
        prompt,
        data,
        teacher_name_by_id,
        subject_name_by_id,
        section_name_by_id,
        room_name_by_id,
    )
    if schedule_reply is not None:
        return schedule_reply

    teacher_match, teacher_matches = _find_teacher_blob(prompt, data.teachers)
    section_match, section_matches = _find_section_blob(prompt, data.sections)
    subject_match, subject_matches = _find_subject_blob(prompt, data.subjects)
    room_match, room_matches = _find_room_blob(prompt, data.rooms)
    basic_sections, teaching_groups, legacy_split_sections = _partition_sections(data.sections)

    asks_section_groups = (
        (any(token in normalized for token in ["ομαδ", "group", "split"]) or "teaching" in normalized)
        and (any(token in normalized for token in ["τμημ", "section"]) or section_match is not None or bool(section_matches))
    )
    if asks_section_groups:
        section, matches = section_match, section_matches
        if section is None:
            if matches:
                candidates = [f"{match.entity_id} ({match.entity_name})" for match in matches[:5]]
                return "Βρήκα πολλά τμήματα:\n" + _bulleted_preview(candidates)
            return "Δεν κατάλαβα για ποιο βασικό τμήμα ρωτάς."
        if is_teaching_group_section(section):
            return (
                f"Το {section.id} είναι ήδη teaching group. "
                f"Μέλη: {', '.join(member_section_ids_for_section(section)) or '-'}."
            )
        related_groups = find_related_teaching_groups(section.id, None, data.sections)
        if not related_groups:
            legacy_related = [
                candidate
                for candidate in legacy_split_sections
                if str(getattr(candidate, "id", "") or "").startswith(f"{section.id}_")
            ]
            if legacy_related:
                items = [f"{candidate.id} ({candidate.name})" for candidate in legacy_related]
                return f"Το {section.id} δεν έχει teaching groups αλλά έχει legacy split sections:\n{_bulleted_preview(items)}"
            return f"Το {section.id} δεν έχει teaching groups."
        items = []
        for group in sorted(related_groups, key=lambda item: str(getattr(item, "name", "") or getattr(item, "id", ""))):
            subject_ids = list(getattr(group, "group_subject_ids", []) or [])
            subject_labels = ", ".join(subject_name_by_id.get(subject_id, subject_id) for subject_id in subject_ids) if subject_ids else "όλα τα μαθήματα"
            items.append(f"{group.id} ({group.name}) - μαθήματα: {subject_labels}")
        return f"Το {section.id} έχει τα εξής teaching groups:\n{_bulleted_preview(items, max_items=12)}"

    asks_teacher_hours = (
        any(token in normalized for token in ["ωραριο", "ωράριο", "ωρες", "ώρες", "υπολοιπο", "υπόλοιπο", "απομεν", "απομέν"])
        and (any(token in normalized for token in ["καθηγητ", "teacher"]) or teacher_match is not None or bool(teacher_matches))
    )
    asks_teacher_details = (any(token in normalized for token in ["καθηγητ", "teacher"]) or teacher_match is not None or bool(teacher_matches)) and any(
        token in normalized
        for token in ["ειδικοτ", "ειδικότ", "στοιχει", "στοιχεί", "ποιος", "ποια στοιχεια", "ποια στοιχεία"]
    )
    if asks_teacher_hours:
        teacher, matches = teacher_match, teacher_matches
        if teacher is None:
            if matches:
                candidates = [f"{match.entity_id} ({match.entity_name})" for match in matches[:5]]
                return "Βρήκα πολλούς καθηγητές:\n" + _bulleted_preview(candidates)
            return "Δεν κατάλαβα για ποιον καθηγητή ρωτάς."
        assigned_hours = sum(
            int(requirement.hours_per_week or 0)
            for requirement in requirements
            if requirement.teacher_id == teacher.id or getattr(requirement, "co_teacher_id", None) == teacher.id
        )
        schedule_exists = any(len(scheduled.entries) > 0 for scheduled in data.base_schedule.scheduled_assignments)
        scheduled_hours = 0
        if schedule_exists:
            for scheduled in data.base_schedule.scheduled_assignments:
                for entry in scheduled.entries:
                    if entry.teacher_id == teacher.id or entry.co_teacher_id == teacher.id:
                        scheduled_hours += 1
        lines = [
            f"Ο/Η {teacher.name} ({teacher.id}) έχει μέγιστο ωράριο {teacher.max_weekly_hours} ώρες.",
            f"Ανατεθειμένες ώρες: {assigned_hours}. Υπόλοιπο βάσει αναθέσεων: {teacher.max_weekly_hours - assigned_hours}.",
        ]
        if schedule_exists:
            lines.append(
                f"Προγραμματισμένες ώρες στο αποθηκευμένο πρόγραμμα: {scheduled_hours}. "
                f"Υπόλοιπο βάσει saved schedule: {teacher.max_weekly_hours - scheduled_hours}."
            )
        else:
            lines.append("Δεν υπάρχει ακόμη αποθηκευμένο εβδομαδιαίο πρόγραμμα για να υπολογίσω scheduled υπόλοιπο.")
        return "\n".join(lines)

    if asks_teacher_details:
        teacher, matches = teacher_match, teacher_matches
        if teacher is None:
            if matches:
                candidates = [f"{match.entity_id} ({match.entity_name})" for match in matches[:5]]
                return "Βρήκα πολλούς καθηγητές:\n" + _bulleted_preview(candidates)
            return "Δεν κατάλαβα για ποιον καθηγητή ρωτάς."
        assigned_hours = sum(
            int(requirement.hours_per_week or 0)
            for requirement in requirements
            if requirement.teacher_id == teacher.id or getattr(requirement, "co_teacher_id", None) == teacher.id
        )
        return (
            f"Ο/Η {teacher.name} έχει αναγνωριστικό {teacher.id}, "
            f"ειδικότητα {teacher.specialty or 'χωρίς καταχωρημένη ειδικότητα'} και "
            f"μέγιστο εβδομαδιαίο ωράριο {teacher.max_weekly_hours} ώρες. "
            f"Στις τρέχουσες αναθέσεις του/της αντιστοιχούν {assigned_hours} ώρες."
        )

    asks_section_subjects = (
        any(token in normalized for token in ["μαθημα", "μαθήμα", "subjects", "subject"])
        and (any(token in normalized for token in ["τμημ", "section"]) or section_match is not None or bool(section_matches))
    )
    asks_section_details = (any(token in normalized for token in ["τμημ", "section"]) or section_match is not None or bool(section_matches)) and any(
        token in normalized for token in ["μαθητ", "μαθητές", "ταξη", "τάξη", "στοιχει", "στοιχεί"]
    )
    if asks_section_subjects:
        section, matches = section_match, section_matches
        if section is None:
            if matches:
                candidates = [f"{match.entity_id} ({match.entity_name})" for match in matches[:5]]
                return "Βρήκα πολλά τμήματα:\n" + _bulleted_preview(candidates)
            return "Δεν κατάλαβα για ποιο τμήμα ρωτάς."
        relevant = [requirement for requirement in requirements if requirement.section_id == section.id]
        if not relevant:
            return f"Το τμήμα {section.id} δεν έχει ακόμη αναθέσεις μαθημάτων."
        items = []
        for requirement in sorted(relevant, key=lambda item: (subject_name_by_id.get(item.subject_id, item.subject_id), item.id)):
            subject_name = subject_name_by_id.get(requirement.subject_id, requirement.subject_id)
            teacher_name = teacher_name_by_id.get(requirement.teacher_id, requirement.teacher_id)
            items.append(f"{subject_name}: {requirement.hours_per_week} ώρες/εβδ. με {teacher_name}")
        return f"Το τμήμα {section.id} έχει τις εξής αναθέσεις:\n{_bulleted_preview(items, max_items=12)}"

    if asks_section_details:
        section, matches = section_match, section_matches
        if section is None:
            if matches:
                candidates = [f"{match.entity_id} ({match.entity_name})" for match in matches[:5]]
                return "Βρήκα πολλά τμήματα:\n" + _bulleted_preview(candidates)
            return "Δεν κατάλαβα για ποιο τμήμα ρωτάς."
        bound_rooms = [room.name for room in data.rooms if room.assigned_section_id == section.id]
        room_label = ", ".join(bound_rooms) if bound_rooms else "χωρίς σταθερή αίθουσα"
        if is_teaching_group_section(section):
            subject_labels = ", ".join(
                subject_name_by_id.get(subject_id, subject_id)
                for subject_id in list(getattr(section, "group_subject_ids", []) or [])
            ) or "όλα τα μαθήματα"
            return (
                f"Η teaching group {section.id} ({section.name}) ανήκει στην τάξη {section.grade}, "
                f"έχει {section.count} μαθητές και μέλη {', '.join(member_section_ids_for_section(section)) or '-'}. "
                f"Μαθήματα: {subject_labels}. Σταθερή αίθουσα: {room_label}."
            )
        related_groups = find_related_teaching_groups(section.id, None, data.sections)
        related_group_label = ", ".join(f"{group.id}" for group in related_groups) if related_groups else "κανένα"
        legacy_related = [
            candidate.id
            for candidate in legacy_split_sections
            if str(getattr(candidate, "id", "") or "").startswith(f"{section.id}_")
        ]
        legacy_label = ", ".join(legacy_related) if legacy_related else "κανένα"
        return (
            f"Το τμήμα {section.id} ({section.name}) ανήκει στην τάξη {section.grade} "
            f"και έχει {section.count} μαθητές. Σταθερή αίθουσα: {room_label}. "
            f"Teaching groups: {related_group_label}. Legacy splits: {legacy_label}."
        )

    asks_subject_details = (any(token in normalized for token in ["μαθημα", "μάθημα", "subject"]) or subject_match is not None or bool(subject_matches)) and any(
        token in normalized for token in ["εργαστ", "εργαστήριο", "στοιχει", "στοιχεί", "ποιο ειναι", "ποιο είναι"]
    )
    if asks_subject_details:
        subject, matches = subject_match, subject_matches
        if subject is None:
            if matches:
                candidates = [f"{match.entity_id} ({match.entity_name})" for match in matches[:5]]
                return "Βρήκα πολλά μαθήματα:\n" + _bulleted_preview(candidates)
            return "Δεν κατάλαβα για ποιο μάθημα ρωτάς."
        section_ids = sorted({requirement.section_id for requirement in requirements if requirement.subject_id == subject.id})
        section_labels = ", ".join(section_ids) if section_ids else "κανένα τμήμα ακόμα"
        return (
            f"Το μάθημα {subject.name} έχει κωδικό {subject.id} "
            f"και είναι {'εργαστηριακό' if subject.is_lab else 'θεωρητικό/γενικό'}. "
            f"Υπάρχει αυτή τη στιγμή σε: {section_labels}."
        )

    asks_room_details = any(token in normalized for token in ["αιθουσ", "room"]) or room_match is not None or bool(room_matches)
    if asks_room_details and any(token in normalized for token in ["τι ", "ποια", "ποιο", "ποιες", "υποστηρ", "section", "τμημ"]):
        room = room_match
        if room is not None:
            section_label = room.assigned_section_id or "χωρίς σταθερό τμήμα"
            subjects = [subject_name_by_id.get(subject_id, subject_id) for subject_id in room.supported_subject_ids]
            subjects_label = ", ".join(subjects) if subjects else "όλα/χωρίς ειδικό περιορισμό"
            return (
                f"Η αίθουσα {room.id} ({room.name}) είναι τύπου {room.room_type.value}, "
                f"χρήση {room.usage_mode.value}, τμήμα {section_label}, "
                f"μαθήματα {subjects_label}."
            )
        section = section_match
        if section is not None:
            rooms = [room for room in data.rooms if room.assigned_section_id == section.id]
            if not rooms:
                return f"Δεν υπάρχει σταθερά δεμένη αίθουσα για το τμήμα {section.id}."
            items = [f"{room.id} ({room.name})" for room in rooms]
            return f"Οι αίθουσες που είναι δεμένες με το τμήμα {section.id} είναι:\n{_bulleted_preview(items)}"
        matches = room_matches or section_matches
        if matches:
            candidates = [f"{match.entity_id} ({match.entity_name})" for match in matches[:5]]
            return "Βρήκα πολλά πιθανά matches:\n" + _bulleted_preview(candidates)

    asks_constraints = any(token in normalized for token in ["περιορισμ", "constraint"])
    if asks_constraints:
        teacher, section, room = teacher_match, section_match, room_match
        relevant_constraints = []
        if teacher is not None:
            relevant_constraints = [
                constraint for constraint in data.constraints if getattr(constraint, "teacher_id", None) == teacher.id
            ]
        elif section is not None:
            relevant_constraints = [
                constraint for constraint in data.constraints if getattr(constraint, "section_id", None) == section.id
            ]
        elif room is not None:
            relevant_constraints = [
                constraint for constraint in data.constraints if getattr(constraint, "room_id", None) == room.id
            ]
        else:
            relevant_constraints = list(data.constraints)
            ambiguous = teacher_matches or section_matches or room_matches
            if ambiguous:
                candidates = [f"{match.entity_id} ({match.entity_name})" for match in ambiguous[:5]]
                return "Βρήκα πολλά πιθανά matches για περιορισμούς:\n" + _bulleted_preview(candidates)
        if not relevant_constraints:
            return "Δεν βρήκα περιορισμούς που να ταιριάζουν στο ερώτημα."
        items = []
        for constraint in relevant_constraints:
            target = getattr(constraint, "teacher_id", None) or getattr(constraint, "section_id", None) or getattr(constraint, "room_id", None) or "GLOBAL"
            item = f"{target}: {constraint.constraint_type.value}"
            if getattr(constraint, "day", None):
                item += f", {constraint.day.value}"
            if getattr(constraint, "period", None):
                item += f", ώρα {constraint.period}"
            if getattr(constraint, "periods", None):
                item += f", ώρες {list(constraint.periods)}"
            items.append(item)
        return f"Βρήκα {len(items)} περιορισμούς:\n{_bulleted_preview(items, max_items=12)}"

    if "τμημ" in normalized or "section" in normalized:
        total_count = len(data.sections)
        if wants_count and not wants_list:
            if not teaching_groups and not legacy_split_sections:
                return f"Υπάρχουν {len(basic_sections)} τμήματα."
            return (
                f"Υπάρχουν {len(basic_sections)} τμήματα. "
                f"Αναλυτικά: {len(basic_sections)} βασικά τμήματα, "
                f"{len(teaching_groups)} teaching groups και "
                f"{len(legacy_split_sections)} legacy split sections."
            )
        if total_count == 0:
            return "Δεν υπάρχουν τμήματα."
        items = []
        if basic_sections:
            items.append("Βασικά τμήματα:")
            items.extend(
                f"{section.id} ({section.name}), μαθητές: {section.count}"
                for section in sorted(basic_sections, key=lambda item: str(item.id))
            )
        if teaching_groups:
            items.append("Teaching groups:")
            items.extend(
                f"{section.id} ({section.name}), μέλη: {', '.join(member_section_ids_for_section(section)) or '-'}"
                for section in sorted(teaching_groups, key=lambda item: str(item.id))
            )
        if legacy_split_sections:
            items.append("Legacy split sections:")
            items.extend(
                f"{section.id} ({section.name}), μαθητές: {section.count}"
                for section in sorted(legacy_split_sections, key=lambda item: str(item.id))
            )
        return (
            "Υπάρχει η εξής δομή τμημάτων:\n"
            + _bulleted_preview(items, max_items=18)
        )

    if "καθηγητ" in normalized or "teacher" in normalized:
        count = len(data.teachers)
        if wants_count and not wants_list:
            return f"Υπάρχουν {count} καθηγητές."
        if count == 0:
            return "Δεν υπάρχουν καθηγητές."
        items = [f"{teacher.id} ({teacher.name}), {teacher.specialty or 'χωρίς ειδικότητα'}" for teacher in sorted(data.teachers, key=lambda item: str(item.id))]
        return f"Υπάρχουν {count} καθηγητές:\n{_bulleted_preview(items, max_items=12)}"

    if "μαθημα" in normalized or "subject" in normalized:
        count = len(data.subjects)
        if wants_count and not wants_list:
            return f"Υπάρχουν {count} μαθήματα."
        if count == 0:
            return "Δεν υπάρχουν μαθήματα."
        items = [f"{subject.id} ({subject.name})" for subject in sorted(data.subjects, key=lambda item: str(item.id))]
        return f"Υπάρχουν {count} μαθήματα:\n{_bulleted_preview(items, max_items=12)}"

    if "αιθουσ" in normalized or "room" in normalized:
        count = len(data.rooms)
        if wants_count and not wants_list:
            return f"Υπάρχουν {count} αίθουσες."
        if count == 0:
            return "Δεν υπάρχουν αίθουσες."
        items = []
        for room in sorted(data.rooms, key=lambda item: str(item.id)):
            section_label = room.assigned_section_id or "-"
            items.append(f"{room.id} ({room.name}), χρήση {room.usage_mode.value}, τμήμα {section_label}")
        return f"Υπάρχουν {count} αίθουσες:\n{_bulleted_preview(items, max_items=12)}"

    if "αναθεσ" in normalized or "assignment" in normalized:
        count = len(requirements)
        if wants_count and not wants_list:
            return f"Υπάρχουν {count} αναθέσεις."
        if count == 0:
            return "Δεν υπάρχουν αναθέσεις."
        items = []
        for requirement in sorted(requirements, key=lambda item: str(item.id)):
            teacher_name = teacher_name_by_id.get(requirement.teacher_id, requirement.teacher_id)
            subject_name = subject_name_by_id.get(requirement.subject_id, requirement.subject_id)
            section_name = section_name_by_id.get(requirement.section_id, requirement.section_id)
            items.append(f"{requirement.id}: {teacher_name} -> {subject_name} ({section_name}), {requirement.hours_per_week} ώρες/εβδ.")
        return f"Υπάρχουν {count} αναθέσεις:\n{_bulleted_preview(items, max_items=12)}"

    if "στοιχεια σχολειου" in normalized or "στοιχεία σχολείου" in normalized or "σχολειο" in normalized:
        return (
            f"Σχολείο: {data.school_name}\n"
            f"Τύπος: {data.school_type.value}\n"
            f"Ημέρες: {', '.join(day.value for day in data.schedule_frame.days)}\n"
            f"Ώρες ανά ημέρα: {data.schedule_frame.periods_per_day}"
        )

    return None
