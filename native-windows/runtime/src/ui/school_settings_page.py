import json
from collections import defaultdict
from types import SimpleNamespace

import pandas as pd
import re
import streamlit as st

from src.data_models import AssistantSettings, Assignment, Day, RoomType, RoomUsageMode, SchoolType, Section, TimeSlot
from src.greek_curriculum import get_default_hours
from src.services.section_identity import merge_section_rows, partition_section_rows, prepare_section_rows
from src.services.section_setup_service import (
    DEFAULT_MAX_STUDENTS_PER_SECTION,
    build_custom_teaching_groups,
    build_general_sections_for_grade,
    build_language_teaching_groups,
    build_stem_teaching_groups,
    convert_legacy_language_sections,
    detect_legacy_language_splits,
    upsert_section_rows,
)
from src.services.teaching_group_builder import (
    build_single_teaching_group_row,
    default_parallel_group_id,
    split_student_counts_evenly,
)
from src.split_language_logic import FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID, TWO_LANG_SUBJECT_ID
from src.state_manager import StateManager
from src.teaching_group_logic import normalize_group_subject_ids, normalize_member_section_ids
from src.ui.table_help import render_excel_upload_guide, upload_preview_column_config
from src.utils import is_foreign_language_section

ROOM_EDITOR_STATE_KEY = "school_settings_room_editor_rows_v2"
ROOM_EDITOR_SOURCE_KEY = "school_settings_room_editor_source_v2"
SECTIONS_EDITOR_STATE_KEY = "school_settings_sections_editor_rows_v1"
SECTIONS_EDITOR_SOURCE_KEY = "school_settings_sections_editor_source_v1"
TEACHING_GROUPS_EDITOR_STATE_KEY = "school_settings_teaching_groups_editor_rows_v1"
TEACHING_GROUPS_EDITOR_SOURCE_KEY = "school_settings_teaching_groups_editor_source_v1"
ALL_SUBJECTS_TOKEN = "__ALL_SUBJECTS__"
TEACHING_GROUP_PRESET_SINGLE = "single"
TEACHING_GROUP_PRESET_LANGUAGE = "language"
TEACHING_GROUP_PRESET_STEM = "stem"
TEACHING_GROUP_PRESET_CUSTOM = "custom"

TEACHING_GROUP_PRESET_LABELS = {
    TEACHING_GROUP_PRESET_SINGLE: "Κοινό μάθημα σε πολλά τμήματα",
    TEACHING_GROUP_PRESET_LANGUAGE: "2η Ξένη Γλώσσα",
    TEACHING_GROUP_PRESET_STEM: "Τεχνολογία / Πληροφορική",
    TEACHING_GROUP_PRESET_CUSTOM: "Custom παράλληλο split",
}

ROOM_USAGE_LABELS = {
    RoomUsageMode.GENERAL.value: "Γενικής χρήσης",
    RoomUsageMode.SECTION_HOME.value: "Σταθερή για τμήμα",
    RoomUsageMode.SUBJECT_SPECIFIC.value: "Ειδική για μαθήματα",
    RoomUsageMode.MIXED.value: "Μεικτή (τμήμα + μαθήματα)",
}

LANGUAGE_TEACHING_GROUP_SUBJECT_IDS = {
    TWO_LANG_SUBJECT_ID,
    FRENCH_LANGUAGE_SUBJECT_ID,
    GERMAN_LANGUAGE_SUBJECT_ID,
}
STEM_TEACHING_GROUP_SUBJECT_IDS = {"TECH_GYM", "IT_GYM"}


def _room_usage_help(mode_value: str) -> str:
    if mode_value == RoomUsageMode.SECTION_HOME.value:
        return "Η αίθουσα προορίζεται κυρίως για ένα τμήμα και χρησιμοποιείται ως βασική του αίθουσα."
    if mode_value == RoomUsageMode.SUBJECT_SPECIFIC.value:
        return "Η αίθουσα χρησιμοποιείται για συγκεκριμένα μαθήματα από περισσότερα τμήματα."
    if mode_value == RoomUsageMode.MIXED.value:
        return "Η αίθουσα ανήκει σε ένα τμήμα αλλά επιτρέπεται μόνο για συγκεκριμένα μαθήματα του."
    return "Η αίθουσα μπορεί να χρησιμοποιηθεί γενικά όπου τη χρειάζεται ο solver."


def _blank_room_editor_row() -> dict:
    next_index = int(st.session_state.get("school_settings_room_editor_counter", 0)) + 1
    st.session_state["school_settings_room_editor_counter"] = next_index
    return {
        "ui_key": f"room_new_{next_index}",
        "id": "",
        "name": "",
        "room_type": RoomType.CLASSROOM.value,
        "capacity": 0,
        "is_lab": False,
        "usage_mode": RoomUsageMode.GENERAL.value,
        "assigned_section_id": "",
        "supported_subject_ids": [],
        "unavailable_slots": "",
    }


def _blank_section_editor_row() -> dict:
    return {
        "id": "",
        "name": "",
        "grade": "",
        "count": 0,
    }


def _general_section_editor_row(row: dict) -> dict:
    return {
        "id": str(row.get("id", "") or ""),
        "name": str(row.get("name", "") or ""),
        "grade": str(row.get("grade", "") or ""),
        "count": int(row.get("count", 0) or 0),
    }


def _blank_teaching_group_editor_row() -> dict:
    return {
        "id": "",
        "name": "",
        "grade": "",
        "count": 0,
        "member_section_ids": "",
        "parallel_group_id": "",
        "group_subject_ids": "",
    }


def _teaching_group_row_has_content(row: dict) -> bool:
    member_section_ids = normalize_member_section_ids(row.get("member_section_ids", []))
    group_subject_ids = normalize_group_subject_ids(row.get("group_subject_ids", []))
    return bool(
        str(row.get("id", "") or "").strip()
        or str(row.get("name", "") or "").strip()
        or str(row.get("grade", "") or "").strip()
        or str(row.get("parallel_group_id", "") or "").strip()
        or int(row.get("count", 0) or 0) > 0
        or member_section_ids
        or group_subject_ids
    )


def _rows_signature(rows: list[dict]) -> str:
    return json.dumps(list(rows or []), ensure_ascii=False, sort_keys=True, default=str)


def _set_sections_editor_state(rows: list[dict]) -> None:
    st.session_state[SECTIONS_EDITOR_STATE_KEY] = list(rows or [])
    st.session_state[SECTIONS_EDITOR_SOURCE_KEY] = _rows_signature(rows)


def _set_sections_draft_state(rows: list[dict]) -> None:
    st.session_state[SECTIONS_EDITOR_STATE_KEY] = list(rows or [])


def _saved_sections_rows(state_manager: StateManager) -> list[dict]:
    general_rows, _ = partition_section_rows(state_manager.get_sections_df())
    general_rows = [
        row
        for row in general_rows
        if not is_foreign_language_section(str(row.get("id", "") or ""), str(row.get("name", "") or ""))
    ]
    return [_general_section_editor_row(row) for row in general_rows]


def _ensure_sections_editor_state(state_manager: StateManager) -> list[dict]:
    saved_rows = _saved_sections_rows(state_manager)
    saved_signature = _rows_signature(saved_rows)
    if (
        SECTIONS_EDITOR_STATE_KEY not in st.session_state
        or st.session_state.get(SECTIONS_EDITOR_SOURCE_KEY) != saved_signature
    ):
        _set_sections_editor_state(saved_rows)
    return st.session_state[SECTIONS_EDITOR_STATE_KEY]


def _sync_sections_editor_state(edited_sections_df) -> list[dict]:
    raw_records = edited_sections_df.to_dict(orient="records")
    normalized_records = prepare_section_rows(raw_records)
    _set_sections_draft_state([_general_section_editor_row(row) for row in normalized_records])
    return normalized_records


def _teaching_group_to_editor_row(row: dict) -> dict:
    return {
        "id": str(row.get("id", "") or ""),
        "name": str(row.get("name", "") or ""),
        "grade": str(row.get("grade", "") or ""),
        "count": int(row.get("count", 0) or 0),
        "member_section_ids": ", ".join(list(row.get("member_section_ids", []) or [])),
        "parallel_group_id": str(row.get("parallel_group_id", "") or ""),
        "group_subject_ids": ", ".join(list(row.get("group_subject_ids", []) or [])),
    }


def _teaching_group_editor_row_to_section_row(row: dict) -> dict:
    return {
        "id": str(row.get("id", "") or "").strip(),
        "name": str(row.get("name", "") or "").strip(),
        "grade": str(row.get("grade", "") or "").strip(),
        "count": int(row.get("count", 0) or 0),
        "is_teaching_group": True,
        "member_section_ids": normalize_member_section_ids(row.get("member_section_ids", "")),
        "parallel_group_id": str(row.get("parallel_group_id", "") or "").strip(),
        "group_subject_ids": normalize_group_subject_ids(row.get("group_subject_ids", "")),
    }


def _set_teaching_groups_editor_state(rows: list[dict]) -> None:
    st.session_state[TEACHING_GROUPS_EDITOR_STATE_KEY] = list(rows or [])
    st.session_state[TEACHING_GROUPS_EDITOR_SOURCE_KEY] = _rows_signature(rows)


def _set_teaching_groups_draft_state(rows: list[dict]) -> None:
    st.session_state[TEACHING_GROUPS_EDITOR_STATE_KEY] = list(rows or [])


def _saved_teaching_group_rows(state_manager: StateManager) -> list[dict]:
    _, teaching_group_rows = partition_section_rows(state_manager.get_sections_df())
    return [_teaching_group_to_editor_row(row) for row in teaching_group_rows]


def _ensure_teaching_groups_editor_state(state_manager: StateManager) -> list[dict]:
    saved_rows = _saved_teaching_group_rows(state_manager)
    saved_signature = _rows_signature(saved_rows)
    if (
        TEACHING_GROUPS_EDITOR_STATE_KEY not in st.session_state
        or st.session_state.get(TEACHING_GROUPS_EDITOR_SOURCE_KEY) != saved_signature
    ):
        _set_teaching_groups_editor_state(saved_rows)
    return st.session_state[TEACHING_GROUPS_EDITOR_STATE_KEY]


def _sync_teaching_groups_editor_state(edited_groups_df) -> list[dict]:
    raw_records = edited_groups_df.to_dict(orient="records")
    normalized_group_rows = prepare_section_rows(
        [_teaching_group_editor_row_to_section_row(row) for row in raw_records]
    )
    normalized_editor_rows = [_teaching_group_to_editor_row(row) for row in normalized_group_rows]
    _set_teaching_groups_draft_state(normalized_editor_rows)
    return normalized_group_rows


def _draft_teaching_group_section_rows() -> list[dict]:
    editor_rows = list(st.session_state.get(TEACHING_GROUPS_EDITOR_STATE_KEY, []) or [])
    normalized_rows = prepare_section_rows(
        [_teaching_group_editor_row_to_section_row(row) for row in editor_rows]
    )
    return [row for row in normalized_rows if _teaching_group_row_has_content(row)]


def _set_teaching_group_draft_rows(section_rows: list[dict]) -> list[dict]:
    normalized_rows = prepare_section_rows([dict(row) for row in list(section_rows or []) if _teaching_group_row_has_content(row)])
    _set_teaching_groups_draft_state([_teaching_group_to_editor_row(row) for row in normalized_rows])
    return normalized_rows


def _append_teaching_group_draft_rows(section_rows: list[dict]) -> list[dict]:
    return _set_teaching_group_draft_rows(_draft_teaching_group_section_rows() + list(section_rows or []))


def _remove_teaching_group_draft_indices(indices: set[int]) -> list[dict]:
    draft_rows = _draft_teaching_group_section_rows()
    kept_rows = [row for index, row in enumerate(draft_rows) if index not in set(indices or set())]
    return _set_teaching_group_draft_rows(kept_rows)


def _draft_general_sections(normalized_sections_rows: list[dict]) -> list[SimpleNamespace]:
    sections: list[SimpleNamespace] = []
    for row in list(normalized_sections_rows or []):
        section_id = str(row.get("id", "") or "").strip()
        section_name = str(row.get("name", "") or "").strip()
        grade = str(row.get("grade", "") or "").strip()
        if not section_id or not section_name or not grade:
            continue
        if is_foreign_language_section(section_id, section_name):
            continue
        sections.append(
            SimpleNamespace(
                id=section_id,
                name=section_name,
                grade=grade,
                count=int(row.get("count", 0) or 0),
            )
        )
    sections.sort(key=lambda item: (str(item.grade), str(item.id), str(item.name)))
    return sections


def _merge_generated_general_sections(normalized_sections_rows: list[dict], generated_rows: list[dict]) -> list[dict]:
    existing_rows = [dict(row) for row in list(normalized_sections_rows or [])]
    generated_ids = {
        str(row.get("id", "") or "").strip()
        for row in list(generated_rows or [])
        if str(row.get("id", "") or "").strip()
    }
    kept_rows = [
        row
        for row in existing_rows
        if str(row.get("id", "") or "").strip() not in generated_ids
    ]
    return upsert_section_rows(kept_rows, generated_rows)


def _selected_draft_sections(section_pool: list[SimpleNamespace], selected_ids: list[str]) -> list[SimpleNamespace]:
    sections_by_id = {str(section.id): section for section in list(section_pool or [])}
    return [sections_by_id[section_id] for section_id in list(selected_ids or []) if section_id in sections_by_id]


def _subject_name_by_id(state_manager: StateManager) -> dict[str, str]:
    return {str(subject.id): str(subject.name) for subject in state_manager.data.subjects}


def _format_section_option(section: SimpleNamespace) -> str:
    count = int(getattr(section, "count", 0) or 0)
    return f"{section.id} - {section.name} ({count} μαθητές)"


def _format_subject_option_label(subject_id: str, subject_names: dict[str, str]) -> str:
    return f"{subject_names.get(subject_id, subject_id)} ({subject_id})"


def _teaching_group_subjects_label(row: dict, subject_names: dict[str, str]) -> str:
    subject_ids = list(row.get("group_subject_ids", []) or [])
    if not subject_ids:
        return "Όλα τα μαθήματα"
    return ", ".join(subject_names.get(subject_id, subject_id) for subject_id in subject_ids)


def _teaching_group_members_label(row: dict, section_name_by_id: dict[str, str]) -> str:
    parts = []
    for section_id in list(row.get("member_section_ids", []) or []):
        section_name = section_name_by_id.get(section_id, "")
        parts.append(f"{section_id} ({section_name})" if section_name else section_id)
    return ", ".join(parts)


def _render_teaching_group_card(
    row: dict,
    *,
    subject_names: dict[str, str],
    section_name_by_id: dict[str, str],
    border: bool = True,
) -> None:
    with st.container(border=border):
        st.markdown(f"**{row.get('name') or row.get('id') or 'Ομάδα'}**")
        details_left, details_right = st.columns([1.2, 1.0])
        with details_left:
            st.caption(
                f"Κωδικός: `{row.get('id', '') or 'θα δημιουργηθεί'}` | "
                f"Τάξη: `{row.get('grade', '') or '-'}` | Μαθητές: `{int(row.get('count', 0) or 0)}`"
            )
            st.write(f"Μέλη τμημάτων: {_teaching_group_members_label(row, section_name_by_id) or '-'}")
        with details_right:
            parallel_group_id = str(row.get("parallel_group_id", "") or "").strip()
            st.write(f"Μαθήματα: {_teaching_group_subjects_label(row, subject_names)}")
            st.write(f"Parallel set: `{parallel_group_id or '-'}`")


def _build_teaching_group_preview_rows(
    preset: str,
    *,
    member_sections: list[SimpleNamespace],
    subject_id: str,
    subject_name: str,
    single_group_name: str,
    single_group_count: int,
    language_parallel_group_id: str,
    language_counts: list[int],
    stem_parallel_group_id: str,
    stem_counts: list[int],
    custom_parallel_group_id: str,
    custom_group_specs: list[dict],
    custom_counts: list[int],
) -> list[dict]:
    if not member_sections:
        return []
    if preset == TEACHING_GROUP_PRESET_SINGLE and subject_id:
        return [
            build_single_teaching_group_row(
                member_sections,
                subject_id=subject_id,
                subject_label=subject_name,
                student_count=single_group_count,
                name=single_group_name or None,
            )
        ]
    if preset == TEACHING_GROUP_PRESET_LANGUAGE:
        return build_language_teaching_groups(
            member_sections,
            parallel_group_id=language_parallel_group_id or None,
            french_count=language_counts[0] if len(language_counts) > 0 else 0,
            german_count=language_counts[1] if len(language_counts) > 1 else 0,
        )
    if preset == TEACHING_GROUP_PRESET_STEM:
        return build_stem_teaching_groups(
            member_sections,
            parallel_group_id=stem_parallel_group_id or None,
            technology_count=stem_counts[0] if len(stem_counts) > 0 else 0,
            it_count=stem_counts[1] if len(stem_counts) > 1 else 0,
        )
    if preset == TEACHING_GROUP_PRESET_CUSTOM:
        return build_custom_teaching_groups(
            member_sections,
            custom_group_specs=custom_group_specs,
            parallel_group_id=custom_parallel_group_id or None,
            custom_counts=custom_counts,
        )
    return []


def _teaching_group_builder_help(preset: str) -> str:
    if preset == TEACHING_GROUP_PRESET_LANGUAGE:
        return (
            "Για 2η Ξένη Γλώσσα επιλέγεις τα βασικά τμήματα που μπαίνουν την ίδια ώρα, π.χ. `Β1` και `Β2`. "
            "Το σύστημα θα φτιάξει μόνο του 2 ομάδες: `Β1+Β2 Γαλλικά` και `Β1+Β2 Γερμανικά`. "
            "Δεν χρειάζεται να φτιάξεις ή να επιλέξεις `Β1_FR`, `Β1_DE`."
        )
    if preset == TEACHING_GROUP_PRESET_STEM:
        return (
            "Για διάσπαση μέσα σε ένα τμήμα επιλέγεις το βασικό τμήμα που χωρίζεται, π.χ. μόνο `Β1`. "
            "Το σύστημα θα φτιάξει 2 παράλληλες ομάδες: `Β1 Τεχνολογία` και `Β1 Πληροφορική`, στην ίδια ώρα. "
            "Δεν χρειάζεται να έχεις ξεχωριστά τμήματα `Β1Α`, `Β1Β`."
        )
    if preset == TEACHING_GROUP_PRESET_SINGLE:
        return (
            "Χρησιμοποίησέ το όταν πολλά τμήματα ενώνονται σε ένα κοινό μάθημα, π.χ. `Α1 + Α2 Εργαστήρια Δεξιοτήτων`."
        )
    if preset == TEACHING_GROUP_PRESET_CUSTOM:
        return (
            "Χρησιμοποίησέ το μόνο αν δεν σε καλύπτουν τα έτοιμα σενάρια. Όλες οι ομάδες του ίδιου parallel set "
            "θα μπαίνουν την ίδια ώρα."
        )
    return ""


def _teaching_group_subject_conflict_tokens(subject_ids: list[str]) -> set[str]:
    normalized_subject_ids = {
        str(subject_id or "").strip()
        for subject_id in list(subject_ids or [])
        if str(subject_id or "").strip()
    }
    conflict_tokens = set(normalized_subject_ids)
    if normalized_subject_ids & LANGUAGE_TEACHING_GROUP_SUBJECT_IDS:
        conflict_tokens.add("__LANG__")
    if normalized_subject_ids & STEM_TEACHING_GROUP_SUBJECT_IDS:
        conflict_tokens.add("__STEM__")
    return conflict_tokens


def _find_conflicting_teaching_group_draft_indices(existing_rows: list[dict], incoming_rows: list[dict]) -> set[int]:
    incoming_descriptors: list[tuple[set[str], set[str]]] = []
    for row in list(incoming_rows or []):
        member_section_ids = {
            str(section_id or "").strip()
            for section_id in list(row.get("member_section_ids", []) or [])
            if str(section_id or "").strip()
        }
        subject_tokens = _teaching_group_subject_conflict_tokens(list(row.get("group_subject_ids", []) or []))
        if member_section_ids and subject_tokens:
            incoming_descriptors.append((member_section_ids, subject_tokens))

    conflicting_indices: set[int] = set()
    for index, row in enumerate(list(existing_rows or [])):
        existing_member_ids = {
            str(section_id or "").strip()
            for section_id in list(row.get("member_section_ids", []) or [])
            if str(section_id or "").strip()
        }
        existing_subject_tokens = _teaching_group_subject_conflict_tokens(list(row.get("group_subject_ids", []) or []))
        if not existing_member_ids or not existing_subject_tokens:
            continue
        for incoming_member_ids, incoming_subject_tokens in incoming_descriptors:
            if existing_member_ids & incoming_member_ids and existing_subject_tokens & incoming_subject_tokens:
                conflicting_indices.add(index)
                break
    return conflicting_indices


def _room_to_editor_row(room) -> dict:
    usage_mode = getattr(getattr(room, "usage_mode", None), "value", getattr(room, "usage_mode", RoomUsageMode.GENERAL.value))
    return {
        "ui_key": f"room_{room.id}",
        "id": room.id,
        "name": room.name,
        "room_type": room.room_type.value if hasattr(room.room_type, "value") else str(room.room_type),
        "capacity": int(room.capacity or 0),
        "is_lab": bool(room.is_lab),
        "usage_mode": usage_mode,
        "assigned_section_id": str(getattr(room, "assigned_section_id", "") or ""),
        "supported_subject_ids": list(getattr(room, "supported_subject_ids", []) or []),
        "unavailable_slots": _room_slots_to_text(room.unavailable_slots),
    }


def _set_room_editor_state(rows: list[dict]) -> None:
    st.session_state[ROOM_EDITOR_STATE_KEY] = list(rows or [])
    st.session_state[ROOM_EDITOR_SOURCE_KEY] = _rows_signature(rows)


def _ensure_room_editor_state(state_manager: StateManager) -> list[dict]:
    saved_rows = [_room_to_editor_row(room) for room in state_manager.data.rooms]
    saved_signature = _rows_signature(saved_rows)
    if (
        ROOM_EDITOR_STATE_KEY not in st.session_state
        or st.session_state.get(ROOM_EDITOR_SOURCE_KEY) != saved_signature
    ):
        _set_room_editor_state(saved_rows or [_blank_room_editor_row()])
    return st.session_state[ROOM_EDITOR_STATE_KEY]


def _sanitize_room_code_fragment(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", str(value or "").upper()).strip("_")
    return cleaned


def _subject_code_fragment(subject_ids: list[str]) -> str:
    normalized = [_sanitize_room_code_fragment(subject_id) for subject_id in subject_ids if _sanitize_room_code_fragment(subject_id)]
    return "_".join(normalized[:2])


def _room_prefix(room_type_value: str, is_lab: bool) -> str:
    if is_lab or str(room_type_value) == RoomType.LAB.value:
        return "LAB"
    if str(room_type_value) == RoomType.GYM.value:
        return "GYM"
    if str(room_type_value) == RoomType.MULTIPURPOSE.value:
        return "MPR"
    if str(room_type_value) == RoomType.OTHER.value:
        return "RM"
    return "ROOM"


def _compute_room_code_base(row: dict, index: int) -> str:
    prefix = _room_prefix(str(row.get("room_type") or RoomType.CLASSROOM.value), bool(row.get("is_lab")))
    section_fragment = _sanitize_room_code_fragment(row.get("assigned_section_id", ""))
    subject_fragment = _subject_code_fragment(list(row.get("supported_subject_ids", []) or []))
    name_fragment = _sanitize_room_code_fragment(str(row.get("name", "")).strip())

    if section_fragment and subject_fragment:
        base = f"{prefix}_{section_fragment}_{subject_fragment}"
    elif section_fragment:
        base = f"{prefix}_{section_fragment}"
    elif subject_fragment:
        base = f"{prefix}_{subject_fragment}"
    elif name_fragment:
        base = f"{prefix}_{name_fragment}"
    else:
        base = f"{prefix}_{index + 1}"
    return base


def _compute_room_ids(rows: list[dict]) -> list[str]:
    used_ids: set[str] = set()
    room_ids: list[str] = []
    for index, row in enumerate(rows):
        existing_id = str(row.get("id", "") or "").strip()
        if existing_id:
            candidate = existing_id
            suffix = 2
            while candidate in used_ids:
                candidate = f"{existing_id}_{suffix}"
                suffix += 1
            used_ids.add(candidate)
            room_ids.append(candidate)
            continue

        base = _compute_room_code_base(row, index)
        candidate = base
        suffix = 2
        while candidate in used_ids:
            candidate = f"{base}_{suffix}"
            suffix += 1
        used_ids.add(candidate)
        room_ids.append(candidate)
    return room_ids


def _subject_options_for_room(state_manager: StateManager, section_id: str) -> list[str]:
    subjects = list(state_manager.data.subjects)
    if not section_id:
        return [ALL_SUBJECTS_TOKEN] + [subject.id for subject in subjects]
    section = next((item for item in state_manager.data.sections if str(item.id) == str(section_id)), None)
    if section is None:
        return [ALL_SUBJECTS_TOKEN] + [subject.id for subject in subjects]
    school_type_value = (
        state_manager.data.school_type.value
        if hasattr(state_manager.data.school_type, "value")
        else str(state_manager.data.school_type or SchoolType.GYMNASIUM.value)
    )
    grade_subject_ids = set(get_default_hours(school_type_value, str(section.grade)).keys())
    filtered_subjects = [subject.id for subject in subjects if not grade_subject_ids or subject.id in grade_subject_ids]
    return [ALL_SUBJECTS_TOKEN] + filtered_subjects


def _format_subject_option(state_manager: StateManager, subject_id: str) -> str:
    if subject_id == ALL_SUBJECTS_TOKEN:
        return "Όλα τα μαθήματα"
    subject = next((item for item in state_manager.data.subjects if item.id == subject_id), None)
    if subject is None:
        return str(subject_id)
    return f"{subject.name} ({subject.id})"


def _normalize_room_row_for_save(row: dict, room_id: str) -> dict:
    usage_mode = str(row.get("usage_mode") or RoomUsageMode.GENERAL.value)
    assigned_section_id = str(row.get("assigned_section_id", "") or "").strip()
    selected_subject_ids = [item for item in list(row.get("supported_subject_ids", []) or []) if item and item != ALL_SUBJECTS_TOKEN]
    if usage_mode == RoomUsageMode.MIXED.value and not selected_subject_ids:
        usage_mode = RoomUsageMode.SECTION_HOME.value
    elif usage_mode == RoomUsageMode.SUBJECT_SPECIFIC.value and not selected_subject_ids:
        usage_mode = RoomUsageMode.GENERAL.value
    elif usage_mode == RoomUsageMode.GENERAL.value:
        assigned_section_id = ""
        selected_subject_ids = []
    elif usage_mode == RoomUsageMode.SECTION_HOME.value:
        selected_subject_ids = []
    elif usage_mode == RoomUsageMode.SUBJECT_SPECIFIC.value:
        assigned_section_id = ""

    return {
        "id": room_id,
        "name": str(row.get("name", "")).strip() or room_id,
        "room_type": str(row.get("room_type") or RoomType.CLASSROOM.value),
        "capacity": int(row.get("capacity") or 0) or None,
        "is_lab": bool(row.get("is_lab", False)),
        "usage_mode": usage_mode,
        "assigned_section_id": assigned_section_id or None,
        "supported_subject_ids": selected_subject_ids,
        "unavailable_slots": _parse_room_slots(row.get("unavailable_slots", "")),
    }


def _room_slots_to_text(slots) -> str:
    parts = []
    for slot in slots or []:
        try:
            parts.append(f"{slot.day.value}:{int(slot.period)}")
        except Exception:
            continue
    return ", ".join(parts)


def _parse_room_slots(text: str) -> list[TimeSlot]:
    results: list[TimeSlot] = []
    for token in str(text or "").split(","):
        token = token.strip()
        if not token or ":" not in token:
            continue
        day_value, period_value = token.split(":", 1)
        try:
            results.append(TimeSlot(day=Day(day_value.strip()), period=int(period_value.strip())))
        except Exception:
            continue
    return results


def render_school_settings_page(state_manager: StateManager):
    st.header("Ρυθμίσεις Σχολικής Μονάδας")

    with st.expander("Ταυτότητα Σχολείου", expanded=True):
        c1, c2 = st.columns([2, 1])
        current_school_type = state_manager.data.school_type
        current_school_type_value = (
            current_school_type.value if hasattr(current_school_type, "value") else str(current_school_type or SchoolType.GYMNASIUM.value)
        )
        school_type_options = [item.value for item in SchoolType]
        with c1:
            school_name = st.text_input("Όνομα Σχολείου", value=state_manager.data.school_name)
        with c2:
            school_type = st.selectbox(
                "Τύπος Σχολείου",
                options=school_type_options,
                index=school_type_options.index(current_school_type_value if current_school_type_value in school_type_options else SchoolType.GYMNASIUM.value),
            )
        if st.button("💾 Αποθήκευση Ταυτότητας & Εισαγωγή Προγράμματος", type="primary"):
            state_manager.data.school_name = school_name
            state_manager.data.school_type = SchoolType(school_type)
            state_manager.save_data(state_manager.data)
            state_manager.seed_defaults(school_type)
            st.success(f"Το σχολείο '{school_name}' αποθηκεύτηκε ως {school_type}.")
            st.rerun()

    with st.expander("Χρονικό Πλαίσιο Προγράμματος", expanded=True):
        day_options = Day.list()
        selected_days = st.multiselect(
            "Ημέρες διδασκαλίας",
            options=day_options,
            default=[day.value if hasattr(day, "value") else str(day) for day in state_manager.data.schedule_frame.days],
        )
        periods_per_day = st.number_input(
            "Ώρες ανά ημέρα",
            min_value=1,
            max_value=12,
            value=int(state_manager.data.schedule_frame.periods_per_day),
        )
        if st.button("Αποθήκευση Χρονικού Πλαισίου"):
            state_manager.data.days = [Day(day_value) for day_value in selected_days] or list(state_manager.data.schedule_frame.days)
            state_manager.data.periods_per_day = int(periods_per_day)
            state_manager.save_data(state_manager.data)
            st.success("Το χρονικό πλαίσιο αποθηκεύτηκε.")
            st.rerun()

    with st.expander("AI Assistant / Timetable agent", expanded=False):
        assistant_settings = state_manager.data.assistant_settings
        st.caption("OpenAI/Codex — σύνδεση με τον υπάρχοντα λογαριασμό σου.")
        codex_col_1, codex_col_2, codex_col_3 = st.columns(3)
        with codex_col_1:
            codex_require_auth0 = st.checkbox(
                "Auth0 identity/roles",
                value=bool(assistant_settings.codex_require_auth0),
                help="Προαιρετική app-user ταυτότητα/ρόλοι. Δεν μπλοκάρει το AI Assistant chat στο desktop app.",
                key="assistant_codex_require_auth0_setting",
            )
        with codex_col_2:
            codex_admin_write = st.checkbox(
                "Admin write mode",
                value=bool(assistant_settings.codex_admin_write),
                help="Οι admin χρήστες μπορούν να στέλνουν Codex turns σε workspace-write. Οι απλοί χρήστες μένουν read-only.",
                key="assistant_codex_admin_write_setting",
            )
        with codex_col_3:
            codex_allow_network = st.checkbox(
                "Admin network",
                value=bool(assistant_settings.codex_allow_network),
                help="Επιτρέπει δικτυακή πρόσβαση μόνο σε admin Codex turns.",
                key="assistant_codex_allow_network_setting",
            )
        st.info(
            "Το OpenAI/Codex χρησιμοποιεί ξεχωριστό official OpenAI / ChatGPT login flow. "
            "Το AI Assistant chat ανοίγει όπως σε LawCanvas/MathCanvas. Το Auth0 είναι προαιρετικό identity/roles layer, όχι assistant gate."
        )
        if st.button("💾 Αποθήκευση Ρυθμίσεων AI Assistant", key="save_assistant_settings_btn"):
            state_manager.data.assistant_settings = AssistantSettings(
                provider="codex_sdk_auth0",
                codex_require_auth0=codex_require_auth0,
                codex_admin_write=codex_admin_write,
                codex_allow_network=codex_allow_network,
            )
            state_manager.save_data(state_manager.data)
            st.success("Οι ρυθμίσεις AI Assistant αποθηκεύτηκαν.")
            st.rerun()

    st.divider()
    st.subheader("Διαχείριση Τμημάτων")
    st.caption("Βήμα 1: ορίστε τα βασικά τμήματα. Βήμα 2: φτιάξτε split groups. Βήμα 3: ελέγξτε την προεπισκόπηση και αποθηκεύστε.")
    sections_rows_state = _ensure_sections_editor_state(state_manager)
    sections_df = (
        pd.DataFrame(sections_rows_state)
        if sections_rows_state
        else pd.DataFrame(columns=["id", "name", "grade", "count"])
    )
    legacy_splits = detect_legacy_language_splits(state_manager.data.sections, assignments=state_manager.data.assignments)
    safe_legacy_splits = [item for item in legacy_splits if item.safe_to_migrate]
    blocked_legacy_splits = [item for item in legacy_splits if not item.safe_to_migrate]
    if legacy_splits:
        st.warning(
            "Βρέθηκαν legacy ξενόγλωσσα split sections τύπου `_FR/_DE`. "
            "Το πρόγραμμα συνεχίζει να τα διαβάζει, αλλά οι νέες καταχωρήσεις πρέπει να γίνονται ως teaching groups."
        )
        if safe_legacy_splits:
            safe_labels = ", ".join(split.base_section_id for split in safe_legacy_splits[:8])
            if len(safe_legacy_splits) > 8:
                safe_labels += f", ... (+{len(safe_legacy_splits) - 8})"
            st.caption(f"Έτοιμα για migration: {safe_labels}")
            if st.button("Μετατροπή Legacy FR/DE σε Teaching Groups", key="migrate_legacy_split_sections_btn"):
                migrated_rows, remapped_section_ids, _ = convert_legacy_language_sections(
                    state_manager.data.sections,
                    assignments=state_manager.data.assignments,
                )
                if remapped_section_ids:
                    state_manager.data.sections = [Section(**row) for row in migrated_rows]
                    for assignment in state_manager.data.assignments:
                        current_section_id = str(getattr(assignment, "section_id", "") or "")
                        if current_section_id in remapped_section_ids:
                            assignment.section_id = remapped_section_ids[current_section_id]
                    state_manager.data.assignments = [
                        Assignment(**assignment.model_dump())
                        if hasattr(assignment, "model_dump")
                        else Assignment(**assignment)
                        for assignment in state_manager.data.assignments
                    ]
                    state_manager.save_data(state_manager.data)
                    _set_sections_editor_state(_saved_sections_rows(state_manager))
                    _set_teaching_groups_editor_state(_saved_teaching_group_rows(state_manager))
                    st.success("Τα legacy ξενόγλωσσα sections μετατράπηκαν σε teaching groups.")
                    st.rerun()
        if blocked_legacy_splits:
            blocked_labels = ", ".join(split.base_section_id for split in blocked_legacy_splits[:8])
            if len(blocked_legacy_splits) > 8:
                blocked_labels += f", ... (+{len(blocked_legacy_splits) - 8})"
            st.info(
                "Κάποια legacy splits δεν μετατράπηκαν αυτόματα επειδή έχουν μη-2LANG αναθέσεις ή θέλουν έλεγχο: "
                f"{blocked_labels}."
            )

    st.markdown("#### Βήμα 1: Βασικά Τμήματα")
    with st.expander("Γρήγορη Δημιουργία Βασικών Τμημάτων", expanded=False):
        quick_grade_col, quick_students_col, quick_max_col = st.columns([1.0, 1.1, 1.0])
        with quick_grade_col:
            quick_grade = st.selectbox(
                "Τάξη",
                options=["1", "2", "3"],
                format_func=lambda value: {"1": "Α Τάξη", "2": "Β Τάξη", "3": "Γ Τάξη"}.get(value, value),
                key="quick_general_sections_grade",
            )
        with quick_students_col:
            quick_total_students = int(
                st.number_input(
                    "Σύνολο μαθητών",
                    min_value=0,
                    step=1,
                    value=0,
                    key="quick_general_sections_total_students",
                )
            )
        with quick_max_col:
            quick_max_students = int(
                st.number_input(
                    "Μέγιστο ανά τμήμα",
                    min_value=1,
                    step=1,
                    value=DEFAULT_MAX_STUDENTS_PER_SECTION,
                    key="quick_general_sections_max_size",
                )
            )

        quick_generated_rows = build_general_sections_for_grade(
            grade_num=quick_grade,
            total_students=quick_total_students,
            existing_section_rows=sections_rows_state,
            max_students_per_section=quick_max_students,
        )
        if quick_generated_rows:
            st.caption("Προεπισκόπηση generated βασικών τμημάτων")
            st.dataframe(
                pd.DataFrame(quick_generated_rows),
                use_container_width=True,
                hide_index=True,
                column_order=["id", "name", "grade", "count"],
            )
            if st.button("Προσθήκη / Ενημέρωση Στο Draft Τμημάτων", key="quick_general_sections_apply_btn", type="primary"):
                merged_general_rows = _merge_generated_general_sections(sections_rows_state, quick_generated_rows)
                _set_sections_draft_state([_general_section_editor_row(row) for row in merged_general_rows])
                st.rerun()
        else:
            st.info("Δώστε αριθμό μαθητών για να δημιουργηθεί προεπισκόπηση.")

    st.caption("Συμπληρώστε μόνο όνομα τμήματος, τάξη και αριθμό μαθητών. Ο κωδικός δημιουργείται αυτόματα και παραμένει κλειδωμένος.")
    edited_sections_df = st.data_editor(
        sections_df,
        column_config={
            "id": st.column_config.TextColumn("Κωδικός", help="Συμπληρώνεται αυτόματα μετά την εισαγωγή ονόματος και τάξης"),
            "name": st.column_config.TextColumn("Όνομα Τμήματος", help="Παράδειγμα: Α1 Γενικής", required=True),
            "grade": st.column_config.TextColumn("Τάξη", help="Παράδειγμα: 1, 2, 3 ή A, B, C ανάλογα με το μοντέλο σας", required=True),
            "count": st.column_config.NumberColumn("Αριθμός Μαθητών", help="Παράδειγμα: 24", min_value=0, step=1),
        },
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        key="sections_editor",
        disabled=["id"],
        column_order=["id", "name", "grade", "count"],
    )
    normalized_sections_rows = _sync_sections_editor_state(edited_sections_df)
    raw_section_ids = [str(value).strip() for value in edited_sections_df.get("id", pd.Series(dtype=str)).fillna("").tolist()]
    normalized_section_ids = [str(row.get("id", "")).strip() for row in normalized_sections_rows]
    if raw_section_ids != normalized_section_ids:
        st.rerun()

    st.markdown("#### Βήμα 2: Ομάδες Διδασκαλίας / Split Sets")
    st.caption(
        "Χρησιμοποιήστε πρώτα τον γρήγορο builder και μόνο αν χρειάζεται περάστε στην προχωρημένη επεξεργασία. "
        "Το ίδιο `parallel_group_id` σημαίνει ότι οι ομάδες πρέπει να προγραμματίζονται την ίδια ώρα."
    )
    _ensure_teaching_groups_editor_state(state_manager)
    subject_names = _subject_name_by_id(state_manager)
    section_pool = _draft_general_sections(normalized_sections_rows)
    section_name_by_id = {str(section.id): str(section.name) for section in section_pool}
    subject_options = [str(subject.id) for subject in state_manager.data.subjects]
    draft_teaching_group_rows = _draft_teaching_group_section_rows()

    metrics_col1, metrics_col2, metrics_col3 = st.columns(3)
    with metrics_col1:
        st.metric("Ομάδες στο σχέδιο", len(draft_teaching_group_rows))
    with metrics_col2:
        st.metric(
            "Parallel sets",
            len({str(row.get("parallel_group_id", "")).strip() for row in draft_teaching_group_rows if str(row.get("parallel_group_id", "")).strip()}),
        )
    with metrics_col3:
        st.metric(
            "Τμήματα που καλύπτονται",
            len({section_id for row in draft_teaching_group_rows for section_id in list(row.get("member_section_ids", []) or [])}),
        )

    reset_groups_col, clear_groups_col = st.columns(2)
    with reset_groups_col:
        if st.button("↺ Επαναφορά Ομάδων στις Αποθηκευμένες", key="reset_teaching_groups_draft_btn"):
            _set_teaching_groups_editor_state(_saved_teaching_group_rows(state_manager))
            st.rerun()
    with clear_groups_col:
        if st.button("🧹 Καθαρισμός Σχεδίου Ομάδων", key="clear_teaching_groups_draft_btn"):
            _set_teaching_group_draft_rows([])
            st.rerun()

    quick_builder_tab, overview_tab, advanced_tab = st.tabs(
        ["Γρήγορη Δημιουργία", "Επισκόπηση Ομάδων", "Προχωρημένη Επεξεργασία"]
    )

    with quick_builder_tab:
        if not section_pool:
            st.info("Συμπληρώστε πρώτα τα βασικά τμήματα και μετά δημιουργήστε ομάδες διδασκαλίας.")
        else:
            st.markdown(
                "1. Επιλέξτε την περίπτωση.\n"
                "2. Διαλέξτε ποια βασικά τμήματα συμμετέχουν.\n"
                "3. Ελέγξτε την προεπισκόπηση και προσθέστε τις ομάδες στο σχέδιο."
            )
            preset = st.radio(
                "Τύπος ομάδας",
                options=list(TEACHING_GROUP_PRESET_LABELS.keys()),
                format_func=lambda key: TEACHING_GROUP_PRESET_LABELS.get(key, key),
                horizontal=True,
                key="teaching_group_builder_preset",
            )
            st.info(_teaching_group_builder_help(preset))
            selected_member_ids = st.multiselect(
                "Βασικά τμήματα που χωρίζονται ή ενώνονται",
                options=[str(section.id) for section in section_pool],
                format_func=lambda section_id: _format_section_option(
                    next(section for section in section_pool if str(section.id) == str(section_id))
                ),
                help=(
                    "Επιλέξτε μόνο τα βασικά τμήματα του σχολείου, π.χ. Β1, Β2. "
                    "Τα τεχνικά split ids ξένων γλωσσών δεν εμφανίζονται εδώ."
                ),
                key="teaching_group_builder_members",
            )
            selected_member_sections = _selected_draft_sections(section_pool, selected_member_ids)
            selected_grades = sorted({str(section.grade) for section in selected_member_sections if str(section.grade)})
            total_students = sum(max(int(getattr(section, "count", 0) or 0), 0) for section in selected_member_sections)
            same_grade = len(selected_grades) <= 1

            builder_info_col1, builder_info_col2, builder_info_col3 = st.columns(3)
            with builder_info_col1:
                st.metric("Επιλεγμένα τμήματα", len(selected_member_sections))
            with builder_info_col2:
                st.metric("Σύνολο μαθητών", total_students)
            with builder_info_col3:
                st.metric("Τάξη", selected_grades[0] if len(selected_grades) == 1 else "Μικτή")

            if selected_member_sections and not same_grade:
                st.warning("Ο γρήγορος builder δουλεύει μόνο με τμήματα της ίδιας τάξης. Χρησιμοποιήστε την προχωρημένη επεξεργασία μόνο αν είναι απολύτως απαραίτητο.")

            single_subject_id = ""
            single_group_name = ""
            single_group_count = total_students
            language_parallel_group_id = default_parallel_group_id("LANG", selected_member_ids) if selected_member_ids else ""
            language_counts = split_student_counts_evenly(total_students, 2)
            stem_parallel_group_id = default_parallel_group_id("STEM", selected_member_ids) if selected_member_ids else ""
            stem_counts = split_student_counts_evenly(total_students, 2)
            custom_parallel_group_id = default_parallel_group_id("SPLIT", selected_member_ids) if selected_member_ids else ""
            custom_group_specs: list[dict] = []
            custom_counts: list[int] = []

            if preset == TEACHING_GROUP_PRESET_SINGLE:
                single_left, single_right = st.columns([1.2, 1.0])
                with single_left:
                    if subject_options:
                        single_subject_id = st.selectbox(
                            "Μάθημα της κοινής ομάδας",
                            options=subject_options,
                            format_func=lambda subject_id: _format_subject_option_label(subject_id, subject_names),
                            key="teaching_group_builder_single_subject",
                        )
                    else:
                        st.info("Δεν υπάρχουν ακόμη διαθέσιμα μαθήματα.")
                with single_right:
                    single_group_name = st.text_input(
                        "Όνομα ομάδας",
                        value="",
                        placeholder="π.χ. A1+A2 Εργαστήρια Δεξιοτήτων",
                        key="teaching_group_builder_single_name",
                    )
                single_group_count = int(
                    st.number_input(
                        "Μαθητές στην κοινή ομάδα",
                        min_value=0,
                        step=1,
                        value=int(total_students),
                        key="teaching_group_builder_single_count",
                    )
                )

            elif preset == TEACHING_GROUP_PRESET_LANGUAGE:
                language_parallel_group_id = st.text_input(
                    "Κωδικός parallel set",
                    value=language_parallel_group_id,
                    help="Οι ομάδες Γαλλικών και Γερμανικών με ίδιο κωδικό θα μπαίνουν την ίδια ώρα.",
                    key="teaching_group_builder_language_parallel",
                )
                language_col1, language_col2 = st.columns(2)
                with language_col1:
                    french_count = int(
                        st.number_input(
                            "Μαθητές Γαλλικών",
                            min_value=0,
                            step=1,
                            value=int(language_counts[0] if len(language_counts) > 0 else 0),
                            key="teaching_group_builder_language_fr_count",
                        )
                    )
                with language_col2:
                    german_count = int(
                        st.number_input(
                            "Μαθητές Γερμανικών",
                            min_value=0,
                            step=1,
                            value=int(language_counts[1] if len(language_counts) > 1 else 0),
                            key="teaching_group_builder_language_de_count",
                        )
                    )
                language_counts = [french_count, german_count]
                if total_students and sum(language_counts) != total_students:
                    st.warning(
                        f"Οι ομάδες Γαλλικών/Γερμανικών έχουν σύνολο {sum(language_counts)} μαθητές ενώ τα επιλεγμένα τμήματα έχουν {total_students}."
                    )

            elif preset == TEACHING_GROUP_PRESET_STEM:
                stem_parallel_group_id = st.text_input(
                    "Κωδικός parallel set",
                    value=stem_parallel_group_id,
                    help="Οι ομάδες Τεχνολογίας και Πληροφορικής θα προγραμματίζονται την ίδια ώρα.",
                    key="teaching_group_builder_stem_parallel",
                )
                stem_col1, stem_col2 = st.columns(2)
                with stem_col1:
                    tech_count = int(
                        st.number_input(
                            "Μαθητές Τεχνολογίας",
                            min_value=0,
                            step=1,
                            value=int(stem_counts[0] if len(stem_counts) > 0 else 0),
                            key="teaching_group_builder_stem_tech_count",
                        )
                    )
                with stem_col2:
                    it_count = int(
                        st.number_input(
                            "Μαθητές Πληροφορικής",
                            min_value=0,
                            step=1,
                            value=int(stem_counts[1] if len(stem_counts) > 1 else 0),
                            key="teaching_group_builder_stem_it_count",
                        )
                    )
                stem_counts = [tech_count, it_count]
                if total_students and sum(stem_counts) != total_students:
                    st.warning(
                        f"Οι ομάδες Τεχνολογίας/Πληροφορικής έχουν σύνολο {sum(stem_counts)} μαθητές ενώ τα επιλεγμένα τμήματα έχουν {total_students}."
                    )

            elif preset == TEACHING_GROUP_PRESET_CUSTOM:
                if not subject_options:
                    st.info("Δεν υπάρχουν ακόμη διαθέσιμα μαθήματα.")
                else:
                    custom_group_count = int(
                        st.number_input(
                            "Πόσες παράλληλες ομάδες θέλετε;",
                            min_value=2,
                            max_value=4,
                            step=1,
                            value=2,
                            key="teaching_group_builder_custom_group_count",
                        )
                    )
                    custom_parallel_group_id = st.text_input(
                        "Κωδικός parallel set",
                        value=custom_parallel_group_id,
                        key="teaching_group_builder_custom_parallel",
                    )
                    default_custom_counts = split_student_counts_evenly(total_students, custom_group_count)
                    for index in range(custom_group_count):
                        st.markdown(f"**Ομάδα {index + 1}**")
                        group_col1, group_col2, group_col3 = st.columns([1.2, 1.2, 0.8])
                        with group_col1:
                            subject_id = st.selectbox(
                                "Μάθημα",
                                options=subject_options,
                                format_func=lambda item: _format_subject_option_label(item, subject_names),
                                key=f"teaching_group_builder_custom_subject_{index}",
                            )
                        with group_col2:
                            default_label = subject_names.get(subject_id, subject_id)
                            label = st.text_input(
                                "Ετικέτα ομάδας",
                                value=default_label,
                                key=f"teaching_group_builder_custom_label_{index}",
                            )
                        with group_col3:
                            count = int(
                                st.number_input(
                                    "Μαθητές",
                                    min_value=0,
                                    step=1,
                                    value=int(default_custom_counts[index] if index < len(default_custom_counts) else 0),
                                    key=f"teaching_group_builder_custom_count_{index}",
                                )
                            )
                        custom_group_specs.append(
                            {
                                "subject_id": subject_id,
                                "label": str(label or subject_names.get(subject_id, subject_id)).strip(),
                            }
                        )
                        custom_counts.append(count)
                    if total_students and sum(custom_counts) != total_students:
                        st.warning(
                            f"Οι custom ομάδες έχουν σύνολο {sum(custom_counts)} μαθητές ενώ τα επιλεγμένα τμήματα έχουν {total_students}."
                        )

            preview_rows = []
            builder_has_required_inputs = bool(selected_member_sections and same_grade)
            if preset == TEACHING_GROUP_PRESET_SINGLE:
                builder_has_required_inputs = builder_has_required_inputs and bool(single_subject_id)
            elif preset == TEACHING_GROUP_PRESET_CUSTOM:
                builder_has_required_inputs = builder_has_required_inputs and bool(custom_group_specs) and all(
                    str(spec.get("subject_id", "") or "").strip() for spec in custom_group_specs
                )

            if builder_has_required_inputs:
                preview_rows = _build_teaching_group_preview_rows(
                    preset,
                    member_sections=selected_member_sections,
                    subject_id=single_subject_id,
                    subject_name=subject_names.get(single_subject_id, single_subject_id),
                    single_group_name=single_group_name,
                    single_group_count=single_group_count,
                    language_parallel_group_id=language_parallel_group_id,
                    language_counts=language_counts,
                    stem_parallel_group_id=stem_parallel_group_id,
                    stem_counts=stem_counts,
                    custom_parallel_group_id=custom_parallel_group_id,
                    custom_group_specs=custom_group_specs,
                    custom_counts=custom_counts,
                )

            st.markdown("##### Προεπισκόπηση")
            if preview_rows:
                for row in preview_rows:
                    _render_teaching_group_card(
                        row,
                        subject_names=subject_names,
                        section_name_by_id=section_name_by_id,
                    )
            else:
                st.info("Επιλέξτε τμήματα και συμπληρώστε τα απαιτούμενα πεδία για να δείτε προεπισκόπηση.")

            existing_draft_rows = _draft_teaching_group_section_rows()
            conflicting_indices = _find_conflicting_teaching_group_draft_indices(existing_draft_rows, preview_rows)
            replace_conflicting_groups = bool(conflicting_indices)
            if conflicting_indices:
                conflicting_labels = ", ".join(
                    str(existing_draft_rows[index].get("name") or existing_draft_rows[index].get("id") or f"Ομάδα {index + 1}")
                    for index in sorted(conflicting_indices)
                )
                st.warning(
                    "Η νέα προεπισκόπηση συγκρούεται με ήδη υπάρχουσες ομάδες του ίδιου split family. "
                    f"Θα χρειαστεί αντικατάσταση των: {conflicting_labels}"
                )
                replace_conflicting_groups = st.checkbox(
                    "Αντικατάσταση conflicting groups στο σχέδιο",
                    value=True,
                    key=f"teaching_group_builder_replace_conflicts_{preset}",
                    help="Χρησιμοποίησέ το όταν θες να ενώσεις ή να ξαναστήσεις groups χωρίς να σβήνεις πρώτα τα παλιά ένα-ένα.",
                )

            if st.button(
                "➕ Προσθήκη / Αντικατάσταση στο Σχέδιο",
                type="primary",
                disabled=not bool(preview_rows),
                key="teaching_group_builder_add_btn",
            ):
                next_rows = list(existing_draft_rows)
                if conflicting_indices and replace_conflicting_groups:
                    next_rows = [
                        row
                        for index, row in enumerate(existing_draft_rows)
                        if index not in conflicting_indices
                    ]
                _set_teaching_group_draft_rows(next_rows + list(preview_rows or []))
                st.rerun()

    with overview_tab:
        draft_teaching_group_rows = _draft_teaching_group_section_rows()
        if not draft_teaching_group_rows:
            st.info("Δεν υπάρχουν ακόμη teaching groups στο σχέδιο.")
        else:
            grouped_rows: dict[str, list[tuple[int, dict]]] = defaultdict(list)
            for index, row in enumerate(draft_teaching_group_rows):
                parallel_group_id = str(row.get("parallel_group_id", "") or "").strip()
                group_key = parallel_group_id or f"SINGLE::{row.get('id', '') or index}"
                grouped_rows[group_key].append((index, row))

            for group_key, indexed_rows in grouped_rows.items():
                parallel_group_id = str(indexed_rows[0][1].get("parallel_group_id", "") or "").strip()
                header_left, header_right = st.columns([1.6, 0.8])
                with header_left:
                    if parallel_group_id:
                        st.markdown(f"**Parallel set `{parallel_group_id}`**")
                        st.caption("Οι παρακάτω ομάδες θα δεσμεύουν τα ίδια τμήματα και θα μπαίνουν την ίδια ώρα.")
                    else:
                        st.markdown("**Μεμονωμένη ομάδα διδασκαλίας**")
                with header_right:
                    remove_label = "🗑 Αφαίρεση set" if parallel_group_id and len(indexed_rows) > 1 else "🗑 Αφαίρεση ομάδας"
                    if st.button(remove_label, key=f"remove_teaching_group_set_{group_key}"):
                        _remove_teaching_group_draft_indices({index for index, _ in indexed_rows})
                        st.rerun()

                for index, row in indexed_rows:
                    row_left, row_right = st.columns([1.8, 0.4])
                    with row_left:
                        _render_teaching_group_card(
                            row,
                            subject_names=subject_names,
                            section_name_by_id=section_name_by_id,
                        )
                    with row_right:
                        if parallel_group_id and len(indexed_rows) > 1:
                            if st.button("Αφαίρεση μόνο αυτής", key=f"remove_teaching_group_row_{group_key}_{index}"):
                                _remove_teaching_group_draft_indices({index})
                                st.rerun()
                st.divider()

    with advanced_tab:
        st.caption(
            "Χρησιμοποιήστε την προχωρημένη επεξεργασία μόνο για ειδικές περιπτώσεις. "
            "Κανονικά οι περισσότερες ομάδες πρέπει να δημιουργούνται από τον builder."
        )
        teaching_group_rows_state = list(st.session_state.get(TEACHING_GROUPS_EDITOR_STATE_KEY, []) or [])
        teaching_groups_df = (
            pd.DataFrame(teaching_group_rows_state)
            if teaching_group_rows_state
            else pd.DataFrame(
                columns=["id", "name", "grade", "count", "member_section_ids", "parallel_group_id", "group_subject_ids"]
            )
        )
        edited_teaching_groups_df = st.data_editor(
            teaching_groups_df,
            column_config={
                "id": st.column_config.TextColumn("Κωδικός", help="Δημιουργείται αυτόματα και καλό είναι να μη αλλάζει."),
                "name": st.column_config.TextColumn("Όνομα Ομάδας", help="Παράδειγμα: A1+A2 Γαλλικά", required=True),
                "grade": st.column_config.TextColumn("Τάξη", help="Παράδειγμα: A, B, Γ", required=True),
                "count": st.column_config.NumberColumn("Μαθητές", help="Συνολικοί μαθητές της ομάδας", min_value=0, step=1),
                "member_section_ids": st.column_config.TextColumn("Μέλη Τμημάτων", help="Comma-separated: A1, A2", required=True),
                "parallel_group_id": st.column_config.TextColumn("Parallel Set", help="Ίδιο value για ομάδες που πρέπει να μπουν την ίδια ώρα."),
                "group_subject_ids": st.column_config.TextColumn("Μαθήματα", help="Comma-separated subject ids, π.χ. FR_GYM, DE_GYM ή TECH_GYM"),
            },
            num_rows="dynamic",
            use_container_width=True,
            hide_index=True,
            key="teaching_groups_editor",
            disabled=["id"],
            column_order=["id", "name", "grade", "count", "member_section_ids", "parallel_group_id", "group_subject_ids"],
        )
        normalized_teaching_group_rows = _sync_teaching_groups_editor_state(edited_teaching_groups_df)
        raw_group_ids = [str(value).strip() for value in edited_teaching_groups_df.get("id", pd.Series(dtype=str)).fillna("").tolist()]
        normalized_group_ids = [str(row.get("id", "")).strip() for row in normalized_teaching_group_rows]
        if raw_group_ids != normalized_group_ids:
            st.rerun()

    st.markdown("#### Βήμα 3: Αποθήκευση και Συγχρονισμός")
    if st.button("Αποθήκευση Τμημάτων και Ομάδων"):
        try:
            valid_general_rows = [
                row
                for row in normalized_sections_rows
                if any(str(row.get(field, "")).strip() for field in ("id", "name", "grade")) or int(row.get("count") or 0) > 0
            ]
            valid_teaching_group_rows = _draft_teaching_group_section_rows()

            if any(not str(row.get("name", "")).strip() for row in valid_general_rows):
                st.error("Κάθε τμήμα πρέπει να έχει όνομα.")
                return
            if any(not str(row.get("grade", "")).strip() for row in valid_general_rows):
                st.error("Κάθε τμήμα πρέπει να έχει τάξη.")
                return
            legacy_authoring_rows = [
                row
                for row in valid_general_rows
                if is_foreign_language_section(str(row.get("id", "") or ""), str(row.get("name", "") or ""))
            ]
            if legacy_authoring_rows:
                st.error("Τα legacy `_FR/_DE` sections δεν δημιουργούνται πλέον από εδώ. Χρησιμοποιήστε teaching groups.")
                return
            if any(not str(row.get("name", "")).strip() for row in valid_teaching_group_rows):
                st.error("Κάθε teaching group πρέπει να έχει όνομα.")
                return
            if any(not str(row.get("grade", "")).strip() for row in valid_teaching_group_rows):
                st.error("Κάθε teaching group πρέπει να έχει τάξη.")
                return
            if any(not list(row.get("member_section_ids", []) or []) for row in valid_teaching_group_rows):
                st.error("Κάθε teaching group πρέπει να έχει τουλάχιστον ένα member section.")
                return

            preserved_legacy_rows = [
                row
                for row in prepare_section_rows(state_manager.get_sections_df())
                if not bool(row.get("is_teaching_group"))
                and is_foreign_language_section(str(row.get("id", "") or ""), str(row.get("name", "") or ""))
            ]
            merged_rows = merge_section_rows(valid_general_rows + preserved_legacy_rows, valid_teaching_group_rows)
            state_manager.update_sections_from_dicts(merged_rows)
            _set_sections_editor_state(_saved_sections_rows(state_manager))
            _set_teaching_groups_editor_state(_saved_teaching_group_rows(state_manager))
            st.success("Τα τμήματα και οι ομάδες διδασκαλίας αποθηκεύτηκαν.")
            st.rerun()
        except Exception as exc:
            st.error(f"Σφάλμα: {exc}")

    st.divider()
    st.subheader("Αίθουσες")
    st.caption("Ορίστε απλά το όνομα, τη χρήση και όπου χρειάζεται το τμήμα ή τα μαθήματα. Ο κωδικός δημιουργείται αυτόματα.")
    with st.expander("Βοήθεια χρήσεων", expanded=False):
        st.markdown(
            "- `Γενικής χρήσης`: διαθέσιμη για όλα τα τμήματα και όλα τα μαθήματα.\n"
            "- `Σταθερή για τμήμα`: βασική αίθουσα συγκεκριμένου τμήματος.\n"
            "- `Ειδική για μαθήματα`: αίθουσα για συγκεκριμένα μαθήματα, π.χ. Μουσική ή Τεχνολογία.\n"
            "- `Μεικτή`: αίθουσα συγκεκριμένου τμήματος αλλά μόνο για επιλεγμένα μαθήματα."
        )
    room_rows_state = _ensure_room_editor_state(state_manager)
    add_col, reset_col = st.columns([1, 1])
    with add_col:
        if st.button("➕ Προσθήκη Αίθουσας", key="add_room_card_btn"):
            room_rows_state.append(_blank_room_editor_row())
            st.rerun()
    with reset_col:
        if st.button("↺ Επαναφορά στις Αποθηκευμένες", key="reset_room_card_btn"):
            _set_room_editor_state([_room_to_editor_row(room) for room in state_manager.data.rooms] or [_blank_room_editor_row()])
            st.rerun()

    section_options = [""] + [str(section.id) for section in state_manager.data.sections]
    section_names = {str(section.id): str(section.name) for section in state_manager.data.sections}

    for row in room_rows_state:
        ui_key = row["ui_key"]
        row["name"] = st.session_state.get(f"room_name_{ui_key}", row.get("name", ""))
        row["room_type"] = st.session_state.get(f"room_type_{ui_key}", row.get("room_type", RoomType.CLASSROOM.value))
        row["capacity"] = st.session_state.get(f"room_capacity_{ui_key}", int(row.get("capacity") or 0))
        row["is_lab"] = st.session_state.get(f"room_is_lab_{ui_key}", bool(row.get("is_lab", False)))
        row["usage_mode"] = st.session_state.get(f"room_usage_mode_{ui_key}", row.get("usage_mode", RoomUsageMode.GENERAL.value))
        row["assigned_section_id"] = st.session_state.get(f"room_section_{ui_key}", row.get("assigned_section_id", ""))
        row["unavailable_slots"] = st.session_state.get(f"room_unavailable_{ui_key}", row.get("unavailable_slots", ""))
        row["supported_subject_ids"] = list(
            st.session_state.get(f"room_subjects_{ui_key}", list(row.get("supported_subject_ids", []) or []))
        )
        if row["usage_mode"] == RoomUsageMode.GENERAL.value:
            row["assigned_section_id"] = ""
            row["supported_subject_ids"] = []
        elif row["usage_mode"] == RoomUsageMode.SECTION_HOME.value:
            row["supported_subject_ids"] = []
        elif row["usage_mode"] == RoomUsageMode.SUBJECT_SPECIFIC.value:
            row["assigned_section_id"] = ""

    generated_codes = _compute_room_ids(room_rows_state)
    remove_row_key = None
    for index, row in enumerate(room_rows_state):
        ui_key = row["ui_key"]
        generated_code = generated_codes[index]
        usage_mode = str(row.get("usage_mode") or RoomUsageMode.GENERAL.value)
        needs_section = usage_mode in {RoomUsageMode.SECTION_HOME.value, RoomUsageMode.MIXED.value}
        needs_subjects = usage_mode in {RoomUsageMode.SUBJECT_SPECIFIC.value, RoomUsageMode.MIXED.value}

        with st.container(border=True):
            st.markdown(f"**Αίθουσα {index + 1}**")
            primary_left, primary_mid, primary_right = st.columns([1.6, 1.0, 1.0])
            with primary_left:
                st.session_state.setdefault(f"room_name_{ui_key}", row.get("name", ""))
                row["name"] = st.text_input(
                    "Όνομα / Αριθμός",
                    key=f"room_name_{ui_key}",
                    placeholder="π.χ. 1 ή Εργαστήριο Πληροφορικής",
                )
            with primary_mid:
                st.session_state.setdefault(f"room_usage_mode_{ui_key}", usage_mode)
                row["usage_mode"] = st.selectbox(
                    "Χρήση",
                    options=list(ROOM_USAGE_LABELS.keys()),
                    format_func=lambda item: ROOM_USAGE_LABELS.get(item, item),
                    key=f"room_usage_mode_{ui_key}",
                )
            with primary_right:
                st.session_state.setdefault(f"room_type_{ui_key}", row.get("room_type", RoomType.CLASSROOM.value))
                row["room_type"] = st.selectbox(
                    "Τύπος",
                    options=[room_type.value for room_type in RoomType],
                    key=f"room_type_{ui_key}",
                )

            usage_mode = str(row.get("usage_mode") or RoomUsageMode.GENERAL.value)
            needs_section = usage_mode in {RoomUsageMode.SECTION_HOME.value, RoomUsageMode.MIXED.value}
            needs_subjects = usage_mode in {RoomUsageMode.SUBJECT_SPECIFIC.value, RoomUsageMode.MIXED.value}

            st.caption(f"Κωδικός: `{generated_code}`")

            secondary_columns = []
            if needs_section and needs_subjects:
                secondary_columns = st.columns([1.0, 1.6])
            elif needs_section or needs_subjects:
                secondary_columns = st.columns([1.0])

            if needs_section:
                section_col = secondary_columns[0]
                with section_col:
                    st.session_state.setdefault(f"room_section_{ui_key}", row.get("assigned_section_id", ""))
                    row["assigned_section_id"] = st.selectbox(
                        "Τμήμα",
                        options=section_options,
                        format_func=lambda item: "Επιλέξτε τμήμα" if item == "" else f"{item} - {section_names.get(item, item)}",
                        key=f"room_section_{ui_key}",
                    )
            else:
                st.session_state[f"room_section_{ui_key}"] = ""
                row["assigned_section_id"] = ""

            subject_options = _subject_options_for_room(state_manager, str(row.get("assigned_section_id", "") or ""))
            current_subjects = [item for item in list(row.get("supported_subject_ids", []) or []) if item in subject_options]
            if not needs_subjects:
                current_subjects = []
                st.session_state[f"room_subjects_{ui_key}"] = []
            else:
                previous_subjects = list(st.session_state.get(f"room_subjects_{ui_key}", current_subjects))
                sanitized_subjects = [item for item in previous_subjects if item in subject_options]
                if sanitized_subjects != previous_subjects:
                    st.session_state[f"room_subjects_{ui_key}"] = sanitized_subjects

            if needs_subjects:
                subject_col = secondary_columns[-1]
                with subject_col:
                    row["supported_subject_ids"] = st.multiselect(
                        "Μαθήματα",
                        options=subject_options,
                        default=list(st.session_state.get(f"room_subjects_{ui_key}", current_subjects)),
                        format_func=lambda item: _format_subject_option(state_manager, item),
                        key=f"room_subjects_{ui_key}",
                        placeholder="Όλα τα μαθήματα ή επιλεγμένα",
                    )
                    if ALL_SUBJECTS_TOKEN in row["supported_subject_ids"] and len(row["supported_subject_ids"]) > 1:
                        row["supported_subject_ids"] = [ALL_SUBJECTS_TOKEN]
                        st.session_state[f"room_subjects_{ui_key}"] = [ALL_SUBJECTS_TOKEN]
                    if row["assigned_section_id"]:
                        st.caption("Εμφανίζονται πρώτα τα μαθήματα της τάξης του επιλεγμένου τμήματος.")

            st.caption(_room_usage_help(usage_mode))

            with st.expander("Προαιρετικά", expanded=False):
                optional_left, optional_mid = st.columns([1.0, 1.4])
                with optional_left:
                    st.session_state.setdefault(f"room_capacity_{ui_key}", int(row.get("capacity") or 0))
                    row["capacity"] = st.number_input(
                        "Χωρητικότητα",
                        min_value=0,
                        step=1,
                        key=f"room_capacity_{ui_key}",
                    )
                    st.session_state.setdefault(f"room_is_lab_{ui_key}", bool(row.get("is_lab", False)))
                    row["is_lab"] = st.checkbox(
                        "Εργαστήριο",
                        key=f"room_is_lab_{ui_key}",
                    )
                with optional_mid:
                    st.session_state.setdefault(f"room_unavailable_{ui_key}", row.get("unavailable_slots", ""))
                    row["unavailable_slots"] = st.text_input(
                        "Μη διαθέσιμα slots",
                        key=f"room_unavailable_{ui_key}",
                        placeholder="π.χ. Monday:1, Tuesday:3",
                    )
                if st.button("🗑 Αφαίρεση Αίθουσας", key=f"remove_room_{ui_key}"):
                    remove_row_key = ui_key

    if remove_row_key is not None:
        st.session_state[ROOM_EDITOR_STATE_KEY] = [row for row in room_rows_state if row["ui_key"] != remove_row_key] or [_blank_room_editor_row()]
        st.rerun()

    if st.button("Αποθήκευση Αιθουσών"):
        try:
            rows = []
            room_rows_state = _ensure_room_editor_state(state_manager)
            room_codes = _compute_room_ids(room_rows_state)
            for row, room_code in zip(room_rows_state, room_codes):
                has_any_content = any(
                    [
                        str(row.get("name", "")).strip(),
                        str(row.get("assigned_section_id", "")).strip(),
                        list(row.get("supported_subject_ids", []) or []),
                        str(row.get("unavailable_slots", "")).strip(),
                    ]
                )
                if not has_any_content:
                    continue
                if not str(row.get("name", "")).strip():
                    raise ValueError("Κάθε αίθουσα πρέπει να έχει όνομα ή αριθμό.")
                rows.append(_normalize_room_row_for_save(row, room_code))
            state_manager.update_rooms_from_dicts(rows)
            _set_room_editor_state([_room_to_editor_row(room) for room in state_manager.data.rooms] or [_blank_room_editor_row()])
            st.success("Οι αίθουσες αποθηκεύτηκαν.")
            st.rerun()
        except Exception as exc:
            st.error(f"Σφάλμα αιθουσών: {exc}")

    st.divider()
    st.markdown("### 📥 Μαζική Εισαγωγή Τμημάτων από Excel")
    render_excel_upload_guide(
        title="Το αρχείο Excel για τμήματα πρέπει να έχει μία γραμμή ανά τμήμα.",
        required_columns=[
            ("name", "Το όνομα του τμήματος", "Α1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ"),
            ("grade", "Την τάξη του τμήματος", "1"),
        ],
        optional_columns=[
            ("count", "Τον αριθμό μαθητών του τμήματος", "24"),
            ("id", "Προαιρετικό κωδικό τμήματος. Αν λείπει, δημιουργείται αυτόματα", "A1"),
        ],
        notes=[
            "Ο κωδικός τμήματος κλειδώνει μετά την εισαγωγή για να μη σπάσουν αναθέσεις και πρόγραμμα.",
            "Αν λείπει το `count`, θα αποθηκευτεί `0` και ο έλεγχος δεδομένων θα το εμφανίσει ως έλλειψη.",
            "Η στήλη `grade` μπορεί να δοθεί ως `1`, `2`, `3` ή αντίστοιχη βαθμίδα που χρησιμοποιεί το σχολείο.",
        ],
        sample_lines=[
            "name,grade,count,id",
            "Α1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ,1,24,A1",
            "Α2 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ,1,25,",
        ],
    )
    uploaded_file = st.file_uploader("Επιλέξτε αρχείο Excel (.xlsx)", type=["xlsx"], key="sections_xlsx_uploader")
    if uploaded_file is not None:
        try:
            excel_df = pd.read_excel(uploaded_file)
            excel_df.columns = [column.lower().strip() for column in excel_df.columns]
            required = {"name", "grade"}
            if not required.issubset(excel_df.columns):
                st.error(f"Το αρχείο πρέπει να περιέχει τις στήλες: {required}")
            else:
                st.write("Προεπισκόπηση:")
                st.dataframe(
                    excel_df.head(),
                    use_container_width=True,
                    hide_index=True,
                    column_config=upload_preview_column_config(list(excel_df.columns)),
                )
                if st.button("Εισαγωγή Τμημάτων από Excel", key="import_sections_excel_btn"):
                    current_ids = {section.id for section in state_manager.data.sections}
                    final_rows = [section.model_dump(mode="json") for section in state_manager.data.sections]
                    added_count = 0
                    blocked_legacy_rows: list[str] = []
                    for row in excel_df.to_dict(orient="records"):
                        section_id = str(row.get("id", "")).strip()
                        if section_id and section_id in current_ids:
                            continue
                        section_name = str(row.get("name", "")).strip()
                        if is_foreign_language_section(section_id, section_name):
                            blocked_legacy_rows.append(section_name or section_id or "(χωρίς όνομα)")
                            continue
                        final_rows.append(
                            {
                                "id": section_id,
                                "name": section_name,
                                "grade": str(row.get("grade", "")).strip(),
                                "count": int(row.get("count")) if pd.notnull(row.get("count")) else 0,
                            }
                        )
                        if section_id:
                            current_ids.add(section_id)
                        added_count += 1
                    if added_count:
                        state_manager.update_sections_from_dicts(final_rows)
                    if blocked_legacy_rows:
                        sample = ", ".join(blocked_legacy_rows[:5])
                        if len(blocked_legacy_rows) > 5:
                            sample += f", ... (+{len(blocked_legacy_rows) - 5})"
                        st.warning(
                            "Παραλείφθηκαν legacy ξενόγλωσσα split rows από το Excel. "
                            "Δημιούργησέ τα ως teaching groups: "
                            f"{sample}"
                        )
                    st.success(f"Εισήχθησαν {added_count} νέα τμήματα.")
                    st.rerun()
        except Exception as exc:
            st.error(f"Σφάλμα κατά την ανάγνωση του αρχείου: {exc}")

    # --- Excel Export ---
    st.divider()
    st.markdown("### 📤 Εξαγωγή Δεδομένων")
    c_exp1, c_exp2 = st.columns(2)
    with c_exp1:
        if state_manager.data.sections:
            from src.services.excel_export import export_sections
            st.download_button(
                "📄 Εξαγωγή Τμημάτων",
                data=export_sections(state_manager.data),
                file_name="sections.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="export_sections_btn_settings",
            )
    with c_exp2:
        if state_manager.data.teachers:
            from src.services.excel_export import export_teachers
            st.download_button(
                "📄 Εξαγωγή Καθηγητών",
                data=export_teachers(state_manager.data),
                file_name="teachers.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="export_teachers_btn_settings",
            )
