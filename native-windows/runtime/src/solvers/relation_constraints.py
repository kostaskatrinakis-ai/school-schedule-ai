"""Shared CP-SAT relation compilation for regular and emergency full-week models."""
from src.services.editable_schedule_rules import active_constraints
from src.services.relation_policies import RELATION_TYPES, relation_cells, relation_requirements


def add_relation_constraints(context):
    model = context.model
    costs = []

    def active(values, name):
        result = model.NewBoolVar(name)
        model.AddMaxEquality(result, list(values) or [0])
        return result

    def limit(count, maximum, upper, rule, name):
        if rule.is_hard:
            model.Add(count <= maximum)
        else:
            excess = model.NewIntVar(0, upper, name)
            model.AddMaxEquality(excess, [0, count-maximum])
            costs.append(rule.weight*excess)

    for rule in active_constraints(context.payload):
        if rule.constraint_type.value not in RELATION_TYPES:
            continue
        cells = relation_cells(context.payload, rule)
        if rule.constraint_type.value == "subject_set_daily_limit":
            for sid in rule.section_ids:
                reqs = relation_requirements(context.payload, rule, sid) - set(context.shadow_ids)
                for di, day in enumerate(context.day_values):
                    selected = [active([context.requirement_period_active(rid, di, p-1) for rid in sorted(reqs)],
                        f"set_slot_{rule.id}_{sid}_{di}_{p}") for d, p in sorted(cells) if d == day]
                    limit(sum(selected), rule.max_count, context.num_periods, rule, f"set_excess_{rule.id}_{sid}_{di}")
        else:
            for tid in rule.teacher_ids:
                selected = [active([context.teacher_working[tid, di, p-1] for d, p in sorted(cells) if d == day],
                    f"region_day_{rule.id}_{tid}_{di}") for di, day in enumerate(context.day_values)]
                limit(sum(selected), rule.max_days, context.num_days, rule, f"region_excess_{rule.id}_{tid}")
    return costs
