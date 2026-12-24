"""Local, deterministic school-quality measurements and incumbent acceptance."""
from collections import Counter, defaultdict
from src.teaching_group_logic import build_sections_by_id, occupied_section_ids_for_requirement, occupancy_token_for_requirement
from src.solvers.common import assignment_shadow_ids, blocked_slots_for_constraint, is_slot_availability_constraint, room_candidate_cost
from src.services.constraint_compliance import evaluate_constraint_compliance


def schedule_quality(data, schedule):
    days=[d.value for d in data.schedule_frame.days]
    teachers={t.id:t.name for t in data.teachers};sections=build_sections_by_id(data.sections)
    req={r.id:r for r in data.teaching_requirements}
    teacher=defaultdict(set);student=defaultdict(set);raw=defaultdict(set)
    for e in schedule.entries():
        day=e.slot.day.value;period=int(e.slot.period);r=req.get(e.assignment_id)
        for tid in {e.teacher_id,e.co_teacher_id}-{None}:teacher[(tid,day)].add(period)
        raw[(e.section_id,day)].add(period)
        if r:
            for sid in occupied_section_ids_for_requirement(r,sections):student[(sid,day)].add(period)
    from src.services.external_school_calendar import external_calendar, actual_transit_periods
    calendar = external_calendar(data)
    for key, cell in calendar.items():
        teacher[key].update(cell["teaching"])
    teacher_rows=[]
    for tid,name in sorted(teachers.items()):
        for day in days:
            ps=sorted(teacher[(tid,day)]);gaps=[p for p in range(min(ps),max(ps)+1) if p not in ps and p not in actual_transit_periods(data,calendar.get((tid,day),{}),ps)] if ps else []
            teacher_rows.append({'id':tid,'name':name,'day':day,'periods':ps,'gaps':gaps,'gap_count':len(gaps)})
    student_rows=[]
    for sid,s in sorted(sections.items()):
        loads=[len(student[(sid,day)] if not s.is_teaching_group else raw[(sid,day)]) for day in days]
        student_rows.append({'id':sid,'name':s.name,'is_group':bool(s.is_teaching_group),'load_scope':('group-specific assigned instruction; shared base lessons excluded' if s.is_teaching_group else 'base occupancy union'),'daily_loads':dict(zip(days,loads)),'range':max(loads)-min(loads),'square_load':sum(v*v for v in loads)})
    base=[r for r in student_rows if not r['is_group']]
    from src.services.teacher_load_balance import teacher_load_report
    teacher_balance=teacher_load_report(data,schedule)
    from src.services.student_load_balance import student_shortfall_report
    shortfalls=student_shortfall_report(data,student_rows)
    from src.services.gap_policy_quality import gap_policy_quality
    weighted=gap_policy_quality(data,schedule,teacher_rows)
    return {**weighted,'student_shortfall_squared':sum(r['shortfall_squared'] for r in shortfalls),'student_coverage_balance':shortfalls,'teacher_load_balance':teacher_balance,'teacher_load_deviation':round(sum(r['absolute_deviation'] for r in teacher_balance),6),'entries':len(schedule.entries()),'teacher_gap_periods':sum(r['gap_count'] for r in teacher_rows),'teacher_days_with_gaps':sum(r['gap_count']>0 for r in teacher_rows),'student_days_below_five':sum(v<5 for r in base for v in r['daily_loads'].values()),'student_load_range_sum':sum(r['range'] for r in base),'student_square_load':sum(r['square_load'] for r in base),'teacher_days':teacher_rows,'student_days':student_rows}


def quality_key(report):
    # Explicit school priorities: prevent short student days first, then all teacher
    # balanced teacher attendance and gaps, then student day imbalance.
    # Acceptance separately caps all metrics against the saved incumbent.
    if 'automatic_balance_preference_cost' in report:
        return (report['automatic_balance_preference_cost'],report.get('student_shortfall_squared',0),
                report['weighted_preference_cost'],report['teacher_gap_periods'],
                report['student_load_range_sum'],report['student_square_load'])
    if report.get('weight_aware_acceptance'):
        return (report.get('student_shortfall_squared',0),report['weighted_preference_cost'],report['teacher_gap_periods'],report['student_load_range_sum'],report['student_square_load'])
    return (report.get('student_shortfall_squared', report['student_days_below_five']),report['teacher_gap_periods']+4*report.get('teacher_load_deviation',0),report.get('teacher_load_deviation',0),report['teacher_gap_periods'],report['student_load_range_sum'],report['student_square_load'])


def hard_schedule_errors(data, schedule, *, require_coverage=True):
    """Validate saved candidates without inventing missing curriculum assignments."""
    from src.services.editable_schedule_rules import active_input, extended_schedule_errors
    data = active_input(data)
    errors=extended_schedule_errors(data,schedule);req={r.id:r for r in data.teaching_requirements};sections=build_sections_by_id(data.sections);rooms={r.id:r for r in data.rooms}
    from src.services.external_school_calendar import external_input_errors, external_schedule_errors, external_overview
    errors.extend(external_input_errors(data))
    errors.extend(external_schedule_errors(data, schedule))
    overview = external_overview(data, schedule=schedule) if any(t.hard for t in data.teacher_workload_targets) else {"teachers":[]}
    for target in data.teacher_workload_targets:
        if target.hard:
            row = next((r for r in overview["teachers"] if r["teacher_id"] == target.teacher_id), None)
            if row and any(d["teaching_hours"] != target.daily_hours for d in row["days"]):
                errors.append(f"Δεν τηρείται το συνολικό ημερήσιο διδακτικό ωράριο: {row['teacher_name']}.")
    if require_coverage and data.school_type == "gel":
        from src.services.gel_validation import schedule_errors
        errors.extend(schedule_errors(data, schedule))
    days=[d.value for d in data.schedule_frame.days];n=data.schedule_frame.periods_per_day
    teacher=set();room=set();raw=set();base=defaultdict(set);tp=defaultdict(set);rp=defaultdict(set);counts=Counter();rd=defaultdict(list)
    for e in schedule.entries():
        r=req.get(e.assignment_id);day=e.slot.day.value;p=int(e.slot.period)
        if not r or day not in days or not 1<=p<=n:
            errors.append('Άγνωστη ανάθεση ή ώρα εκτός πλαισίου.');continue
        counts[r.id]+=1;rd[r.id].append(day);rp[e.section_id].add((day,p))
        if (e.teacher_id,e.co_teacher_id,e.subject_id,e.section_id)!=(r.teacher_id,r.co_teacher_id,r.subject_id,r.section_id):errors.append('Η εγγραφή δεν αντιστοιχεί στην πραγματική ανάθεση.')
        for tid in {e.teacher_id,e.co_teacher_id}-{None}:
            k=(tid,day,p)
            if k in teacher and data.solver_rules.enforce_teacher_conflicts:errors.append('Σύγκρουση εκπαιδευτικού.')
            teacher.add(k);tp[(tid,day)].add(p)
        if e.room_id:
            k=(e.room_id,day,p)
            if k in room and data.solver_rules.enforce_room_conflicts:errors.append('Σύγκρουση αίθουσας.')
            room.add(k)
            if e.room_id not in rooms or (data.solver_rules.enforce_lab_compatibility and room_candidate_cost(data,r,rooms[e.room_id]) is None):errors.append('Ακατάλληλη αίθουσα.')
        if r.room_id and e.room_id!=r.room_id:errors.append('Παραβίαση σταθερής αίθουσας.')
        k=(e.section_id,day,p)
        if k in raw and data.solver_rules.enforce_section_conflicts:errors.append('Σύγκρουση υποομάδας.')
        raw.add(k)
        for sid in occupied_section_ids_for_requirement(r,sections):base[(sid,day,p)].add(occupancy_token_for_requirement(r,sections))
    if data.solver_rules.enforce_section_conflicts and any(len(v)>1 for v in base.values()):errors.append('Σύγκρουση τμήματος.')
    shadow=assignment_shadow_ids(data)
    if require_coverage and data.solver_rules.enforce_assignment_coverage:
        if dict(counts)!={r.id:int(r.hours_per_week) for r in req.values() if r.id not in shadow}:errors.append('Δεν καλύπτονται ακριβώς οι πραγματικές αναθέσεις.')
    try:
        errors.extend(c.description for c in evaluate_constraint_compliance(data,schedule) if c.is_hard and c.percentage<100)
    except Exception as exc:errors.append('Αποτυχία ελέγχου περιορισμών: '+str(exc))
    from src.services.external_school_calendar import external_calendar
    calendar = external_calendar(data)
    from src.services.teacher_load_balance import available_teacher_days
    for t in data.teachers:
        banned=set();blocked=set()
        for c in data.constraints:
            if getattr(c,"teacher_id",None)!=t.id or not c.is_hard:continue
            if c.constraint_type.value=='teacher_day_off' and c.day:banned.add(c.day.value)
            if is_slot_availability_constraint(c):blocked.update(blocked_slots_for_constraint(data,c))
        for i,d in enumerate(days):
            if all((i,j) in blocked for j in range(n)):banned.add(d)
        available=set(available_teacher_days(data,t.id))
        combined={d:tp[(t.id,d)] | calendar.get((t.id,d),{}).get("teaching",set()) for d in days}
        worked={d for d in days if combined[d]}
        local_worked={d for d in days if tp[(t.id,d)]}
        hours=sum(r.hours_per_week for r in req.values() if r.id not in shadow and t.id in {r.teacher_id,r.co_teacher_id})
        if data.solver_rules.enforce_teacher_daily_presence and hours>=len(available) and not available<=worked:errors.append('Απουσία σε διαθέσιμη ημέρα: '+t.name)
        if banned&local_worked:errors.append('Διδασκαλία σε μη διαθέσιμη ημέρα: '+t.name)
        if data.solver_rules.enforce_max_continuous:
            w=data.solver_rules.max_continuous_hours+1
            if any(all(p in combined[d] for p in range(i,i+w)) for d in days for i in range(1,n-w+2)):errors.append('Υπέρβαση συνεχόμενων ωρών: '+t.name)
    from src.services.pupil_coverage import pupil_schedule_rows, pupil_gap_errors, unfilled_rotation_errors
    pupil_rows, pupil_errors = pupil_schedule_rows(data, schedule)
    from src.services.teaching_rotation import rotation_groups, rotation_assignment_deficits
    if any(subject != groups[0].rotation.primary_subject_id
           for groups in rotation_groups(data).values()
           for _, subject, _ in rotation_assignment_deficits(data, groups)):
        errors.extend(pupil_errors)
    errors.extend(unfilled_rotation_errors(data, schedule, pupil_rows))
    from src.services.pupil_coverage import unfilled_complementary_base_ids
    preference_bases = unfilled_complementary_base_ids(data)
    if data.solver_rules.avoid_student_gaps or preference_bases:
        errors.extend(pupil_errors)
        continuity_rows = pupil_rows if data.solver_rules.avoid_student_gaps else [
            row for row in pupil_rows if row['section_id'] in preference_bases]
        errors.extend(pupil_gap_errors(continuity_rows))
    from src.services.subject_distribution import distribution_errors
    errors.extend(distribution_errors(data, schedule, check_minimum=require_coverage))
    rotations=defaultdict(list)
    for s in sections.values():
        if s.rotation:rotations[s.parallel_group_id].append(s)
    for groups in rotations.values():
        primary=groups[0].rotation.primary_subject_id;groupids={g.id for g in groups}
        slots=[(e.slot.day.value,e.slot.period) for e in schedule.entries() if e.section_id in groupids and e.subject_id==primary]
        if len(slots)!=len(set(slots)):errors.append('Σύγκρουση πρωτεύοντος μαθήματος rotation.')
        if len(set().union(*(rp[g.id] for g in groups)))>sum(groups[0].rotation.subject_hours.values()):errors.append('Υπέρβαση στόχου rotation.')
        for g in groups:
            slots={(e.slot.day.value,e.slot.period) for e in schedule.entries() if e.section_id==g.id and e.subject_id==primary}
            if g.rotation.separate_primary_hours and any((d,p+1) in slots for d,p in slots):errors.append('Διαδοχικές ώρες rotation.')
    return list(dict.fromkeys(errors))


def improves_incumbent(before, after):
    if 'automatic_balance_preference_cost' in before and 'automatic_balance_preference_cost' in after:
        return quality_key(after) < quality_key(before)
    if before.get('weight_aware_acceptance') and after.get('weight_aware_acceptance'):
        return (after.get('student_shortfall_squared',0)<=before.get('student_shortfall_squared',0) and
                (after['weighted_preference_cost'],quality_key(after))<(before['weighted_preference_cost'],quality_key(before)))
    before_rows={r['id']:r['shortfall_squared'] for r in before.get('student_coverage_balance',[])}
    return (all(r['shortfall_squared']<=before_rows.get(r['id'],r['shortfall_squared']) for r in after.get('student_coverage_balance',[]))
            and after.get('student_shortfall_squared',0)<=before.get('student_shortfall_squared',0)
            and after['student_days_below_five']<=before['student_days_below_five']
            and after['teacher_gap_periods']<=before['teacher_gap_periods']
            and after['student_load_range_sum']<=before['student_load_range_sum']
            and (not 'teacher_load_deviation' in before or after.get('teacher_load_deviation',0)<=before['teacher_load_deviation']+0.000001)
            and quality_key(after)<quality_key(before))


def normalize_schedule_payload(data, raw):
    """Native slots omit redundant identities; fill only from real requirements."""
    from src.data_models import WeeklySchedule
    req={r.id:r for r in data.teaching_requirements};rows=[]
    for row in raw.get('scheduled_assignments',[]):
        rid=row['requirement_id'];r=req.get(rid)
        if r is None:raise ValueError('Άγνωστη ανάθεση στην πρόταση: '+rid)
        entries=[]
        for entry in row.get('entries',[]):
            value={'assignment_id':rid,'teacher_id':r.teacher_id,'subject_id':r.subject_id,'section_id':r.section_id,'co_teacher_id':r.co_teacher_id}
            value.update(entry);entries.append(value)
        rows.append({'requirement_id':rid,'entries':entries})
    return WeeklySchedule.model_validate({'scheduled_assignments':rows})
