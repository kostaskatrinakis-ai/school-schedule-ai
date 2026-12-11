from __future__ import annotations

import re
from typing import Any, Callable, Optional

from src.data_models import AssistantIntent
from src.services.assistant_deterministic import build_deterministic_intent
from src.services.entity_resolution import resolve_entity_from_items
from src.services.assistant_pending import AssistantPendingTask
from src.services.assistant_workflows import build_split_language_sections_intent


FollowupParser = Callable[..., AssistantIntent]


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _extract_first_int(value: str) -> Optional[int]:
    match = re.search(r"\b(\d+)\b", str(value or ""))
    if not match:
        return None
    return int(match.group(1))


def _fill_pending_intent_from_followup(
    *,
    task: AssistantPendingTask,
    prompt: str,
    state_data: Any,
) -> Optional[AssistantIntent]:
    if not task.raw_intent:
        return None

    try:
        intent = AssistantIntent.model_validate(task.raw_intent)
    except Exception:
        return None

    if not intent.actions:
        return None

    question = _normalize_text(task.clarification_question or "")
    answer = str(prompt or "").strip()
    if not answer:
        return None

    action = intent.actions[0]

    def _resolve(items: list[object]):
        item, matches = resolve_entity_from_items(answer, items)
        return item, matches

    if "ποιο τμημα" in question or "ποιο τμήμα" in question:
        section, _ = _resolve(list(getattr(state_data, "sections", []) or []))
        if section is None:
            return None
        if action.section is not None:
            action.section.id = section.id
            if not action.section.name:
                action.section.name = section.name
        if action.room is not None:
            action.room.section_id = section.id
            if not action.room.section_name:
                action.room.section_name = section.name
        if action.assignment is not None:
            action.assignment.section_id = section.id
            if not action.assignment.section_name:
                action.assignment.section_name = section.name
        if action.constraint is not None:
            action.constraint.section_id = section.id
        return intent

    if "ποια αιθουσα" in question or "ποια αίθουσα" in question:
        room, _ = _resolve(list(getattr(state_data, "rooms", []) or []))
        if room is None or action.room is None:
            return None
        action.room.id = room.id
        if not action.room.name:
            action.room.name = room.name
        return intent

    if "ποιο μαθημα" in question or "ποιο μάθημα" in question or "ποια μαθηματα" in question or "ποια μαθήματα" in question:
        subjects = list(getattr(state_data, "subjects", []) or [])
        matches = []
        for part in re.split(r"[,/]| και ", answer, flags=re.IGNORECASE):
            item, _ = resolve_entity_from_items(part.strip(), subjects)
            if item is not None and item.id not in [subject.id for subject in matches]:
                matches.append(item)
        if not matches:
            subject, _ = _resolve(subjects)
            if subject is not None:
                matches = [subject]
        if not matches:
            return None
        if action.subject is not None and len(matches) == 1:
            action.subject.id = matches[0].id
            if not action.subject.name:
                action.subject.name = matches[0].name
        if action.assignment is not None and len(matches) == 1:
            action.assignment.subject_id = matches[0].id
            if not action.assignment.subject_name:
                action.assignment.subject_name = matches[0].name
        if action.room is not None:
            action.room.subject_ids = [subject.id for subject in matches]
            if not action.room.subject_names:
                action.room.subject_names = [subject.name for subject in matches]
        return intent

    if "ποιον καθηγητη" in question or "ποιον καθηγητή" in question:
        teacher, _ = _resolve(list(getattr(state_data, "teachers", []) or []))
        if teacher is None:
            return None
        if action.teacher is not None:
            action.teacher.id = teacher.id
            if not action.teacher.name:
                action.teacher.name = teacher.name
        if action.assignment is not None:
            action.assignment.teacher_id = teacher.id
            if not action.assignment.teacher_name:
                action.assignment.teacher_name = teacher.name
        if action.constraint is not None:
            action.constraint.teacher_id = teacher.id
            if not action.constraint.teacher_name:
                action.constraint.teacher_name = teacher.name
        return intent

    if "ποσους μαθητες" in question or "πόσους μαθητές" in question:
        count = _extract_first_int(answer)
        if count is None:
            return None
        if action.section is not None:
            action.section.count = count
            return intent
        return None

    if "πώς θέλετε να ονομάσω την αίθουσα" in question or "πως θελετε να ονομασω την αιθουσα" in question:
        if action.room is None:
            return None
        action.room.name = answer
        return intent

    return None


def _build_followup_reconstruction_prompt(task: AssistantPendingTask, prompt: str) -> str:
    original_prompt = task.original_prompt or ""
    question = _normalize_text(task.clarification_question or "")
    answer = str(prompt or "").strip()
    if not answer:
        return "\n".join(part for part in [original_prompt, task.clarification_question or ""] if part)

    if "ποιο τμημα" in question or "ποιο τμήμα" in question:
        return "\n".join(part for part in [original_prompt, f"τμήμα {answer}"] if part)
    if "ποια αιθουσα" in question or "ποια αίθουσα" in question:
        return "\n".join(part for part in [original_prompt, f"αίθουσα {answer}"] if part)
    if "ποιο μαθημα" in question or "ποιο μάθημα" in question or "ποια μαθηματα" in question or "ποια μαθήματα" in question:
        return "\n".join(part for part in [original_prompt, f"μάθημα {answer}"] if part)
    if "ποιον καθηγητη" in question or "ποιον καθηγητή" in question:
        return "\n".join(part for part in [original_prompt, f"καθηγητής {answer}"] if part)
    if "ποσους μαθητες" in question or "πόσους μαθητές" in question:
        return "\n".join(part for part in [original_prompt, f"{answer} μαθητές"] if part)
    if "πώς θέλετε να ονομάσω την αίθουσα" in question or "πως θελετε να ονομασω την αιθουσα" in question:
        return "\n".join(part for part in [original_prompt, f"αίθουσα {answer}"] if part)
    return "\n".join(
        part
        for part in [
            original_prompt,
            task.clarification_question or "",
            answer,
        ]
        if part
    )


def resolve_pending_followup_intent(
    *,
    prompt: str,
    raw_task: Any,
    state_data: Any,
    history: Optional[list[dict[str, str]]],
    parse_followup_intent: FollowupParser,
) -> tuple[Optional[AssistantIntent], Optional[str], Optional[str]]:
    if not raw_task:
        return None, None, None

    try:
        task = AssistantPendingTask.model_validate(raw_task)
    except Exception:
        return None, "Δεν μπόρεσα να συνεχίσω το εκκρεμές βήμα. Πες μου ξανά το αίτημά σου.", None

    if task.kind != "llm_clarification":
        return None, "Το εκκρεμές βήμα δεν υποστηρίζεται πλέον. Πες μου ξανά τι θέλεις να κάνω.", None

    enriched_intent = _fill_pending_intent_from_followup(
        task=task,
        prompt=prompt,
        state_data=state_data,
    )
    if enriched_intent is not None:
        return enriched_intent, None, task.original_prompt or prompt

    combined_prompt = _build_followup_reconstruction_prompt(task, prompt)

    deterministic_intent = build_deterministic_intent(combined_prompt, state_data)
    if deterministic_intent is None:
        deterministic_intent = build_split_language_sections_intent(combined_prompt, state_data)
    if deterministic_intent is not None:
        return deterministic_intent, None, task.original_prompt or prompt

    try:
        intent = parse_followup_intent(
            original_user_text=task.original_prompt,
            clarification_question=task.clarification_question or "",
            followup_answer=prompt,
            history=history,
            state_data=state_data,
        )
    except Exception as exc:
        return None, str(exc), None

    return intent, None, task.original_prompt or prompt
