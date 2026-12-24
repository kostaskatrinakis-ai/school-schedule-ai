"""Unassigned curriculum hours, independent of scheduled/unscheduled staffed lessons."""
from src.greek_curriculum import get_default_hours, GYMNASIUM_SUBJECTS
from src.services.assignment_audit import _grade_key_for_section, _school_type_value
from src.teaching_group_logic import build_sections_by_id, effective_section_hours


def staffing_deficits(data):
    if _school_type_value(data) == "gel":
        from src.services.gel_validation import coverage_issues
        return coverage_issues(data)[0]
    sections = build_sections_by_id(data.sections)
    names = {s['id']: s['name'] for s in GYMNASIUM_SUBJECTS}
    names.update({s.id: s.name for s in data.subjects})
    names['2LANG_GYM'] = 'Δεύτερη ξένη γλώσσα'
    result = []
    for section in data.sections:
        targets = dict(get_default_hours(_school_type_value(data), _grade_key_for_section(section)))
        children = [g for g in data.sections if section.id in g.member_section_ids]
        if section.rotation:
            targets = section.rotation.subject_hours
        elif section.is_teaching_group:
            targets = {sid: targets.get(sid, targets.get('2LANG_GYM', 0) if sid in {'FR_GYM', 'DE_GYM'} else 0) for sid in section.group_subject_ids}
        else:
            delegated = {sid for group in children for sid in group.group_subject_ids}
            if delegated.intersection({'FR_GYM', 'DE_GYM'}):
                delegated.add('2LANG_GYM')
            targets = {sid: hours for sid, hours in targets.items() if sid not in delegated}
        for subject, expected in targets.items():
            requirements = [r for r in data.teaching_requirements if r.subject_id == subject]
            if section.is_teaching_group:
                actual = sum(r.hours_per_week for r in requirements if r.section_id == section.id)
            elif subject == '2LANG_GYM':
                actual = max(effective_section_hours(section.id, [r for r in data.teaching_requirements if r.subject_id == sid], sections) for sid in ['2LANG_GYM', 'FR_GYM', 'DE_GYM'])
            else:
                actual = effective_section_hours(section.id, requirements, sections)
            if expected > actual:
                missing = expected - actual
                label = names.get(subject, subject)
                result.append(dict(section_id=section.id, section_name=section.name, subject_id=subject,
                                   subject_name=label, missing_hours=missing,
                                   message=f'{section.name} · {label}: {missing}ω χωρίς ανάθεση. Δεν αποτελούν διδασκαλία ή εποπτεία.'))
    return result


def staffing_notes(data):
    return [row['message'] for row in staffing_deficits(data)]
