"""Daily rules govern the repaired day; unchanged weekdays are audited separately.

This is not a relaxation of the selected day's hard rules. An emergency cannot
repair a pre-existing violation on a fixed weekday, and never writes the regular
timetable or its rules. Weekly/existential rules retain their full-week context.
"""
from collections import defaultdict

from src.services.editable_schedule_rules import active_constraints, target_days
from src.services.emergency_occurrences import participants
from src.services.emergency_rule_audit import audit_registered_rules, rule_label, DAY_NAMES
from src.services.teacher_load_balance import available_teacher_days, assigned_teacher_hours
from src.solvers.common import is_slot_availability_constraint


DAILY_TYPES = {
    'teacher_no_gaps', 'teacher_desired_gaps', 'teacher_max_gaps',
    'max_daily_hours', 'min_daily_hours', 'teacher_break_after_consecutive',
    'teacher_start_period', 'section_early_finish', 'staff_no_overlap',
    'subject_set_daily_limit', 'teacher_avoid_first_period',
    'avoid_first_period', 'avoid_last_period',
}


def is_daily_rule(rule):
    kind = rule.constraint_type.value
    return (kind in DAILY_TYPES
            or (kind == 'teacher_max_period' and rule.min_days is None)
            or (kind in {'teacher_day_off', 'teacher_daily_hours_target'} and rule.day is not None))


def project_fixed_daily_rules(data, snapshot):
    """Return a request-only copy and evidence derived from the real baseline."""
    selected = next(day for day in data.schedule_frame.days if day.value == snapshot.day)
    scoped = data.model_copy(deep=True)
    scoped.constraints = []
    daily_rules = [rule for rule in active_constraints(data) if is_daily_rule(rule)]
    for rule in active_constraints(data):
        if not is_daily_rule(rule):
            scoped.constraints.append(rule.model_copy(deep=True))
        elif snapshot.day in target_days(data, rule):
            scoped.constraints.append(rule.model_copy(update={'day': selected}, deep=True))

    evidence = []
    originals = {rule.id: rule for rule in daily_rules}
    for day in data.schedule_frame.days:
        if day == selected:
            continue
        # Availability already has exact fixed-slot evidence in its own audit.
        rules = [rule.model_copy(update={'day': day}, deep=True) for rule in daily_rules
                 if rule.is_hard and day.value in target_days(data, rule)
                 and not is_slot_availability_constraint(rule)]
        if not rules:
            continue
        audit_data = data.model_copy(update={'constraints': rules})
        for check in audit_registered_rules(audit_data, data.base_schedule):
            if not check['violation_units']:
                continue
            label = rule_label(data, originals[check['rule_id']])
            evidence.append(dict(rule_id=check['rule_id'], day=day.value,
                reason='preexisting_fixed_daily_rule', original_violation_units=check['violation_units'],
                message=f"Προϋπάρχουσα απόκλιση στο κανονικό πρόγραμμα: {label}, {DAY_NAMES.get(day.value, day.value)}. "
                        "Η ημέρα αυτή μένει αμετάβλητη και δεν εμποδίζει το έκτακτο άλλης ημέρας. "
                        "Ο υποχρεωτικός κανόνας εφαρμόζεται πλήρως στην ημέρα του έκτακτου."))
    evidence.extend(fixed_daily_policy_evidence(data, snapshot.day))
    return scoped, evidence


def fixed_daily_policy_evidence(data, selected_day):
    occupied = defaultdict(set)
    for entry in data.base_schedule.entries():
        for tid in participants(entry):
            occupied[tid, entry.slot.day.value].add(entry.slot.period)
    from src.services.external_school_calendar import external_calendar
    for key, cell in external_calendar(data).items():
        occupied[key].update(cell['teaching'])
    evidence = []
    for teacher in data.teachers:
        available = available_teacher_days(data, teacher.id)
        for day in data.schedule_frame.days:
            if day.value == selected_day:
                continue
            work = occupied[teacher.id, day.value]
            failures = []
            if data.solver_rules.enforce_max_continuous:
                span = data.solver_rules.max_continuous_hours + 1
                units = sum(all(p + off in work for off in range(span)) for p in work)
                if units:
                    failures.append(('enforce_max_continuous', 'Μέγιστες συνεχόμενες ώρες', units))
            if (data.solver_rules.enforce_teacher_daily_presence and day.value in available
                    and assigned_teacher_hours(data, teacher.id) >= len(available) and not work):
                failures.append(('enforce_teacher_daily_presence', 'Καθημερινή διδακτική παρουσία', 1))
            for policy, label, units in failures:
                evidence.append(dict(policy=policy, teacher_id=teacher.id, day=day.value,
                    reason='preexisting_fixed_daily_policy', original_violation_units=units,
                    message=f"Προϋπάρχουσα απόκλιση: {label} · {teacher.name} · {DAY_NAMES.get(day.value, day.value)}. "
                            "Η σταθερή ημέρα μένει αμετάβλητη· ο κανόνας ελέγχεται πλήρως στην ημέρα του έκτακτου."))
    return evidence
