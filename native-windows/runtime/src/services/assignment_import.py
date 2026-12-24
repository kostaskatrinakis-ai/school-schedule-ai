from __future__ import annotations

from difflib import SequenceMatcher
from typing import Iterable, Optional

from src.services.entity_resolution import normalize_match_text, resolve_entity_from_items
from src.services.section_setup_service import find_related_teaching_groups
from src.split_language_logic import (
    FRENCH_LANGUAGE_SUBJECT_ID,
    GERMAN_LANGUAGE_SUBJECT_ID,
    TWO_LANG_SUBJECT_ID,
    get_split_language_code,
    infer_specific_two_lang_subject_id,
    infer_two_lang_language_code,
    is_two_lang_subject,
    two_lang_language_code_for_subject,
)
from src.teaching_group_logic import group_subject_ids_for_section, is_teaching_group_section


SUBJECT_ALIAS_GROUPS = (
    {
        "preferred_ids": ("ANC_LANG_GYM", "ANC_GYM"),
        "aliases": (
            "Αρχαία Ελλ Γλώσσα",
            "Αρχαια Ελλ Γλωσσα",
            "Αρχαία Ελληνική Γλώσσα",
            "Αρχαια Ελληνικη Γλωσσα",
            "Αρχαία Ελλ Γλώσσα Α",
            "Αρχαία Ελλ Γλώσσα Β",
            "Αρχαία Ελλ Γλώσσα Γ",
            "Αρχαία Ελληνική Γλώσσα Α",
            "Αρχαία Ελληνική Γλώσσα Β",
            "Αρχαία Ελληνική Γλώσσα Γ",
        ),
    },
    {
        "preferred_ids": ("MOD_LANG_GYM", "MOD_GYM"),
        "aliases": (
            "Νεοελ Γλώσσα",
            "Νεοελ Γλωσσα",
            "Νεοελληνική Γλώσσα",
            "Νεοελληνικη Γλωσσα",
            "Νεοελ Γλώσσα Α",
            "Νεοελ Γλώσσα Β",
            "Νεοελ Γλώσσα Γ",
            "Νεοελληνική Γλώσσα Α",
            "Νεοελληνική Γλώσσα Β",
            "Νεοελληνική Γλώσσα Γ",
        ),
    },
    {
        "preferred_ids": ("MOD_LIT_GYM", "MOD_GYM"),
        "aliases": (
            "Λογοτεχνία",
            "Λογοτεχνια",
            "Λογοτεχνία Α",
            "Λογοτεχνία Β",
            "Λογοτεχνία Γ",
            "Νεοελληνική Λογοτεχνία",
            "Νεοελληνικη Λογοτεχνια",
            "Νεοελληνική Λογοτεχνία Α",
            "Νεοελληνική Λογοτεχνία Β",
            "Νεοελληνική Λογοτεχνία Γ",
        ),
    },
    {
        "preferred_ids": ("ODYSSEY_GYM", "ANC_GYM"),
        "aliases": (
            "Οδύσσεια",
            "Οδυσσεια",
            "Ηροδότου Ιστορίες",
            "Ηροδοτου Ιστοριες",
        ),
    },
    {
        "preferred_ids": ("ILIAD_GYM", "ANC_GYM"),
        "aliases": (
            "Ιλιάδα",
            "Ιλιαδα",
            "Αρχαία Ελλάδα",
            "Αρχαια Ελλαδα",
            "Αρχαία Ελλάδα Τόπος και Άνθρωποι",
            "Αρχαια Ελλαδα Τοπος και Ανθρωποι",
        ),
    },
    {
        "preferred_ids": ("HELEN_GYM", "ANC_GYM"),
        "aliases": (
            "Ελένη",
            "Ελενη",
            "Ανθολόγιο Φιλοσοφικών Κειμένων",
            "Ανθολογιο Φιλοσοφικων Κειμενων",
        ),
    },
    {
        "preferred_ids": ("HOME_ECON_GYM", "ECON_GYM"),
        "aliases": (
            "Οικιακή Οικονομία",
            "Οικιακη Οικονομια",
            "Οικιακή Οικονομία Α",
        ),
    },
    {
        "preferred_ids": ("ECONOMICS_GYM", "ECON_GYM"),
        "aliases": (
            "Οικονομικά",
            "Οικονομικα",
            "Οικονομικά Γ",
        ),
    },
    {
        "preferred_ids": ("ENG_GYM",),
        "aliases": (
            "Αγγλικά Α",
            "Αγγλικά Β",
            "Αγγλικά Γ",
            "Αγγλικα Α",
            "Αγγλικα Β",
            "Αγγλικα Γ",
        ),
    },
    {
        "preferred_ids": ("REL_GYM",),
        "aliases": (
            "Θρησκευτικά Α",
            "Θρησκευτικά Β",
            "Θρησκευτικά Γ",
            "Θρησκευτικα Α",
            "Θρησκευτικα Β",
            "Θρησκευτικα Γ",
        ),
    },
    {
        "preferred_ids": ("HIST_GYM",),
        "aliases": (
            "Ιστορία Α",
            "Ιστορία Β",
            "Ιστορία Γ",
            "Ιστορια Α",
            "Ιστορια Β",
            "Ιστορια Γ",
        ),
    },
    {
        "preferred_ids": ("SOC_GYM",),
        "aliases": (
            "Κοινωνική και Πολιτική Αγωγή Γ",
            "Κοινωνικη και Πολιτικη Αγωγη Γ",
            "ΚΠΑ",
        ),
    },
    {
        "preferred_ids": ("MATH_GYM",),
        "aliases": (
            "Μαθηματικά Α",
            "Μαθηματικά Β",
            "Μαθηματικά Γ",
            "Μαθηματικα Α",
            "Μαθηματικα Β",
            "Μαθηματικα Γ",
        ),
    },
    {
        "preferred_ids": ("PHYS_GYM",),
        "aliases": (
            "Φυσική Α",
            "Φυσική Β",
            "Φυσική Γ",
            "Φυσικη Α",
            "Φυσικη Β",
            "Φυσικη Γ",
        ),
    },
    {
        "preferred_ids": ("CHEM_GYM",),
        "aliases": (
            "Χημεία Β",
            "Χημεία Γ",
            "Χημεια Β",
            "Χημεια Γ",
        ),
    },
    {
        "preferred_ids": ("BIO_GYM",),
        "aliases": (
            "Βιολογία Α",
            "Βιολογία Β",
            "Βιολογία Γ",
            "Βιολογια Α",
            "Βιολογια Β",
            "Βιολογια Γ",
        ),
    },
    {
        "preferred_ids": ("GEO_GYM",),
        "aliases": (
            "Γεωγραφία Α",
            "Γεωγραφία Β",
            "Γεωγραφια Α",
            "Γεωγραφια Β",
            "Γεωλογία - Γεωγραφία",
            "Γεωλογια Γεωγραφια",
        ),
    },
    {
        "preferred_ids": (FRENCH_LANGUAGE_SUBJECT_ID, TWO_LANG_SUBJECT_ID),
        "aliases": (
            "Γαλλικά",
            "Γαλλικα",
            "Γαλλικά Α",
            "Γαλλικά Β",
            "Γαλλικά Γ",
            "Γαλλικα Α",
            "Γαλλικα Β",
            "Γαλλικα Γ",
            "French",
        ),
    },
    {
        "preferred_ids": (GERMAN_LANGUAGE_SUBJECT_ID, TWO_LANG_SUBJECT_ID),
        "aliases": (
            "Γερμανικά",
            "Γερμανικα",
            "Γερμανικά Α",
            "Γερμανικά Β",
            "Γερμανικά Γ",
            "Γερμανικα Α",
            "Γερμανικα Β",
            "Γερμανικα Γ",
            "German",
        ),
    },
    {
        "preferred_ids": (TWO_LANG_SUBJECT_ID,),
        "two_lang_family": True,
        "aliases": (
            "Γαλ-Γερμ",
            "Γαλ Γερμ",
            "Γαλ-Γερμ Α",
            "Γαλ-Γερμ Β",
            "Γαλ-Γερμ Γ",
            "2η Ξένη Γλώσσα Α",
            "2η Ξένη Γλώσσα Β",
            "2η Ξένη Γλώσσα Γ",
            "2η Ξενη Γλωσσα Α",
            "2η Ξενη Γλωσσα Β",
            "2η Ξενη Γλωσσα Γ",
        ),
    },
    {
        "preferred_ids": ("ART_GYM",),
        "aliases": (
            "Καλλιτεχνικά Α",
            "Καλλιτεχνικά Β",
            "Καλλιτεχνικά Γ",
            "Καλλιτεχνικα Α",
            "Καλλιτεχνικα Β",
            "Καλλιτεχνικα Γ",
        ),
    },
    {
        "preferred_ids": ("MUS_GYM",),
        "aliases": (
            "Μουσική Α",
            "Μουσική Β",
            "Μουσική Γ",
            "Μουσικη Α",
            "Μουσικη Β",
            "Μουσικη Γ",
        ),
    },
    {
        "preferred_ids": ("TECH_GYM",),
        "aliases": (
            "Τεχνολογία Α",
            "Τεχνολογία Β",
            "Τεχνολογία Γ",
            "Τεχνολογια Α",
            "Τεχνολογια Β",
            "Τεχνολογια Γ",
        ),
    },
    {
        "preferred_ids": ("IT_GYM",),
        "aliases": (
            "Πληροφορική Α",
            "Πληροφορική Β",
            "Πληροφορική Γ",
            "Πληροφορικη Α",
            "Πληροφορικη Β",
            "Πληροφορικη Γ",
        ),
    },
    {
        "preferred_ids": ("PE_GYM",),
        "aliases": (
            "Γυμναστική",
            "Γυμναστικη",
            "Γυμναστική Α",
            "Γυμναστική Β",
            "Γυμναστική Γ",
            "Φυσική Αγωγή Α",
            "Φυσική Αγωγή Β",
            "Φυσική Αγωγή Γ",
            "Φυσικη Αγωγη Α",
            "Φυσικη Αγωγη Β",
            "Φυσικη Αγωγη Γ",
        ),
    },
    {
        "preferred_ids": ("SKILLS_GYM",),
        "aliases": (
            "Εργαστήριο Δεξιοτήτων",
            "Εργαστηριο Δεξιοτητων",
            "Εργαστήριο δεξιοτήτων Α",
            "Εργαστήριο δεξιοτήτων Β",
            "Εργαστήριο δεξιοτήτων Γ",
            "Εργαστήρια Δεξιοτήτων Α",
            "Εργαστήρια Δεξιοτήτων Β",
            "Εργαστήρια Δεξιοτήτων Γ",
        ),
    },
)


def _clean_text(value: object) -> str:
    return str(value or "").strip()


def _strip_grade_suffix(value: str) -> str:
    normalized = _clean_text(value)
    if not normalized:
        return ""
    compact = normalized.replace(".", " ")
    parts = compact.split()
    if len(parts) >= 2 and parts[-1].upper() in {"A", "B", "C", "Α", "Β", "Γ"}:
        return " ".join(parts[:-1]).strip()
    return normalized


def _first_token(value: str) -> str:
    parts = [part for part in _clean_text(value).replace("-", " ").split() if part]
    return normalize_match_text(parts[0]) if parts else ""


def _remaining_tokens(value: str) -> str:
    parts = [part for part in _clean_text(value).replace("-", " ").split() if part]
    if len(parts) <= 1:
        return ""
    return normalize_match_text(" ".join(parts[1:]))


def resolve_subject_for_import(value: object, subjects: Iterable[object], teacher: Optional[object] = None) -> Optional[object]:
    subject_list = list(subjects)
    subject, _ = resolve_entity_from_items(value, subject_list)
    if subject is not None:
        return subject

    stripped_value = _strip_grade_suffix(_clean_text(value))
    if stripped_value and stripped_value != _clean_text(value):
        subject, _ = resolve_entity_from_items(stripped_value, subject_list)
        if subject is not None:
            return subject

    subject_by_id = {
        str(getattr(subject, "id", "") or ""): subject
        for subject in subject_list
        if str(getattr(subject, "id", "") or "").strip()
    }
    normalized_candidates = {
        normalize_match_text(_clean_text(value)),
        normalize_match_text(stripped_value),
    }
    normalized_candidates.discard("")

    if "GLOS_GEL" in subject_by_id and "MOD_LANG_GYM" not in subject_by_id:
        # Unqualified "Ιστορία" and "Μαθηματικά" retain their catalogue names.
        # A direction suffix explicitly selects the parallel course.
        aliases = {
            "ANC_GEL": ("Αρχαία Ελληνικά", "Αρχαία"),
            "GLOS_GEL": ("Νέα Ελληνικά", "Νεοελληνική Γλώσσα", "Νεοελ Γλώσσα"),
            "HIST_GEL": ("Ιστορία",), "MATH_GEL": ("Μαθηματικά",),
            "PHYS_GEL": ("Φυσική",), "BIO_GEL": ("Βιολογία",), "CHEM_GEL": ("Χημεία",),
            "ITB_GEL": ("Εισαγωγή στις Αρχές της Επιστήμης των Υπολογιστών",),
        }
        for sid, names in aliases.items():
            for name in names:
                for suffix in ("ΓΠ", "Γενικής Παιδείας", "Προσανατολισμού", "ΟΠ", "Κατεύθυνσης", ""):
                    if normalize_match_text(name + suffix) in normalized_candidates:
                        target = "OP_" + sid if suffix in ("Προσανατολισμού", "ΟΠ", "Κατεύθυνσης") else sid
                        if target in subject_by_id:
                            return subject_by_id[target]

    for group in SUBJECT_ALIAS_GROUPS:
        alias_variants = {
            normalize_match_text(alias)
            for alias in group.get("aliases", ())
            if normalize_match_text(alias)
        }
        if not alias_variants.intersection(normalized_candidates):
            continue
        if group.get("two_lang_family"):
            specific_subject_id = infer_specific_two_lang_subject_id(
                TWO_LANG_SUBJECT_ID,
                teacher_specialty=getattr(teacher, "specialty", ""),
            )
            if specific_subject_id and specific_subject_id in subject_by_id and specific_subject_id != TWO_LANG_SUBJECT_ID:
                return subject_by_id[specific_subject_id]
        for preferred_id in group.get("preferred_ids", ()):
            if preferred_id in subject_by_id:
                return subject_by_id[preferred_id]

    return None


def resolve_teacher_for_import(value: object, teachers: Iterable[object]) -> Optional[object]:
    teacher_list = list(teachers)
    teacher, _ = resolve_entity_from_items(value, teacher_list)
    if teacher is not None:
        return teacher

    query = _clean_text(value)
    query_norm = normalize_match_text(query)
    if not query_norm:
        return None

    query_surname = _first_token(query)
    query_given = _remaining_tokens(query)
    scored: list[tuple[float, object]] = []

    for teacher in teacher_list:
        teacher_name = _clean_text(getattr(teacher, "name", ""))
        teacher_id = _clean_text(getattr(teacher, "id", ""))
        if not teacher_name and not teacher_id:
            continue

        base_score = max(
            SequenceMatcher(None, query_norm, normalize_match_text(teacher_name)).ratio(),
            SequenceMatcher(None, query_norm, normalize_match_text(teacher_id)).ratio(),
        )

        surname_score = 0.0
        given_score = 0.0
        teacher_surname = _first_token(teacher_name)
        teacher_given = _remaining_tokens(teacher_name)
        if query_surname and teacher_surname:
            surname_score = SequenceMatcher(None, query_surname, teacher_surname).ratio()
            if surname_score >= 0.88:
                base_score += 0.12
        if query_given and teacher_given:
            given_score = SequenceMatcher(None, query_given, teacher_given).ratio()
            if given_score >= 0.72:
                base_score += 0.06

        scored.append((min(base_score, 1.0), teacher))

    if not scored:
        return None

    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best_teacher = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0.0
    if best_score >= 0.82 and (best_score - second_score) >= 0.04:
        return best_teacher
    return None
def _language_suffix_from_group(section: object) -> Optional[str]:
    for subject_id in group_subject_ids_for_section(section):
        subject_language = two_lang_language_code_for_subject(subject_id)
        if subject_language is not None:
            return subject_language
    section_id = _clean_text(getattr(section, "id", "")).upper()
    section_name = normalize_match_text(_clean_text(getattr(section, "name", "")))
    if section_id.endswith("_FR") or "ΓΑΛΛ" in section_name or "FRENCH" in section_name:
        return "FR"
    if section_id.endswith("_DE") or "ΓΕΡΜ" in section_name or "GERMAN" in section_name:
        return "DE"
    return None


def resolve_section_for_import(
    value: object,
    sections: Iterable[object],
    *,
    subject_id: Optional[str] = None,
    teacher: Optional[object] = None,
) -> Optional[object]:
    section_list = list(sections)
    section, _ = resolve_entity_from_items(value, section_list)
    if section is None:
        return None

    section_id = _clean_text(getattr(section, "id", ""))
    if is_teaching_group_section(section):
        return section

    related_teaching_groups = find_related_teaching_groups(section_id, subject_id, section_list)
    if related_teaching_groups:
        if len(related_teaching_groups) == 1:
            return related_teaching_groups[0]
        if is_two_lang_subject(subject_id):
            suffix = infer_two_lang_language_code(
                subject_id=subject_id,
                teacher_specialty=getattr(teacher, "specialty", ""),
            )
            if suffix:
                matched_group = next(
                    (candidate for candidate in related_teaching_groups if _language_suffix_from_group(candidate) == suffix),
                    None,
                )
                if matched_group is not None:
                    return matched_group
        return None

    if not is_two_lang_subject(subject_id):
        return section

    if get_split_language_code(section_id, _clean_text(getattr(section, "name", ""))):
        return section

    suffix = infer_two_lang_language_code(
        subject_id=subject_id,
        section_id=section_id,
        section_name=_clean_text(getattr(section, "name", "")),
        teacher_specialty=getattr(teacher, "specialty", ""),
    )
    if suffix:
        split_id = f"{section_id}_{suffix}"
        split_section = next(
            (candidate for candidate in section_list if _clean_text(getattr(candidate, "id", "")) == split_id),
            None,
        )
        if split_section is not None:
            return split_section

    split_candidates = [
        candidate
        for candidate in section_list
        if _clean_text(getattr(candidate, "id", "")).startswith(f"{section_id}_")
        and get_split_language_code(
            _clean_text(getattr(candidate, "id", "")),
            _clean_text(getattr(candidate, "name", "")),
        )
    ]
    if len(split_candidates) == 1:
        return split_candidates[0]
    if len(split_candidates) > 1:
        return None

    return section
