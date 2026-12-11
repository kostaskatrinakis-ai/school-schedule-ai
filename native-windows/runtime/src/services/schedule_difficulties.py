"""Named, measured difficulties and precisely scoped rule context; no causal guesses."""
from collections import defaultdict
from src.services.report_rule_evidence import relevant_rule_ids
from src.teaching_group_logic import build_sections_by_id, occupied_section_ids_for_requirement


def difficulty_entities(data,schedule,gaps,unscheduled,evidence):
    entries=schedule.entries();result=[];names={r.id:r.name for r in data.sections}
    reqs={r.id:r for r in data.teaching_requirements};sections=build_sections_by_id(data.sections)
    missing=defaultdict(int)
    for row in unscheduled:missing[row['requirement_id']]+=row['missing_hours']
    active={tid for r in reqs.values() for tid in (r.teacher_id,r.co_teacher_id) if tid}
    average=sum(gaps.get(t,{}).get('total_gaps',0) for t in active)/max(1,len(active))
    evidence_by_id={r['constraint_id']:r for r in evidence}
    for teacher in data.teachers:
        own=[e for e in entries if teacher.id in {e.teacher_id,e.co_teacher_id}]
        rule_ids=relevant_rule_ids(data,teacher.id,own)
        rules=[evidence_by_id[i] for i in rule_ids if i in evidence_by_id]
        hours=sum(missing[r.id] for r in reqs.values() if teacher.id in {r.teacher_id,r.co_teacher_id})
        total=gaps.get(teacher.id,{}).get('total_gaps',0)
        if hours or total>average or any(r['status']=='violated' for r in rules):
            result.append(dict(entity_kind='teacher',entity_id=teacher.id,entity_name=teacher.name,
                metrics=dict(missing_hours=hours,internal_gaps=total),rules=rules,
                note='Μετρημένη επιβάρυνση στο επιλεγμένο πρόγραμμα. Οι σχετικοί κανόνες δίνουν το πλαίσιο· δεν αποδεικνύουν μόνοι τους ότι το αποτέλεσμα είναι αναπόφευκτο.'))
    for sid,section in sections.items():
        related={r.id for r in reqs.values() if sid in {r.section_id,*occupied_section_ids_for_requirement(r,sections)}}
        hours=sum(missing[rid] for rid in related)
        subject_ids={reqs[rid].subject_id for rid in related}
        teacher_ids={tid for rid in related for tid in (reqs[rid].teacher_id,reqs[rid].co_teacher_id) if tid}
        def relevant(rule):
            scope=rule.scope.value
            if scope=='section':return rule.section_id==sid
            if scope=='subject':return rule.subject_id in subject_ids
            if scope=='teacher':return rule.teacher_id in teacher_ids
            if scope=='global':
                if rule.constraint_type.value=='subject_set_daily_limit':return sid in rule.section_ids and bool(subject_ids.intersection(rule.subject_ids))
                if rule.constraint_type.value=='teacher_time_region_days':return bool(teacher_ids.intersection(rule.teacher_ids))
                if rule.constraint_type.value=='lesson_adjacency':return bool(related.intersection({rule.anchor_requirement_id,*[l.requirement_id for l in rule.adjacency_links]}))
                return bool(related)
            return False
        rules=[evidence_by_id[r.id] for r in data.constraints if r.id in evidence_by_id and relevant(r)]
        if hours or any(r['status']=='violated' for r in rules):
            result.append(dict(entity_kind='section',entity_id=sid,entity_name=names[sid],
                metrics=dict(missing_hours=hours),rules=rules,
                note='Ελλείψεις ή αποκλίσεις του τμήματος και συγκεκριμένοι σχετικοί κανόνες. Χωριστή διάγνωση αιτιών εκτελείται όταν δεν βρίσκεται εφικτό πρόγραμμα.'))
    return result
