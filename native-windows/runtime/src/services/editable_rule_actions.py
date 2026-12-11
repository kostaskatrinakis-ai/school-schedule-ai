"""AI/native rule payload construction and identity-preserving updates."""
from src.domain.constraints import TeacherConstraint,SubjectConstraint,SectionConstraint,RoomConstraint,GlobalConstraint


def build_constraint(data,payload,result,resolvers):
    raw=payload.model_dump(exclude_none=True)
    raw.pop('teacher_name',None)
    scope=raw.get('scope')
    if not scope:
        scope=next((s for s in ['teacher','subject','section','room'] if raw.get(s+'_id')), 'global')
        if payload.teacher_name:scope='teacher'
    raw['scope']=scope
    from src.services.teacher_daily_hours_target import target_hours_error
    target_error = target_hours_error(raw, {'schedule_frame': data.schedule_frame.model_dump(mode='json')})
    if target_error:
        result.errors.append(target_error)
        return None
    if scope!='global':
        field=scope+'_id';value=raw.get(field) or (payload.teacher_name if scope=='teacher' else None)
        resolved=resolvers[scope](data,value,result)
        if result.errors or result.needs_clarification or not resolved:return None
        raw[field]=resolved
    if scope=='global' and (not raw.get('use_school_leadership',True) or raw.get('constraint_type') == 'teacher_time_region_days'):
        ids=[]
        for value in raw.get('teacher_ids',[]):
            resolved=resolvers['teacher'](data,value,result)
            if not resolved or result.errors or result.needs_clarification:return None
            ids.append(resolved)
        raw['teacher_ids']=ids
    for field, target in [('subject_ids','subject'),('section_ids','section')]:
        if field in raw:
            raw[field]=[resolvers[target](data,value,result) for value in raw[field]]
    if result.errors or result.needs_clarification:return None
    model={'teacher':TeacherConstraint,'subject':SubjectConstraint,'section':SectionConstraint,'room':RoomConstraint,'global':GlobalConstraint}[scope]
    return model.model_validate(raw)


def update_constraint(data,payload,result,resolvers):
    matches=[c for c in data.constraints if c.id==payload.id]
    if len(matches)!=1:
        result.needs_clarification=True;result.clarification_question='Ποιον καταχωρημένο περιορισμό θέλεις να αλλάξω; Χρειάζεται το ακριβές ID.'
        return
    current=matches[0];raw=current.model_dump()
    changes=payload.model_dump(exclude_unset=True)
    for key in changes:
        if key not in ['id','scope','constraint_type','teacher_name']:raw[key]=changes[key]
    # Resolve supplied entity names; preserve unspecified fields and rule identity.
    if changes.get('teacher_name'):
        raw['teacher_id']=resolvers['teacher'](data,changes['teacher_name'],result)
    if result.errors or result.needs_clarification:return
    for scope,resolve in resolvers.items():
        field=scope+'_id'
        if field in changes and changes[field]:
            raw[field]=resolve(data,changes[field],result)
    if result.errors or result.needs_clarification:return
    if 'teacher_ids' in changes:
        raw['teacher_ids']=[resolvers['teacher'](data,value,result) for value in changes['teacher_ids'] or []]
    for field,target in [('subject_ids','subject'),('section_ids','section')]:
        if field in changes:raw[field]=[resolvers[target](data,value,result) for value in changes[field] or []]
    if result.errors or result.needs_clarification:return
    from src.services.teacher_daily_hours_target import target_hours_error
    target_error = target_hours_error(raw, {'schedule_frame': data.schedule_frame.model_dump(mode='json')})
    if target_error:
        result.errors.append(target_error)
        return
    value=type(current).model_validate(raw)
    data.constraints=[value if c.id==current.id else c for c in data.constraints]
    result.applied.append('Ενημερώθηκε ο περιορισμός '+current.id+'.')
