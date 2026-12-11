"""Check aggregate pupil allocation without storing student identities."""
from collections import defaultdict


def teaching_group_membership_errors(payload):
    sections = {section.id: section for section in payload.sections}
    pairs = defaultdict(list)
    from src.services.pupil_membership import explicit_membership_errors
    errors = explicit_membership_errors(payload)
    for group in payload.sections:
        if not group.is_teaching_group or not group.parallel_group_id:
            continue
        pairs[group.parallel_group_id].append(group)
        counts = group.member_student_counts or {}
        if not counts:
            continue  # Legacy rows may have only a total; do not invent membership.
        if set(counts) != set(group.member_section_ids) or sum(counts.values()) != group.count:
            errors.append(f"Η ομάδα {group.name} χρειάζεται κατανομή μαθητών ανά βασικό τμήμα με άθροισμα {group.count}.")
        for member, count in counts.items():
            base = sections.get(member)
            if base is None or base.is_teaching_group or count < 0 or count > base.count:
                errors.append(f"Η ομάδα {group.name} έχει μη έγκυρο πλήθος μαθητών από το {member}.")
    for key, groups in pairs.items():
        if len(groups) < 2:
            continue
        members = {member for group in groups for member in group.member_section_ids}
        base_total = sum(sections[m].count for m in members if m in sections)
        if base_total and sum(group.count for group in groups) != base_total:
            errors.append(f"Οι ομάδες του συγχρονισμού {key} χρειάζονται συνολικά {base_total} μαθητές.")
        if not all(group.member_student_counts for group in groups):
            continue
        for member in members:
            base = sections.get(member)
            total = sum(group.member_student_counts.get(member, 0) for group in groups)
            if base is not None and total != base.count:
                errors.append(f"Στον συγχρονισμό {key}, το {member} κατανέμεται σε {total} μαθητές αντί για {base.count}.")
    return errors
