"""Narrow single-request parsing of total workload; local assignments stay intact."""
import re
import unicodedata
from src.domain.actions import AssistantIntent


def workload_intent(prompt, data):
    if data is None:
        return None
    text = "".join(c for c in unicodedata.normalize("NFD", prompt.casefold()) if not unicodedata.combining(c)).replace("ς", "σ")
    if not any(token in text for token in ("συνολ", "αλλο σχολ", "αλλα σχολ", "total teaching")):
        return None
    if any(token in text for token in ("τουλαχιστον", "το πολυ", "εκτακ", "απουσ", "λειπει", "σχολα", "χωρισ κενα", "ενω", ";", "?", "πως ", "μπορει", "εαν ")):
        return None  # Compound/conditional/range requests require the existing planner.
    match = re.search(r"\b([1-9]|1[0-2])\s*ωρεσ\s*(?:διδασκαλιασ\s*)?(?:την\s*μερα|τη\s*μερα|καθε\s*μερα|ανα\s*ημερα|την\s*ημερα)", text)
    if not match or len(set(re.findall(r"\d+", text))) != 1:
        return None
    from src.services.assistant_deterministic import _resolve_from_prompt
    teacher, candidates = _resolve_from_prompt(prompt, data.teachers)
    if teacher is None:
        return AssistantIntent(needs_clarification=True, clarification_question="Για ποιον εκπαιδευτικό θέλεις ημερήσιο στόχο συνολικής διδασκαλίας;")
    # Ensure a second named teacher is never silently ignored by the local shortcut.
    others = [t for t in data.teachers if t.id != teacher.id]
    other, ambiguous = _resolve_from_prompt(prompt, others)
    if other is not None or ambiguous:
        return None
    hours = int(match.group(1)); hard = "υποχρεωτικ" in text or "ακριβωσ" in text
    return AssistantIntent.model_validate({"assistant_text":
        f"Για τον/την {teacher.name} προτείνω {'υποχρεωτικό' if hard else 'προτιμώμενο'} στόχο {hours} συνολικών ωρών διδασκαλίας την ημέρα. "
        "Οι ώρες στο σχολείο μας και οι αναθέσεις του παραμένουν ξεχωριστές. Συνυπολογίζονται μόνο οι δηλωμένες εξωτερικές διδακτικές ώρες, όχι η μετακίνηση.",
        "actions": [{"action_type": "set_teacher_workload_target", "teacher_workload_target": {
            "teacher_id": teacher.id, "daily_hours": hours, "hard": hard, "weight": 100}}]})


def requires_external_planner(prompt):
    text = "".join(c for c in unicodedata.normalize("NFD", prompt.casefold()) if not unicodedata.combining(c))
    return any(term in text for term in ("αλλο σχολ", "αλλα σχολ", "συστεγ", "μετακιν", "συνολικ", "total teaching"))
