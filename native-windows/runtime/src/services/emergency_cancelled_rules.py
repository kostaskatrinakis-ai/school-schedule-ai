"""Evidence-based exceptions for actually cancelled occurrences only."""
from collections import Counter
from src.services.editable_schedule_rules import active_constraints, target_days


def cancelled_rule_policy(data, snapshot):
    overrides, adjustments = {}, []
    cancelled = [row for row in snapshot.changes if row['kind'] == 'cancelled']
    remaining = snapshot.fixed + snapshot.surviving
    for rule in active_constraints(data):
        if rule.constraint_type.value != 'teacher_consecutive_subject' or not rule.min_consecutive_periods:
            continue
        selected = set(target_days(data, rule))
        if snapshot.day not in selected: continue
        for req in data.teaching_requirements:
            if req.teacher_id != rule.teacher_id: continue
            if rule.subject_id and req.subject_id != rule.subject_id: continue
            if rule.section_id and req.section_id != rule.section_id: continue
            lost = [row for row in cancelled if row['assignment_id'] == req.id]
            if not lost: continue
            counts = Counter(e.slot.day.value for e in remaining
                if e.assignment_id == req.id and e.slot.day.value in selected)
            possible = max(counts.values(), default=0)
            if possible >= rule.min_consecutive_periods: continue
            overrides[rule.id, req.id] = possible
            adjustments.append(dict(rule_id=rule.id, assignment_id=req.id,
                reason='cancelled_consecutive_occurrences', original_minimum=rule.min_consecutive_periods,
                applied_minimum=possible, cancelled_occurrence_ids=[row['occurrence_id'] for row in lost],
                message=f"Ο κανόνας {rule.id} προσαρμόστηκε μόνο για την ανάθεση {req.id}: μετά τις ακυρώσεις απομένουν έως {possible} ώρες την ίδια ημέρα αντί για το απαιτούμενο συνεχόμενο {rule.min_consecutive_periods}ωρο. Οι διαθέσιμες ώρες εξακολουθούν να πρέπει να είναι συνεχόμενες."))
    empty_days = {snapshot.day} if snapshot.originals and not snapshot.surviving and len(cancelled) == len(snapshot.originals) else set()
    if empty_days:
        for rule in active_constraints(data):
            if rule.constraint_type.value == 'school_early_finish' and snapshot.day in target_days(data, rule):
                adjustments.append(dict(rule_id=rule.id, reason='fully_cancelled_school_day', day=snapshot.day,
                    message=f"Ο κανόνας {rule.id} θεωρεί την πλήρως ακυρωμένη ημέρα ως ημέρα χωρίς καθυστερημένη λήξη. Δεν δημιουργούνται μαθήματα για να συμπληρωθεί ελάχιστο ωράριο."))
    return overrides, empty_days, adjustments
