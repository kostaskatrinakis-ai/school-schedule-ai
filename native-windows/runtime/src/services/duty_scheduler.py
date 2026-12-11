"""Δίκαιη αυτόματη ανάθεση εφημεριών.

Κανόνες:
- Διαθέσιμοι για μια μέρα είναι μόνο οι καθηγητές που βρίσκονται στο σχολείο
  εκείνη τη μέρα (έχουν μάθημα βάσει του εβδομαδιαίου προγράμματος).
- Για «σπασμένο» πόστο, η 1η βάρδια απαιτεί παρουσία στις πρώτες ώρες και η 2η
  στις υπόλοιπες.
- Κάθε καθηγητής το πολύ μία εφημερία ανά μέρα.
- Δίκαιη κατανομή: επιλέγεται κάθε φορά ο διαθέσιμος καθηγητής με το μικρότερο
  συνολικό φορτίο εφημεριών (full = 1.0, μισή βάρδια = 0.5).

Ο αλγόριθμος είναι deterministic και πεπερασμένος (κανένα timeout/hang).
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from src.domain.duties import DutyAssignment


def _segment_weight(segment: str) -> float:
    return 1.0 if segment == "full" else 0.5


def _day_value(day: Any) -> str:
    return day.value if hasattr(day, "value") else str(day)


def _segments_for_post(post: Any, periods_per_day: int) -> list[tuple[str, int, int]]:
    """Επιστρέφει [(segment, low_period, high_period), ...] για ένα πόστο."""
    if post.split_enabled and periods_per_day >= 2:
        split = max(1, min(int(post.split_after_period), periods_per_day - 1))
        return [("first", 1, split), ("second", split + 1, periods_per_day)]
    return [("full", 1, periods_per_day)]


def generate_duty_assignments(data: Any) -> tuple[list[DutyAssignment], list[str]]:
    """Παράγει τις αναθέσεις εφημεριών + προειδοποιήσεις για ακάλυπτες θέσεις."""
    warnings: list[str] = []
    posts = list(getattr(data, "duty_posts", []) or [])
    days = list(data.schedule_frame.days)
    periods_per_day = int(data.schedule_frame.periods_per_day)

    if not posts:
        return [], ["Δεν έχουν οριστεί πόστα εφημερίας."]

    # Καθηγητές που εξαιρούνται ρητά από τις εφημερίες.
    excluded = set(getattr(data, "duty_excluded_teacher_ids", []) or [])

    # Παρουσία καθηγητών ανά μέρα/ώρα από το εβδομαδιαίο πρόγραμμα.
    presence: dict[str, dict[int, set[str]]] = defaultdict(lambda: defaultdict(set))
    for entry in data.base_schedule.entries():
        dval = _day_value(entry.slot.day)
        presence[dval][int(entry.slot.period)].add(entry.teacher_id)
        if getattr(entry, "co_teacher_id", None):
            presence[dval][int(entry.slot.period)].add(entry.co_teacher_id)

    def present_in_window(dval: str, low: int, high: int) -> set[str]:
        teachers: set[str] = set()
        for period in range(low, high + 1):
            teachers |= presence[dval].get(period, set())
        teachers.discard("")
        return teachers - excluded

    load: dict[str, float] = defaultdict(float)
    assignments: list[DutyAssignment] = []

    for day in days:
        dval = _day_value(day)
        used_today: set[str] = set()
        for post in posts:
            segments = _segments_for_post(post, periods_per_day)
            required = max(1, int(post.required_teachers))
            for slot_index in range(required):
                for segment, low, high in segments:
                    weight = 1.0 if segment == "full" else 0.5
                    eligible = present_in_window(dval, low, high) - used_today
                    teacher_id = ""
                    if eligible:
                        teacher_id = sorted(eligible, key=lambda tid: (load[tid], tid))[0]
                        load[teacher_id] += weight
                        used_today.add(teacher_id)
                    else:
                        label = post.name or post.id
                        seg_text = {"full": "όλη η μέρα", "first": "1η βάρδια", "second": "2η βάρδια"}.get(segment, segment)
                        warnings.append(
                            f"Δεν βρέθηκε διαθέσιμος καθηγητής για «{label}» ({dval}, {seg_text})."
                        )
                    assignments.append(
                        DutyAssignment(
                            post_id=post.id,
                            day=day,
                            slot_index=slot_index,
                            segment=segment,
                            teacher_id=teacher_id,
                        )
                    )

    return assignments, warnings


def total_weekly_positions(data: Any) -> float:
    """Συνολικό σταθμισμένο πλήθος θέσεων εφημερίας την εβδομάδα (full=1, μισή=0.5)."""
    posts = list(getattr(data, "duty_posts", []) or [])
    days = list(data.schedule_frame.days)
    periods_per_day = int(data.schedule_frame.periods_per_day)
    total = 0.0
    for _day in days:
        for post in posts:
            segments = _segments_for_post(post, periods_per_day)
            required = max(1, int(post.required_teachers))
            for _ in range(required):
                for segment, _low, _high in segments:
                    total += _segment_weight(segment)
    return total


def eligible_teachers(data: Any) -> set[str]:
    """Καθηγητές που μπορούν να κάνουν εφημερία: μη εξαιρεμένοι & με παρουσία στο πρόγραμμα."""
    excluded = set(getattr(data, "duty_excluded_teacher_ids", []) or [])
    present: set[str] = set()
    for entry in data.base_schedule.entries():
        if entry.teacher_id:
            present.add(entry.teacher_id)
        if getattr(entry, "co_teacher_id", None):
            present.add(entry.co_teacher_id)
    return present - excluded


def duty_summary(data: Any) -> dict[str, Any]:
    """Σύνοψη φόρτου εφημεριών: πόσες εφημερίες πρέπει να κάνει κάθε καθηγητής
    την εβδομάδα ώστε να καλυφθούν όλα τα πόστα, + τρέχουσα κατανομή."""
    excluded = set(getattr(data, "duty_excluded_teacher_ids", []) or [])
    eligible = eligible_teachers(data)
    eligible_count = len(eligible)
    total_positions = total_weekly_positions(data)
    target_avg = (total_positions / eligible_count) if eligible_count else 0.0
    target_per_teacher = int(math.ceil(target_avg)) if eligible_count else 0

    teacher_name_by_id = {t.id: (t.name or t.id) for t in data.teachers}

    counts: dict[str, float] = defaultdict(float)
    uncovered = 0
    for assignment in getattr(data, "duty_assignments", []) or []:
        if assignment.teacher_id:
            counts[assignment.teacher_id] += _segment_weight(assignment.segment)
        else:
            uncovered += 1

    per_teacher = []
    for teacher_id in eligible:
        per_teacher.append(
            {
                "teacher_id": teacher_id,
                "teacher_name": teacher_name_by_id.get(teacher_id, teacher_id),
                "count": counts.get(teacher_id, 0.0),
            }
        )
    # Καθηγητές με ανάθεση αλλά εκτός eligible (π.χ. χειροκίνητα) — να φαίνονται κι αυτοί.
    for teacher_id, value in counts.items():
        if teacher_id not in eligible:
            per_teacher.append(
                {
                    "teacher_id": teacher_id,
                    "teacher_name": teacher_name_by_id.get(teacher_id, teacher_id),
                    "count": value,
                }
            )
    per_teacher.sort(key=lambda row: (-row["count"], row["teacher_name"]))

    return {
        "eligible_teacher_count": eligible_count,
        "excluded_teacher_count": len(excluded),
        "total_positions": total_positions,
        "weekly_target_per_teacher": target_per_teacher,
        "weekly_target_avg": round(target_avg, 2),
        "uncovered_positions": uncovered,
        "per_teacher": per_teacher,
    }
