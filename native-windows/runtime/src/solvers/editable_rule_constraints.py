"""CP-SAT enforcement of reusable finish, staff and distinct adjacency rules."""
from collections import defaultdict
from src.services.editable_schedule_rules import leadership_ids, target_days


def any_work(model,values,name):
    result=model.NewBoolVar(name)
    if values:model.AddMaxEquality(result,values)
    else:model.Add(result==0)
    return result


def add_editable_rules(model,data,teacher_working,section_working,lessons,lesson_vars,lesson_options,locked_entries=None,pupil_daily_working=None,early_finish_empty_days=None,local_teacher_working=None):
    days=[d.value for d in data.schedule_frame.days];n=data.schedule_frame.periods_per_day;terms=[]
    requirement_working={}
    def req_work(rid,di,pi):
        key=(rid,di,pi)
        if key not in requirement_working:
            values=[lesson_vars[(lesson.id,di,pi,room)] for lesson in lessons if lesson.requirement_id==rid
                    for d,p,room in lesson_options.get(lesson.id,[]) if d==di and p==pi]
            if any(e.slot.day.value==days[di] and e.slot.period==pi+1 for e in (locked_entries or {}).get(rid,[])):values.append(1)
            requirement_working[key]=any_work(model,values,f'adj_req_{rid}_{di}_{pi}')
        return requirement_working[key]
    for rule in data.constraints:
        kind=rule.constraint_type.value;selected=[days.index(d) for d in target_days(data,rule) if d in days]
        weight=rule.weight;name=rule.id
        if kind=='teacher_max_period':
            tid=rule.teacher_id;limit=rule.max_period or rule.period
            if not limit:continue
            early=[]
            for di in selected:
                work=[teacher_working[tid,di,p] for p in range(n)]
                late=any_work(model,work[limit:],f'{name}_late_{di}')
                if rule.min_days is None:
                    if rule.is_hard:model.Add(late==0)
                    else:terms.append(weight*late)
                else:
                    present=any_work(model,work,f'{name}_present_{di}')
                    good=model.NewBoolVar(f'{name}_early_{di}')
                    model.Add(good<=present);model.Add(good+late<=1);model.Add(good>=present-late)
                    early.append(good)
            if rule.min_days is not None:
                if rule.is_hard:model.Add(sum(early)>=rule.min_days)
                else:
                    deficit=model.NewIntVar(0,rule.min_days,f'{name}_missing_days')
                    model.Add(deficit>=rule.min_days-sum(early));terms.append(weight*deficit)
        elif kind=='teacher_start_period':
            first=rule.period or 1
            for di in selected:
                work=[teacher_working[rule.teacher_id,di,p] for p in range(n)]
                present=any_work(model,work,f'{name}_present_{di}')
                before=any_work(model,work[:first-1],f'{name}_before_{di}')
                if rule.is_hard:
                    model.Add(work[first-1]==present);model.Add(before==0)
                else:
                    missed=model.NewBoolVar(f'{name}_missed_{di}')
                    model.Add(missed>=present-work[first-1]);model.Add(missed>=before);terms.append(weight*missed)
        elif kind=='staff_no_overlap':
            ids=leadership_ids(data,rule)
            for di in selected:
                for pi in range(n):
                    count=sum(teacher_working[tid,di,pi] for tid in ids)
                    if rule.is_hard:model.Add(count<=1)
                    else:
                        excess=model.NewIntVar(0,max(0,len(ids)-1),f'{name}_overlap_{di}_{pi}')
                        model.Add(excess>=count-1);terms.append(weight*excess)
        elif kind=='school_early_finish':
            limit=rule.max_period or rule.period or 6;early=[]
            ids=[t.id for t in data.teachers]
            for di in selected:
                if days[di] in (early_finish_empty_days or set()):
                    early.append(1)
                    continue
                work=[(local_teacher_working or teacher_working)[tid,di,p] for tid in ids for p in range(n)]
                late=any_work(model,[(local_teacher_working or teacher_working)[tid,di,p] for tid in ids for p in range(limit,n)],f'{name}_late_{di}')
                present=any_work(model,work,f'{name}_present_{di}')
                good=model.NewBoolVar(f'{name}_early_{di}')
                model.Add(good<=present);model.Add(good+late<=1);model.Add(good>=present-late);early.append(good)
            if rule.is_hard:model.Add(sum(early)>=(rule.min_days or 1))
            else:
                deficit=model.NewIntVar(0,rule.min_days or 1,f'{name}_missing_days')
                model.Add(deficit>=(rule.min_days or 1)-sum(early));terms.append(weight*deficit)
            if rule.min_daily_periods:
                from src.services.pupil_coverage import unfilled_complementary_base_ids
                preference_bases = unfilled_complementary_base_ids(data)
                if pupil_daily_working is None:
                    from src.solvers.pupil_constraints import regular_pupil_plan, add_pupil_working
                    partitions, plan = regular_pupil_plan(data)
                    pupil_daily_working = add_pupil_working(model, data, section_working, partitions, plan)
                for cid, di in sorted({(cid, di) for cid, di, _ in pupil_daily_working}):
                    load=sum(pupil_daily_working.get((cid,di,p),0) for p in range(n))
                    preference = any(cid == base or cid.startswith(base+':') for base in preference_bases)
                    if rule.is_hard and not preference:model.Add(load>=rule.min_daily_periods)
                    else:
                        deficit=model.NewIntVar(0,rule.min_daily_periods,f'{name}_{cid}_{di}_daily_deficit')
                        model.Add(deficit>=rule.min_daily_periods-load);terms.append(weight*deficit)
        elif kind=='section_subject_sequence':
            from src.solvers.section_sequence_constraints import add_section_sequence
            terms.extend(add_section_sequence(model, data, rule, req_work))
        elif kind=='lesson_adjacency':
            used_anchor=defaultdict(list);used_target=defaultdict(list)
            for index,link in enumerate(rule.adjacency_links):
                choices=[]
                offsets=[1] if link.order=='before' else [-1] if link.order=='after' else [-1,1]
                for di in selected:
                    for pi in range(n):
                        for offset in offsets:
                            other=pi+offset
                            if not 0<=other<n:continue
                            pick=model.NewBoolVar(f'{name}_link_{index}_{di}_{pi}_{other}')
                            model.Add(pick<=req_work(rule.anchor_requirement_id,di,pi))
                            model.Add(pick<=req_work(link.requirement_id,di,other))
                            choices.append(pick);used_anchor[di,pi].append(pick);used_target[link.requirement_id,di,other].append(pick)
                if rule.is_hard:model.Add(sum(choices)==1)
                else:
                    missing=model.NewBoolVar(f'{name}_missing_{index}')
                    model.Add(sum(choices)+missing==1);terms.append(weight*missing)
            for values in used_anchor.values():model.Add(sum(values)<=1)

    return terms
