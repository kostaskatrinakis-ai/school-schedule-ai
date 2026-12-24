"""Presentation of school identities without changing storage or solver keys."""
from __future__ import annotations
import re

_MISSING = {"teachers": "Εκπαιδευτικός που λείπει", "subjects": "Μάθημα που λείπει",
            "sections": "Τμήμα που λείπει", "rooms": "Αίθουσα που λείπει"}
_TEXT_FIELDS = {"message", "messages", "description", "detail", "details", "reason", "reasons",
                "notes", "note", "explanation", "requested", "actual", "target", "title", "label",
                "teacher", "subject", "section", "room", "summary_basis", "proof_limit", "errors", "warnings"}


def name(data, collection, identity):
    if not identity:
        return ""
    item = next((x for x in getattr(data, collection, []) if x.id == identity), None)
    return (item.name if item and str(item.name or "").strip() else _MISSING.get(collection, "Στοιχείο που λείπει"))


def rule_target_names(data, rule):
    """Names for a rule's plural selectors, scoped to their own collections."""
    return [name(data, collection, identity)
            for field, collection in (("teacher_ids", "teachers"), ("subject_ids", "subjects"),
                                      ("section_ids", "sections"))
            for identity in (getattr(rule, field, None) or ())]


def replacements(data):
    names = {}
    ambiguous = set()

    def register(key, label):
        # A room and a class can both be identified by Γ1. Free text has no
        # collection context, so never turn a rendered class name into a room.
        if key in names and names[key] != label:
            ambiguous.add(key)
        names[key] = label

    for collection in ("teachers", "subjects", "sections", "rooms", "external_schools", "duty_posts"):
        for item in getattr(data, collection, []):
            if item.id:
                register(item.id, name(data, collection, item.id))
    for item in getattr(data, "teaching_requirements", []):
        register(item.id, " · ".join([name(data, "subjects", item.subject_id), name(data, "sections", item.section_id), name(data, "teachers", item.teacher_id)]))
    from src.services.emergency_rule_audit import RULE_TITLES
    for item in getattr(data, "constraints", []):
        kind = getattr(item.constraint_type, "value", str(item.constraint_type))
        register(item.id, RULE_TITLES.get(kind, "Περιορισμός"))
    return {key: label for key, label in names.items() if key not in ambiguous}


def display_report(data, report):
    """Resolve human text in a detached report. Technical IDs stay lossless."""
    names = replacements(data)
    pattern = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(x) for x in sorted(names, key=len, reverse=True)) + r")(?![\w-])") if names else None

    def visit(node, field=""):
        if isinstance(node, dict):
            return {key: visit(value, key) for key, value in node.items()}
        if isinstance(node, list):
            return [visit(value, field) for value in node]
        if isinstance(node, str) and pattern and (field in _TEXT_FIELDS or field.endswith("_text")):
            return pattern.sub(lambda match: names[match.group()], node)
        return node
    return visit(report)
