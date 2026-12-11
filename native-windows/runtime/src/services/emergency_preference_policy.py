"""Suspend ordinary preferences for teacher absences, without editing the school."""
from src.services.editable_schedule_rules import active_constraints
from src.services.emergency_rule_audit import rule_label


def teacher_absence_preferences(data, absent, partial, retained_rule_ids=()):
    if not absent and not any((partial or {}).values()):
        return data, []
    retained = set(retained_rule_ids)
    ignored = [dict(rule_id=rule.id, label=rule_label(data, rule))
               for rule in active_constraints(data) if not rule.is_hard and rule.id not in retained]
    ids = {row['rule_id'] for row in ignored}
    effective = data.model_copy(deep=True)
    effective.constraints = [rule for rule in effective.constraints if rule.id not in ids]
    for target in data.teacher_workload_targets:
        if not target.hard:
            ignored.append(dict(teacher_id=target.teacher_id, kind='daily_workload_target',
                                label=f'Προτίμηση ημερήσιου φόρτου: {target.daily_hours} ώρες'))
    return effective, ignored


def preference_summary(ignored):
    if not ignored:
        return []
    return [f'Λόγω απουσίας εκπαιδευτικού παρακάμφθηκαν {len(ignored)} προτιμήσεις μόνο για αυτό το έκτακτο. '
            'Οι υποχρεωτικοί κανόνες διατηρήθηκαν.']
