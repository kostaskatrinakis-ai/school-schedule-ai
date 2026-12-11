"""Remove rule references only to entities deleted by the current transaction."""


def cleanup_deleted_rule_references(before, data, result):
    removed={key:{v.id for v in getattr(before,key)}-{v.id for v in getattr(data,key)}
             for key in ['teachers','subjects','sections','rooms','teaching_requirements']}
    missing_role=False
    for key in ['director_teacher_id','deputy_teacher_id']:
        if getattr(data,key) in removed['teachers']:
            setattr(data,key,None);missing_role=True
    for subject in data.subjects:
        if subject.required_room_id in removed['rooms']:subject.required_room_id=None
    def affected(rule):
        for field,key in [('teacher_id','teachers'),('subject_id','subjects'),('section_id','sections'),('room_id','rooms')]:
            if getattr(rule,field,None) in removed[key]:return True
        if rule.constraint_type.value=='staff_no_overlap':
            return missing_role if rule.use_school_leadership else bool(set(rule.teacher_ids)&removed['teachers'])
        if rule.constraint_type.value=='section_subject_sequence':
            return bool(set(rule.sequence_requirement_ids) & removed['teaching_requirements'])
        if rule.constraint_type.value=='lesson_adjacency':
            return rule.anchor_requirement_id in removed['teaching_requirements'] or any(link.requirement_id in removed['teaching_requirements'] for link in rule.adjacency_links)
        return False
    deleted=[c.id for c in data.constraints if affected(c)]
    data.constraints=[c for c in data.constraints if c.id not in deleted]
    if deleted:result.warnings.append('Αφαιρέθηκαν οι συνδεδεμένοι περιορισμοί των διαγραμμένων εγγραφών: '+', '.join(deleted)+'.')
