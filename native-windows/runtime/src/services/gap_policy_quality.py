"""Weight-aware acceptance of gap preferences instead of unconditional gap caps."""
from collections import defaultdict
from src.services.emergency_rule_audit import audit_registered_rules


def gap_policy_quality(data,schedule,teacher_rows):
    from src.services.automatic_workload_balance import automatic_balance_quality
    automatic = automatic_balance_quality(data, schedule)
    from src.domain.constraints import unsupported_constraint_guidance
    from src.services.editable_schedule_rules import active_input
    from copy import deepcopy
    snapshot = deepcopy(data)
    snapshot.sync_legacy_from_core()
    data = active_input(snapshot)
    data.constraints = [rule for rule in data.constraints if unsupported_constraint_guidance(rule) is None]
    # Every supported active soft rule participates once, even when no special
    # gap policy is enabled. The audit already includes its weighted penalty.
    enabled=data.solver_rules.optimize_gap_fairness or any(not c.is_hard for c in data.constraints)
    if not enabled and not automatic["automatic_workload_balance"]:return {}
    active={tid for r in data.teaching_requirements if r.hours_per_week>0 for tid in (r.teacher_id,r.co_teacher_id) if tid}
    counts=defaultdict(int)
    for row in teacher_rows:
        if row['id'] in active:counts[row['id']]+=row['gap_count']
    weekly=[counts[tid] for tid in active]
    spread=max(weekly,default=0)-min(weekly,default=0)
    audit = audit_registered_rules(data,schedule)
    cost=sum(r['weighted_penalty'] for r in audit if not r['is_hard'])
    if data.solver_rules.optimize_teacher_gaps:cost+=100*sum(weekly)
    if data.solver_rules.optimize_gap_fairness:cost+=100*data.solver_rules.gap_fairness_weight*spread
    result = dict(weighted_preference_cost=cost+automatic["automatic_workload_cost"],
                  teacher_weekly_gap_range=spread,weight_aware_acceptance=True,**automatic)
    if automatic["automatic_workload_balance"]:
        from src.services.automatic_workload_balance import GAP_PREFERENCE_KINDS
        teachers = {row["teacher_id"] for row in automatic["automatic_workload_balance"]}
        gap_ids = {rule.id for rule in data.constraints if getattr(rule, 'teacher_id', None) in teachers
                   and rule.constraint_type.value in GAP_PREFERENCE_KINDS}
        result["automatic_balance_preference_cost"] = automatic["automatic_workload_cost"] + sum(
            row['weighted_penalty'] for row in audit if not row['is_hard'] and row['rule_id'] in gap_ids)
    return result
