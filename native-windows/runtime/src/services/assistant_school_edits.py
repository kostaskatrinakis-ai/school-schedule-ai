"""Precise school edits shared by native Codex chat and intent parsing."""
from __future__ import annotations

import re
import unicodedata

from src.data_models import (ActionType, AssistantAction, AssistantIntent, ConstraintActionPayload,
                             ConstraintType, Day, TeachingRequirementActionPayload)
from src.services.entity_resolution import text_variants


def folded(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.lower())
                   if not unicodedata.combining(c))


NUMBERS = {"μια": 1, "μιαν": 1, "ενα": 1, "δυο": 2, "τρεις": 3,
           "τρια": 3, "τεσσερις": 4, "τεσσερα": 4, "πεντε": 5, "εξι": 6,
           "επτα": 7, "εφτα": 7, "οκτω": 8, "εννεα": 9, "δεκα": 10}
NUMBER = r"(?:\d+|" + "|".join(NUMBERS) + r")"


def number(value):
    return int(value) if value.isdigit() else NUMBERS[value]


def entities(text, rows, *, surnames=False):
    words = re.findall(r"[a-zα-ω0-9_]+", folded(text))
    variants = [set(text_variants(word)) for word in words]
    found = []
    for row in rows:
        row_ids = set(text_variants(row.id))
        tokens = re.findall(r"[a-zα-ω0-9]+", folded(row.name))
        matches = [i for i, token in enumerate(tokens) if any(
            set(text_variants(token)) & value or
            (len(token) >= 4 and any(v.rstrip("ΣS") == t.rstrip("ΣS")
                                   for v in value for t in text_variants(token)))
            for value in variants)]
        full = bool(tokens) and len(matches) == len(tokens)
        named = full or (surnames and bool(matches))
        exact_id = any(row_ids & value for value in variants)
        if exact_id or named:
            found.append((row, full or exact_id, set(tokens[i] for i in matches)))
    # A full name takes precedence over another person's shared given name.
    full_tokens = set().union(*(matched for _, full, matched in found if full)) if found else set()
    return [row for row, full, matched in found if full or not matched <= full_tokens]


def question(text):
    return AssistantIntent(assistant_text="Χρειάζομαι διευκρίνιση πριν αλλάξω τα στοιχεία.",
                           actions=[], needs_clarification=True, clarification_question=text)


def _break_intent(text, data):
    normalized = folded(text)
    if "αναθεσ" in normalized or any(word in normalized for word in ["αφαιρε", "διαγρα", "σβησ"]):
        return None
    if not ("συνεχο" in normalized and "κεν" in normalized and
            any(word in normalized for word in ["μετα", "επειτα", "αμεσως"])):
        return None
    count = re.search(rf"\b({NUMBER})\s*(?:ωρ|συνεχο)", normalized)
    if not count:
        return question("Μετά από πόσες συνεχόμενες ώρες διδασκαλίας θέλεις το κενό;")
    block = number(count.group(1))
    if not 2 <= block <= data.schedule_frame.periods_per_day:
        return question("Πόσες συνεχόμενες ώρες, από 2 έως το ημερήσιο ωράριο, θέλεις πριν από το κενό;")
    weight_match = re.search(r"(?:βαρος|βαρυτητα|weight)\s*[:=]?\s*(\d+)", normalized)
    weight = int(weight_match.group(1)) if weight_match else 10
    if not 1 <= weight <= 100:
        return question("Ποιο βάρος από 1 έως 100 θέλεις για το κενό;")
    teachers = entities(text, data.teachers, surnames=True)
    if not teachers:
        return question("Για ποιους υπάρχοντες εκπαιδευτικούς θέλεις κενό μετά τη συνεχόμενη διδασκαλία;")
    prefix = re.split(r"\b(?:οταν|μετα|επειτα|αν)\b", normalized)[0]
    ignored = {"βαλε", "ορισε", "προσθεσε", "περιορισμο", "περιορισμος", "κανονα", "κανονας",
               "θελω", "εκπαιδευτικοι", "εκπαιδευτικους", "καθηγητες", "καθηγητριες", "υποχρεωτικα",
               "δευτερα", "τριτη", "τεταρτη", "πεμπτη", "παρασκευη"}
    if any(not entities(token, data.teachers, surnames=True) and token not in ignored
           for token in re.findall(r"[a-zα-ω]{4,}", prefix)):
        return None  # Let the agent resolve any other named person; never apply only a subset.
    for token in re.findall(r"[a-zα-ω]{4,}", normalized):
        matches = entities(token, data.teachers, surnames=True)
        if len(matches) > 1 and len(teachers) > 1 and not any(folded(t.name) in normalized for t in matches):
            return question("Ποιον εκπαιδευτικό εννοείς; " + ", ".join(t.name for t in matches))
    day = next((day for key, day in [("δευτερα", Day.MONDAY), ("τριτη", Day.TUESDAY),
               ("τεταρτη", Day.WEDNESDAY), ("πεμπτη", Day.THURSDAY), ("παρασκευη", Day.FRIDAY)]
                if key in normalized), None)
    hard = any(word in normalized for word in ["υποχρεωτικ", "αυστηρ", "απαραβατ"])
    actions = []
    for teacher in teachers:
        existing = [c for c in data.constraints if c.constraint_type == ConstraintType.TEACHER_BREAK_AFTER_CONSECUTIVE
                    and getattr(c, "teacher_id", None) == teacher.id and c.day == day]
        if len(existing) > 1:
            return question(f"Υπάρχουν πολλοί κανόνες διαλείμματος για {teacher.name}. Ποιον θέλεις να αλλάξω;")
        payload = ConstraintActionPayload(teacher_id=teacher.id, scope="teacher",
            constraint_type=ConstraintType.TEACHER_BREAK_AFTER_CONSECUTIVE, day=day,
            min_consecutive_periods=block, weight=weight, is_hard=hard)
        if existing:
            payload.id = existing[0].id
        actions.append(AssistantAction(action_type=ActionType.UPDATE_CONSTRAINT if existing else ActionType.CREATE_CONSTRAINT,
                                       constraint=payload))
    return AssistantIntent(assistant_text=f"Κενό μετά από {block} συνεχόμενες ώρες για " +
        ", ".join(t.name for t in teachers) + f", με βάρος {weight}.", actions=actions)


def _assignment_intent(text, data):
    normalized = folded(text)
    if any(word in normalized for word in ["συνδιδασκαλ", "αιθουσ", "μεταφερε", "αντικαταστ", "τυπου", "διαθεσιμο",
                                          "περιορισμ", "εφημερι", "ρυθμισ", "κενο"]):
        return None  # These require additional fields from the complete tool schema.
    if not any(word in normalized for word in ["αναθεσ", "διδασκ", "ωρα στο", "ωρες στο", "ωρα στο", "ωρες για"]):
        return None
    deleting = any(word in normalized for word in ["διαγραψ", "διαγραφ", "σβησ", "αφαιρεσ", "αφαιρε", "βγαλε", "delete", "remove"])
    creating = any(word in normalized for word in ["προσθεσ", "δημιουργ", "καταχωρ", "βαλε", "create"]) or bool(re.search(r"\bαναθεσε\b", normalized))
    hours_match = re.search(rf"\b({NUMBER})\s*ωρ(?:α|ες|ων)\b", normalized)
    hours = number(hours_match.group(1)) if hours_match else None
    # A coordinated removal can include another entity, e.g. a teacher AND
    # their assignments. This shortcut only handles assignment rows; leave the
    # complete request to the typed agent instead of silently deleting a subset.
    # Numeric hour corrections ("one hour and not two") remain supported below.
    if deleting and hours is None and re.search(r"\b(?:και|μαζι\s+με|and|with)\b", normalized):
        return None
    correction = hours is not None and any(word in normalized for word in ["οχι", "αντι", "διορθ", "αλλαξ", "ενημερω", "κανε", "κανει", "καινει", "μειωσ", "ορισε"])
    if creating and deleting:
        return None
    if not (deleting or creating or correction):
        return None
    teachers = entities(text, data.teachers, surnames=True)
    subjects = entities(text, data.subjects)
    sections = entities(text, data.sections)
    explicit = [r for r in data.teaching_requirements if re.search(r"(?<!\w)" + re.escape(folded(r.id)) + r"(?!\w)", normalized)]
    for matches, label in [(teachers, "εκπαιδευτικό"), (subjects, "μάθημα"), (sections, "τμήμα")]:
        if len(matches) > 1:
            return question(f"Ποιο {label} εννοείς; " + ", ".join(row.name for row in matches))
    if creating:
        if not (teachers and subjects and sections and hours):
            return question("Για τη νέα ανάθεση χρειάζομαι εκπαιδευτικό, μάθημα, τμήμα και εβδομαδιαίες ώρες. Ποιο στοιχείο λείπει;")
        return AssistantIntent(assistant_text="Θα προσθέσω τη νέα ανάθεση.", actions=[AssistantAction(
            action_type=ActionType.CREATE_ASSIGNMENT, assignment=TeachingRequirementActionPayload(
                teacher_id=teachers[0].id, teacher_name=teachers[0].name,
                subject_id=subjects[0].id, subject_name=subjects[0].name,
                section_id=sections[0].id, section_name=sections[0].id, hours_per_week=hours))])
    if not (explicit or teachers or subjects or sections):
        return question("Ποια ανάθεση θέλεις να αλλάξω; Δώσε εκπαιδευτικό, τμήμα, μάθημα ή το ID της.")
    matches = explicit or [r for r in data.teaching_requirements
        if (not teachers or r.teacher_id == teachers[0].id)
        and (not subjects or r.subject_id == subjects[0].id)
        and (not sections or r.section_id == sections[0].id)]
    if not matches:
        return question("Δεν βρήκα ανάθεση με αυτά τα στοιχεία. Ποια υπάρχουσα ανάθεση εννοείς;")
    all_rows = deleting and hours is None and ("ολες" in normalized or "all assignments" in normalized)
    if len(matches) > 1 and not all_rows:
        names = {s.id: s.name for s in data.subjects}
        return question("Ποια ανάθεση εννοείς; " + "; ".join(
            f"{names.get(r.subject_id, r.subject_id)} στο {r.section_id} ({r.hours_per_week} ώρες, {r.id})" for r in matches))
    # 'Μία ώρα, όχι δύο, αφαίρεσέ την' updates the load; it does not delete the row.
    action_type = ActionType.UPDATE_ASSIGNMENT if correction else ActionType.DELETE_ASSIGNMENT if deleting else None
    if action_type is None:
        return None
    if deleting and hours is not None and not correction:
        if len(matches) != 1:
            return question("Από ποια ανάθεση θέλεις να αφαιρέσω ώρες;")
        hours = matches[0].hours_per_week - hours
        action_type = ActionType.UPDATE_ASSIGNMENT if hours > 0 else ActionType.DELETE_ASSIGNMENT
        if hours < 0:
            return question("Οι ώρες που ζήτησες να αφαιρέσω υπερβαίνουν την ανάθεση. Πόσες ώρες πρέπει να μείνουν;")
    return AssistantIntent(assistant_text="Θα ενημερώσω την ανάθεση." if action_type == ActionType.UPDATE_ASSIGNMENT
                           else "Θα αφαιρέσω τις συγκεκριμένες αναθέσεις.", actions=[AssistantAction(
        action_type=action_type, assignment=TeachingRequirementActionPayload(
            id=row.id, **({"hours_per_week": hours} if action_type == ActionType.UPDATE_ASSIGNMENT else {}))) for row in matches])


def build_school_edit_intent(prompt, data):
    """Recognize complete explicit edits only; unresolved compound text stays with the agent."""
    normalized = folded(prompt)
    if data is None or re.search(r"\b(?:ποια|ποιες|ποιος|ποιο|ποσες|ποσα|γιατι|πως|δειξε|ελεγξε|μην)\b", normalized):
        return None
    if re.search(r"\b(?:μη|δεν)\s+(?:\w+\s+){0,2}(?:αφαιρε|διαγρα|σβη|προσθε|δημιουργ|αλλα|ενημε|βαλ|βγαλ)", normalized):
        return None
    if re.search(r"\bοχι\s+(?:να\s+)?(?:αφαιρε|διαγρα|σβη|προσθε|δημιουργ|αλλα|ενημε|βαλ|βγαλ)", normalized):
        return None
    clauses = [part.strip() for part in re.split(r"[.!?;\n]+\s*|\s+και\s+(?=(?:μετα\s+)?(?:προσθεσ|αφαιρεσ|διαγραψ|διορθω|αλλαξ|ενημερω))", folded(prompt)) if part.strip()]
    intents = []
    for clause in clauses:
        intent = _break_intent(clause, data) or _assignment_intent(clause, data)
        if intent is None:
            return None
        if intent.needs_clarification:
            return intent
        intents.append(intent)
    if not intents:
        return None
    return AssistantIntent(assistant_text=" ".join(i.assistant_text for i in intents),
                           actions=[action for intent in intents for action in intent.actions])
