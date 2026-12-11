"""Weekly teacher gaps shared by generation and full-week emergency repair."""
from src.domain.enums import ConstraintType
from src.solvers.quality_objective import interior_gap


def add_gap_policies(context):
    model, data = context.model, context.payload
    upper = context.num_days * max(0, context.num_periods - 2)
    teacher_transit = getattr(context, "teacher_transit", None) or {}
    weekly = {}

    def total(teacher_id):
        if teacher_id not in weekly:
            gaps = []
            for day in range(context.num_days):
                work = [context.teacher_working[teacher_id, day, period]
                        for period in range(context.num_periods)]
                gaps.extend(interior_gap(model, work, period, f"weekly_gap_{teacher_id}_{day}_{period}") - teacher_transit.get((teacher_id,day,period),0)
                            for period in range(1, context.num_periods - 1))
            value = model.NewIntVar(0, upper, f"weekly_gaps_{teacher_id}")
            model.Add(value == sum(gaps))
            weekly[teacher_id] = value
        return weekly[teacher_id]

    terms = []
    for rule in data.constraints:
        if rule.constraint_type != ConstraintType.MAX_GAPS_PER_WEEK or not rule.is_enabled:
            continue
        if rule.teacher_id not in context.teacher_ids:
            continue
        gaps = total(rule.teacher_id)
        if rule.is_hard:
            model.Add(gaps <= rule.max_weekly_gaps)
        else:
            excess = model.NewIntVar(0, upper, f"weekly_gap_excess_{rule.id}")
            model.AddMaxEquality(excess, [0, gaps - rule.max_weekly_gaps])
            terms.append(rule.weight * excess)
            from src.services.automatic_workload_balance import record_gap_preference
            record_gap_preference(context, rule, [terms[-1]])

    if data.solver_rules.optimize_gap_fairness:
        active_ids = context.gap_teacher_ids
        if active_ids is None:
            active_ids = {tid for req in data.teaching_requirements if req.hours_per_week > 0
                          for tid in (req.teacher_id, req.co_teacher_id) if tid}
        counts = [total(tid) for tid in sorted(set(active_ids)) if tid in context.teacher_ids]
        if len(counts) >= 2:
            highest = model.NewIntVar(0, upper, "highest_weekly_teacher_gaps")
            lowest = model.NewIntVar(0, upper, "lowest_weekly_teacher_gaps")
            model.AddMaxEquality(highest, counts)
            model.AddMinEquality(lowest, counts)
            terms.append(100 * data.solver_rules.gap_fairness_weight * (highest - lowest))
    return terms
