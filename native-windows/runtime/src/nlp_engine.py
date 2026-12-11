import json
import re
import unicodedata
from typing import Any, Dict, List, Optional

from src.data_models import AssistantAction, AssistantIntent, PreferenceFeedbackIntent, RoomActionPayload, RoomType, RoomUsageMode, ActionType
from src.services.action_executor import execute_assistant_intent
from src.services.assistant_deterministic import build_deterministic_intent
from src.services.timetable_agent_instructions import timetable_agent_compact_instructions


class NLPDependencyError(RuntimeError):
    pass


class NLPConfigurationError(RuntimeError):
    pass


class NLPInferenceError(RuntimeError):
    pass


ROOM_REQUEST_VERBS = ["δημιουργ", "φτιαξ", "προσθεσ", "ορισε", "βαλε", "στησ", "θελω", "θέλω", "κανε", "κάνε", "χρειαζ"]
ROOM_REQUEST_NOUNS = ["αιθουσ", "room"]
SECTION_ROOM_HINTS = [
    "για καθε τμημα",
    "για κάθε τμήμα",
    "για τα τμηματα",
    "για τα τμήματα",
    "αιθουσες τμηματων",
    "αίθουσες τμημάτων",
    "τμηματα γενικης",
    "τμήματα γενικής",
    "βασικες αιθουσες",
    "βασικές αίθουσες",
]
SPECIAL_ROOM_HINTS = [
    "ειδικες αιθουσες",
    "ειδικές αίθουσες",
    "αιθουσες μαθηματων",
    "αίθουσες μαθημάτων",
    "τεχνολογ",
    "καλλιτεχν",
    "μουσικ",
    "ξενες γλωσσ",
    "ξένες γλώσσ",
    "foreign language",
]
ALL_BOTH_HINTS = ["και τα δυο", "και τα δύο", "και τα 2", "ολες", "όλες", "ολα", "όλα", "μαζι", "μαζί"]
SPECIAL_ROOM_GROUPS = [
    {
        "key": "technology",
        "name": "Αίθουσα Τεχνολογίας",
        "match": ["τεχνολογ", "technology", "tech_"],
        "room_type": RoomType.OTHER,
    },
    {
        "key": "arts",
        "name": "Αίθουσα Καλλιτεχνικών",
        "match": ["καλλιτεχν", "art_"],
        "room_type": RoomType.OTHER,
    },
    {
        "key": "music",
        "name": "Αίθουσα Μουσικής",
        "match": ["μουσικ", "mus_"],
        "room_type": RoomType.OTHER,
    },
    {
        "key": "foreign_languages",
        "name": "Αίθουσα Ξένων Γλωσσών",
        "match": ["ξεν", "foreign", "2lang", "αγγλ", "γαλλ", "γερμ", "eng_", "fr_", "ger_"],
        "room_type": RoomType.CLASSROOM,
    },
]
COMPOUND_STEP_VERB_PATTERN = (
    r"(?:να\s+)?(?:προσθεσ|πρόσθεσ|δημιουργ|φτιαξ|φτιάξ|ενημερω|ενημέρω|"
    r"αλλαξ|άλλαξ|διορθω|διόρθω|ορισε|όρισε|βαλε|βάλε|καταχωρ|καταχώρ|"
    r"σβησ|σβήσ|διαγραψ|διαγράψ|αφαιρεσ|αφαίρεσ|τρεξε|τρέξε|εκτελεσ|εκτέλεσ|"
    r"κλειδωσ|κλείδωσ|σηκωσ|σήκωσ|ρυθμισ|ρύθμισ)"
)


def _normalize_search_text(value: str) -> str:
    text = str(value or "")
    decomposed = unicodedata.normalize("NFKD", text)
    no_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^0-9A-Za-zΑ-Ωα-ω\s]+", " ", no_marks)
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def _contains_any(text: str, parts: list[str]) -> bool:
    return any(part in text for part in parts)


def _strip_list_prefix(text: str) -> str:
    cleaned = re.sub(r"^\s*(?:[-*•]\s*|\d+[.)]\s*)", "", text or "")
    return re.sub(r"\s+", " ", cleaned).strip(" ,.;:")


def _split_compound_user_text(user_text: str) -> list[str]:
    segments = [
        _strip_list_prefix(fragment)
        for fragment in re.split(r"[\n;]+", user_text or "")
        if _strip_list_prefix(fragment)
    ]
    if len(segments) <= 1:
        segments = [_strip_list_prefix(user_text)]

    connector_pattern = re.compile(
        rf"\s+(?:και\s+μετα|και\s+μετά|μετα|μετά|επειτα|έπειτα|στη\s+συνεχεια|στη\s+συνέχεια|κατοπιν|κατόπιν)\s+|"
        rf",\s*(?=(?:και\s+)?{COMPOUND_STEP_VERB_PATTERN}\b)|"
        rf"\s+και\s+(?={COMPOUND_STEP_VERB_PATTERN}\b)",
        flags=re.IGNORECASE,
    )

    clauses: list[str] = []
    for segment in segments:
        parts = [part.strip(" ,.;:") for part in connector_pattern.split(segment) if part.strip(" ,.;:")]
        clauses.extend(parts if parts else [segment])
    return [clause for clause in clauses if clause]


def _is_degenerate_room_create_intent(intent: AssistantIntent) -> bool:
    if len(intent.actions) != 1:
        return False
    action = intent.actions[0]
    if action.action_type != ActionType.CREATE_ROOM or action.room is None:
        return False
    return not action.room.model_dump(exclude_none=True)


def _looks_like_room_creation_request(text: str) -> bool:
    normalized = _normalize_search_text(text)
    return _contains_any(normalized, ROOM_REQUEST_VERBS) and _contains_any(normalized, ROOM_REQUEST_NOUNS)


def _match_special_room_groups(state_data: Optional[Any]) -> list[dict[str, Any]]:
    if state_data is None:
        return []
    matched_groups: list[dict[str, Any]] = []
    subjects = list(getattr(state_data, "subjects", []) or [])
    for group in SPECIAL_ROOM_GROUPS:
        matched_subject_ids: list[str] = []
        for subject in subjects:
            search_blob = _normalize_search_text(f"{getattr(subject, 'id', '')} {getattr(subject, 'name', '')}")
            if _contains_any(search_blob, group["match"]):
                matched_subject_ids.append(str(subject.id))
        if matched_subject_ids:
            matched_groups.append(
                {
                    "key": group["key"],
                    "name": group["name"],
                    "subject_ids": matched_subject_ids,
                    "room_type": group["room_type"],
                }
            )
    return matched_groups


def _room_request_scope_flags(user_text: str, state_data: Optional[Any]) -> tuple[bool, bool, bool]:
    normalized = _normalize_search_text(user_text)
    wants_both = _contains_any(normalized, ALL_BOTH_HINTS)
    wants_section_rooms = _contains_any(normalized, SECTION_ROOM_HINTS) or ("τμημ" in normalized and "αιθουσ" in normalized)
    wants_special_rooms = _contains_any(normalized, SPECIAL_ROOM_HINTS)

    special_groups = _match_special_room_groups(state_data)
    if wants_both:
        wants_section_rooms = True
        wants_special_rooms = True
    if not wants_section_rooms and not wants_special_rooms and special_groups and "αιθουσ" in normalized:
        return False, False, True
    return wants_section_rooms, wants_special_rooms, wants_both


def _build_room_setup_clarification(state_data: Optional[Any]) -> AssistantIntent:
    special_groups = _match_special_room_groups(state_data)
    special_names = ", ".join(group["name"].replace("Αίθουσα ", "") for group in special_groups[:4])
    if special_names:
        question = (
            "Θέλεις να δημιουργήσω βασικές αίθουσες για τα τμήματα, ειδικές αίθουσες για "
            f"{special_names}, ή και τα δύο;"
        )
    else:
        question = "Θέλεις να δημιουργήσω βασικές αίθουσες για τα τμήματα ή ειδικές αίθουσες μαθημάτων;"
    return AssistantIntent(
        assistant_text="Χρειάζομαι μια μικρή διευκρίνιση για το είδος των αιθουσών.",
        actions=[],
        needs_clarification=True,
        clarification_question=question,
    )


def _build_bulk_room_setup_intent(user_text: str, state_data: Optional[Any]) -> Optional[AssistantIntent]:
    if state_data is None or not _looks_like_room_creation_request(user_text):
        return None

    wants_section_rooms, wants_special_rooms, _ = _room_request_scope_flags(user_text, state_data)
    sections = list(getattr(state_data, "sections", []) or [])
    special_groups = _match_special_room_groups(state_data)

    if not wants_section_rooms and not wants_special_rooms:
        return _build_room_setup_clarification(state_data)

    actions: list[AssistantAction] = []
    summary_parts: list[str] = []

    if wants_section_rooms:
        if not sections:
            return AssistantIntent(
                assistant_text="Δεν υπάρχουν ακόμα τμήματα για να αντιστοιχίσω βασικές αίθουσες.",
                actions=[],
                needs_clarification=True,
                clarification_question="Θέλεις πρώτα να δημιουργήσω τα τμήματα ή να μου πεις ποια τμήματα σε ενδιαφέρουν;",
            )
        for section in sections:
            actions.append(
                AssistantAction(
                    action_type=ActionType.CREATE_ROOM,
                    room=RoomActionPayload(
                        name=str(section.id),
                        usage_mode=RoomUsageMode.SECTION_HOME,
                        room_type=RoomType.CLASSROOM,
                        section_id=str(section.id),
                    ),
                )
            )
        summary_parts.append(f"βασικές αίθουσες για {len(sections)} τμήματα")

    if wants_special_rooms:
        if not special_groups:
            return AssistantIntent(
                assistant_text="Δεν βρήκα διαθέσιμα μαθήματα για ειδικές αίθουσες στο τρέχον σχολείο.",
                actions=[],
                needs_clarification=True,
                clarification_question="Θέλεις να δημιουργήσω μόνο βασικές αίθουσες τμημάτων ή να μου πεις συγκεκριμένα μαθήματα;",
            )
        for group in special_groups:
            actions.append(
                AssistantAction(
                    action_type=ActionType.CREATE_ROOM,
                    room=RoomActionPayload(
                        name=group["name"],
                        usage_mode=RoomUsageMode.SUBJECT_SPECIFIC,
                        room_type=group["room_type"],
                        subject_ids=list(group["subject_ids"]),
                    ),
                )
            )
        summary_parts.append(f"ειδικές αίθουσες για {len(special_groups)} ομάδες μαθημάτων")

    if not actions:
        return None

    return AssistantIntent(
        assistant_text="Θα δημιουργήσω " + " και ".join(summary_parts) + ".",
        actions=actions,
        needs_clarification=False,
        clarification_question=None,
    )


def _extract_first_json_object(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if not text:
        raise NLPInferenceError("Το μοντέλο επέστρεψε κενή απάντηση.")

    if text.startswith("{") and text.endswith("}"):
        return text

    start = text.find("{")
    if start < 0:
        raise NLPInferenceError("Η απάντηση του μοντέλου δεν περιέχει JSON object.")

    depth = 0
    end = -1
    for idx in range(start, len(text)):
        char = text[idx]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                end = idx
                break

    if end < 0:
        raise NLPInferenceError("Η απάντηση του μοντέλου έχει μη ολοκληρωμένο JSON object.")

    return text[start : end + 1]


def _truncate_text(value: str, max_chars: int) -> str:
    if len(value) <= max_chars:
        return value
    return value[: max_chars - 1] + "…"


def _format_state_context(
    state_data: Optional[Any],
    teacher_limit: int = 30,
    subject_limit: int = 40,
    section_limit: int = 40,
    assignment_limit: int = 30,
) -> str:
    if state_data is None:
        return "Δεν δόθηκε state context."

    teachers_all = getattr(state_data, "teachers", [])
    subjects_all = getattr(state_data, "subjects", [])
    sections_all = getattr(state_data, "sections", [])
    rooms_all = getattr(state_data, "rooms", [])
    requirements_all = getattr(state_data, "teaching_requirements", None) or getattr(state_data, "assignments", [])

    teachers = teachers_all[:teacher_limit]
    subjects = subjects_all[:subject_limit]
    sections = sections_all[:section_limit]
    rooms = rooms_all[:section_limit]
    requirements = requirements_all[:assignment_limit]

    teacher_lines = [f"{_truncate_text(t.id, 32)}: {_truncate_text(str(t.name), 48)}" for t in teachers]
    subject_lines = [f"{_truncate_text(s.id, 40)}: {_truncate_text(str(s.name), 56)}" for s in subjects]
    section_lines = [f"{_truncate_text(s.id, 24)}: {_truncate_text(str(s.name), 48)}" for s in sections]
    room_lines = [
        (
            f"{_truncate_text(r.id, 28)}: {_truncate_text(str(r.name), 36)} | "
            f"usage={_truncate_text(str(getattr(getattr(r, 'usage_mode', None), 'value', getattr(r, 'usage_mode', 'general'))), 18)} | "
            f"section={_truncate_text(str(getattr(r, 'assigned_section_id', '') or '-'), 18)}"
        )
        for r in rooms
    ]
    requirement_lines = [
        (
            f"{_truncate_text(a.id, 28)}: "
            f"teacher={_truncate_text(str(a.teacher_id), 24)}, "
            f"subject={_truncate_text(str(a.subject_id), 24)}, "
            f"section={_truncate_text(str(a.section_id), 18)}, "
            f"hours={a.hours_per_week}"
        )
        for a in requirements
    ]

    tail_info = []
    if len(teachers_all) > len(teachers):
        tail_info.append(f"teachers+{len(teachers_all) - len(teachers)}")
    if len(subjects_all) > len(subjects):
        tail_info.append(f"subjects+{len(subjects_all) - len(subjects)}")
    if len(sections_all) > len(sections):
        tail_info.append(f"sections+{len(sections_all) - len(sections)}")
    if len(rooms_all) > len(rooms):
        tail_info.append(f"rooms+{len(rooms_all) - len(rooms)}")
    if len(requirements_all) > len(requirements):
        tail_info.append(f"requirements+{len(requirements_all) - len(requirements)}")

    tail_line = f"\n\nTrimmedContext: {', '.join(tail_info)}" if tail_info else ""

    return (
        "ΔΙΑΘΕΣΙΜΑ IDs:\n"
        f"Teachers:\n{chr(10).join(teacher_lines) if teacher_lines else '(none)'}\n\n"
        f"Subjects:\n{chr(10).join(subject_lines) if subject_lines else '(none)'}\n\n"
        f"Sections:\n{chr(10).join(section_lines) if section_lines else '(none)'}\n\n"
        f"Rooms:\n{chr(10).join(room_lines) if room_lines else '(none)'}\n\n"
        f"TeachingRequirements:\n{chr(10).join(requirement_lines) if requirement_lines else '(none)'}"
        f"{tail_line}"
    )


def _format_history(
    history: Optional[List[Dict[str, str]]],
    max_turns: int = 6,
    max_chars_per_turn: int = 280,
    max_total_chars: int = 1200,
) -> str:
    if not history:
        return ""

    turns = history[-max_turns:]
    lines = []
    total_chars = 0
    for turn in turns:
        role = turn.get("role", "user")
        content = _truncate_text(str(turn.get("content", "")), max_chars_per_turn)
        line = f"{role.upper()}: {content}"
        if total_chars + len(line) > max_total_chars:
            break
        lines.append(line)
        total_chars += len(line)
    return "\n".join(lines)


class CodexAssistantNLP:
    """Structured intents through the existing signed-in Codex connection."""

    def __init__(self, *, agent=None):
        self._agent = agent

    def _run_structured_prompt(self, prompt, *, model_cls, history=None, state_data=None):
        from src.codex_agent_wrapper import CodexAgentWrapper

        agent = self._agent or CodexAgentWrapper()
        if not agent.get_status().get("authenticated"):
            raise NLPConfigurationError("Χρειάζεται σύνδεση OpenAI/Codex από τις ρυθμίσεις AI Assistant.")
        instructions = "\n\n".join([
            timetable_agent_compact_instructions(),
            "Μετέτρεψε το αίτημα σε JSON σύμφωνα με το schema. Μην εκτελέσεις εντολές ή αλλαγές. "
            "Επέστρεψε μόνο το JSON. Αν λείπουν στοιχεία, ζήτησε διευκρίνιση.",
            json.dumps(model_cls.model_json_schema(), ensure_ascii=False),
            _format_state_context(state_data),
        ])
        chunks = []
        try:
            for event in agent.run_streamed(
                prompt, instructions=instructions, conversation=history or [],
                sandbox_mode="read-only", network_access=False,
            ):
                if event.get("type") == "error":
                    raise NLPInferenceError(str(event.get("content") or event.get("message") or "Σφάλμα OpenAI/Codex."))
                if event.get("type") == "chunk":
                    chunks.append(str(event.get("content") or ""))
            return model_cls.model_validate_json(_extract_first_json_object("".join(chunks)))
        except NLPInferenceError:
            raise
        except Exception as exc:
            raise NLPInferenceError(f"Δεν αναγνωρίστηκε έγκυρη απάντηση OpenAI/Codex: {exc}") from exc

    def _parse_single_intent(self, *, user_text, history=None, state_data=None):
        intent = _build_bulk_room_setup_intent(user_text, state_data)
        if intent is not None:
            return intent
        intent = build_deterministic_intent(user_text, state_data)
        if intent is not None and not _is_degenerate_room_create_intent(intent):
            if not (intent.needs_clarification and not intent.actions and state_data is None):
                return intent
        return self._run_structured_prompt(
            user_text, model_cls=AssistantIntent, history=history, state_data=state_data,
        )

    def _parse_compound_intent(
        self,
        *,
        user_text: str,
        history: Optional[List[Dict[str, str]]] = None,
        state_data: Optional[Any] = None,
    ) -> Optional[AssistantIntent]:
        clauses = _split_compound_user_text(user_text)
        if len(clauses) < 2:
            return None

        working_state = state_data.model_copy(deep=True) if state_data is not None else None
        combined_actions: list[AssistantAction] = []

        for index, clause in enumerate(clauses, start=1):
            intent = self._parse_single_intent(
                user_text=clause,
                history=history,
                state_data=working_state,
            )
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
            assistant_text=f"Ετοίμασα {len(combined_actions)} ενέργειες από {len(clauses)} βήματα και θα τις εκτελέσω με τη σειρά που τις έδωσες.",
            actions=combined_actions,
            needs_clarification=False,
            clarification_question=None,
        )

    def parse_intent(
        self,
        user_text: str,
        history: Optional[List[Dict[str, str]]] = None,
        state_data: Optional[Any] = None,
    ) -> AssistantIntent:
        compound_intent = self._parse_compound_intent(
            user_text=user_text,
            history=history,
            state_data=state_data,
        )
        if compound_intent is not None:
            return compound_intent

        return self._parse_single_intent(
            user_text=user_text,
            history=history,
            state_data=state_data,
        )

    def parse_followup_intent(self, original_user_text, clarification_question, followup_answer, history=None, state_data=None):
        prompt = f"Αρχικό αίτημα: {original_user_text}\nΔιευκρίνιση: {clarification_question}\nΑπάντηση: {followup_answer}"
        return self._run_structured_prompt(prompt, model_cls=AssistantIntent, history=history, state_data=state_data)

    def parse_preference_feedback(self, comment, rating):
        return self._run_structured_prompt(
            f"Βαθμολογία: {int(rating)}/5\nΣχόλιο: {comment}", model_cls=PreferenceFeedbackIntent,
        )
