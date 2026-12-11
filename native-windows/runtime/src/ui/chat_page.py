import traceback
import os
import re
import unicodedata
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, List, Optional, Tuple
from uuid import uuid4

import streamlit as st

from src.assistant_actions import apply_assistant_intent
from src.auth import (
    auth0_runtime_status,
    get_current_user,
    is_admin_user,
    is_local_dev_auth_enabled,
    logout,
)
from src.codex_agent_wrapper import CodexAgentWrapper
from src.data_models import ActionType, AssistantIntent
from src.nlp_engine import (
    CodexAssistantNLP,
    NLPConfigurationError,
    NLPDependencyError,
    NLPInferenceError,
)
from src.services.assistant_pending import AssistantPendingTask
from src.services.assistant_queries import (
    answer_data_query,
    looks_like_data_query as query_looks_like_data_query,
    looks_like_validation_query as query_looks_like_validation_query,
)
from src.services.assistant_deterministic import build_deterministic_intent
from src.services.assistant_followups import resolve_pending_followup_intent
from src.services.assistant_workflows import build_split_language_sections_intent
from src.services.entity_resolution import resolve_entity_from_items
from src.services.section_setup_service import (
    build_custom_teaching_groups,
    build_general_sections_for_grade,
    build_language_teaching_groups,
    build_stem_teaching_groups,
    upsert_section_rows,
)
from src.services.timetable_agent_instructions import build_timetable_agent_instruction_block
from src.solver_engine import (
    SchoolScheduler,
    SolverDependencyError,
    apply_solution_to_input,
)
from src.state_manager import StateManager
from src.split_language_logic import TWO_LANG_SUBJECT_ID


def _set_session_value(key: str, value: Any) -> None:
    try:
        st.session_state[key] = value
    except Exception:
        setattr(st.session_state, key, value)


def _ensure_chat_session_state() -> None:
    if "assistant_messages" not in st.session_state:
        st.session_state.assistant_messages = [
            {
                "role": "assistant",
                "content": "",
            }
        ]

    if "assistant_engine" not in st.session_state:
        st.session_state.assistant_engine = None

    if "assistant_engine_key" not in st.session_state:
        st.session_state.assistant_engine_key = None

    if "assistant_engine_error" not in st.session_state:
        st.session_state.assistant_engine_error = None

    if "sections_wizard_pending" not in st.session_state:
        _set_session_value("sections_wizard_pending", None)

    if "assistant_pending_change" not in st.session_state:
        st.session_state.assistant_pending_change = None

    if "assistant_preface_signature" not in st.session_state:
        st.session_state.assistant_preface_signature = None

    if "assistant_last_sections_recipe" not in st.session_state:
        _set_session_value("assistant_last_sections_recipe", None)

    if "assistant_pending_task" not in st.session_state:
        st.session_state.assistant_pending_task = None

    if "assistant_active_provider" not in st.session_state:
        st.session_state.assistant_active_provider = None

    if "codex_thread_id" not in st.session_state:
        st.session_state.codex_thread_id = None

    if "assistant_codex_sandbox_mode" not in st.session_state:
        st.session_state.assistant_codex_sandbox_mode = None

    if "assistant_codex_thread_owner" not in st.session_state:
        st.session_state.assistant_codex_thread_owner = None

    if "assistant_codex_status_loaded" not in st.session_state:
        st.session_state.assistant_codex_status_loaded = False

    if "assistant_prompt_nonce" not in st.session_state:
        st.session_state.assistant_prompt_nonce = 0

    if "assistant_conversations" not in st.session_state:
        st.session_state.assistant_conversations = []

    if "assistant_active_conversation_id" not in st.session_state:
        st.session_state.assistant_active_conversation_id = None

    if "assistant_history_open" not in st.session_state:
        st.session_state.assistant_history_open = False

    if "assistant_overlay_mode" not in st.session_state:
        st.session_state.assistant_overlay_mode = "live"


def _assistant_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _assistant_message_copy(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    copied: list[dict[str, str]] = []
    for message in messages or []:
        role = str((message or {}).get("role", "") or "").strip().lower()
        content = str((message or {}).get("content", "") or "").strip()
        if role not in {"assistant", "user"} or not content:
            continue
        copied.append({"role": role, "content": content})
    return copied


def _assistant_conversation_title(messages: list[dict[str, Any]]) -> str:
    for message in messages or []:
        if str((message or {}).get("role", "") or "").strip().lower() != "user":
            continue
        content = re.sub(r"\s+", " ", str((message or {}).get("content", "") or "")).strip()
        if content:
            return content[:54] + ("..." if len(content) > 54 else "")
    return "Νέα συνομιλία"


def _assistant_has_user_message(messages: list[dict[str, Any]]) -> bool:
    return any(str((message or {}).get("role", "") or "").strip().lower() == "user" for message in messages or [])


def _sync_active_assistant_conversation() -> None:
    messages = _assistant_message_copy(st.session_state.get("assistant_messages", []) or [])
    if not _assistant_has_user_message(messages):
        return

    conversations = st.session_state.get("assistant_conversations", []) or []
    active_id = st.session_state.get("assistant_active_conversation_id")
    now = _assistant_now_iso()
    title = _assistant_conversation_title(messages)

    for conversation in conversations:
        if conversation.get("id") != active_id:
            continue
        conversation["title"] = title
        conversation["messages"] = messages
        conversation["updated_at"] = now
        st.session_state.assistant_conversations = conversations
        return

    conversation_id = str(uuid4())
    conversations.append(
        {
            "id": conversation_id,
            "title": title,
            "messages": messages,
            "created_at": now,
            "updated_at": now,
        }
    )
    st.session_state.assistant_conversations = conversations
    st.session_state.assistant_active_conversation_id = conversation_id


def _reset_assistant_chat_messages(state_manager: StateManager) -> None:
    st.session_state.assistant_messages = [{"role": "assistant", "content": ""}]
    _set_session_value("sections_wizard_pending", None)
    _set_session_value("assistant_last_sections_recipe", None)
    _clear_pending_change()
    _clear_pending_task()
    _reset_codex_thread_context()
    st.session_state.assistant_preface_signature = None
    st.session_state.assistant_prompt_nonce = int(st.session_state.get("assistant_prompt_nonce", 0) or 0) + 1
    _sync_chat_preface_message(state_manager)


def _start_new_assistant_chat(state_manager: StateManager) -> None:
    _sync_active_assistant_conversation()
    st.session_state.assistant_active_conversation_id = None
    _reset_assistant_chat_messages(state_manager)


def _activate_assistant_conversation(conversation_id: str, state_manager: StateManager) -> bool:
    _sync_active_assistant_conversation()
    for conversation in st.session_state.get("assistant_conversations", []) or []:
        if conversation.get("id") != conversation_id:
            continue
        st.session_state.assistant_messages = _assistant_message_copy(conversation.get("messages", []) or [])
        if not st.session_state.assistant_messages:
            st.session_state.assistant_messages = [{"role": "assistant", "content": ""}]
        st.session_state.assistant_active_conversation_id = conversation_id
        _reset_codex_thread_context()
        st.session_state.assistant_prompt_nonce = int(st.session_state.get("assistant_prompt_nonce", 0) or 0) + 1
        _sync_chat_preface_message(state_manager)
        return True
    return False


def _delete_assistant_conversation(conversation_id: str, state_manager: StateManager) -> bool:
    conversations = st.session_state.get("assistant_conversations", []) or []
    remaining = [conversation for conversation in conversations if conversation.get("id") != conversation_id]
    if len(remaining) == len(conversations):
        return False
    st.session_state.assistant_conversations = remaining
    if st.session_state.get("assistant_active_conversation_id") == conversation_id:
        st.session_state.assistant_active_conversation_id = None
        _reset_assistant_chat_messages(state_manager)
    return True


def _clear_assistant_conversation(state_manager: StateManager) -> None:
    _sync_active_assistant_conversation()
    st.session_state.assistant_active_conversation_id = None
    _reset_assistant_chat_messages(state_manager)


def _render_assistant_conversation_controls(state_manager: StateManager, *, key_prefix: str) -> None:
    _sync_active_assistant_conversation()
    conversations = sorted(
        list(st.session_state.get("assistant_conversations", []) or []),
        key=lambda conversation: str(conversation.get("updated_at", "")),
        reverse=True,
    )
    if not conversations:
        st.info("Δεν υπάρχει ιστορικό. Οι προηγούμενες συνομιλίες θα εμφανίζονται εδώ όταν ανοίγεις νέο chat.")
        return
    active_id = st.session_state.get("assistant_active_conversation_id")
    for index, conversation in enumerate(conversations):
        conversation_id = str(conversation.get("id", ""))
        title = str(conversation.get("title", "") or "Συνομιλία")
        updated_at = str(conversation.get("updated_at", "") or "")
        active_marker = " · τρέχουσα" if conversation_id == active_id else ""
        with st.container(border=True):
            st.markdown(f"**{title}**{active_marker}")
            preview = ""
            for message in reversed(conversation.get("messages", []) or []):
                preview = str((message or {}).get("content", "") or "").strip()
                if preview:
                    break
            if preview:
                st.caption(preview[:140] + ("..." if len(preview) > 140 else ""))
            if updated_at:
                st.caption(updated_at)
            open_col, delete_col = st.columns([0.72, 0.28])
            with open_col:
                if st.button(
                    "Άνοιγμα",
                    key=f"{key_prefix}_open_history_{conversation_id}",
                    disabled=conversation_id == active_id,
                    use_container_width=True,
                ):
                    if _activate_assistant_conversation(conversation_id, state_manager):
                        st.session_state.assistant_overlay_mode = "live"
                        st.rerun()
            with delete_col:
                if st.button(
                    "🗑",
                    key=f"{key_prefix}_delete_history_{conversation_id}",
                    use_container_width=True,
                ):
                    if _delete_assistant_conversation(conversation_id, state_manager):
                        st.rerun()


def _set_assistant_overlay_mode(mode: str) -> None:
    st.session_state.assistant_overlay_mode = mode if mode in {"live", "history", "codex"} else "live"


def _render_assistant_overlay_toolbar(
    state_manager: StateManager,
    *,
    key_prefix: str,
    codex_ready: Optional[bool] = None,
) -> None:
    mode = str(st.session_state.get("assistant_overlay_mode", "live") or "live")
    st.markdown('<div class="timetable-assistant-drag-handle"></div>', unsafe_allow_html=True)
    title_col, live_col, history_col, codex_col, new_col = st.columns([1.8, 0.74, 0.86, 0.84, 0.68])
    with title_col:
        st.markdown("### Assistant")
    with live_col:
        if st.button("Live", key=f"{key_prefix}_mode_live", use_container_width=True, type="primary" if mode == "live" else "secondary"):
            _set_assistant_overlay_mode("live")
            st.rerun()
    with history_col:
        if st.button("History", key=f"{key_prefix}_mode_history", use_container_width=True, type="primary" if mode == "history" else "secondary"):
            _sync_active_assistant_conversation()
            _set_assistant_overlay_mode("history")
            st.rerun()
    with codex_col:
        codex_label = "Codex" if not codex_ready else "Codex ✓"
        if st.button(codex_label, key=f"{key_prefix}_mode_codex", use_container_width=True, type="primary" if mode == "codex" else "secondary"):
            _set_assistant_overlay_mode("codex")
            st.rerun()
    with new_col:
        if st.button("New", key=f"{key_prefix}_new_chat_btn", use_container_width=True):
            _start_new_assistant_chat(state_manager)
            _set_assistant_overlay_mode("live")
            st.rerun()


def _parse_grades_from_text(text: str) -> List[Tuple[str, str]]:
    t = _normalize_for_match(text)
    grade_map = {
        "1": ("1", "A"),
        "2": ("2", "B"),
        "3": ("3", "Γ"),
        "a": ("1", "A"),
        "b": ("2", "B"),
        "c": ("3", "Γ"),
        "α": ("1", "A"),
        "β": ("2", "B"),
        "γ": ("3", "Γ"),
    }

    grades: List[Tuple[int, str, str]] = []
    seen: set[str] = set()
    for match in re.finditer(r"[a-zα-ω0-9]+", t):
        token = match.group(0)
        if token not in grade_map:
            continue
        grade_num, grade_letter = grade_map[token]
        if grade_letter in seen:
            continue
        grades.append((match.start(), grade_num, grade_letter))
        seen.add(grade_letter)

    grades.sort(key=lambda item: item[0])
    return [(grade_num, grade_letter) for _, grade_num, grade_letter in grades]


def _parse_grade_from_text(text: str) -> Optional[Tuple[str, str]]:
    grades = _parse_grades_from_text(text)
    return grades[0] if grades else None


def _normalize_for_match(text: str) -> str:
    raw = (text or "").strip().lower()
    decomposed = unicodedata.normalize("NFD", raw)
    no_diacritics = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", no_diacritics)


def _parse_student_count(text: str) -> Optional[int]:
    matches = re.findall(r"\d+", text or "")
    if not matches:
        return None
    try:
        return int(matches[0])
    except Exception:
        return None


def _looks_like_room_context(text: str) -> bool:
    t = _normalize_for_match(text)
    return any(token in t for token in ["αιθουσ", "αίθουσ", "room"])


def _parse_sections_student_count(text: str) -> Optional[int]:
    t = _normalize_for_match(text)
    patterns = [
        r"(\d+)\s*μαθητ",
        r"μαθητ(?:ες|ων|ών)?\s*(?:ειναι|είναι|:|=)?\s*(\d+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, t)
        if match:
            try:
                return int(match.group(1))
            except Exception:
                return None
    return None


def _is_sections_creation_request(text: str) -> bool:
    t = _normalize_for_match(text)
    if _looks_like_room_context(text):
        return False
    has_sections_word = any(k in t for k in ["τμημ", "section", "sections"])
    has_create_word = any(k in t for k in ["δημιουργ", "φτιαξ", "create", "make"])
    has_grade = _parse_grade_from_text(text) is not None
    has_count = _parse_sections_student_count(text) is not None
    return (has_sections_word and has_create_word) or (has_sections_word and has_grade and has_count)


def _yes_no(text: str) -> Optional[bool]:
    t = _normalize_for_match(text)
    yes_tokens = ["ναι", "yes", "ok", "οκ", "βεβαια", "nai"]
    no_tokens = ["οχι", "όχι", "no", "oxi"]
    if any(tok in t for tok in yes_tokens):
        return True
    if any(tok in t for tok in no_tokens):
        return False
    return None


def _parse_language_choices(text: str) -> List[str]:
    t = _normalize_for_match(text)
    langs = []
    if any(k in t for k in ["γαλλ", "french", "fr"]):
        langs.append("FR")
    if any(k in t for k in ["γερμ", "german", "de"]):
        langs.append("DE")
    if any(k in t for k in ["και τα δυο", "και τα δύο", "both", "όλα", "ολα"]):
        langs = ["FR", "DE"]
    return sorted(list(set(langs)))


def _looks_like_same_sections_followup(text: str) -> bool:
    t = _normalize_for_match(text)
    if not _parse_grades_from_text(text):
        return False
    repeat_hints = [
        "κανε το ιδιο",
        "κάνε το ίδιο",
        "το ιδιο",
        "όπως πριν",
        "οπως πριν",
        "same",
        "same thing",
        "και για τη",
        "και για την",
        "και για το",
        "και για τον",
    ]
    return any(hint in t for hint in repeat_hints)


def _normalize_sections_recipe(recipe: Optional[dict]) -> Optional[dict]:
    if not isinstance(recipe, dict):
        return None
    include_foreign = recipe.get("include_foreign")
    if include_foreign is None:
        normalized_include_foreign = None
    else:
        normalized_include_foreign = bool(include_foreign)
    return {
        "create_general": True,
        "include_foreign": normalized_include_foreign,
        "languages": sorted(list(set(str(lang).upper() for lang in (recipe.get("languages") or []) if str(lang).strip()))),
    }


def _store_last_sections_recipe(recipe: Optional[dict]) -> None:
    _set_session_value("assistant_last_sections_recipe", _normalize_sections_recipe(recipe))


def _language_label(lang_code: str) -> str:
    return "Γαλλικά" if str(lang_code).upper() == "FR" else "Γερμανικά"


def _sections_recipe_summary(recipe: Optional[dict]) -> str:
    normalized_recipe = _normalize_sections_recipe(recipe)
    if not normalized_recipe:
        return "γενικά τμήματα"
    if normalized_recipe.get("include_foreign"):
        languages = normalized_recipe.get("languages") or []
        if languages:
            labels = ", ".join(_language_label(lang) for lang in languages)
            return f"γενικά τμήματα και ξενόγλωσσα ({labels})"
        return "γενικά τμήματα και ξενόγλωσσα"
    return "γενικά τμήματα"


def _sections_count_prompt(
    grade_letter: str,
    recipe: Optional[dict] = None,
    *,
    intro: str = "",
) -> str:
    intro_text = f"{intro}\n\n" if intro else ""
    recipe_text = ""
    normalized_recipe = _normalize_sections_recipe(recipe)
    if normalized_recipe and normalized_recipe.get("include_foreign") is not None:
        recipe_text = f" Θα εφαρμόσω το ίδιο setup ({_sections_recipe_summary(normalized_recipe)})."
    return f"{intro_text}Πόσοι μαθητές είναι στην {grade_letter} τάξη;{recipe_text}"


def _build_sections_queue(
    grades: List[Tuple[str, str]],
    recipe: Optional[dict] = None,
) -> Optional[dict]:
    if not grades:
        return None
    remaining = [
        {"grade_num": grade_num, "grade_letter": grade_letter}
        for grade_num, grade_letter in grades[1:]
    ]
    return {
        "mode": "await_student_count",
        "grade_num": grades[0][0],
        "grade_letter": grades[0][1],
        "remaining_grades": remaining,
        "recipe": _normalize_sections_recipe(recipe),
        "draft_general_rows": [],
        "draft_teaching_group_rows": [],
    }
def _wizard_draft_general_rows(pending: dict) -> list[dict]:
    return list(pending.get("draft_general_rows") or [])


def _wizard_draft_teaching_group_rows(pending: dict) -> list[dict]:
    return list(pending.get("draft_teaching_group_rows") or [])


def _wizard_current_general_rows(pending: dict) -> list[dict]:
    return list(pending.get("current_general_rows") or [])


def _wizard_all_general_rows(pending: dict) -> list[dict]:
    return upsert_section_rows(
        _wizard_draft_general_rows(pending),
        _wizard_current_general_rows(pending),
    )


def _wizard_available_section_ids(pending: dict) -> list[str]:
    return [str(row.get("id", "") or "").strip() for row in _wizard_all_general_rows(pending) if str(row.get("id", "") or "").strip()]


def _wizard_preview_text(pending: dict) -> str:
    general_rows = _wizard_draft_general_rows(pending)
    teaching_group_rows = _wizard_draft_teaching_group_rows(pending)
    lines = ["### Προεπισκόπηση Section Setup"]
    if general_rows:
        lines.append("Βασικά τμήματα:")
        for row in general_rows:
            lines.append(f"- {row.get('id')} ({row.get('name')}), μαθητές: {int(row.get('count', 0) or 0)}")
    if teaching_group_rows:
        lines.append("Teaching groups:")
        for row in teaching_group_rows:
            member_ids = ", ".join(list(row.get("member_section_ids", []) or [])) or "-"
            subject_ids = ", ".join(list(row.get("group_subject_ids", []) or [])) or "-"
            parallel_group_id = str(row.get("parallel_group_id", "") or "").strip() or "-"
            lines.append(
                f"- {row.get('name')} | μέλη: {member_ids} | μαθήματα: {subject_ids} | parallel set: {parallel_group_id} | μαθητές: {int(row.get('count', 0) or 0)}"
            )
    if len(lines) == 1:
        lines.append("- Δεν υπάρχει ακόμη draft setup.")
    return "\n".join(lines)


def _parse_split_type_choice(text: str) -> Optional[str]:
    normalized = _normalize_for_match(text)
    if any(token in normalized for token in ["ξενη γλωσσα", "ξένη γλώσσα", "γαλλ", "γερμ", "2lang", "foreign language"]):
        return "language"
    if any(token in normalized for token in ["τεχνολογ", "πληροφορ", "tech", "it"]):
        return "stem"
    if any(token in normalized for token in ["custom", "ιδιαιτερ", "ιδιαίτερ", "αλλο split", "άλλο split"]):
        return "custom"
    return None


def _parse_language_split_counts(text: str) -> dict[str, int]:
    normalized = _normalize_for_match(text)
    patterns = {
        "FR": r"(\d+)\s*(?:μαθητ(?:ες|ων|ών)?\s*)?(?:στα|σε)?\s*γαλλ",
        "DE": r"(\d+)\s*(?:μαθητ(?:ες|ων|ών)?\s*)?(?:στα|σε)?\s*γερμ",
    }
    counts: dict[str, int] = {}
    for code, pattern in patterns.items():
        match = re.search(pattern, normalized)
        if match:
            counts[code] = int(match.group(1))
    return counts


def _parse_stem_split_counts(text: str) -> dict[str, int]:
    normalized = _normalize_for_match(text)
    patterns = {
        "TECH": r"(\d+)\s*(?:μαθητ(?:ες|ων|ών)?\s*)?(?:στη|στην|σε)?\s*τεχνολογ",
        "IT": r"(\d+)\s*(?:μαθητ(?:ες|ων|ών)?\s*)?(?:στη|στην|σε)?\s*πληροφορ",
    }
    counts: dict[str, int] = {}
    for code, pattern in patterns.items():
        match = re.search(pattern, normalized)
        if match:
            counts[code] = int(match.group(1))
    return counts


def _parse_section_ids_from_text(text: str, available_ids: list[str]) -> list[str]:
    normalized = _normalize_for_match(text).upper().replace(" ", "")
    mapping = {"Α": "A", "A": "A", "Β": "B", "B": "B", "Γ": "Γ", "G": "Γ", "C": "Γ"}
    parsed: list[str] = []
    for match in re.finditer(r"([A-ZΑ-Ω])([0-9]{1,2})", normalized):
        section_id = f"{mapping.get(match.group(1), match.group(1))}{match.group(2)}"
        if section_id in available_ids and section_id not in parsed:
            parsed.append(section_id)
    for section_id in available_ids:
        normalized_id = _normalize_for_match(section_id).upper().replace(" ", "")
        if normalized_id and normalized_id in normalized and section_id not in parsed:
            parsed.append(section_id)
    return parsed


def _resolve_subject_from_text(text: str, subjects: list[object]):
    subject, _ = resolve_entity_from_items(text, subjects)
    return subject


def _build_pending_split_group_rows(
    *,
    split_type: str,
    member_rows: list[object],
    pending: dict,
    state_manager: StateManager,
) -> list[dict]:
    if split_type == "language":
        rows = build_language_teaching_groups(
            member_rows,
            french_count=int(pending.get("current_language_counts", {}).get("FR", 0) or 0),
            german_count=int(pending.get("current_language_counts", {}).get("DE", 0) or 0),
            parallel_group_id=str(pending.get("current_parallel_group_id", "") or "").strip() or None,
            existing_section_rows=_wizard_draft_general_rows(pending) + _wizard_draft_teaching_group_rows(pending),
        )
        for row in rows:
            row["group_subject_ids"] = [TWO_LANG_SUBJECT_ID]
        return rows
    if split_type == "stem":
        return build_stem_teaching_groups(
            member_rows,
            technology_count=int(pending.get("current_stem_counts", {}).get("TECH", 0) or 0),
            it_count=int(pending.get("current_stem_counts", {}).get("IT", 0) or 0),
            parallel_group_id=str(pending.get("current_parallel_group_id", "") or "").strip() or None,
            existing_section_rows=_wizard_draft_general_rows(pending) + _wizard_draft_teaching_group_rows(pending),
        )
    if split_type == "custom":
        return build_custom_teaching_groups(
            member_rows,
            custom_group_specs=list(pending.get("current_custom_group_specs") or []),
            custom_counts=list(pending.get("current_custom_counts") or []),
            parallel_group_id=str(pending.get("current_parallel_group_id", "") or "").strip() or None,
            existing_section_rows=_wizard_draft_general_rows(pending) + _wizard_draft_teaching_group_rows(pending),
        )
    return []


def _save_sections_wizard_draft(state_manager: StateManager, pending: dict) -> tuple[int, int]:
    merged_rows = upsert_section_rows(
        state_manager.get_sections_df(),
        _wizard_draft_general_rows(pending) + _wizard_draft_teaching_group_rows(pending),
    )
    state_manager.update_sections_from_dicts(merged_rows)
    return len(_wizard_draft_general_rows(pending)), len(_wizard_draft_teaching_group_rows(pending))


def _wizard_parse_count(text: str) -> Optional[int]:
    count = _parse_sections_student_count(text)
    if count is not None:
        return count
    matches = re.findall(r"\d+", text or "")
    if not matches:
        return None
    try:
        return int(matches[-1])
    except Exception:
        return None


def _wizard_general_rows_by_id(pending: dict) -> dict[str, dict]:
    return {
        str(row.get("id", "") or "").strip(): row
        for row in _wizard_all_general_rows(pending)
        if str(row.get("id", "") or "").strip()
    }


def _wizard_member_rows_from_ids(pending: dict, member_ids: list[str]) -> list[object]:
    rows_by_id = _wizard_general_rows_by_id(pending)
    return [SimpleNamespace(**rows_by_id[section_id]) for section_id in member_ids if section_id in rows_by_id]


def _wizard_member_total_students(member_rows: list[object]) -> int:
    return sum(max(int(getattr(row, "count", 0) or 0), 0) for row in list(member_rows or []))


def _wizard_append_general_rows(pending: dict, rows: list[dict]) -> dict:
    updated_pending = dict(pending)
    updated_pending["draft_general_rows"] = upsert_section_rows(
        _wizard_draft_general_rows(pending),
        rows,
    )
    updated_pending.pop("current_general_rows", None)
    updated_pending.pop("current_total_students", None)
    return updated_pending


def _wizard_append_teaching_group_rows(pending: dict, rows: list[dict]) -> dict:
    updated_pending = dict(pending)
    updated_pending["draft_teaching_group_rows"] = upsert_section_rows(
        _wizard_draft_teaching_group_rows(pending),
        rows,
    )
    return updated_pending


def _wizard_clear_split_state(pending: dict) -> dict:
    updated_pending = dict(pending)
    for key in [
        "current_split_type",
        "current_split_member_ids",
        "current_parallel_group_id",
        "current_language_counts",
        "current_stem_counts",
        "current_custom_group_count",
        "current_custom_group_specs",
        "current_custom_counts",
        "current_custom_index",
    ]:
        updated_pending.pop(key, None)
    return updated_pending


def _wizard_reply_with_preview(
    pending: dict,
    question: str,
    *,
    intro: str = "",
) -> str:
    parts = []
    if intro:
        parts.append(intro)
    parts.append(_wizard_preview_text(pending))
    parts.append(question)
    return "\n\n".join(part for part in parts if part)


def _wizard_added_split_rows_message(rows: list[dict]) -> str:
    if not rows:
        return "Δεν προστέθηκε split case."
    lines = ["Πρόσθεσα το split case στο draft:"]
    for row in rows:
        member_ids = ", ".join(list(row.get("member_section_ids", []) or [])) or "-"
        subject_ids = ", ".join(list(row.get("group_subject_ids", []) or [])) or "-"
        lines.append(
            f"- {row.get('name')} | μέλη: {member_ids} | μαθήματα: {subject_ids} | μαθητές: {int(row.get('count', 0) or 0)}"
        )
    return "\n".join(lines)


def _looks_like_mutating_request(text: str) -> bool:
    t = _normalize_for_match(text)
    mutating_verbs = [
        "δημιουργ",
        "φτιαξ",
        "προσθεσ",
        "ενημερω",
        "αλλαξ",
        "διαγραφ",
        "σβησ",
        "generate",
        "create",
        "update",
        "delete",
        "remove",
        "τρεξ",
        "run",
        "solve",
        "εφαρμο",
    ]
    has_mutation_verb = any(v in t for v in mutating_verbs)
    has_target = any(
        target in t
        for target in [
            "τμημ",
            "section",
            "καθηγητ",
            "teacher",
            "μαθημα",
            "subject",
            "αναθεσ",
            "assignment",
            "περιορισμ",
            "constraint",
            "προγραμμα",
            "schedule",
            "solver",
        ]
    )
    return has_mutation_verb and has_target


def _is_robotic_assistant_text(text: str) -> bool:
    normalized = _normalize_for_match(text)
    markers = [
        "ολοκληρωθηκε η επεξεργασια του αιτηματος",
        "δεν εντοπιστηκε εκτελεσιμη ενεργεια στο αιτημα",
        "καταλαβα το ερωτημα, αλλα δεν χρειαζεται καμια αλλαγη στα δεδομενα",
    ]
    return any(marker in normalized for marker in markers)


def _handle_small_talk(text: str) -> Optional[str]:
    t = re.sub(r"\s+", " ", _normalize_for_match(text)).strip()
    if not t:
        return "Σε ακούω. Πες μου τι θέλεις να κάνω στο πρόγραμμα."

    if _looks_like_mutating_request(text) or _looks_like_state_information_query(text):
        return None

    if any(token in t for token in ["γεια", "hello", "hi", "hey", "καλημερα", "καλησπερα", "καληνυχτα"]):
        return (
            "Γεια σου! Μπορούμε να μιλήσουμε φυσικά. "
            "Πες μου τι θέλεις να αλλάξουμε στο πρόγραμμα ή τι στοιχεία να σου δείξω."
        )

    if any(token in t for token in ["εισαι εδω", "εισαι εκει", "are you there"]):
        return (
            "Ναι, είμαι εδώ. Μπορείς να μου γράψεις κανονικά τι θέλεις να ελέγξω, "
            "να εξηγήσω ή να αλλάξουμε στο σχολικό πρόγραμμα."
        )

    if any(token in t for token in ["πως εισαι", "τι κανεις", "how are you", "what's up", "whats up"]):
        return "Είμαι έτοιμος να βοηθήσω. Πες μου τι θέλεις να αλλάξουμε ή να ελέγξουμε."

    if any(token in t for token in ["ευχαριστ", "thanks", "thank you", "θενξ"]):
        return "Παρακαλώ. Αν θέλεις, συνεχίζουμε με το επόμενο βήμα."

    if any(token in t for token in ["τι μπορεις", "help", "βοηθεια", "πως δουλευ", "πώς δουλευ"]):
        return (
            "Μπορώ να απαντήσω για τα δεδομένα και να προτείνω αλλαγές σε τμήματα, αναθέσεις, "
            "περιορισμούς και δημιουργία προγράμματος, πάντα με επιβεβαίωση πριν την εκτέλεση."
        )

    words = re.findall(r"[a-zα-ω0-9]+", t)
    if len(words) <= 3 and not any(ch.isdigit() for ch in t):
        return "Σε ακούω. Γράψε λίγο πιο συγκεκριμένα τι θέλεις να κάνω."

    return None


def _looks_like_validation_query(text: str) -> bool:
    return query_looks_like_validation_query(text)


def _build_natural_no_action_reply(
    prompt: str,
    state_manager: StateManager,
    assistant_text: str,
) -> str:
    info_reply = _handle_state_information_query(prompt, state_manager)
    if info_reply:
        return info_reply

    small_talk_reply = _handle_small_talk(prompt)
    if small_talk_reply:
        return small_talk_reply

    cleaned_assistant_text = (assistant_text or "").strip()
    if cleaned_assistant_text and not _is_robotic_assistant_text(cleaned_assistant_text):
        return cleaned_assistant_text

    if _looks_like_mutating_request(prompt):
        return (
            "Το κατάλαβα ως αίτημα αλλαγής, αλλά λείπουν λεπτομέρειες. "
            "Πες μου συγκεκριμένα τμήμα/καθηγητή/μάθημα και τι να αλλάξω."
        )

    return "Σε ακούω. Πες μου τι θέλεις να δούμε ή να αλλάξουμε."


def _looks_like_state_information_query(text: str) -> bool:
    return query_looks_like_data_query(text)


def _bulleted_preview(items: List[str], max_items: int = 15) -> str:
    if not items:
        return ""
    shown = items[:max_items]
    lines = [f"- {item}" for item in shown]
    remaining = len(items) - len(shown)
    if remaining > 0:
        lines.append(f"- ... και {remaining} ακόμη.")
    return "\n".join(lines)


def _build_data_quality_block(
    state_manager: StateManager,
    input_data=None,
    *,
    title: str = "### Έλεγχος δεδομένων",
    max_items_per_severity: int = 6,
    include_success_message: bool = False,
) -> str:
    return state_manager.get_validation_summary(
        input_data=input_data,
        title=title,
        max_items_per_severity=max_items_per_severity,
        include_success_message=include_success_message,
    )


def _build_chat_preface_message(state_manager: StateManager) -> tuple[str, str]:
    quality_block = _build_data_quality_block(
        state_manager,
        title="### Αυτόματος έλεγχος πριν τη συζήτηση",
        max_items_per_severity=8,
        include_success_message=True,
    )
    content = "\n\n".join(
        part
        for part in [
            (
                "Πριν ξεκινήσουμε, έκανα αυτόματο έλεγχο στα δεδομένα του σχολείου. "
                "Πρώτα σε ενημερώνω για τυχόν ελλείψεις και μετά συνεχίζουμε κανονικά τη συζήτηση."
            ),
            quality_block,
            (
                "Μπορείς τώρα να μου πεις να διορθώσουμε κάτι συγκεκριμένο ή να γράψεις "
                "`έλεγξε τα δεδομένα` για νέα αναλυτική αναφορά οποιαδήποτε στιγμή."
            ),
        ]
        if part
    )
    return content, quality_block


def _sync_chat_preface_message(state_manager: StateManager) -> None:
    content, quality_signature = _build_chat_preface_message(state_manager)
    current_signature = st.session_state.get("assistant_preface_signature")
    messages = st.session_state.get("assistant_messages", [])
    has_only_preface = len(messages) == 1 and messages[0].get("role") == "assistant"
    has_user_messages = any(message.get("role") == "user" for message in messages)
    if not messages:
        st.session_state.assistant_messages = [{"role": "assistant", "content": content}]
        st.session_state.assistant_preface_signature = quality_signature
        return
    if has_only_preface or (not has_user_messages and current_signature != quality_signature):
        if has_only_preface:
            st.session_state.assistant_messages[0]["content"] = content
        elif not any(message.get("content") == content for message in messages if message.get("role") == "assistant"):
            st.session_state.assistant_messages.insert(0, {"role": "assistant", "content": content})
        st.session_state.assistant_preface_signature = quality_signature


def _handle_state_information_query(
    prompt: str,
    state_manager: StateManager,
) -> Optional[str]:
    return answer_data_query(prompt, state_manager)
def _handle_sections_wizard(
    prompt: str,
    state_manager: StateManager,
) -> Optional[str]:
    pending = st.session_state.get("sections_wizard_pending")
    normalized_prompt = _normalize_for_match(prompt)

    if pending:
        if any(token in normalized_prompt for token in ["ακυρ", "cancel", "stop", "τερματ", "σταματα", "σταμάτα"]):
            _set_session_value("sections_wizard_pending", None)
            _set_session_value("assistant_last_sections_recipe", None)
            return "Ακύρωσα το draft section setup. Δεν αποθηκεύτηκε καμία αλλαγή."

        mode = pending.get("mode")
        if mode == "await_student_count":
            count = _wizard_parse_count(prompt)
            if count is None or count <= 0:
                return f"Πόσους μαθητές έχει η τάξη {pending['grade_letter']}; (γράψτε αριθμό)"
            generated_rows = build_general_sections_for_grade(
                grade_num=pending["grade_num"],
                total_students=count,
                existing_section_rows=state_manager.get_sections_df() + _wizard_draft_general_rows(pending),
            )
            updated_pending = _wizard_append_general_rows(pending, generated_rows)
            grade_lines = [
                f"Για την τάξη {pending['grade_letter']} προτείνω τα εξής βασικά τμήματα:"
            ]
            grade_lines.extend(
                f"- {row.get('id')} ({row.get('name')}), μαθητές: {int(row.get('count', 0) or 0)}"
                for row in generated_rows
            )
            remaining = list(updated_pending.get("remaining_grades") or [])
            if remaining:
                next_grade = remaining.pop(0)
                updated_pending["mode"] = "await_student_count"
                updated_pending["grade_num"] = next_grade["grade_num"]
                updated_pending["grade_letter"] = next_grade["grade_letter"]
                updated_pending["remaining_grades"] = remaining
                _set_session_value("sections_wizard_pending", updated_pending)
                return _wizard_reply_with_preview(
                    updated_pending,
                    f"Πόσους μαθητές έχει η τάξη {next_grade['grade_letter']}; (γράψτε αριθμό)",
                    intro="\n".join(grade_lines),
                )
            updated_pending["mode"] = "ask_split_yesno"
            updated_pending.pop("grade_num", None)
            updated_pending.pop("grade_letter", None)
            updated_pending.pop("remaining_grades", None)
            _set_session_value("sections_wizard_pending", updated_pending)
            return _wizard_reply_with_preview(
                updated_pending,
                (
                    "Υπάρχουν split περιπτώσεις για αυτά τα βασικά τμήματα; "
                    "Απάντησε με Ναι ή Όχι."
                ),
                intro="\n".join(grade_lines),
            )

        if mode == "ask_split_yesno":
            answer = _yes_no(prompt)
            if answer is None:
                return "Απάντησε με Ναι ή Όχι: υπάρχουν split περιπτώσεις που πρέπει να φτιάξω ως teaching groups;"
            if answer is False:
                updated_pending = _wizard_clear_split_state(pending)
                updated_pending["mode"] = "confirm_save"
                _set_session_value("sections_wizard_pending", updated_pending)
                return _wizard_reply_with_preview(
                    updated_pending,
                    "Να αποθηκεύσω το παραπάνω section setup; (Ναι/Όχι)",
                )

            updated_pending = _wizard_clear_split_state(pending)
            updated_pending["mode"] = "ask_split_type"
            _set_session_value("sections_wizard_pending", updated_pending)
            return (
                "Τι split θέλεις να προσθέσω;\n\n"
                "- `2η Ξένη Γλώσσα`\n"
                "- `Τεχνολογία / Πληροφορική`\n"
                "- `Custom split`\n\n"
                "Γράψε έναν από τους παραπάνω τύπους."
            )

        if mode == "ask_split_type":
            answer = _yes_no(prompt)
            if answer is False:
                updated_pending = _wizard_clear_split_state(pending)
                updated_pending["mode"] = "confirm_save"
                _set_session_value("sections_wizard_pending", updated_pending)
                return _wizard_reply_with_preview(
                    updated_pending,
                    "Να αποθηκεύσω το παραπάνω section setup; (Ναι/Όχι)",
                )
            split_type = _parse_split_type_choice(prompt)
            if split_type is None:
                return "Δεν κατάλαβα split type. Γράψε: `2η Ξένη Γλώσσα`, `Τεχνολογία / Πληροφορική` ή `Custom split`."
            updated_pending = _wizard_clear_split_state(pending)
            updated_pending["mode"] = "ask_split_members"
            updated_pending["current_split_type"] = split_type
            _set_session_value("sections_wizard_pending", updated_pending)
            available_ids = ", ".join(_wizard_available_section_ids(updated_pending)) or "-"
            return (
                f"Ποια βασικά τμήματα συμμετέχουν σε αυτό το split; Διαθέσιμα: {available_ids}.\n\n"
                "Γράψε π.χ. `A1 και A2` ή `B1`."
            )

        if mode == "ask_split_members":
            available_ids = _wizard_available_section_ids(pending)
            selected_member_ids = _parse_section_ids_from_text(prompt, available_ids)
            if not selected_member_ids:
                return f"Δεν κατάλαβα ποια βασικά τμήματα συμμετέχουν. Διαθέσιμα: {', '.join(available_ids) or '-'}."
            member_rows = _wizard_member_rows_from_ids(pending, selected_member_ids)
            member_grades = {str(getattr(row, "grade", "") or "").strip() for row in member_rows if str(getattr(row, "grade", "") or "").strip()}
            if len(member_grades) > 1:
                return "Όλα τα member sections του ίδιου split πρέπει να ανήκουν στην ίδια τάξη. Δώσε τμήματα από μία μόνο τάξη."

            split_type = str(pending.get("current_split_type") or "")
            updated_pending = dict(pending)
            updated_pending["current_split_member_ids"] = selected_member_ids
            updated_pending["current_parallel_group_id"] = ""
            if split_type == "language":
                updated_pending["mode"] = "ask_language_counts"
                _set_session_value("sections_wizard_pending", updated_pending)
                return (
                    "Πόσοι μαθητές πάνε σε Γαλλικά και πόσοι σε Γερμανικά;\n\n"
                    "Γράψε π.χ. `12 Γαλλικά, 11 Γερμανικά`."
                )
            if split_type == "stem":
                updated_pending["mode"] = "ask_stem_counts"
                _set_session_value("sections_wizard_pending", updated_pending)
                return (
                    "Πόσοι μαθητές πάνε σε Τεχνολογία και πόσοι σε Πληροφορική;\n\n"
                    "Γράψε π.χ. `12 Τεχνολογία, 12 Πληροφορική`."
                )
            updated_pending["mode"] = "ask_custom_group_count"
            _set_session_value("sections_wizard_pending", updated_pending)
            return "Πόσες παράλληλες custom ομάδες θέλεις να φτιάξω; (δώσε αριθμό 2-6)"

        if mode == "ask_language_counts":
            counts = _parse_language_split_counts(prompt)
            if "FR" not in counts or "DE" not in counts:
                return "Χρειάζομαι και τους δύο αριθμούς. Γράψε π.χ. `12 Γαλλικά, 11 Γερμανικά`."
            member_rows = _wizard_member_rows_from_ids(pending, list(pending.get("current_split_member_ids") or []))
            total_students = _wizard_member_total_students(member_rows)
            if total_students and (counts["FR"] + counts["DE"]) != total_students:
                return (
                    f"Οι ομάδες Γαλλικών/Γερμανικών πρέπει να αθροίζουν {total_students} μαθητές. "
                    f"Τώρα δώσατε {counts['FR'] + counts['DE']}."
                )
            updated_pending = dict(pending)
            updated_pending["current_language_counts"] = {"FR": counts["FR"], "DE": counts["DE"]}
            split_rows = _build_pending_split_group_rows(
                split_type="language",
                member_rows=member_rows,
                pending=updated_pending,
                state_manager=state_manager,
            )
            updated_pending = _wizard_append_teaching_group_rows(updated_pending, split_rows)
            updated_pending = _wizard_clear_split_state(updated_pending)
            updated_pending["mode"] = "ask_more_splits"
            _set_session_value("sections_wizard_pending", updated_pending)
            return _wizard_reply_with_preview(
                updated_pending,
                "Υπάρχει άλλη split περίπτωση; Απάντησε με Ναι ή Όχι.",
                intro=_wizard_added_split_rows_message(split_rows),
            )

        if mode == "ask_stem_counts":
            counts = _parse_stem_split_counts(prompt)
            if "TECH" not in counts or "IT" not in counts:
                return "Χρειάζομαι και τους δύο αριθμούς. Γράψε π.χ. `12 Τεχνολογία, 12 Πληροφορική`."
            member_rows = _wizard_member_rows_from_ids(pending, list(pending.get("current_split_member_ids") or []))
            total_students = _wizard_member_total_students(member_rows)
            if total_students and (counts["TECH"] + counts["IT"]) != total_students:
                return (
                    f"Οι ομάδες Τεχνολογίας/Πληροφορικής πρέπει να αθροίζουν {total_students} μαθητές. "
                    f"Τώρα δώσατε {counts['TECH'] + counts['IT']}."
                )
            updated_pending = dict(pending)
            updated_pending["current_stem_counts"] = {"TECH": counts["TECH"], "IT": counts["IT"]}
            split_rows = _build_pending_split_group_rows(
                split_type="stem",
                member_rows=member_rows,
                pending=updated_pending,
                state_manager=state_manager,
            )
            updated_pending = _wizard_append_teaching_group_rows(updated_pending, split_rows)
            updated_pending = _wizard_clear_split_state(updated_pending)
            updated_pending["mode"] = "ask_more_splits"
            _set_session_value("sections_wizard_pending", updated_pending)
            return _wizard_reply_with_preview(
                updated_pending,
                "Υπάρχει άλλη split περίπτωση; Απάντησε με Ναι ή Όχι.",
                intro=_wizard_added_split_rows_message(split_rows),
            )

        if mode == "ask_custom_group_count":
            group_count = _wizard_parse_count(prompt)
            if group_count is None or group_count < 2 or group_count > 6:
                return "Δώσε αριθμό custom ομάδων από 2 έως 6."
            updated_pending = dict(pending)
            updated_pending["mode"] = "ask_custom_group_spec"
            updated_pending["current_custom_group_count"] = group_count
            updated_pending["current_custom_group_specs"] = []
            updated_pending["current_custom_counts"] = []
            updated_pending["current_custom_index"] = 0
            _set_session_value("sections_wizard_pending", updated_pending)
            return f"Για την ομάδα 1/{group_count}, πες ποιο μάθημα είναι και πόσους μαθητές έχει."

        if mode == "ask_custom_group_spec":
            subject = _resolve_subject_from_text(prompt, state_manager.data.subjects)
            count = _wizard_parse_count(prompt)
            if subject is None or count is None or count <= 0:
                return (
                    "Για κάθε custom ομάδα χρειάζομαι μάθημα και αριθμό μαθητών. "
                    "Γράψε π.χ. `Μουσική 12`."
                )
            updated_pending = dict(pending)
            custom_group_specs = list(updated_pending.get("current_custom_group_specs") or [])
            custom_counts = list(updated_pending.get("current_custom_counts") or [])
            current_index = int(updated_pending.get("current_custom_index") or 0)
            custom_group_specs.append({"subject_id": subject.id, "label": subject.name})
            custom_counts.append(count)
            updated_pending["current_custom_group_specs"] = custom_group_specs
            updated_pending["current_custom_counts"] = custom_counts
            total_groups = int(updated_pending.get("current_custom_group_count") or len(custom_group_specs))
            if len(custom_group_specs) < total_groups:
                updated_pending["current_custom_index"] = current_index + 1
                _set_session_value("sections_wizard_pending", updated_pending)
                return f"Για την ομάδα {current_index + 2}/{total_groups}, πες ποιο μάθημα είναι και πόσους μαθητές έχει."

            member_rows = _wizard_member_rows_from_ids(pending, list(pending.get("current_split_member_ids") or []))
            total_students = _wizard_member_total_students(member_rows)
            if total_students and sum(custom_counts) != total_students:
                updated_pending = _wizard_clear_split_state(updated_pending)
                updated_pending["mode"] = "ask_split_type"
                _set_session_value("sections_wizard_pending", updated_pending)
                return (
                    f"Οι custom ομάδες αθροίζουν {sum(custom_counts)} μαθητές ενώ τα επιλεγμένα βασικά τμήματα έχουν {total_students}. "
                    "Δώσε ξανά το split από την αρχή."
                )

            split_rows = _build_pending_split_group_rows(
                split_type="custom",
                member_rows=member_rows,
                pending=updated_pending,
                state_manager=state_manager,
            )
            updated_pending = _wizard_append_teaching_group_rows(updated_pending, split_rows)
            updated_pending = _wizard_clear_split_state(updated_pending)
            updated_pending["mode"] = "ask_more_splits"
            _set_session_value("sections_wizard_pending", updated_pending)
            return _wizard_reply_with_preview(
                updated_pending,
                "Υπάρχει άλλη split περίπτωση; Απάντησε με Ναι ή Όχι.",
                intro=_wizard_added_split_rows_message(split_rows),
            )

        if mode == "ask_more_splits":
            answer = _yes_no(prompt)
            if answer is None:
                return "Απάντησε με Ναι ή Όχι: υπάρχει άλλη split περίπτωση;"
            if answer:
                updated_pending = _wizard_clear_split_state(pending)
                updated_pending["mode"] = "ask_split_type"
                _set_session_value("sections_wizard_pending", updated_pending)
                return (
                    "Τι split θέλεις να προσθέσω τώρα;\n\n"
                    "- `2η Ξένη Γλώσσα`\n"
                    "- `Τεχνολογία / Πληροφορική`\n"
                    "- `Custom split`"
                )
            updated_pending = _wizard_clear_split_state(pending)
            updated_pending["mode"] = "confirm_save"
            _set_session_value("sections_wizard_pending", updated_pending)
            return _wizard_reply_with_preview(
                updated_pending,
                "Να αποθηκεύσω το παραπάνω section setup; (Ναι/Όχι)",
            )

        if mode == "confirm_save":
            answer = _yes_no(prompt)
            if answer is None:
                return "Απάντησε με Ναι ή Όχι: να αποθηκεύσω το section setup;"
            if answer is False:
                _set_session_value("sections_wizard_pending", None)
                return "ΟΚ, κράτησα το preview μόνο στη συζήτηση και δεν αποθήκευσα αλλαγές."

            general_count, teaching_group_count = _save_sections_wizard_draft(state_manager, pending)
            _set_session_value("sections_wizard_pending", None)
            _set_session_value("assistant_last_sections_recipe", None)
            return (
                "Αποθηκεύτηκε το canonical section setup.\n\n"
                f"- Βασικά τμήματα: {general_count}\n"
                f"- Teaching groups: {teaching_group_count}"
            )

    grades = _parse_grades_from_text(prompt)
    if not _is_sections_creation_request(prompt):
        return None

    count = _wizard_parse_count(prompt)

    if not grades and count is None:
        return "Για δημιουργία τμημάτων γράψε τάξη και μαθητές, π.χ. 'Α γυμνασίου 74 μαθητές δημιούργησε τμήματα'."

    if not grades:
        return "Δεν κατάλαβα την τάξη. Πες μου αν είναι Α, Β ή Γ Γυμνασίου."

    if count is not None and len(grades) > 1:
        return (
            "Βλέπω ότι ζητάς τμήματα για περισσότερες από μία τάξεις, αλλά έδωσες μόνο έναν αριθμό μαθητών. "
            "Πες μου πόσους μαθητές έχει κάθε τάξη ξεχωριστά, ξεκινώντας από την πρώτη."
        )

    if count is None:
        _set_session_value("sections_wizard_pending", _build_sections_queue(grades))
        grade_letters = [grade_letter for _, grade_letter in grades]
        intro = ""
        if len(grade_letters) > 1:
            intro = f"Θα ξεκινήσω με τις τάξεις {', '.join(grade_letters)}."
        return _sections_count_prompt(grades[0][1], intro=intro)

    initial_pending = _build_sections_queue(grades) or {}
    generated_rows = build_general_sections_for_grade(
        grade_num=grades[0][0],
        total_students=count,
        existing_section_rows=state_manager.get_sections_df(),
    )
    initial_pending = _wizard_append_general_rows(initial_pending, generated_rows)
    remaining = list(initial_pending.get("remaining_grades") or [])
    grade_lines = [
        f"Ξεκινάω το draft setup για την τάξη {grades[0][1]} με τα εξής βασικά τμήματα:"
    ]
    grade_lines.extend(
        f"- {row.get('id')} ({row.get('name')}), μαθητές: {int(row.get('count', 0) or 0)}"
        for row in generated_rows
    )
    if remaining:
        next_grade = remaining.pop(0)
        initial_pending["mode"] = "await_student_count"
        initial_pending["grade_num"] = next_grade["grade_num"]
        initial_pending["grade_letter"] = next_grade["grade_letter"]
        initial_pending["remaining_grades"] = remaining
        _set_session_value("sections_wizard_pending", initial_pending)
        return _wizard_reply_with_preview(
            initial_pending,
            f"Πόσους μαθητές έχει η τάξη {next_grade['grade_letter']}; (γράψτε αριθμό)",
            intro="\n".join(grade_lines),
        )

    initial_pending["mode"] = "ask_split_yesno"
    initial_pending.pop("grade_num", None)
    initial_pending.pop("grade_letter", None)
    initial_pending.pop("remaining_grades", None)
    _set_session_value("sections_wizard_pending", initial_pending)
    return _wizard_reply_with_preview(
        initial_pending,
        "Υπάρχουν split περιπτώσεις για αυτά τα βασικά τμήματα; Απάντησε με Ναι ή Όχι.",
        intro="\n".join(grade_lines),
    )


def _format_list(title: str, items: list) -> str:
    if not items:
        return ""
    lines = [f"{title}"]
    for item in items:
        lines.append(f"- {item}")
    return "\n".join(lines)


def _clear_pending_change() -> None:
    st.session_state.assistant_pending_change = None


def _clear_pending_task() -> None:
    st.session_state.assistant_pending_task = None


def _set_pending_task(
    *,
    original_prompt: str,
    clarification_question: str,
    intent: Optional[AssistantIntent] = None,
    kind: str = "llm_clarification",
) -> None:
    task = AssistantPendingTask(
        kind=kind,
        original_prompt=original_prompt,
        clarification_question=clarification_question,
        raw_intent=intent.model_dump(mode="json") if intent is not None else None,
    )
    st.session_state.assistant_pending_task = task.model_dump(mode="json")


def _action_type_label(action_type: ActionType) -> str:
    labels = {
        ActionType.CREATE_TEACHER: "Δημιουργία καθηγητή",
        ActionType.UPDATE_TEACHER: "Ενημέρωση καθηγητή",
        ActionType.DELETE_TEACHER: "Διαγραφή καθηγητή",
        ActionType.CREATE_SUBJECT: "Δημιουργία μαθήματος",
        ActionType.UPDATE_SUBJECT: "Ενημέρωση μαθήματος",
        ActionType.DELETE_SUBJECT: "Διαγραφή μαθήματος",
        ActionType.CREATE_SECTION: "Δημιουργία τμήματος",
        ActionType.UPDATE_SECTION: "Ενημέρωση τμήματος",
        ActionType.DELETE_SECTION: "Διαγραφή τμήματος",
        ActionType.CREATE_ROOM: "Δημιουργία αίθουσας",
        ActionType.UPDATE_ROOM: "Ενημέρωση αίθουσας",
        ActionType.DELETE_ROOM: "Διαγραφή αίθουσας",
        ActionType.CREATE_ASSIGNMENT: "Δημιουργία ανάθεσης",
        ActionType.UPDATE_ASSIGNMENT: "Ενημέρωση ανάθεσης",
        ActionType.DELETE_ASSIGNMENT: "Διαγραφή ανάθεσης",
        ActionType.CREATE_CONSTRAINT: "Προσθήκη περιορισμού",
        ActionType.DELETE_CONSTRAINT: "Αφαίρεση περιορισμού",
        ActionType.UPDATE_SCHOOL_CONFIG: "Ενημέρωση στοιχείων σχολείου",
        ActionType.UPDATE_SOLVER_RULES: "Αλλαγή κανόνων solver",
        ActionType.GENERATE_SCHEDULE: "Δημιουργία προγράμματος",
    }
    return labels.get(action_type, str(action_type))


def _summarize_proposed_actions(intent: AssistantIntent, preview_applied: List[str]) -> List[str]:
    if preview_applied:
        return list(preview_applied)
    return [_action_type_label(action.action_type) for action in intent.actions]


def _build_confirmation_response(
    intent: AssistantIntent,
    proposed_actions: List[str],
    data_quality_block: str = "",
) -> str:
    response_parts = ["### Πρόταση πριν την εκτέλεση"]
    response_parts.append(
        (intent.assistant_text or "").strip() or "Κατάλαβα το αίτημα αλλαγών και ετοίμασα τα βήματα."
    )
    response_parts.append("Δεν έχει εφαρμοστεί ακόμη καμία αλλαγή. Θα γίνει μόνο αν απαντήσεις `Ναι`.")
    response_parts.append(
        _format_list("### Τι θα κάνω αν πεις Ναι", proposed_actions if proposed_actions else ["Δεν βρέθηκαν αλλαγές."])
    )
    if data_quality_block:
        response_parts.append(data_quality_block)
    response_parts.append("Να προχωρήσω; Απάντησε με Ναι ή Όχι.")
    return "\n\n".join(part for part in response_parts if part)


def _effective_applied_actions(
    applied_actions: List[str],
    errors: List[str],
    data_changed: bool,
    schedule_generated: bool,
) -> List[str]:
    """
    Returns only actions that can be reported as truly executed.
    If there were errors and no persisted change, report zero executed actions.
    """
    if errors and not (data_changed or schedule_generated):
        return []
    return list(applied_actions)


def _build_execution_overview(
    requested_actions: int,
    applied_actions: List[str],
    errors: List[str],
    needs_clarification: bool = False,
) -> str:
    if needs_clarification:
        done_answer = "Όχι"
        status_text = "Περιμένω διευκρίνιση πριν εκτελέσω αλλαγές."
    elif requested_actions <= 0:
        done_answer = "Όχι"
        status_text = "Δεν εντοπίστηκε εκτελέσιμη ενέργεια στο αίτημα."
    elif errors and not applied_actions:
        done_answer = "Όχι"
        status_text = "Δεν ολοκληρώθηκε λόγω σφαλμάτων."
    elif errors and applied_actions:
        done_answer = "Μερικώς"
        status_text = "Ολοκληρώθηκε μερικώς: εφαρμόστηκαν κάποιες ενέργειες, αλλά υπήρξαν και σφάλματα."
    else:
        done_answer = "Ναι"
        status_text = "Ολοκληρώθηκε."

    lines = [
        "### Αναφορά εκτέλεσης",
        f"- Έγινε η δουλειά που ζήτησες; {done_answer}",
        f"- Κατάσταση: {status_text}",
    ]

    if requested_actions > 0:
        lines.append(f"- Ενέργειες που ζήτησες: {requested_actions}")
    lines.append(f"- Ενέργειες που εκτελέστηκαν: {len(applied_actions)}")
    return "\n".join(lines)


def _build_clarification_response(intent: AssistantIntent, clarification: str) -> str:
    overview = _build_execution_overview(
        requested_actions=len(intent.actions),
        applied_actions=[],
        errors=[],
        needs_clarification=True,
    )
    response_parts = [overview, f"### Τι χρειάζομαι από εσένα\n{clarification}"]
    if intent.assistant_text:
        response_parts.append(intent.assistant_text)
    return "\n\n".join(part for part in response_parts if part)


def _resolve_pending_task(
    prompt: str,
    state_manager: StateManager,
    engine: CodexAssistantNLP,
) -> tuple[Optional[AssistantIntent], Optional[str], Optional[str]]:
    raw_task = st.session_state.get("assistant_pending_task")
    if not raw_task:
        return None, None, None

    def _parse_followup(**kwargs) -> AssistantIntent:
        try:
            return engine.parse_followup_intent(**kwargs)
        except NLPInferenceError as exc:
            raise RuntimeError(f"Σφάλμα NLP στη διευκρίνιση: {exc}") from exc
        except Exception as exc:
            raise RuntimeError(f"Μη αναμενόμενο σφάλμα NLP στη διευκρίνιση: {exc}") from exc

    intent, error, original_prompt = resolve_pending_followup_intent(
        prompt=prompt,
        raw_task=raw_task,
        state_data=state_manager.data,
        history=st.session_state.assistant_messages,
        parse_followup_intent=_parse_followup,
    )
    _clear_pending_task()
    return intent, error, original_prompt


def _process_intent_for_chat(
    *,
    prompt: str,
    original_prompt: str,
    state_manager: StateManager,
    intent: AssistantIntent,
) -> str:
    if intent.needs_clarification:
        clarification = intent.clarification_question or "Χρειάζομαι διευκρίνιση για να συνεχίσω."
        _set_pending_task(original_prompt=original_prompt, clarification_question=clarification, intent=intent)
        return _build_clarification_response(intent, clarification)

    if not intent.actions and not intent.needs_clarification:
        return _build_natural_no_action_reply(
            prompt=prompt,
            state_manager=state_manager,
            assistant_text=intent.assistant_text,
        )

    preview_data, preview_result = apply_assistant_intent(state_manager.data, intent)

    if preview_result.needs_clarification:
        clarification = (
            preview_result.clarification_question
            or intent.clarification_question
            or "Χρειάζομαι διευκρίνιση για να συνεχίσω."
        )
        _set_pending_task(original_prompt=original_prompt, clarification_question=clarification, intent=intent)
        return _build_clarification_response(intent, clarification)

    if preview_result.errors:
        response_parts = [
            _build_execution_overview(
                requested_actions=len(intent.actions),
                applied_actions=[],
                errors=preview_result.errors,
            )
        ]
        if intent.assistant_text:
            response_parts.append(intent.assistant_text)
        errors_block = _format_list("### Σφάλματα", preview_result.errors)
        if errors_block:
            response_parts.append(errors_block)
        return "\n\n".join(part for part in response_parts if part)

    proposed_actions = _summarize_proposed_actions(intent, preview_result.applied)
    preview_quality_block = _build_data_quality_block(
        state_manager,
        input_data=preview_data,
        title="### Έλεγχος δεδομένων μετά την προτεινόμενη αλλαγή",
        max_items_per_severity=4,
        include_success_message=False,
    )
    st.session_state.assistant_pending_change = {
        "intent": intent.model_dump(mode="json"),
        "proposed_actions": proposed_actions,
    }
    return _build_confirmation_response(
        intent,
        proposed_actions,
        data_quality_block=preview_quality_block,
    )


def _execute_intent_and_build_response(
    state_manager: StateManager,
    intent: AssistantIntent,
) -> str:
    updated_data, execution_result = apply_assistant_intent(state_manager.data, intent)

    if execution_result.needs_clarification:
        clarification = (
            execution_result.clarification_question
            or intent.clarification_question
            or "Χρειάζομαι διευκρίνιση για να συνεχίσω."
        )
        return _build_clarification_response(intent, clarification)

    non_generate_actions = [
        action for action in intent.actions if action.action_type != ActionType.GENERATE_SCHEDULE
    ]
    data_changed = len(non_generate_actions) > 0 and not execution_result.errors
    schedule_generated = False

    if execution_result.trigger_generate_schedule and not execution_result.errors:
        can_solve, diagnostics = state_manager.can_solve(input_data=updated_data)
        if not can_solve:
            execution_result.errors.append("Αποτυχία pre-solve validation.")
            execution_result.errors.extend(diagnostics)
        else:
            try:
                scheduler = SchoolScheduler(
                    updated_data,
                    preference_profile=state_manager.preference_memory.weekly_schedule_profile,
                )
                solve_result = scheduler.solve()
            except SolverDependencyError as exc:
                execution_result.errors.append(str(exc))
            except Exception as exc:
                execution_result.errors.append(f"Αποτυχία solver: {exc}")
                execution_result.warnings.append(traceback.format_exc(limit=1))
            else:
                execution_result.warnings.extend(solve_result.diagnostics)
                if solve_result.feasible:
                    total_slots = apply_solution_to_input(
                        updated_data,
                        solve_result,
                        overwrite=True,
                    )
                    schedule_generated = True
                    execution_result.applied.append(
                        f"Ολοκληρώθηκε Δημιουργία Προγράμματος ({total_slots} τοποθετήσεις)."
                    )
                else:
                    execution_result.errors.append(
                        "Δεν βρέθηκε εφικτή λύση από OR-Tools."
                    )

    if data_changed or schedule_generated:
        state_manager.data = updated_data
        state_manager.save_data(state_manager.data)

    executed_actions = _effective_applied_actions(
        applied_actions=execution_result.applied,
        errors=execution_result.errors,
        data_changed=data_changed,
        schedule_generated=schedule_generated,
    )

    response_parts = [
        _build_execution_overview(
            requested_actions=len(intent.actions),
            applied_actions=executed_actions,
            errors=execution_result.errors,
        )
    ]

    if intent.assistant_text:
        response_parts.append(intent.assistant_text)

    executed_block = _format_list(
        "### Τι ακριβώς έκανα",
        executed_actions if executed_actions else ["Δεν εφαρμόστηκε καμία αλλαγή."],
    )
    errors_block = _format_list("### Σφάλματα", execution_result.errors)
    warnings_block = _format_list("### Diagnostics", execution_result.warnings)

    if executed_block:
        response_parts.append(executed_block)
    if errors_block:
        response_parts.append(errors_block)
    if warnings_block:
        response_parts.append(warnings_block)

    data_quality_block = _build_data_quality_block(
        state_manager,
        input_data=updated_data,
        title="### Έλεγχος δεδομένων μετά την αλλαγή",
        max_items_per_severity=5,
        include_success_message=False,
    )
    if data_quality_block:
        response_parts.append(data_quality_block)

    return "\n\n".join(part for part in response_parts if part)


def _handle_pending_change_confirmation(
    prompt: str,
    state_manager: StateManager,
) -> Optional[str]:
    pending = st.session_state.get("assistant_pending_change")
    if not pending:
        return None

    answer = _yes_no(prompt)
    normalized = _normalize_for_match(prompt)
    cancel_requested = any(token in normalized for token in ["ακυρ", "cancel", "stop", "στοπ"])

    if answer is True:
        raw_intent = pending.get("intent")
        _clear_pending_change()
        try:
            intent = AssistantIntent.model_validate(raw_intent or {})
        except Exception as exc:
            return f"Δεν μπόρεσα να φορτώσω το εκκρεμές αίτημα αλλαγών: {exc}"
        return _execute_intent_and_build_response(state_manager, intent)

    if answer is False or cancel_requested:
        _clear_pending_change()
        return "ΟΚ, ακυρώθηκε η προτεινόμενη αλλαγή. Δεν έγινε καμία αλλαγή."

    proposed_actions = pending.get("proposed_actions") or []
    pending_block = _format_list(
        "### Εκκρεμεί επιβεβαίωση αλλαγών",
        proposed_actions if proposed_actions else ["Υπάρχει έτοιμη πρόταση αλλαγών."],
    )
    return f"{pending_block}\n\nΑπάντησε με Ναι για εκτέλεση ή Όχι για ακύρωση."


def _workspace_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _sync_assistant_provider_session(provider: str) -> None:
    provider_key = "codex_sdk_auth0"
    if st.session_state.get("assistant_active_provider") == provider_key:
        return

    st.session_state.assistant_active_provider = provider_key
    st.session_state.assistant_engine = None
    st.session_state.assistant_engine_key = None
    st.session_state.assistant_engine_error = None
    st.session_state.codex_thread_id = None
    st.session_state.assistant_codex_sandbox_mode = None
    st.session_state.assistant_codex_thread_owner = None
    st.session_state.assistant_codex_status = None
    st.session_state.assistant_codex_status_loaded = False
    _clear_pending_change()
    _clear_pending_task()


def _initialize_codex_engine_if_needed(force: bool = False) -> Optional[CodexAgentWrapper]:
    engine_key = "codex_sdk_auth0"
    if force:
        st.session_state.assistant_engine = None
        st.session_state.assistant_engine_key = None
        st.session_state.assistant_engine_error = None
        st.session_state.codex_thread_id = None
        st.session_state.assistant_codex_status = None
        st.session_state.assistant_codex_status_loaded = False

    if (
        st.session_state.get("assistant_engine") is not None
        and st.session_state.get("assistant_engine_key") == engine_key
    ):
        return st.session_state.assistant_engine

    try:
        engine = CodexAgentWrapper(working_dir=_workspace_root())
    except Exception as exc:
        st.session_state.assistant_engine = None
        st.session_state.assistant_engine_key = None
        st.session_state.assistant_engine_error = f"Αποτυχία αρχικοποίησης OpenAI/Codex client: {exc}"
        st.session_state.codex_thread_id = None
        st.session_state.assistant_codex_status = None
        return None

    st.session_state.assistant_engine = engine
    st.session_state.assistant_engine_key = engine_key
    st.session_state.assistant_engine_error = None
    return engine


def _codex_sandbox_mode(admin_enabled: bool, *, admin_write_enabled: bool = True) -> str:
    return "workspace-write" if admin_enabled and admin_write_enabled else "read-only"


def _codex_network_access(admin_enabled: bool, *, admin_write_enabled: bool = True, network_enabled: bool = True) -> bool:
    return bool(admin_enabled and admin_write_enabled and network_enabled)


def _reset_codex_thread_context() -> None:
    st.session_state.codex_thread_id = None
    st.session_state.assistant_codex_sandbox_mode = None
    st.session_state.assistant_codex_thread_owner = None


def _set_cached_codex_status(status: Optional[dict[str, Any]]) -> None:
    st.session_state.assistant_codex_status = dict(status or {}) if status else None


def _sync_codex_thread_scope(user: Optional[dict[str, Any]], sandbox_mode: str, network_access: bool = False) -> None:
    owner = str((user or {}).get("sub", "") or "local-owner").strip()
    scoped_mode = f"{sandbox_mode}:network={bool(network_access)}"
    previous_mode = str(st.session_state.get("assistant_codex_sandbox_mode", "") or "").strip()
    previous_owner = str(st.session_state.get("assistant_codex_thread_owner", "") or "").strip()
    if st.session_state.get("codex_thread_id") and (previous_mode != scoped_mode or previous_owner != owner):
        st.session_state.codex_thread_id = None
    st.session_state.assistant_codex_sandbox_mode = scoped_mode
    st.session_state.assistant_codex_thread_owner = owner


def _looks_like_workspace_request(text: str) -> bool:
    normalized = _normalize_for_match(text)
    if any(token in normalized for token in [".py", "src/", "requirements.txt", "package.json", "school_data.json"]):
        return True
    workspace_tokens = [
        "auth0",
        "login",
        "logout",
        "codex",
        "sdk",
        "token",
        "api key",
        "api-key",
        "workspace",
        "repo",
        "project",
        "app",
        "κωδικ",
        "code",
        "source",
        "file",
        "files",
        "αρχει",
        "φακελ",
        "folder",
        "bug",
        "error",
        "fix",
        "implement",
        "streamlit",
        "requirement",
        "dependency",
        "config",
        "module",
        "script",
        "ui",
    ]
    return any(token in normalized for token in workspace_tokens)


def _looks_like_codex_status_query(text: str) -> bool:
    normalized = _normalize_for_match(text)
    codex_tokens = ["codex", "workspace agent", "workspace-agent", "codex sdk", "chatgpt", "openai"]
    status_tokens = [
        "συνδεδεμ",
        "connected",
        "login",
        "logged",
        "auth",
        "authenticated",
        "mode",
        "read only",
        "read-only",
        "readonly",
        "workspace-write",
        "write mode",
        "online",
        "offline",
        "internet",
        "network",
        "ιντερνετ",
        "δίκτυ",
        "δικτυ",
        "ενεργ",
        "active",
        "διαθεσιμ",
        "available",
    ]
    return any(token in normalized for token in codex_tokens) and any(
        token in normalized for token in status_tokens
    )


def _handle_codex_status_query(
    prompt: str,
    *,
    admin_enabled: bool,
    admin_write_enabled: bool,
    network_enabled: bool,
    engine: Optional[CodexAgentWrapper],
    auth_required: bool,
) -> Optional[str]:
    if not _looks_like_codex_status_query(prompt):
        return None

    if engine is None:
        return st.session_state.get("assistant_engine_error") or "Ο OpenAI/Codex agent δεν αρχικοποιήθηκε."

    status = engine.get_status()
    authenticated = bool(status.get("authenticated"))
    auth_mode = str(status.get("mode", "") or "").strip()
    info = str(status.get("error", "") or status.get("info", "") or "").strip()
    sandbox_mode = _codex_sandbox_mode(admin_enabled, admin_write_enabled=admin_write_enabled)
    network_access = _codex_network_access(
        admin_enabled,
        admin_write_enabled=admin_write_enabled,
        network_enabled=network_enabled,
    )
    auth0_ready, auth0_message = auth0_runtime_status()

    lines = ["### Κατάσταση OpenAI/Codex"]
    lines.append(f"- Assistant provider: `codex_sdk_auth0`")
    lines.append(f"- Auth0 assistant gate: `{auth_required}`")
    lines.append(f"- Auth0 runtime ready: `{auth0_ready}`")
    if auth0_message:
        lines.append(f"- Auth0 note: {auth0_message}")
    if authenticated:
        lines.append("- OpenAI/Codex: υπάρχει local OpenAI / ChatGPT login session.")
    else:
        lines.append("- OpenAI/Codex: δεν υπάρχει ενεργό local OpenAI / ChatGPT login session.")
    if auth_mode:
        lines.append(f"- Codex auth mode: `{auth_mode}`")
    lines.append(f"- Access mode για τον τρέχοντα app χρήστη: `{sandbox_mode}`")
    if admin_enabled and admin_write_enabled:
        lines.append("- Ο admin χρήστης μπορεί να στέλνει νέα prompts σε `workspace-write` mode.")
    else:
        lines.append("- Ο τρέχων χρήστης δουλεύει σε `read-only` mode.")
    lines.append(f"- Network access για τον τρέχοντα χρήστη: `{network_access}`")
    lines.append(
        "Σημαντικό: το Codex status προέρχεται από την local OpenAI/Codex OAuth συνεδρία και όχι από live έλεγχο internet."
    )
    if info:
        lines.append(f"### Raw status\n{info}")
    return "\n\n".join(lines)


def _build_codex_context_summary(state_manager: StateManager) -> str:
    data = state_manager.data
    return "\n".join(
        [
            f"Workspace root: {_workspace_root()}",
            f"Primary data file: {os.path.join(_workspace_root(), 'school_data.json')}",
            "Primary data collections in school_data.json: teachers, subjects, sections, rooms, teaching_requirements, base_schedule, constraints, solver_rules, emergency_plans, assistant_settings.",
            f"Teachers: {len(data.teachers)}",
            f"Subjects: {len(data.subjects)}",
            f"Sections: {len(data.sections)}",
            f"Rooms: {len(data.rooms)}",
            f"Constraints: {len(data.constraints)}",
            f"Assignments: {len(getattr(data, 'teaching_requirements', []) or [])}",
        ]
    )


def _build_codex_verified_data_context(prompt: str, state_manager: StateManager) -> str:
    verified_answer = answer_data_query(prompt, state_manager)
    if not verified_answer:
        return ""
    return "\n".join(
        [
            "Verified app data context:",
            verified_answer,
            "Treat the verified app data context above as authoritative for this user question.",
            "If it already answers the question, respond directly from it and do not inspect workspace files or narrate a search process.",
        ]
    )


def _build_codex_turn_prompt(
    prompt: str,
    state_manager: StateManager,
    *,
    codex_status: Optional[dict[str, Any]] = None,
    sandbox_mode: str = "read-only",
    admin_enabled: bool = False,
    auth_required: bool = True,
    network_access: bool = False,
) -> str:
    return "\n".join(
        [
            _build_codex_turn_instructions(
                prompt,
                state_manager,
                codex_status=codex_status,
                sandbox_mode=sandbox_mode,
                admin_enabled=admin_enabled,
                auth_required=auth_required,
                network_access=network_access,
            ),
            "",
            f"User request:\n{prompt}",
        ]
    )


def _build_codex_turn_instructions(
    prompt: str,
    state_manager: StateManager,
    *,
    codex_status: Optional[dict[str, Any]] = None,
    sandbox_mode: str = "read-only",
    admin_enabled: bool = False,
    auth_required: bool = True,
    network_access: bool = False,
) -> str:
    authenticated = bool((codex_status or {}).get("authenticated"))
    auth_mode = str((codex_status or {}).get("mode", "") or "").strip() or "unknown"
    verified_data_context = _build_codex_verified_data_context(prompt, state_manager)
    if sandbox_mode == "workspace-write":
        sandbox_instructions = (
            "You are operating in WORKSPACE-WRITE mode for an admin/local-owner user. "
            "You may guide app/data changes and produce exact, minimal changes for the school timetable workspace when needed. "
            "Do not claim that a persistent change was completed unless the app or a verified local control command actually completed it."
        )
    else:
        sandbox_instructions = (
            "You are operating in READ-ONLY mode. Do not modify files, saved school data, project configuration, or connection settings in this turn."
        )

    return "\n".join(
        [
            build_timetable_agent_instruction_block(),
            "",
            sandbox_instructions,
            "If the user asks about school data, use the verified app data context below when provided.",
            "Only inspect workspace files for a data question when the verified app data context is missing or insufficient.",
            "If the request requires app/data changes and the sandbox is read-only, explain the limitation clearly instead of pretending the change happened.",
            "For persistent app actions, prefer `.python/python.exe scripts/timetable_agent_control.py schema/status/apply-intent/generate-schedule/update-settings` before direct JSON edits.",
            "If the user asks about Codex/OpenAI/Auth0/offline status, answer strictly from the local status block below and do not invent any live network check that is not provided there.",
            "Do not narrate internal search steps, missing CLI tools, or command choices to the user.",
            "Return only the user-facing answer in Greek unless the user explicitly requests another language.",
            "",
            "App context:",
            _build_codex_context_summary(state_manager),
            "",
            verified_data_context,
            "",
            "Local OpenAI/Codex status:",
            f"Codex authenticated local session: {authenticated}",
            f"Codex auth mode: {auth_mode}",
            f"Sandbox mode for this turn: {sandbox_mode}",
            f"Network access for this turn: {network_access}",
            f"Auth0 assistant gate active for this turn: {auth_required}",
            f"Admin app user: {admin_enabled}",
            "Important: local OpenAI/Codex OAuth status is not a live internet connectivity check.",
        ]
    )


def _codex_conversation_turns(current_prompt: str, *, max_turns: int = 14) -> list[dict[str, str]]:
    turns: list[dict[str, str]] = []
    for message in st.session_state.get("assistant_messages", []) or []:
        role = str((message or {}).get("role", "") or "").strip().lower()
        if role not in {"user", "assistant"}:
            continue
        content = str((message or {}).get("content", "") or "").strip()
        if not content:
            continue
        turns.append({"role": role, "content": content})

    normalized_prompt = str(current_prompt or "").strip()
    if normalized_prompt and not any(turn["role"] == "user" and turn["content"] == normalized_prompt for turn in turns[-2:]):
        turns.append({"role": "user", "content": normalized_prompt})

    return turns[-max_turns:]


def _run_codex_turn(
    engine: CodexAgentWrapper,
    prompt: str,
    message_placeholder,
    state_manager: Optional[StateManager] = None,
    *,
    instructions: Optional[str] = None,
    conversation: Optional[list[dict[str, str]]] = None,
    sandbox_mode: str = "workspace-write",
    network_access: bool = False,
) -> str:
    loading_text = "_Επεξεργάζομαι το αίτημα..._" if sandbox_mode == "workspace-write" else "_Αναζητώ την απάντηση..._"
    message_placeholder.markdown(loading_text)
    full_response = ""
    for event in engine.run_streamed(
        prompt,
        instructions=instructions,
        conversation=conversation,
        thread_id=st.session_state.get("codex_thread_id"),
        sandbox_mode=sandbox_mode,
        network_access=network_access,
    ):
        event_type = str(event.get("type", "") or "")
        if event_type == "thread.started" and event.get("threadId"):
            st.session_state.codex_thread_id = event.get("threadId")
        elif event_type == "chunk":
            full_response += str(event.get("content", "") or "")
        elif event_type == "error":
            raise RuntimeError(str(event.get("content", "") or "Codex execution failed"))

    if state_manager is not None and sandbox_mode == "workspace-write":
        state_manager.data = state_manager.load_data()

    return full_response or "Η εκτέλεση ολοκληρώθηκε χωρίς τελικό μήνυμα."


def _handle_codex_turn(
    prompt: str,
    state_manager: StateManager,
    engine: Optional[CodexAgentWrapper],
    message_placeholder,
    *,
    admin_enabled: bool,
    admin_write_enabled: bool,
    auth_required: bool,
    user: Optional[dict[str, Any]],
) -> str:
    if engine is None:
        return st.session_state.get("assistant_engine_error") or "Ο OpenAI/Codex agent δεν είναι διαθέσιμος αυτή τη στιγμή."

    status = engine.get_status()
    if not status.get("authenticated"):
        return (
            "Ο Codex agent δεν είναι συνδεδεμένος με OpenAI / ChatGPT αυτή τη στιγμή. "
            "Πάτησε `Σύνδεση με OpenAI/Codex` από το panel κατάστασης και ξαναδοκίμασε."
        )

    sandbox_mode = _codex_sandbox_mode(admin_enabled, admin_write_enabled=admin_write_enabled)
    network_access = _codex_network_access(
        admin_enabled,
        admin_write_enabled=admin_write_enabled,
        network_enabled=bool(getattr(state_manager.data.assistant_settings, "codex_allow_network", True)),
    )
    _sync_codex_thread_scope(user, sandbox_mode, network_access=network_access)
    try:
        instructions = _build_codex_turn_instructions(
            prompt,
            state_manager,
            codex_status=status,
            sandbox_mode=sandbox_mode,
            admin_enabled=admin_enabled,
            auth_required=auth_required,
            network_access=network_access,
        )
        conversation = _codex_conversation_turns(prompt)
        return _run_codex_turn(
            engine,
            prompt,
            message_placeholder,
            state_manager if sandbox_mode == "workspace-write" else None,
            instructions=instructions,
            conversation=conversation,
            sandbox_mode=sandbox_mode,
            network_access=network_access,
        )
    except Exception as exc:
        _reset_codex_thread_context()
        return f"Σφάλμα OpenAI/Codex σε `{sandbox_mode}` mode: {exc}"


def _codex_status_snapshot(engine: Optional[CodexAgentWrapper], *, refresh: bool = False) -> dict[str, Any]:
    if engine is None:
        return {
            "configured": False,
            "available": False,
            "authenticated": False,
            "error": st.session_state.get("assistant_engine_error") or "Ο OpenAI/Codex agent δεν αρχικοποιήθηκε.",
        }
    if not refresh:
        cached = st.session_state.get("assistant_codex_status")
        if isinstance(cached, dict) and cached:
            return dict(cached)
        return {
            "configured": False,
            "available": True,
            "authenticated": False,
            "unchecked": True,
            "info": "Η κατάσταση Codex δεν έχει ελεγχθεί ακόμα σε αυτή τη συνεδρία.",
        }
    try:
        status = engine.get_status()
    except Exception as exc:
        status = {
            "configured": False,
            "available": False,
            "authenticated": False,
            "error": str(exc),
        }
        _set_cached_codex_status(status)
        return status
    status = dict(status or {})
    _set_cached_codex_status(status)
    return status


def _ensure_codex_status_loaded(engine: Optional[CodexAgentWrapper]) -> None:
    if engine is None or st.session_state.get("assistant_codex_status_loaded"):
        return
    _codex_status_snapshot(engine, refresh=True)
    st.session_state.assistant_codex_status_loaded = True


def _render_codex_connection_controls(
    *,
    engine: Optional[CodexAgentWrapper],
    key_prefix: str,
    auth_gate_pending: bool = False,
    allow_login: bool = True,
    allow_logout: bool = True,
    sandbox_mode: str = "",
    network_access: Optional[bool] = None,
    refresh_status: bool = False,
) -> dict[str, Any]:
    status = _codex_status_snapshot(engine, refresh=refresh_status)
    authenticated = bool(status.get("authenticated"))
    info = str(status.get("error", "") or status.get("info", "") or "").strip()
    unchecked = bool(status.get("unchecked"))

    if authenticated:
        st.success("OpenAI/Codex: συνδεδεμένος με OpenAI / ChatGPT")
        mode = str(status.get("mode", "") or "").strip()
        if mode:
            st.caption(f"Mode: {mode}")
        if sandbox_mode:
            st.caption(f"Sandbox για τον τρέχοντα χρήστη: {sandbox_mode}")
        if network_access is not None:
            st.caption(f"Network access για τον τρέχοντα χρήστη: {network_access}")
        if info:
            st.caption(info)
        if auth_gate_pending:
            st.info(
                "Το OpenAI/Codex session είναι έτοιμο. Το assistant chat μπορεί να συνεχίσει από το ίδιο παράθυρο."
            )
        if allow_logout and st.button(
            "Αποσύνδεση από Codex",
            key=f"{key_prefix}_codex_logout_button",
            use_container_width=True,
        ):
            try:
                if engine is not None:
                    engine.logout()
                _reset_codex_thread_context()
                st.rerun()
            except Exception as exc:
                st.error(f"Αποτυχία αποσύνδεσης Codex: {exc}")
    else:
        if unchecked:
            st.info("OpenAI/Codex: πάτησε ανανέωση για έλεγχο σύνδεσης ή σύνδεση για να ανοίξει το login flow.")
        else:
            st.warning("OpenAI/Codex: δεν υπάρχει ενεργό OpenAI / ChatGPT login.")
        if info:
            st.caption(info)
        if auth_gate_pending:
            st.info(
                "Μπορείς να συνδέσεις το OpenAI/Codex από εδώ και μετά να συνεχίσεις απευθείας στο chat."
            )
        if engine is None:
            st.error(status.get("error") or "Ο OpenAI/Codex agent δεν αρχικοποιήθηκε.")
        elif allow_login:
            if st.button(
                "Σύνδεση με OpenAI/Codex",
                key=f"{key_prefix}_codex_login_button",
                type="primary",
                use_container_width=True,
            ):
                try:
                    result = engine.login()
                    status = {
                        "configured": False,
                        "available": True,
                        "authenticated": False,
                        "login_started": True,
                        "info": str(result.get("message", "") or "")
                        or "Άνοιξε το official Codex/OpenAI login flow.",
                    }
                    _set_cached_codex_status(status)
                    st.info(
                        status["info"]
                    )
                except Exception as exc:
                    status["login_error"] = str(exc)
                    _set_cached_codex_status(
                        {
                            "configured": False,
                            "available": False,
                            "authenticated": False,
                            "error": str(exc),
                        }
                    )
                    st.error(f"Αποτυχία εκκίνησης Codex login: {exc}")
        else:
            st.caption("Δεν επιτρέπεται εκκίνηση Codex/OpenAI login για τον τρέχοντα χρήστη.")

    if st.button(
        "Ανανέωση κατάστασης",
        key=f"{key_prefix}_codex_refresh_status_button",
        use_container_width=True,
    ):
        _codex_status_snapshot(engine, refresh=True)
        st.rerun()
    return status


def _render_codex_status_panel(
    *,
    user: Optional[dict[str, Any]],
    auth_required: bool,
    admin_enabled: bool,
    admin_write_enabled: bool,
    network_enabled: bool,
    engine: Optional[CodexAgentWrapper],
) -> None:
    with st.expander("⚙️ OpenAI/Codex σύνδεση", expanded=True):
        auth0_ready, auth0_message = auth0_runtime_status()
        if user is not None:
            st.write(f"App χρήστης: **{user.get('name', 'User')}**")
            if user.get("email"):
                st.caption(user.get("email"))
            st.caption("App ρόλος: Admin" if admin_enabled else "App ρόλος: User")
        else:
            st.info("Local owner mode: το assistant chat δεν μπλοκάρεται από Auth0 στο τοπικό desktop app.")
            if auth_required:
                st.caption("Η ρύθμιση Auth0 παραμένει αποθηκευμένη, αλλά δεν λειτουργεί ως assistant chat gate.")

        if auth0_ready:
            st.caption("Auth0 runtime: έτοιμο, χρησιμοποιείται μόνο για app-user identity/ρόλο όταν υπάρχει login.")
        elif auth0_message:
            st.caption(auth0_message)
        if is_local_dev_auth_enabled():
            st.caption("Local dev Auth0 bypass ενεργό.")

        st.caption("OpenAI/Codex auth source: LawCanvas/MathCanvas-style native OAuth/PKCE sign-in")
        st.caption("Το Codex status δείχνει local login session, όχι live έλεγχο internet.")

        sandbox_mode = _codex_sandbox_mode(admin_enabled, admin_write_enabled=admin_write_enabled)
        network_access = _codex_network_access(
            admin_enabled,
            admin_write_enabled=admin_write_enabled,
            network_enabled=network_enabled,
        )
        _render_codex_connection_controls(
            engine=engine,
            key_prefix="codex_status_panel",
            allow_login=True,
            allow_logout=True,
            sandbox_mode=sandbox_mode,
            network_access=network_access,
        )

        if user is not None and st.button("Logout Auth0", key="auth0_logout_button", use_container_width=True):
            logout()


def _assistant_prompt_input(*, surface: str, key_prefix: str, placeholder: str) -> Optional[str]:
    if surface in {"dialog", "window"} and hasattr(st, "form") and hasattr(st, "text_area"):
        nonce = int(st.session_state.get("assistant_prompt_nonce", 0) or 0)
        with st.form(f"{key_prefix}_composer_form_{nonce}", clear_on_submit=True):
            prompt = st.text_area(
                "Μήνυμα",
                key=f"{key_prefix}_composer_text_{nonce}",
                placeholder="Μήνυμα",
                label_visibility="collapsed",
                height=88,
            )
            submitted = st.form_submit_button("↑", type="primary", use_container_width=True)
        if not submitted:
            return None
        st.session_state.assistant_prompt_nonce = nonce + 1
        return str(prompt or "").strip()
    return st.chat_input(placeholder)


def _render_codex_chat_page(state_manager: StateManager, *, surface: str = "page") -> None:
    settings = state_manager.data.assistant_settings
    auth0_identity_enabled = bool(settings.codex_require_auth0)
    user = get_current_user()
    admin_enabled = True if user is None else (is_admin_user(user) if auth0_identity_enabled else True)
    admin_write_enabled = bool(settings.codex_admin_write)
    network_enabled = bool(getattr(settings, "codex_allow_network", True))
    engine = _initialize_codex_engine_if_needed()
    _ensure_codex_status_loaded(engine)

    codex_ready = False
    if engine is not None:
        try:
            codex_ready = bool(_codex_status_snapshot(engine).get("authenticated"))
        except Exception:
            codex_ready = False

    _render_assistant_overlay_toolbar(state_manager, key_prefix="codex", codex_ready=codex_ready)
    overlay_mode = str(st.session_state.get("assistant_overlay_mode", "live") or "live")

    if overlay_mode == "codex":
        _render_codex_status_panel(
            user=user,
            auth_required=auth0_identity_enabled,
            admin_enabled=admin_enabled,
            admin_write_enabled=admin_write_enabled,
            network_enabled=network_enabled,
            engine=engine,
        )
        return

    if overlay_mode == "history":
        _render_assistant_conversation_controls(state_manager, key_prefix="codex")
        return

    issue_counts = state_manager.get_validation_issue_counts()
    error_count = int(issue_counts.get("error", 0))
    warning_count = int(issue_counts.get("warning", 0))
    if error_count or warning_count:
        st.warning(
            f"Υπάρχουν {error_count} κρίσιμα και {warning_count} προειδοποιήσεις στα δεδομένα. "
            "Ο agent θα τα λάβει υπόψη πριν από αλλαγές."
        )

    if not codex_ready:
        st.caption("OpenAI/Codex δεν είναι συνδεδεμένο. Το chat παραμένει διαθέσιμο για απλές ερωτήσεις και δεδομένα. Πάτησε `Codex` για σύνδεση.")
    else:
        st.caption("OpenAI/Codex session ενεργό. Τα αιτήματα agent θα σταλούν με το native OAuth/PKCE session.")

    for message in st.session_state.assistant_messages:
        if message.get("content"):
            with st.chat_message(message["role"]):
                st.markdown(message["content"])

    prompt = _assistant_prompt_input(
        surface=surface,
        key_prefix="codex",
        placeholder="Πες στον Timetable agent τι να κάνει...",
    )
    if not prompt:
        return

    st.session_state.assistant_messages.append({"role": "user", "content": prompt})
    _sync_active_assistant_conversation()
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        message_placeholder = st.empty()
        response = _handle_codex_status_query(
            prompt,
            admin_enabled=admin_enabled,
            admin_write_enabled=admin_write_enabled,
            network_enabled=network_enabled,
            engine=engine,
            auth_required=False,
        )
        if response is None:
            response = _handle_state_information_query(prompt, state_manager)
        if response is None:
            response = _handle_small_talk(prompt)
        if response is None and codex_ready:
            response = _handle_codex_turn(
                prompt,
                state_manager,
                engine,
                message_placeholder,
                admin_enabled=admin_enabled,
                admin_write_enabled=admin_write_enabled,
                auth_required=False,
                user=user,
            )
        if response is None and not codex_ready and _looks_like_workspace_request(prompt):
            response = (
                "Το αίτημα χρειάζεται OpenAI/Codex agent, αλλά δεν είναι διαθέσιμος τώρα. "
                "Σύνδεσε τον Codex από το panel κατάστασης και ξαναδοκίμασε."
            )
        if response is None and not codex_ready:
            response = (
                "Ο Codex agent δεν είναι έτοιμος. Μπορώ να απαντήσω μόνο σε απλές ερωτήσεις για τα ήδη φορτωμένα δεδομένα "
                "μέχρι να ολοκληρωθεί το OpenAI / ChatGPT login."
            )

        message_placeholder.markdown(response)
        st.session_state.assistant_messages.append({"role": "assistant", "content": response})
        _sync_active_assistant_conversation()


def render_chat_page(state_manager: StateManager, *, surface: str = "page"):
    _ensure_chat_session_state()
    settings = state_manager.data.assistant_settings
    provider = settings.provider
    _sync_assistant_provider_session(provider)

    if surface == "dialog":
        pass
    elif surface == "window":
        st.header("🤖 Timetable agent")
        st.caption("Ξεχωριστό chat παράθυρο του School Schedule AI.")
    else:
        st.header("🤖 Timetable agent")
    _sync_chat_preface_message(state_manager)
    _render_codex_chat_page(state_manager, surface=surface)
