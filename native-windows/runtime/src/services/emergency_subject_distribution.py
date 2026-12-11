"""Emergency-only bounds from original occurrences and actual cancellations.

Each inherited deviation has a named target/day and an original-schedule proof.
The model and independent validator recompute these bounds, never use a draft's
claims, and cannot spend one target's allowance on another. Regular rules stay
strict; no occurrence, availability, conflict or pupil-coverage rule is changed.
"""
from collections import Counter

from src.services.editable_schedule_rules import active_constraints
from src.services.subject_distribution import distribution_plans


def _loads(plan, occurrences, excluded_days=()):
    loads, ordinary = {}, {}
    for day in plan["daily_caps"]:
        loads[day] = 0 if day in excluded_days else sum(occurrences[rid, day] for rid in plan["requirement_ids"])
        ordinary[day] = 0 if day in excluded_days else sum(occurrences[rid, day] for rid in plan["requirement_ids"]
            if not any(rule.day is None or rule.day.value == day for rule in plan["block_rules"][rid]))
    return loads, ordinary


def _excess(plan, loads, ordinary):
    return {day: max(0, loads[day]-plan["daily_caps"][day], ordinary[day]-plan["daily_cap"])
            for day in loads if max(loads[day]-plan["daily_caps"][day], ordinary[day]-plan["daily_cap"]) > 0}


def project_emergency_distribution(data, snapshot):
    plans = distribution_plans(data)
    for rule in active_constraints(data):
        if rule.constraint_type.value == "subject_spread":
            plans.extend(distribution_plans(data, explicit_rule=rule))
    original = Counter((e.assignment_id, e.slot.day.value) for e in snapshot.fixed + snapshot.originals)
    surviving = Counter((e.assignment_id, e.slot.day.value) for e in snapshot.fixed + snapshot.surviving)
    overrides, adjustments = {}, []
    for plan in plans:
        pupils_absent = plan["section_id"] in snapshot.absent_section_ids
        excluded = [snapshot.day] if pupils_absent else []
        original_loads, original_ordinary = _loads(plan, original)
        loads, ordinary = _loads(plan, surviving, excluded)
        before, after = original_loads[snapshot.day], loads[snapshot.day]
        removed = before-after
        remaining_hours = max(0, plan["weekly_hours"]-removed)
        lost_day = int(before > 0 and after == 0)
        cancellation_minimum = min(remaining_hours, max(0, plan["minimum_days"]-lost_day))
        original_used = sum(v > 0 for v in original_loads.values())
        used = sum(v > 0 for v in loads.values())
        original_excess = _excess(plan, original_loads, original_ordinary)
        inherited_excess = _excess(plan, loads, ordinary) if plan["is_hard"] else {}
        minimum = min(cancellation_minimum, used) if plan["is_hard"] else cancellation_minimum
        inherited_missing = max(0, cancellation_minimum-minimum) if plan["minimum_days_enforced"] else 0
        inherited = bool(inherited_excess or inherited_missing)
        if removed <= 0 and not inherited:
            continue  # Co-teacher absence creates no cancellation allowance.
        override = dict(configured_minimum_days=plan["minimum_days"], minimum_days=minimum,
            required_hours=remaining_hours, cancelled_occurrences=removed,
            excluded_days=excluded)
        if inherited:
            override.update(
                daily_caps={d: max(plan["daily_caps"][d], loads[d]) for d in loads},
                ordinary_daily_caps={d: max(plan["daily_cap"], ordinary[d]) for d in loads},
                required_hours=sum(loads.values()),
                emergency_baseline=dict(original_daily_loads=original_loads, original_ordinary_loads=original_ordinary,
                    surviving_daily_loads=loads, configured_daily_caps=dict(plan["daily_caps"]),
                    configured_ordinary_cap=plan["daily_cap"], configured_minimum_days=plan["minimum_days"],
                    cancellation_minimum_days=cancellation_minimum,
                    original_used_days=original_used, original_missing_days=max(0, plan["minimum_days"]-original_used),
                    original_excess_by_day=original_excess, inherited_excess_by_day=inherited_excess,
                    inherited_missing_days=inherited_missing,
                    missing_original_hours=max(0, plan["weekly_hours"]-sum(original_loads.values()))))
        overrides[plan["rule_id"], plan["target_id"]] = override
        detail = dict(override, rule_id=plan["rule_id"], target_id=plan["target_id"],
            section_id=plan["section_id"], group_id=plan["group_id"], subject_id=plan["subject_id"],
            label=plan["label"], is_hard=plan["is_hard"], day=snapshot.day,
            lost_subject_days=lost_day, configured_weekly_hours=plan["weekly_hours"],
            daily_caps=dict(override.get("daily_caps", plan["daily_caps"])))
        if removed > 0:
            adjustments.append(dict(detail, reason="absent_pupils" if pupils_absent else "cancelled_lessons",
            message=f"{plan['label']}: ακυρώθηκαν {removed} ώρες μόνο στην επιλεγμένη ημέρα· "
                f"οι ελάχιστες ημέρες λόγω ακύρωσης είναι {cancellation_minimum}. "
                "Δεν προστέθηκε μάθημα και οι άλλες ημέρες παραμένουν σταθερές."))
        if inherited:
            from src.services.emergency_rule_audit import DAY_NAMES
            days = ", ".join(f"{DAY_NAMES.get(d, d)}: {loads[d]} ώρες" for d in inherited_excess)
            evidence = (days + "; " if days else "") + f"{used}/{cancellation_minimum} ημέρες μετά τις πραγματικές ακυρώσεις"
            adjustments.append(dict(detail, reason="preexisting_distribution",
                message=f"Προϋπάρχουσα απόκλιση κατανομής: {plan['label']} — {evidence}. "
                    "Το έκτακτο διατηρεί μόνο την αποδεδειγμένη απόκλιση, χωρίς νέα ή μεγαλύτερη. "
                    "Ο κανόνας της κανονικής εβδομάδας παραμένει αυστηρός."))
    return overrides, adjustments
