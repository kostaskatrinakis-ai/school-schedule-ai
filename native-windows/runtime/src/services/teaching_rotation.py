"""Validate explicit rotations without deriving pupil membership from a subject name."""
from collections import Counter, defaultdict


def rotation_groups(payload):
    groups = defaultdict(list)
    for section in payload.sections:
        if section.rotation is not None:
            groups[section.parallel_group_id or section.id].append(section)
    return dict(groups)


def rotation_assignment_deficits(payload, sections):
    """Missing declared pupil hours; never invent a teacher or an assignment."""
    deficits = []
    for section in sections:
        if section.rotation is None:
            continue
        actual = Counter()
        for requirement in payload.teaching_requirements:
            if requirement.section_id == section.id:
                actual[requirement.subject_id] += requirement.hours_per_week
        for subject_id, expected in section.rotation.subject_hours.items():
            if actual[subject_id] < expected:
                deficits.append((section, subject_id, expected - actual[subject_id]))
    return deficits


def rotation_group_label(payload, sections):
    sections_by_id = {section.id: section for section in payload.sections}
    names = []
    for section in sections:
        for member_id in section.member_section_ids:
            member = sections_by_id.get(member_id)
            name = member.name if member else member_id
            if name not in names:
                names.append(name)
    return "+".join(names) or ", ".join(section.name for section in sections)


def rotation_input_errors(payload):
    errors = []
    for key, sections in rotation_groups(payload).items():
        prefix = f"Εναλλαγή {rotation_group_label(payload, sections)}: "
        if len(sections) != 2:
            errors.append(prefix + "χρειάζονται ακριβώς δύο ομάδες με την ίδια ρύθμιση εναλλαγής.")
            continue
        first, second = sections
        if first.rotation != second.rotation:
            errors.append(prefix + "οι δύο ομάδες έχουν διαφορετικές ρυθμίσεις.")
        if not all(s.is_teaching_group and s.parallel_group_id and s.member_section_ids for s in sections):
            errors.append(prefix + "χρειάζονται ομάδες χωρισμένου τμήματος και κοινός συγχρονισμός.")
        if set(first.member_section_ids) != set(second.member_section_ids):
            errors.append(prefix + "οι δύο ομάδες πρέπει να προέρχονται από τα ίδια τμήματα.")
        if sum(1 for s in payload.sections if s.parallel_group_id == first.parallel_group_id) != 2:
            errors.append(prefix + "ο συγχρονισμός πρέπει να περιέχει μόνο τις δύο ομάδες εναλλαγής.")
        for section in sections:
            actual = Counter()
            for requirement in payload.teaching_requirements:
                if requirement.section_id == section.id:
                    actual[requirement.subject_id] += requirement.hours_per_week
            expected = section.rotation.subject_hours
            if dict(actual) != expected:
                labels = {s.id: s.name for s in payload.subjects}
                excess = [(sid, hours - expected.get(sid, 0)) for sid, hours in actual.items() if hours > expected.get(sid, 0)]
                if excess:
                    detail = ", ".join(f"{labels.get(sid, sid)} +{hours}ω" for sid, hours in excess)
                    errors.append(prefix + f"η ομάδα {section.name} έχει επιπλέον ώρες: {detail}. Έλεγξε τις αναθέσεις ανά ομάδα.")
            if set(section.group_subject_ids) != set(expected):
                errors.append(prefix + f"τα μαθήματα της ομάδας {section.name} διαφέρουν από τη ρύθμιση εναλλαγής.")
        if not payload.solver_rules.enforce_teacher_conflicts or not payload.solver_rules.enforce_section_conflicts:
            errors.append(prefix + "ενεργοποίησε τον έλεγχο συγκρούσεων εκπαιδευτικών και τμημάτων.")
        if not payload.solver_rules.enforce_assignment_coverage:
            errors.append(prefix + "η εναλλαγή απαιτεί πλήρη κάλυψη των αναθέσεων.")
    return errors
