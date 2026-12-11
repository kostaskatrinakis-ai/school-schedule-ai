"""Validate section-builder inputs before generating or saving any rows."""
from __future__ import annotations

from typing import Any


def section_builder_question(payload: dict[str, Any]) -> str | None:
    grade = str(payload.get("grade_num") or payload.get("grade") or "").strip()
    if not grade:
        return "Σε ποια τάξη θέλεις να δημιουργήσω τα τμήματα;"
    for key, question in (
        ("total_students", "Πόσοι μαθητές θα είναι συνολικά στην τάξη ή πόσους μαθητές θέλεις σε κάθε τμήμα;"),
        ("max_students_per_section", "Πόσους μαθητές θέλεις το πολύ σε κάθε τμήμα;"),
    ):
        value = payload.get(key)
        try:
            if isinstance(value, bool) or int(value) <= 0 or float(value) != int(value):
                return question
        except (TypeError, ValueError, OverflowError):
            return question
    return None
