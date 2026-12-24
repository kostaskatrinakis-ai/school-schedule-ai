"""Validate Codex plans and report only outcomes confirmed by the app engine."""
from __future__ import annotations

import json
import re
from typing import Any, Callable

from pydantic import ValidationError

from src.data_models import AssistantIntent
from src.services.action_catalog import allowed_ai_commands, risk_for_command
from src.services.action_executor import execute_assistant_intent
from src.services.section_builder_request import section_builder_question


def greek_message(value: Any, fallback: str) -> str:
    text = str(value or "").strip()
    if not re.search(r"[Α-Ωα-ωάέήίόύώ]", text) or any(token in text for token in ("Traceback", "{'", '"status":', "validation error", "https://errors.pydantic")):
        return fallback
    replacements = {
        "name και grade": "όνομα και τάξη", "name": "όνομα", "grade": "τάξη",
        "member_section_ids": "τμήματα που συμμετέχουν", "teacher_id": "κωδικός εκπαιδευτικού",
        "subject_id": "κωδικός μαθήματος", "section_id": "κωδικός τμήματος",
        "hours_per_week": "εβδομαδιαίες ώρες", "teaching group": "ομάδα διδασκαλίας",
        "teaching groups": "ομάδες διδασκαλίας", "AssistantIntent JSON": "αίτημα αλλαγής",
    }
    for original in sorted(replacements, key=len, reverse=True):
        text = re.sub(r"\b" + re.escape(original) + r"\b", replacements[original], text)
    return text


def _question(question: str, *, retry: bool = False, detail: Any = None) -> dict[str, Any]:
    # Only the first question is active. Subsequent missing facts are addressed
    # with the user's answer and a fresh snapshot on the next turn.
    match = re.search(r"[;?]", question)
    if match:
        question = question[:match.end()].strip()
    return {
        "status": "needs_clarification", "saved": False, "needs_clarification": True,
        "message": "Δεν έχει αποθηκευτεί καμία αλλαγή. " + question,
        "clarification_question": question, "continue_model": retry,
        "command_results": [] if detail is None else [detail],
    }


def _payload(item: dict[str, Any]) -> dict[str, Any]:
    value = item.get("payload") or {}
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise ValueError("Payload must be an object")
    return value


def _intent_question(payload: dict[str, Any], state_manager: Any) -> str | None:
    intent = AssistantIntent.model_validate(payload.get("intent", payload))
    if intent.needs_clarification:
        return greek_message(intent.clarification_question, "Ποια στοιχεία θέλεις να χρησιμοποιήσω για την αλλαγή;")
    for action in intent.actions:
        if action.action_type.value == "create_section" and action.section:
            if not action.section.name or not action.section.grade:
                return "Ποιο όνομα και ποια τάξη θέλεις για το νέο τμήμα;"
            if action.section.count is None or action.section.count <= 0:
                return "Πόσους μαθητές θέλεις σε κάθε νέο τμήμα;"
    # The domain executor works on a deep copy, so validation cannot persist a partial plan.
    _, preview = execute_assistant_intent(state_manager.data, intent)
    if preview.needs_clarification:
        return greek_message(preview.clarification_question, "Ποια στοιχεία θέλεις να χρησιμοποιήσω για την αλλαγή;")
    if preview.errors:
        reason = greek_message(preview.errors[0], "Δεν μπόρεσα να αντιστοιχίσω όλα τα στοιχεία του αιτήματος.")
        return reason + " Μπορείς να διευκρινίσεις τα στοιχεία που λείπουν ή χρειάζονται διόρθωση;"
    return None


def execute_plan(plan: dict[str, Any], state_manager: Any, run_command: Callable, *,
                 local_desktop_owner: bool = False) -> dict[str, Any]:
    # Only the native transport supplies this trusted context; plan/payload claims
    # never grant permission. Remote and generic callers retain the saved gate.
    if plan.get("needs_clarification"):
        return _question(greek_message(plan.get("clarification_question"), "Ποια στοιχεία θέλεις να χρησιμοποιήσω για την αλλαγή;"))
    commands = plan.get("commands")
    if not isinstance(commands, list) or not commands or len(commands) > 18:
        return _question("Ποια αλλαγή θέλεις να κάνω;", retry=True, detail={"error": "The plan has no commands."})

    prepared = []
    for item in commands:
        if not isinstance(item, dict):
            return _question("Δεν μπόρεσα να διαβάσω το αίτημα αλλαγής. Μπορείς να το διατυπώσεις ξανά;", retry=True)
        command = str(item.get("command") or "").strip().lower()
        if command not in allowed_ai_commands():
            return _question("Η συγκεκριμένη ενέργεια δεν υποστηρίζεται από την εφαρμογή. Τι ακριβώς θέλεις να αλλάξω;", retry=True, detail={"unsupported_command": command})
        if risk_for_command(command) != "read" and not (local_desktop_owner is True or state_manager.data.assistant_settings.codex_admin_write):
            return {"status": "error", "saved": False, "message": "Δεν έγινε αλλαγή, επειδή η δυνατότητα αλλαγών από τον assistant είναι απενεργοποιημένη στις Ρυθμίσεις."}
        if risk_for_command(command) == "destructive" and item.get("confirm_destructive") is not True:
            return _question("Η ενέργεια διαγράφει ή αντικαθιστά αποθηκευμένα στοιχεία. Επιβεβαιώνεις ότι θέλεις να προχωρήσω με αυτήν ακριβώς την αλλαγή;")
        try:
            payload = _payload(item)
            if command == "gel-groups" and payload.get("remove") and item.get("confirm_destructive") is not True:
                return _question("Επιβεβαιώνεις τη διαγραφή της συγκεκριμένης κατανομής ΓΕΛ;")
            if command == "apply-intent":
                actions = payload.get("intent", payload).get("actions", [])
                if any(str(action.get("action_type", "")).startswith("delete_") for action in actions if isinstance(action, dict)) and item.get("confirm_destructive") is not True:
                    return _question("Επιβεβαιώνεις τη διαγραφή αυτών των συγκεκριμένων στοιχείων;")
            question = None
            if command == "build-general-sections":
                question = section_builder_question(payload)
            elif command == "apply-intent":
                question = _intent_question(payload, state_manager)
            if question:
                return _question(question, retry=True, detail={"command": command, "payload": payload, "clarification_question": question})
        except (ValidationError, ValueError, TypeError) as exc:
            return _question("Δεν μπόρεσα να αντιστοιχίσω σωστά τα στοιχεία. Ποια ακριβώς αλλαγή θέλεις να κάνω;", retry=True, detail={"command": command, "validation_error": str(exc)})
        prepared.append((command, payload))

    results = []
    for command, payload in prepared:
        try:
            result = run_command(command, json.dumps(payload, ensure_ascii=False))
        except Exception:
            result = {"status": "error", "saved": False, "errors": ["Παρουσιάστηκε πρόβλημα κατά την εκτέλεση της αλλαγής. Δοκίμασε ξανά."]}
        results.append({"command": command, "result": result})
        if result.get("errors") or result.get("needs_clarification") or result.get("status") not in {"ok", "success"}:
            break

    saved = any(item["result"].get("saved") for item in results)
    if saved:
        state_manager.data = state_manager.load_data()
    return summarize_results(results, expected_count=len(prepared))


def summarize_results(results: list[dict[str, Any]], *, expected_count: int) -> dict[str, Any]:
    saved = any(item["result"].get("saved") for item in results)
    failed = len(results) != expected_count or any(
        item["result"].get("errors") or item["result"].get("needs_clarification")
        or item["result"].get("status") not in {"ok", "success"} for item in results
    )
    read_only = all(risk_for_command(item["command"]) == "read" for item in results)
    sections = [row for item in results if item["command"] == "build-general-sections" and item["result"].get("saved") for row in item["result"].get("sections", [])]
    if saved and failed:
        headline = "Αποθηκεύτηκε μόνο μέρος των αλλαγών. Οι υπόλοιπες ενέργειες δεν εκτελέστηκαν."
    elif sections and not failed:
        headline = f"Αποθηκεύτηκαν {len(sections)} τμήματα, με συνολικά {sum(int(row.get('count') or 0) for row in sections)} μαθητές."
    elif saved:
        headline = "Οι αλλαγές αποθηκεύτηκαν."
    else:
        headline = "Δεν αποθηκεύτηκε καμία αλλαγή."
    details = []
    for item in results:
        result = item["result"]
        if result.get("saved"):
            if item["command"] == "build-general-sections":
                details.extend(f"{row.get('name') or row.get('id')}: {row.get('count', 0)} μαθητές." for row in result.get("sections", []))
            else:
                details.extend(greek_message(value, "Αποθηκεύτηκε η ζητούμενη αλλαγή.") for value in result.get("applied", []))
        if result.get("needs_clarification"):
            details.append(greek_message(result.get("clarification_question"), "Ποια στοιχεία θέλεις να χρησιμοποιήσω για να συνεχίσω;"))
        for key, fallback in (("errors", "Η εφαρμογή δεν μπόρεσε να εκτελέσει το αίτημα. Δοκίμασε ξανά."), ("warnings", "Χρειάζεται έλεγχος των στοιχείων πριν συνεχίσουμε.")):
            details.extend(greek_message(value, fallback) for value in result.get(key, []))
    return {
        "status": "partial" if saved and failed else "needs_attention" if failed else "ok",
        "saved": saved, "message": "\n\n".join([headline] + list(dict.fromkeys(details))),
        "command_results": results, "continue_model": read_only and not failed,
    }
