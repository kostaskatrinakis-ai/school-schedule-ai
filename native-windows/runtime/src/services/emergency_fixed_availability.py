"""Report existing availability conflicts on immutable days of an emergency.

An emergency owns only its selected day. An exact blocked slot occupied on a
different, unchanged weekday is evidence to report, not a slot to reschedule.
The selected day never receives an exception, even for an existing conflict.
"""
from collections import defaultdict

from src.services.editable_schedule_rules import active_constraints
from src.services.emergency_occurrences import participants, lesson_name
from src.services.emergency_rule_audit import DAY_NAMES, rule_label
from src.solvers.common import blocked_slots_for_constraint, is_slot_availability_constraint
from src.teaching_group_logic import build_sections_by_id, occupied_section_ids_for_requirement


def fixed_availability_evidence(data, snapshot):
    if not snapshot.fixed:
        return {}, []
    days = [day.value for day in data.schedule_frame.days]
    requirements = {row.id: row for row in data.teaching_requirements}
    sections = build_sections_by_id(data.sections)
    occupied = defaultdict(list)
    for entry in snapshot.fixed:
        day = entry.slot.day.value
        if day == snapshot.day:
            continue
        slot = (days.index(day), entry.slot.period - 1)
        scopes = {
            "teacher": participants(entry),
            "subject": {entry.subject_id},
            "section": {entry.section_id, *occupied_section_ids_for_requirement(
                requirements[entry.assignment_id], sections)},
            "room": {entry.room_id},
        }
        for scope, targets in scopes.items():
            for target in targets:
                occupied[scope, target, slot].append(entry)

    exemptions, evidence = {}, []
    for rule in active_constraints(data):
        if not rule.is_hard or not is_slot_availability_constraint(rule):
            continue
        scope = rule.scope.value
        target = getattr(rule, scope + "_id")
        conflicts = sorted(slot for slot in blocked_slots_for_constraint(data, rule)
                           if occupied[scope, target, slot])
        if not conflicts:
            continue
        exemptions[rule.id] = set(conflicts)
        occurrences = [dict(assignment_id=entry.assignment_id, day=days[di], period=pi + 1,
                            label=lesson_name(data, entry))
                       for di, pi in conflicts for entry in occupied[scope, target, (di, pi)]]
        positions = ", ".join(f"{DAY_NAMES.get(days[di], days[di])} {pi + 1}η" for di, pi in conflicts)
        evidence.append(dict(rule_id=rule.id, reason="preexisting_fixed_availability",
            original_violation_units=len(conflicts), fixed_occurrences=occurrences,
            message=f"Προϋπάρχουσα σύγκρουση στο κανονικό πρόγραμμα: {rule_label(data, rule)}. "
                    f"Αποθηκευμένες ώρες: {positions}. Οι ώρες αυτές μένουν αμετάβλητες, "
                    "επειδή ανήκουν σε άλλη ημέρα. Χρειάζονται διόρθωση στο κανονικό πρόγραμμα. "
                    "Οι απαγορεύσεις στην ημέρα του έκτακτου εφαρμόζονται πλήρως."))
    return exemptions, evidence
