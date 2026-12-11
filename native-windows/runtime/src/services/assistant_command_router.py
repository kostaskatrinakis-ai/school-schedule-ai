"""Τοπικός NL router για app-control εντολές πέρα από το CRUD intent schema.

Καλύπτει με ντετερμινιστικές ελληνικές φράσεις τις ενέργειες που το
AssistantIntent schema δεν εκφράζει: αρχεία προγράμματος, εφημερίες,
έκτακτο πρόγραμμα, μετακίνηση ώρας, αναφορές. Δουλεύει offline (χωρίς
LLM) και είναι ο ίδιος δρόμος για in-app chat και Telegram.

Risk πολιτική (βλ. action_catalog):
- read εντολές εκτελούνται άμεσα.
- mutate εντολές εκτελούνται όταν η φράση του χρήστη είναι σαφής εντολή.
- destructive εντολές απαιτούν μονοσήμαντο στόχο, αλλιώς ζητούν διευκρίνιση.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Callable, Optional

from src.services.assistant_deterministic import _extract_day, _resolve_from_prompt

Runner = Callable[[str, str], dict[str, Any]]


@dataclass
class RoutedCommandOutcome:
    message: str
    saved: bool = False
    status: str = "ok"
    needs_clarification: bool = False


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    no_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_marks).strip().lower()


def _has_any(text: str, parts: list[str]) -> bool:
    return any(part in text for part in parts)


_DAY_TOKENS: list[tuple[str, str]] = [
    ("δευτερα", "Monday"),
    ("τριτη", "Tuesday"),
    ("τεταρτη", "Wednesday"),
    ("πεμπτη", "Thursday"),
    ("παρασκευη", "Friday"),
    ("monday", "Monday"),
    ("tuesday", "Tuesday"),
    ("wednesday", "Wednesday"),
    ("thursday", "Thursday"),
    ("friday", "Friday"),
]

_GREEK_DAY_LABELS = {
    "Monday": "Δευτέρα",
    "Tuesday": "Τρίτη",
    "Wednesday": "Τετάρτη",
    "Thursday": "Πέμπτη",
    "Friday": "Παρασκευή",
}


def _ordered_day_period_pairs(normalized: str) -> list[tuple[str, Optional[int]]]:
    """Βρίσκει διαδοχικά ζεύγη (ημέρα, ώρα) με τη σειρά εμφάνισης στο κείμενο."""
    pairs: list[tuple[int, str, Optional[int]]] = []
    for token, day_value in _DAY_TOKENS:
        for match in re.finditer(re.escape(token), normalized):
            tail = normalized[match.end():match.end() + 24]
            period_match = re.search(r"(\d{1,2})\s*η?\s*(?:ωρα|ώρα|period)?", tail)
            period: Optional[int] = None
            if period_match:
                value = int(period_match.group(1))
                if 1 <= value <= 12:
                    period = value
            pairs.append((match.start(), day_value, period))
    pairs.sort(key=lambda item: item[0])
    deduplicated: list[tuple[str, Optional[int]]] = []
    last_start = -10
    for start, day_value, period in pairs:
        if start - last_start < 3 and deduplicated and deduplicated[-1][0] == day_value:
            continue
        deduplicated.append((day_value, period))
        last_start = start
    return deduplicated


# ── Archives ──────────────────────────────────────────────────────────


def _format_archive_line(record: dict[str, Any], index: int) -> str:
    label = str(record.get("label") or record.get("reason") or "").strip()
    kind = str(record.get("kind") or "").strip()
    created = str(record.get("created_at") or "").strip()
    filename = str(record.get("filename") or record.get("path") or "").strip()
    kind_label = {"base": "κανονικό", "emergency": "έκτακτο"}.get(kind, kind)
    parts = [f"{index}. {filename}"]
    if kind_label:
        parts.append(kind_label)
    if created:
        parts.append(created)
    if label:
        parts.append(label)
    return " — ".join(parts)


def _archives_from_runner(runner: Runner) -> list[dict[str, Any]]:
    result = runner("list-schedule-archives", "")
    archives = result.get("archives") if isinstance(result, dict) else None
    return list(archives or [])


def _match_archives(prompt_normalized: str, archives: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tokens = [token for token in re.findall(r"[0-9a-zα-ω_.\-]{3,}", prompt_normalized)]
    matches = []
    for record in archives:
        haystack = _normalize(
            " ".join(
                str(record.get(key) or "")
                for key in ("filename", "path", "label", "reason", "created_at", "kind")
            )
        )
        score = sum(1 for token in tokens if token in haystack)
        if score:
            matches.append((score, record))
    if not matches:
        return []
    matches.sort(key=lambda item: -item[0])
    top_score = matches[0][0]
    return [record for score, record in matches if score == top_score]


def _route_archives(prompt: str, normalized: str, runner: Runner) -> Optional[RoutedCommandOutcome]:
    mentions_archives = _has_any(normalized, ["αποθηκευμεν", "snapshot", "αρχειοθετη", "archive"]) and _has_any(
        normalized, ["προγραμμα", "schedule", "snapshot", "αρχειοθετη", "archive"]
    )
    if not mentions_archives:
        return None

    wants_restore = _has_any(normalized, ["επαναφορ", "επανεφερε", "restore", "γυρνα", "γυρισε"])
    wants_delete = _has_any(normalized, ["διαγραψε", "σβησε", "delete", "αφαιρεσε"])
    archives = _archives_from_runner(runner)

    if wants_restore or wants_delete:
        if not archives:
            return RoutedCommandOutcome(message="Δεν υπάρχουν αποθηκευμένα snapshots προγράμματος.")
        matched = _match_archives(normalized, archives)
        action_label = "επαναφορά" if wants_restore else "διαγραφή"
        if len(matched) != 1:
            listing = "\n".join(_format_archive_line(record, index + 1) for index, record in enumerate(archives[:10]))
            return RoutedCommandOutcome(
                message=(
                    f"Για {action_label} χρειάζομαι συγκεκριμένο snapshot. Διαθέσιμα:\n{listing}\n"
                    "Πες μου το όνομα αρχείου ή την ημερομηνία του."
                ),
                status="needs_attention",
                needs_clarification=True,
            )
        target = matched[0]
        payload = json.dumps({"path": str(target.get("path") or target.get("filename") or "")}, ensure_ascii=False)
        command = "restore-schedule-archive" if wants_restore else "delete-schedule-archive"
        result = runner(command, payload)
        errors = result.get("errors") or []
        if errors:
            return RoutedCommandOutcome(message="\n".join(str(item) for item in errors), status="error")
        applied = result.get("applied") or []
        message = "\n".join(str(item) for item in applied) or f"Ολοκληρώθηκε η {action_label}."
        if wants_restore:
            message += "\nΤο προηγούμενο πρόγραμμα αρχειοθετήθηκε αυτόματα πριν την επαναφορά."
        return RoutedCommandOutcome(message=message, saved=bool(result.get("saved")))

    if not archives:
        return RoutedCommandOutcome(message="Δεν υπάρχουν αποθηκευμένα snapshots προγράμματος.")
    listing = "\n".join(_format_archive_line(record, index + 1) for index, record in enumerate(archives[:15]))
    suffix = "" if len(archives) <= 15 else f"\n… και {len(archives) - 15} ακόμα."
    return RoutedCommandOutcome(message=f"Αποθηκευμένα προγράμματα ({len(archives)}):\n{listing}{suffix}")


# ── Duties ────────────────────────────────────────────────────────────


def _route_duties(prompt: str, normalized: str, runner: Runner) -> Optional[RoutedCommandOutcome]:
    if not _has_any(normalized, ["εφημερι", "duty", "duties"]):
        return None

    if _has_any(normalized, ["καθαρισ", "σβησε", "διαγραψε", "clear"]):
        result = runner("clear-duties", "")
        applied = result.get("applied") or ["Καθαρίστηκαν οι εφημερίες."]
        return RoutedCommandOutcome(message="\n".join(str(item) for item in applied), saved=bool(result.get("saved")))

    if _has_any(normalized, ["δημιουργ", "φτιαξε", "βγαλε", "τρεξε", "generate", "ανανεωσε"]):
        result = runner("generate-duties", "")
        errors = result.get("errors") or []
        if errors:
            return RoutedCommandOutcome(message="\n".join(str(item) for item in errors), status="error")
        applied = result.get("applied") or ["Δημιουργήθηκαν εφημερίες."]
        warnings = result.get("warnings") or []
        message = "\n".join(str(item) for item in [*applied, *warnings[:5]])
        return RoutedCommandOutcome(message=message, saved=bool(result.get("saved")))

    if _has_any(normalized, ["συνοψη", "ποσες", "ποιος", "ποιοι", "summary", "φορτο", "δειξε", "λιστα"]):
        result = runner("duty-summary", "")
        summary = result.get("duty_summary") if isinstance(result, dict) else None
        per_teacher = (summary or {}).get("per_teacher") if isinstance(summary, dict) else None
        if isinstance(per_teacher, list) and per_teacher:
            lines = []
            for row in per_teacher:
                if isinstance(row, dict):
                    name = str(row.get("teacher_name") or row.get("teacher_id") or "")
                    count = row.get("current", row.get("count", ""))
                    lines.append(f"{name}: {count}")
            uncovered = (summary or {}).get("uncovered")
            header = "Φορτίο εφημεριών ανά εκπαιδευτικό:"
            footer = f"\nΑκάλυπτες θέσεις: {uncovered}" if uncovered else ""
            return RoutedCommandOutcome(message=header + "\n" + "\n".join(lines) + footer)
        message = str(result.get("message") or "") if isinstance(result, dict) else ""
        return RoutedCommandOutcome(message=message or "Δεν υπάρχουν καταχωρημένες εφημερίες.")

    return None


# ── Emergency schedule ────────────────────────────────────────────────


def _route_emergency(prompt: str, normalized: str, manager: Any, runner: Runner) -> Optional[RoutedCommandOutcome]:
    if not _has_any(normalized, ["εκτακτ", "αναπληρωσ", "emergency"]):
        return None
    if not _has_any(normalized, ["προγραμμα", "schedule", "φτιαξε", "δημιουργ", "βγαλε", "generate"]):
        return None

    absent_teachers = []
    for teacher in getattr(manager.data, "teachers", []) or []:
        name_normalized = _normalize(getattr(teacher, "name", ""))
        if name_normalized and name_normalized in normalized:
            absent_teachers.append(teacher)
        elif _normalize(getattr(teacher, "id", "")) in normalized.split():
            absent_teachers.append(teacher)

    day = _extract_day(prompt)
    if day is None:
        pairs = _ordered_day_period_pairs(normalized)
        day_value = pairs[0][0] if pairs else None
    else:
        day_value = day.value if hasattr(day, "value") else str(day)

    if not absent_teachers:
        return RoutedCommandOutcome(
            message="Για έκτακτο πρόγραμμα χρειάζομαι ποιος εκπαιδευτικός απουσιάζει (όνομα) και ποια μέρα.",
            status="needs_attention",
            needs_clarification=True,
        )
    if not day_value:
        return RoutedCommandOutcome(
            message="Για ποια μέρα να φτιάξω το έκτακτο πρόγραμμα;",
            status="needs_attention",
            needs_clarification=True,
        )

    payload = json.dumps(
        {
            "day": day_value,
            "absent_teacher_ids": [teacher.id for teacher in absent_teachers],
            "note": "Assistant natural-language request",
        },
        ensure_ascii=False,
    )
    result = runner("generate-emergency-schedule", payload)
    errors = result.get("errors") or []
    if errors:
        return RoutedCommandOutcome(message="\n".join(str(item) for item in errors), status="error")
    applied = result.get("applied") or ["Δημιουργήθηκε έκτακτο πρόγραμμα."]
    names = ", ".join(teacher.name for teacher in absent_teachers)
    day_label = _GREEK_DAY_LABELS.get(str(day_value), str(day_value))
    return RoutedCommandOutcome(
        message=f"Έκτακτο πρόγραμμα για {day_label} (απόντες: {names}).\n" + "\n".join(str(item) for item in applied),
        saved=bool(result.get("saved")),
    )


# ── Move schedule entry ───────────────────────────────────────────────


def _find_assignment(manager: Any, prompt: str) -> tuple[Optional[Any], str]:
    data = manager.data
    section, section_matches = _resolve_from_prompt(prompt, getattr(data, "sections", []) or [])
    subject, subject_matches = _resolve_from_prompt(prompt, getattr(data, "subjects", []) or [])
    teacher, _teacher_matches = _resolve_from_prompt(prompt, getattr(data, "teachers", []) or [])
    if section is None and len(section_matches) > 1:
        return None, "Σε ποιο τμήμα αναφέρεσαι; Βρήκα περισσότερα από ένα."
    if subject is None and len(subject_matches) > 1:
        return None, "Σε ποιο μάθημα αναφέρεσαι; Βρήκα περισσότερα από ένα."

    requirements = list(getattr(data, "teaching_requirements", None) or getattr(data, "assignments", []) or [])
    candidates = []
    for requirement in requirements:
        if section is not None and str(requirement.section_id) != str(section.id):
            continue
        if subject is not None and requirement.subject_id != subject.id:
            continue
        if teacher is not None and requirement.teacher_id != teacher.id and getattr(requirement, "co_teacher_id", None) != teacher.id:
            continue
        candidates.append(requirement)
    if len(candidates) == 1:
        return candidates[0], ""
    if not candidates:
        return None, "Δεν βρήκα ανάθεση που να ταιριάζει (τμήμα/μάθημα/καθηγητής)."
    return None, "Η περιγραφή ταιριάζει σε περισσότερες από μία αναθέσεις. Δώσε τμήμα και μάθημα μαζί."


def _route_move(prompt: str, normalized: str, manager: Any, runner: Runner) -> Optional[RoutedCommandOutcome]:
    if not _has_any(normalized, ["μετακινησε", "μετεφερε", "μετακινηση", "move "]):
        return None

    pairs = _ordered_day_period_pairs(normalized)
    if len(pairs) < 2 or pairs[0][1] is None or pairs[1][1] is None:
        return RoutedCommandOutcome(
            message=(
                "Για μετακίνηση ώρας χρειάζομαι: μάθημα, τμήμα, από ποια μέρα/ώρα και σε ποια μέρα/ώρα. "
                "Παράδειγμα: «Μετακίνησε τα Μαθηματικά του Α1 από Δευτέρα 2η ώρα σε Τρίτη 3η ώρα»."
            ),
            status="needs_attention",
            needs_clarification=True,
        )
    (from_day, from_period), (to_day, to_period) = pairs[0], pairs[1]

    requirement, error_message = _find_assignment(manager, prompt)
    if requirement is None:
        return RoutedCommandOutcome(message=error_message, status="needs_attention", needs_clarification=True)

    base_schedule = getattr(manager.data, "base_schedule", None)
    entries = []
    for scheduled in getattr(base_schedule, "scheduled_assignments", []) or []:
        if str(getattr(scheduled, "requirement_id", "")) == str(requirement.id):
            entries = list(getattr(scheduled, "entries", []) or [])
            break
    entry_index = None
    for index, entry in enumerate(entries):
        entry_day = entry.slot.day.value if hasattr(entry.slot.day, "value") else str(entry.slot.day)
        if entry_day == from_day and int(entry.slot.period) == int(from_period):
            entry_index = index
            break
    if entry_index is None:
        from_label = _GREEK_DAY_LABELS.get(from_day, from_day)
        return RoutedCommandOutcome(
            message=f"Δεν βρήκα προγραμματισμένη ώρα για αυτή την ανάθεση την {from_label} την {from_period}η ώρα.",
            status="needs_attention",
            needs_clarification=True,
        )

    payload = json.dumps(
        {
            "assignment_id": requirement.id,
            "entry_index": entry_index,
            "day": to_day,
            "period": int(to_period),
        },
        ensure_ascii=False,
    )
    result = runner("move-schedule-entry", payload)
    errors = result.get("errors") or []
    if errors:
        return RoutedCommandOutcome(message="\n".join(str(item) for item in errors), status="error")
    applied = result.get("applied") or []
    to_label = _GREEK_DAY_LABELS.get(to_day, to_day)
    message = "\n".join(str(item) for item in applied) or f"Η ώρα μετακινήθηκε σε {to_label}, {to_period}η ώρα."
    return RoutedCommandOutcome(message=message, saved=bool(result.get("saved")))


# ── Clear schedule (destructive, stateless confirm) ──────────────────


def _route_clear_schedule(prompt: str, normalized: str, runner: Runner) -> Optional[RoutedCommandOutcome]:
    wants_clear = _has_any(normalized, ["καθαρισε", "καθαρισμος", "σβησε", "διαγραψε", "clear"]) and _has_any(
        normalized, ["προγραμμα", "schedule", "timetable"]
    )
    if not wants_clear:
        return None
    if _has_any(normalized, ["αποθηκευμεν", "snapshot", "αρχειοθετη", "archive", "εφημερι"]):
        return None  # archives/duties έχουν δικά τους routes

    include_emergency = _has_any(normalized, ["εκτακτ", "ολα", "emergency", "all"])
    if "οριστικα" not in normalized and "οριστικά" not in prompt.lower():
        scope_label = "κανονικού και έκτακτων προγραμμάτων" if include_emergency else "κανονικού προγράμματος"
        return RoutedCommandOutcome(
            message=(
                f"Ο καθαρισμός {scope_label} δεν αναιρείται εύκολα. "
                "Αν είσαι σίγουρος, γράψε: «καθαρισμός προγράμματος οριστικά»"
                + (" ή «καθαρισμός όλων οριστικά»." if not include_emergency else ".")
            ),
            status="needs_attention",
            needs_clarification=True,
        )

    payload = json.dumps({"include_emergency_plans": include_emergency}, ensure_ascii=False)
    result = runner("clear-schedule", payload)
    errors = result.get("errors") or []
    if errors:
        return RoutedCommandOutcome(message="\n".join(str(item) for item in errors), status="error")
    applied = result.get("applied") or ["Το πρόγραμμα καθαρίστηκε."]
    return RoutedCommandOutcome(message="\n".join(str(item) for item in applied), saved=bool(result.get("saved")))


# ── Reports ───────────────────────────────────────────────────────────


def _route_reports(prompt: str, normalized: str, runner: Runner) -> Optional[RoutedCommandOutcome]:
    if _has_any(normalized, ["συμμορφωση", "τηρηθηκαν", "compliance", "παραβιασ"]) and _has_any(
        normalized, ["περιορισμ", "constraint", "προγραμμα"]
    ):
        result = runner("constraint-compliance", "")
        rows = result.get("rows") if isinstance(result, dict) else None
        if isinstance(rows, list) and rows:
            lines = []
            for row in rows[:20]:
                if isinstance(row, dict):
                    description = str(row.get("description") or row.get("constraint_id") or "")
                    label = str(row.get("label") or "")
                    lines.append(f"{label} {description}".strip())
            if lines:
                return RoutedCommandOutcome(message="Συμμόρφωση περιορισμών:\n" + "\n".join(lines))
        message = str(result.get("message") or "") if isinstance(result, dict) else ""
        return RoutedCommandOutcome(message=message or "Δεν υπάρχουν δεδομένα συμμόρφωσης. Χρειάζεται αποθηκευμένο πρόγραμμα.")
    return None


def route_assistant_command(prompt: str, manager: Any, runner: Runner) -> Optional[RoutedCommandOutcome]:
    """Επιστρέφει αποτέλεσμα αν το αίτημα αντιστοιχεί σε γνωστή εντολή, αλλιώς None."""
    normalized = _normalize(prompt)
    if not normalized:
        return None
    for route in (
        lambda: _route_move(prompt, normalized, manager, runner),
        lambda: _route_archives(prompt, normalized, runner),
        lambda: _route_duties(prompt, normalized, runner),
        lambda: _route_emergency(prompt, normalized, manager, runner),
        lambda: _route_clear_schedule(prompt, normalized, runner),
        lambda: _route_reports(prompt, normalized, runner),
    ):
        outcome = route()
        if outcome is not None:
            return outcome
    return None
