"""One contiguous, ordered chain of assignment occurrences for one section."""
from collections import Counter, defaultdict

DAY_NAMES = dict(zip(
    ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'],
    ['Δευτέρα', 'Τρίτη', 'Τετάρτη', 'Πέμπτη', 'Παρασκευή']))


def sequence_starts(data, rule):
    """Candidate (day, 1-based start); a chain never crosses a day boundary."""
    last = data.schedule_frame.periods_per_day - len(rule.sequence_requirement_ids) + 1
    days = [day.value for day in data.schedule_frame.days]
    if rule.day:
        days = [day for day in days if day == rule.day.value]
    starts = [rule.period] if rule.period else range(1, last + 1)
    return [(day, start) for day in days for start in starts if 1 <= start <= last]


def sequence_matches(rule, requirement_slots):
    ids = rule.sequence_requirement_ids
    if len(ids) < 2:
        return []
    starts = requirement_slots.get(ids[0], set())
    return sorted((day, start) for day, start in starts
                  if (not rule.day or day == rule.day.value)
                  and (not rule.period or start == rule.period)
                  and all((day, start + offset) in requirement_slots.get(rid, set())
                          for offset, rid in enumerate(ids)))


def schedule_requirement_slots(schedule):
    slots = defaultdict(set)
    for entry in schedule.entries():
        slots[entry.assignment_id].add((entry.slot.day.value, entry.slot.period))
    return slots



def sequence_requirement_matches_section(requirement, section_id, sections):
    from src.teaching_group_logic import occupied_section_ids_for_section, occupied_section_ids_for_requirement
    return requirement.section_id == section_id or bool(
        set(occupied_section_ids_for_section(section_id, sections)).intersection(
            occupied_section_ids_for_requirement(requirement, sections)))


def sequence_input_errors(data, rules):
    requirements = {r.id: r for r in data.teaching_requirements}
    from src.teaching_group_logic import build_sections_by_id
    sections = build_sections_by_id(data.sections)
    from src.solvers.common import assignment_shadow_ids
    shadow_ids = assignment_shadow_ids(data)
    errors = []
    seen = set()
    for rule in rules:
        if rule.constraint_type.value != 'section_subject_sequence':
            continue
        def error(code, message):
            errors.append(dict(code=code, message=message, related_ids=[rule.id, rule.section_id]))
        ids = rule.sequence_requirement_ids
        if rule.section_id not in sections:
            error('sequence_unknown_section', 'Η σειρά μαθημάτων χρειάζεται υπαρκτό τμήμα.')
        if len(ids) < 2 or any(rid not in requirements for rid in ids):
            error('sequence_unknown_assignment', 'Επίλεξε τουλάχιστον δύο υπάρχουσες αναθέσεις για τη σειρά μαθημάτων.')
            continue
        if any(rid in shadow_ids for rid in ids):
            error('sequence_shadow_assignment', 'Η βασική ανάθεση ξένης γλώσσας έχει αντικατασταθεί από ομάδες μαθητών και δεν προγραμματίζεται χωριστά. Επίλεξε το μάθημα της αντίστοιχης ομάδας Γαλλικών ή Γερμανικών.')
        if any(not sequence_requirement_matches_section(requirements[rid], rule.section_id, sections) for rid in ids):
            error('sequence_wrong_section', 'Όλα τα μαθήματα της σειράς πρέπει να αφορούν το επιλεγμένο τμήμα ή συνδεδεμένη ομάδα μαθητών.')
        for rid, count in Counter(ids).items():
            if count > requirements[rid].hours_per_week:
                error('sequence_insufficient_hours', 'Η σειρά ζητά περισσότερες εμφανίσεις μαθήματος από τις εβδομαδιαίες ώρες της ανάθεσής του.')
        if not sequence_starts(data, rule):
            error('sequence_outside_frame', 'Η σειρά μαθημάτων δεν χωρά στο ημερήσιο ωράριο από την επιλεγμένη ώρα ή ημέρα. Επίλεξε νωρίτερη έναρξη ή λιγότερα μαθήματα.')
        key = (rule.section_id, tuple(ids), rule.day, rule.period)
        if rule.is_enabled and key in seen:
            error('sequence_duplicate', 'Η ίδια σειρά μαθημάτων έχει ήδη καταχωριστεί για αυτό το τμήμα, την ημέρα και την ώρα. Επεξεργάσου την υπάρχουσα καταχώριση.')
        if rule.is_enabled:
            seen.add(key)
    return errors


def sequence_description(data, rule):
    requirements = {r.id: r for r in data.teaching_requirements}
    subjects = {s.id: s.name for s in data.subjects}
    names = [subjects.get(requirements[rid].subject_id, requirements[rid].subject_id)
             if rid in requirements else 'Διαγραμμένη ανάθεση' for rid in rule.sequence_requirement_ids]
    day = DAY_NAMES[rule.day.value] if rule.day else 'Όποια ημέρα χωρά στο πρόγραμμα'
    start = f'έναρξη {rule.period}η ώρα' if rule.period else 'ελεύθερη ώρα έναρξης'
    return day + ' · ' + start + ' · ' + ' → '.join(names) + ' · Μία πλήρης σειρά την εβδομάδα, χωρίς ενδιάμεσο κενό.'


def sequence_observation(data, rule, schedule):
    slots = schedule_requirement_slots(schedule)
    matches = sequence_matches(rule, slots)
    if matches:
        return 'Η πλήρης σειρά καλύπτεται: ' + ', '.join(
            f'{DAY_NAMES.get(day, day)}, {start}η–{start + len(rule.sequence_requirement_ids) - 1}η ώρα'
            for day, start in matches) + '.'
    requirements = {r.id: r for r in data.teaching_requirements}
    subjects = {s.id: s.name for s in data.subjects}
    pieces = []
    for rid in dict.fromkeys(rule.sequence_requirement_ids):
        req = requirements.get(rid)
        name = subjects.get(req.subject_id, req.subject_id) if req else 'Διαγραμμένη ανάθεση'
        positions = ', '.join(f'{DAY_NAMES.get(day, day)} {period}η' for day, period in sorted(slots.get(rid, set())))
        pieces.append(name + ': ' + (positions or 'δεν έχει τοποθετηθεί'))
    return ('Δεν βρέθηκε ολόκληρη η ζητούμενη σειρά διαδοχικά στην επιλεγμένη ημέρα/ώρα. '
            'Οι πραγματικές θέσεις είναι: ' + '; '.join(pieces) + '.')
