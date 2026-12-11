from __future__ import annotations

import re
import unicodedata
from typing import Optional

from src.data_models import (
    ActionType,
    AssistantAction,
    AssistantIntent,
    SectionActionPayload,
)
from src.services.teaching_group_builder import default_parallel_group_id
from src.services.section_setup_service import find_related_teaching_groups
from src.split_language_logic import TWO_LANG_SUBJECT_ID


def _normalize_text(text: str) -> str:
    raw = (text or "").strip().lower()
    decomposed = unicodedata.normalize("NFD", raw)
    no_diacritics = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", no_diacritics)


def _detect_base_section_id(prompt: str) -> Optional[str]:
    normalized = _normalize_text(prompt).upper().replace(" ", "")
    match = re.search(r"([A-ZΑ-Ω])([0-9]{1,2})", normalized)
    if not match:
        return None
    letter = match.group(1)
    digit = match.group(2)
    mapping = {"Α": "A", "A": "A", "Β": "B", "B": "B", "Γ": "Γ", "G": "Γ", "C": "Γ"}
    return f"{mapping.get(letter, letter)}{digit}"


def _extract_language_counts(prompt: str) -> dict[str, int]:
    normalized = _normalize_text(prompt)
    patterns = {
        "FR": r"(\d+)\s*(?:μαθητ(?:ες|ών)?\s*)?(?:στα|σε)?\s*γαλλ",
        "DE": r"(\d+)\s*(?:μαθητ(?:ες|ών)?\s*)?(?:στα|σε)?\s*γερμ",
    }
    counts: dict[str, int] = {}
    for lang, pattern in patterns.items():
        match = re.search(pattern, normalized)
        if match:
            counts[lang] = int(match.group(1))
    return counts


def _language_suffix_from_section(section: object) -> Optional[str]:
    section_id = str(getattr(section, "id", "") or "").upper()
    section_name = _normalize_text(str(getattr(section, "name", "") or ""))
    if section_id.endswith("_FR") or "γαλλ" in section_name:
        return "FR"
    if section_id.endswith("_DE") or "γερμ" in section_name:
        return "DE"
    return None


def build_split_language_sections_intent(prompt: str, state_data) -> Optional[AssistantIntent]:
    normalized = _normalize_text(prompt)
    if "γαλλ" not in normalized and "γερμ" not in normalized:
        return None
    if not any(token in normalized for token in ["μαθητ", "εχουν", "έχουν", "υπαρχ", "βάλε", "βαλε", "ενημερω", "ενημέρω"]):
        return None

    base_section_id = _detect_base_section_id(prompt)
    counts = _extract_language_counts(prompt)
    if not base_section_id or not counts:
        return None

    base_section = next((section for section in state_data.sections if str(section.id) == base_section_id), None)
    if base_section is None:
        return AssistantIntent(
            assistant_text=f"Δεν βρήκα το βασικό τμήμα {base_section_id}.",
            actions=[],
            needs_clarification=True,
            clarification_question=f"Θέλεις πρώτα να δημιουργήσουμε το βασικό τμήμα {base_section_id};",
        )

    actions: list[AssistantAction] = []
    labels = {"FR": "ΓΑΛΛΙΚΑ", "DE": "ΓΕΡΜΑΝΙΚΑ"}
    related_teaching_groups = find_related_teaching_groups(base_section_id, TWO_LANG_SUBJECT_ID, state_data.sections)
    canonical_groups_by_lang = {
        lang_code: group
        for group in related_teaching_groups
        for lang_code in [_language_suffix_from_section(group)]
        if lang_code
    }
    legacy_sections_by_lang = {
        lang_code: next((section for section in state_data.sections if str(getattr(section, "id", "")) == f"{base_section_id}_{lang_code}"), None)
        for lang_code in ("FR", "DE")
    }
    if legacy_sections_by_lang.get("FR") is not None or legacy_sections_by_lang.get("DE") is not None:
        if not canonical_groups_by_lang:
            return AssistantIntent(
                assistant_text=(
                    f"Βρήκα legacy split sections για το {base_section_id} (`_FR/_DE`). "
                    "Το νέο authoring γίνεται μόνο με teaching groups. "
                    "Μετέτρεψέ τα πρώτα από τη σελίδα Στοιχεία Σχολείου και μετά ενημερώνω τις ομάδες."
                ),
                actions=[],
                needs_clarification=False,
            )
    canonical_parallel_group_id = next(
        (
            str(getattr(group, "parallel_group_id", "") or "").strip()
            for group in related_teaching_groups
            if str(getattr(group, "parallel_group_id", "") or "").strip()
        ),
        default_parallel_group_id("LANG", [base_section_id]),
    )

    for lang_code, count in sorted(counts.items()):
        canonical_group = canonical_groups_by_lang.get(lang_code)
        if canonical_group is not None:
            actions.append(
                AssistantAction(
                    action_type=ActionType.UPDATE_SECTION,
                    section=SectionActionPayload(
                        id=str(canonical_group.id),
                        count=count,
                    ),
                )
            )
            continue

        actions.append(
            AssistantAction(
                action_type=ActionType.CREATE_SECTION,
                section=SectionActionPayload(
                    id=None,
                    name=f"{base_section_id} {labels[lang_code]}",
                    grade=base_section.grade,
                    count=count,
                    is_teaching_group=True,
                    member_section_ids=[base_section_id],
                    parallel_group_id=canonical_parallel_group_id if len(counts) > 1 else "",
                    group_subject_ids=[TWO_LANG_SUBJECT_ID],
                ),
            )
        )

    if not actions:
        return None

    languages = ", ".join(f"{labels[lang]}={count}" for lang, count in sorted(counts.items()))
    return AssistantIntent(
        assistant_text=f"Θα ενημερώσω τις ξενόγλωσσες teaching groups του {base_section_id} με {languages}.",
        actions=actions,
        needs_clarification=False,
    )
