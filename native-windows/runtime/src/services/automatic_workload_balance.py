"""Derived daily balance for known teaching in a shared school campus.

This is a scheduling preference, not a new stored constraint. Explicit daily
targets take precedence, and existing gap rules keep their original meaning.
"""
from collections import defaultdict

POLICY_VERSION = 1
BALANCE_WEIGHT = 100
GAP_PREFERENCE_KINDS = frozenset({"teacher_no_gaps", "teacher_desired_gaps", "teacher_max_gaps",
                                "max_gaps_per_week", "teacher_break_after_consecutive"})


def record_gap_preference(context, rule, terms):
    """Keep the existing expressions and weights when sharing a priority tier."""
    recorded = getattr(context, "declared_gap_terms", None)
    if recorded is not None and rule.constraint_type.value in GAP_PREFERENCE_KINDS:
        recorded.setdefault(rule.teacher_id, []).extend(terms)


def automatic_balance_profiles(data):
    from src.services.teacher_load_balance import available_teacher_days, total_assigned_teacher_hours, assigned_teacher_hours

    schools = {school.id: school for school in data.external_schools}
    explicit = {target.teacher_id for target in data.teacher_workload_targets}
    rows = []
    for teacher in data.teachers:
        commitments = [row for row in data.external_teaching if row.teacher_id == teacher.id]
        if teacher.id in explicit or not commitments:
            continue
        if not any(schools.get(row.school_id) and schools[row.school_id].details_known
                   and schools[row.school_id].co_located for row in commitments):
            continue
        if any(not row.teaching_hours_known for row in commitments):
            continue
        days = available_teacher_days(data, teacher.id)
        local = assigned_teacher_hours(data, teacher.id)
        if len(days) < 2 or local <= 0:
            continue
        total = total_assigned_teacher_hours(data, teacher.id)
        lower, remainder = divmod(total, len(days))
        upper = lower + bool(remainder)
        target = str(lower) if lower == upper else f"{lower}–{upper}"
        message = (f"Αυτόματη ισοκατανομή: {local} ώρες στο σχολείο μας + {total-local} σε άλλα σχολεία "
                   f"= {total} συνολικά · στόχος {target} ώρες ανά ημέρα. "
                   "Οι δηλωμένοι κανόνες και προτιμήσεις για τα κενά παραμένουν ενεργοί.")
        rows.append({"teacher_id": teacher.id, "local_hours": local,
                     "external_hours": total-local, "total_hours": total,
                     "days": days, "target_floor": lower, "target_ceiling": int(upper),
                     "weight": BALANCE_WEIGHT, "message": message})
    return rows


def automatic_balance_quality(data, schedule):
    from src.services.external_school_calendar import external_calendar

    profiles = automatic_balance_profiles(data)
    occupied = defaultdict(set)
    for entry in schedule.entries():
        for teacher in {entry.teacher_id, entry.co_teacher_id} - {None}:
            occupied[teacher, entry.slot.day.value].add(entry.slot.period)
    calendar = external_calendar(data)
    rows = []
    for profile in profiles:
        teacher = profile["teacher_id"]
        loads = {day: len(occupied[teacher, day] | calendar.get((teacher, day), {}).get("teaching", set()))
                 for day in profile["days"]}
        excess = sum(max(0, profile["target_floor"]-load, load-profile["target_ceiling"])
                     for load in loads.values())
        rows.append({**profile, "daily_loads": loads, "imbalance_units": excess,
                     "balanced": all(profile["target_floor"] <= load <= profile["target_ceiling"]
                                     for load in loads.values()),
                     "weighted_penalty": profile["weight"] * excess})
    return {"automatic_workload_balance": rows,
            "automatic_workload_cost": sum(row["weighted_penalty"] for row in rows)}
