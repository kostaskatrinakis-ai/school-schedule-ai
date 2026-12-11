"""Entity scope for evidence, shared by regular and emergency reports."""
from src.teaching_group_logic import build_sections_by_id, occupied_section_ids_for_requirement


def affected_entities(data,rule):
    sections=build_sections_by_id(data.sections)
    scope=rule.scope.value;kind=rule.constraint_type.value
    def matches(req):
        pupils={req.section_id,*occupied_section_ids_for_requirement(req,sections)}
        teachers={req.teacher_id,req.co_teacher_id}-{None,''}
        if kind=='section_subject_sequence':return req.id in rule.sequence_requirement_ids
        if scope=='teacher':return rule.teacher_id in teachers
        if scope=='subject':return rule.subject_id==req.subject_id
        if scope=='section':return rule.section_id in pupils
        if scope=='room':return req.room_id==rule.room_id or any(s.id==req.subject_id and s.required_room_id==rule.room_id for s in data.subjects)
        if kind=='teacher_time_region_days':return bool(teachers.intersection(rule.teacher_ids))
        if kind=='subject_set_daily_limit':return req.subject_id in rule.subject_ids and bool(pupils.intersection(rule.section_ids))
        if kind=='lesson_adjacency':return req.id in {rule.anchor_requirement_id,*[l.requirement_id for l in rule.adjacency_links]}
        if kind=='staff_no_overlap':
            ids={data.director_teacher_id,data.deputy_teacher_id} if rule.use_school_leadership else set(rule.teacher_ids)
            return bool(teachers.intersection(ids))
        return True
    requirements=[r for r in data.teaching_requirements if matches(r)]
    teacher_ids={tid for r in requirements for tid in (r.teacher_id,r.co_teacher_id) if tid}
    section_ids={sid for r in requirements for sid in {r.section_id,*occupied_section_ids_for_requirement(r,sections)}}
    if scope=='teacher':teacher_ids.add(rule.teacher_id)
    if scope=='section':section_ids.add(rule.section_id)
    return dict(affected_teachers=[dict(id=t.id,name=t.name) for t in data.teachers if t.id in teacher_ids],
                affected_sections=[dict(id=s.id,name=s.name) for s in data.sections if s.id in section_ids])
