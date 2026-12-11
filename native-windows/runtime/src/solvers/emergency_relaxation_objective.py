"""Prioritize approved hard-rule deviations before ordinary timetable preferences."""
from dataclasses import replace
from src.solvers.registered_rule_constraints import add_registered_rules


def exception_preference_terms(context, rule_ids):
    payload = context.payload.model_copy(deep=True)
    payload.constraints = [r for r in payload.constraints if r.id in rule_ids and r.is_enabled and not r.is_hard]
    # This second context measures only the approved rules, without duplicating
    # general fairness preferences in the exception priority.
    payload.solver_rules.optimize_gap_fairness = False
    return add_registered_rules(replace(context, payload=payload))


def general_policy_exception_terms(context, original, snapshot, approved_ids, absent, hourly_excused):
    from src.services.teacher_load_balance import available_teacher_days, assigned_teacher_hours
    from src.services.emergency_attendance import teachers_with_cancelled_day
    terms=[];model=context.model;di=context.day_values.index(snapshot.day)
    if 'policy:enforce_max_continuous' in approved_ids:
        maximum=original.solver_rules.max_continuous_hours
        for teacher in original.teachers:
            for start in range(context.num_periods-maximum):
                excess=model.NewIntVar(0,1,f'approved_continuous_{teacher.id}_{start}')
                model.AddMaxEquality(excess,[0,sum(context.teacher_working[teacher.id,di,p] for p in range(start,start+maximum+1))-maximum])
                terms.append(100*excess)
    if 'policy:enforce_teacher_daily_presence' in approved_ids:
        exempt=set(absent)|teachers_with_cancelled_day(snapshot)
        for teacher in original.teachers:
            available=available_teacher_days(original,teacher.id)
            if teacher.id in exempt or snapshot.day not in available or assigned_teacher_hours(original,teacher.id)<len(available):continue
            missing=model.NewIntVar(0,1,f'approved_presence_{teacher.id}')
            model.AddMaxEquality(missing,[0,1-context.teacher_daily_loads[teacher.id,di]-sum(hourly_excused[teacher.id])])
            terms.append(100*missing)
    # Different-day assignments cannot change in a one-day occurrence repair.
    return terms
