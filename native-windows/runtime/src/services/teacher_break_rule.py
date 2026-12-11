"""Rest after a teaching run, across subjects, classes and co-teaching."""


def break_windows(periods, block, periods_per_day):
    """Return (last taught, following) pairs; end of day needs no extra slot."""
    occupied = set(periods)
    return [(end, end + 1) for end in range(block, periods_per_day)
            if all(period in occupied for period in range(end - block + 1, end + 1))]


def break_violation_periods(periods, block, periods_per_day):
    occupied = set(periods)
    return [following for _, following in break_windows(occupied, block, periods_per_day)
            if following in occupied]


def add_teacher_break_rules(context):
    from src.domain.enums import ConstraintType
    from src.services.editable_schedule_rules import active_constraints, target_days

    terms = []
    for rule in active_constraints(context.payload):
        if rule.constraint_type != ConstraintType.TEACHER_BREAK_AFTER_CONSECUTIVE:
            continue
        if rule.teacher_id not in context.teacher_ids:
            continue
        block = rule.min_consecutive_periods
        for day in target_days(context.payload, rule):
            day_idx = context.day_values.index(day)
            for start in range(context.num_periods - block):
                work = [context.teacher_working[rule.teacher_id, day_idx, period]
                        for period in range(start, start + block + 1)]
                if rule.is_hard:
                    context.model.Add(sum(work) <= block)
                else:
                    violation = context.model.NewBoolVar(f"rest_{rule.id}_{day_idx}_{start}")
                    context.model.AddMinEquality(violation, work)
                    terms.append(rule.weight * violation)
                    from src.services.automatic_workload_balance import record_gap_preference
                    record_gap_preference(context, rule, [terms[-1]])
    return terms
