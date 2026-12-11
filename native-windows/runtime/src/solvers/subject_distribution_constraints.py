"""Full-week distribution constraints over existing placement variables."""
from src.services.subject_distribution import distribution_plans, matching_block_rules
from src.services.teacher_load_balance import available_teacher_days


def add_subject_distribution(context, *, explicit_rule=None):
    model = context.model
    terms, diagnostics = [], []
    reqs = {r.id: r for r in context.payload.teaching_requirements}
    teacher_days = {t.id: set(available_teacher_days(context.payload, t.id)) for t in context.payload.teachers}
    for index, plan in enumerate(distribution_plans(context.payload, explicit_rule=explicit_rule,
                                                   emergency_overrides=context.distribution_overrides)):
        active_days = []
        available_days = []
        capacity = 0
        prefix = f"distribution_{plan['rule_id']}_{index}"
        for di, day in enumerate(context.day_values):
            all_vars, ordinary_vars = [], []
            available_periods = set()
            for rid in plan["requirement_ids"]:
                values = [(p, var) for (d, p), variables in context.requirement_slot_vars.get(rid, {}).items()
                          if d == di and day not in plan.get("excluded_days", []) for var in variables]
                all_vars.extend(var for _, var in values)
                req = reqs[rid]
                if all(day in teacher_days.get(tid, set(context.day_values))
                       for tid in [req.teacher_id, req.co_teacher_id] if tid):
                    available_periods.update(p for p, _ in values)
                if not any(c.day is None or c.day.value == day for c in plan["block_rules"][rid]):
                    ordinary_vars.extend(var for _, var in values)
            active = model.NewBoolVar(f"{prefix}_day_{di}")
            if all_vars:
                model.Add(sum(all_vars) >= active)
                model.Add(sum(all_vars) <= len(all_vars)*active)
                if available_periods:
                    available_days.append(day)
            else:
                model.Add(active == 0)
            active_days.append(active)
            capacity += min(plan["daily_caps"][day], len(available_periods))
            if plan["is_hard"]:
                model.Add(sum(all_vars) <= plan["daily_caps"][day])
                model.Add(sum(ordinary_vars) <= plan.get("ordinary_daily_caps", {}).get(day, plan["daily_cap"]))
            else:
                excess = model.NewIntVar(0, plan["weekly_hours"], f"{prefix}_excess_{di}")
                model.AddMaxEquality(excess, [0, sum(all_vars)-plan["daily_caps"][day]])
                terms.append(plan["weight"]*excess)
        if plan["minimum_days_enforced"]:
            if plan["is_hard"]:
                model.Add(sum(active_days) >= plan["minimum_days"])
                required_hours = plan.get("required_hours", plan["weekly_hours"])
                if len(available_days) < plan["minimum_days"] or capacity < required_hours:
                    diagnostics.append(f"Υποχρεωτική κατανομή μαθημάτων: {plan['label']} — "
                        f"{required_hours} ώρες σε τουλάχιστον {plan['minimum_days']} ημέρες, "
                        f"αλλά μόνο {len(available_days)} ημέρες / έως {capacity} ώρες επιτρέπονται "
                        "από διαθεσιμότητα, αίθουσες ή κλειδωμένες θέσεις. Κανένας υποχρεωτικός κανόνας δεν χαλαρώθηκε.")
            else:
                missing = model.NewIntVar(0, len(context.day_values), f"{prefix}_missing_days")
                model.AddMaxEquality(missing, [0, plan["minimum_days"]-sum(active_days)])
                terms.append(plan["weight"]*missing)
        if explicit_rule is not None and plan["is_hard"]:
            for rid in plan["requirement_ids"]:
                for block in matching_block_rules(context.payload, reqs[rid]):
                    if block.min_consecutive_periods > plan["daily_cap"]:
                        diagnostics.append(f"Σύγκρουση υποχρεωτικών κανόνων: {plan['label']} — "
                            f"ο {explicit_rule.id} επιτρέπει έως {plan['daily_cap']} ώρες ανά ημέρα, "
                            f"ενώ ο {block.id} ζητά {block.min_consecutive_periods} συνεχόμενες. "
                            "Κανένας από τους δύο κανόνες δεν απενεργοποιήθηκε.")
    return terms, diagnostics
