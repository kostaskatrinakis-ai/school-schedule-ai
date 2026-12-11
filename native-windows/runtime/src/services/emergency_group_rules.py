"""Group structure and its declared restrictions cannot be waived for an emergency."""


def is_protected_group_rule(data, rule):
    groups = {s.id for s in data.sections if s.is_teaching_group}
    requirements = {r.id: r for r in data.teaching_requirements if r.section_id in groups}
    if getattr(rule, 'section_id', None) in groups or groups.intersection(getattr(rule, 'section_ids', [])):
        return True
    links = [getattr(rule, 'anchor_requirement_id', None)]
    links += [link.requirement_id for link in getattr(rule, 'adjacency_links', [])]
    links += getattr(rule, 'sequence_requirement_ids', [])
    if any(key in requirements for key in links):
        return True
    subjects = set(getattr(rule, 'subject_ids', []))
    if getattr(rule, 'subject_id', None):
        subjects.add(rule.subject_id)
    if not subjects:
        return False
    # Match the declared assignment, never the spelling of a subject or school.
    return any(r.subject_id in subjects and
               (not getattr(rule, 'teacher_id', None) or rule.teacher_id in [r.teacher_id, r.co_teacher_id]) and
               (not getattr(rule, 'section_id', None) or rule.section_id == r.section_id)
               for r in requirements.values())
