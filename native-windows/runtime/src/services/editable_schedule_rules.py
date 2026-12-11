"""Persistent rule semantics and independent checks; no solve or data writes."""
from collections import defaultdict


def active_constraints(data):
    disabled_rooms={r.id for r in data.rooms if not r.availability_enabled}
    return [c for c in data.constraints if c.is_enabled and not (
        c.constraint_type.value=='room_unavailable' and c.room_id in disabled_rooms)]


def active_input(data):
    value=data.model_copy(deep=True)
    value.constraints=active_constraints(value)
    return value


def required_room_id(data, requirement):
    subject=next((s for s in data.subjects if s.id==requirement.subject_id),None)
    return (subject.required_room_id if subject else None) or requirement.room_id


def leadership_ids(data, rule):
    return [v for v in ([data.director_teacher_id,data.deputy_teacher_id]
                        if rule.use_school_leadership else rule.teacher_ids) if v]


def target_days(data, rule):
    return [rule.day.value] if rule.day else [d.value for d in data.schedule_frame.days]


def maximum_matching(options):
    """Map distinct demands to distinct occupied/available periods."""
    owners={}
    def visit(index,seen):
        for slot in sorted(options[index]):
            if slot in seen:continue
            seen.add(slot)
            if slot not in owners or visit(owners[slot],seen):
                owners[slot]=index
                return True
        return False
    return sum(visit(i,set()) for i in range(len(options)))


def adjacency_matches(rule, requirement_slots):
    anchor=requirement_slots.get(rule.anchor_requirement_id,set());options=[]
    if rule.day:anchor={s for s in anchor if s[0]==rule.day.value}
    for link in rule.adjacency_links:
        target=requirement_slots.get(link.requirement_id,set())
        offsets=[1] if link.order=='before' else [-1] if link.order=='after' else [-1,1]
        options.append({(d,p) for d,p in anchor if any((d,p+off) in target for off in offsets)})
    return maximum_matching(options)


def extended_schedule_errors(data,schedule):
    """Check actual entries, including co-teachers, independently of CP variables."""
    errors=[];teachers=defaultdict(set);requirements=defaultdict(set);school=defaultdict(set);students=defaultdict(set)
    from src.teaching_group_logic import build_sections_by_id, occupied_section_ids_for_requirement
    sections=build_sections_by_id(data.sections)
    rooms={r.id:r for r in data.rooms};reqs={r.id:r for r in data.teaching_requirements}
    for entry in schedule.entries():
        d=entry.slot.day.value;p=int(entry.slot.period);req=reqs.get(entry.assignment_id)
        school[d].add(p);requirements[entry.assignment_id].add((d,p))
        for tid in {entry.teacher_id,entry.co_teacher_id}-{None}:teachers[tid,d].add(p)
        if req:
            for sid in occupied_section_ids_for_requirement(req,sections):students[sid,d].add(p)
            forced=required_room_id(data,req)
            if forced and entry.room_id!=forced:errors.append('Παραβίαση υποχρεωτικής αίθουσας: '+req.id)
        room=rooms.get(entry.room_id)
        if room and room.availability_enabled and any(s.day.value==d and s.period==p for s in room.unavailable_slots):
            errors.append('Μη διαθέσιμη αίθουσα: '+room.name)
    from src.services.pupil_coverage import pupil_schedule_rows, minimum_pupil_errors
    pupil_rows, pupil_errors = pupil_schedule_rows(data, schedule)
    if any(c.is_hard and getattr(c, "min_daily_periods", None) for c in active_constraints(data)):
        errors.extend(pupil_errors)
    for rule in active_constraints(data):
        if not rule.is_hard:continue
        kind=rule.constraint_type.value;days=target_days(data,rule)
        if kind in {'subject_set_daily_limit','teacher_time_region_days'}:
            from src.services.relation_policies import audit_relation
            audited= audit_relation(data,schedule,rule)
            if audited['units']: errors.append('Παραβίαση σύνθετου περιορισμού '+rule.id+': '+str(audited['observations']))
        elif kind=='teacher_max_period':
            limit=rule.max_period or rule.period
            if not limit:continue
            worked=[d for d in days if teachers[rule.teacher_id,d]]
            early=[d for d in worked if max(teachers[rule.teacher_id,d])<=limit]
            if (rule.min_days is not None and len(early)<rule.min_days) or (rule.min_days is None and len(early)!=len(worked)):
                errors.append('Παραβίαση ώρας αποχώρησης: '+rule.teacher_id)
        elif kind=='teacher_start_period':
            first=rule.period or 1
            if any(teachers[rule.teacher_id,d] and min(teachers[rule.teacher_id,d])!=first for d in days):
                errors.append('Παραβίαση πρώτης ώρας διδασκαλίας: '+rule.teacher_id)
        elif kind=='teacher_daily_hours_target':
            from src.services.teacher_daily_hours_target import target_hours_deviation, teaching_periods
            units, _ = target_hours_deviation(data, rule, teaching_periods(data, schedule))
            if units:
                errors.append('Παραβίαση στόχου διδακτικών ωρών σε μία ημέρα: '+rule.teacher_id)
        elif kind=='teacher_break_after_consecutive':
            from src.services.teacher_break_rule import break_violation_periods
            if any(break_violation_periods(teachers[rule.teacher_id,d], rule.min_consecutive_periods,
                                          data.schedule_frame.periods_per_day) for d in days):
                errors.append('Παραβίαση κενού μετά από συνεχόμενη διδασκαλία: '+rule.teacher_id)
        elif kind=='staff_no_overlap':
            ids=leadership_ids(data,rule)
            for d in days:
                if any(sum(p in teachers[tid,d] for tid in ids)>1 for p in range(1,data.schedule_frame.periods_per_day+1)):
                    errors.append('Ταυτόχρονη διδασκαλία εκπαιδευτικών: '+rule.id)
        elif kind=='school_early_finish':
            early=[d for d in days if school[d] and max(school[d])<=(rule.max_period or rule.period or 6)]
            if len(early)<(rule.min_days or 1):errors.append('Δεν υπάρχει η απαιτούμενη κοινή ημέρα πρόωρης λήξης σχολείου.')
            if rule.min_daily_periods:
                errors.extend(minimum_pupil_errors(pupil_rows, rule.min_daily_periods, data=data))
        elif kind=='section_subject_sequence':
            from src.services.section_subject_sequence import sequence_matches
            if not sequence_matches(rule, requirements):
                errors.append('Δεν τηρείται η σειρά συνεχόμενων μαθημάτων του τμήματος: '+rule.id)
        elif kind=='lesson_adjacency':
            if adjacency_matches(rule,requirements)<len(rule.adjacency_links):
                errors.append('Δεν καλύπτονται οι διακριτές διαδοχικές εμφανίσεις μαθημάτων: '+rule.id)
    return list(dict.fromkeys(errors))


def rule_input_errors(data):
    """Structural and capacity diagnostics, not a claim of overall feasibility."""
    from src.solvers.common import (assignment_shadow_ids,blocked_slots_for_constraint,
                                   room_unavailable_slots,is_slot_availability_constraint)
    errors=[];rooms={r.id:r for r in data.rooms};teachers={t.id for t in data.teachers}
    reqs={r.id:r for r in data.teaching_requirements};days=[d.value for d in data.schedule_frame.days]
    n=data.schedule_frame.periods_per_day;rules=active_constraints(data)
    def error(code,message,ids):errors.append({'code':code,'message':message,'related_ids':ids})
    from src.services.relation_policies import RELATION_TYPES, relation_cells
    for rule in rules:
        from src.services.teacher_daily_hours_target import target_hours_error
        target_error = target_hours_error(rule.model_dump(mode="json"), {"schedule_frame": data.schedule_frame.model_dump(mode="json")})
        if target_error:
            error("invalid_teacher_daily_hours_target", target_error, [rule.id])
        if rule.constraint_type.value in RELATION_TYPES:
            try: relation_cells(data,rule)
            except ValueError as exc: error('invalid_relation',str(exc),[rule.id])
    from src.services.section_subject_sequence import sequence_input_errors
    errors.extend(sequence_input_errors(data, rules))
    roles=[data.director_teacher_id,data.deputy_teacher_id]
    for role in roles:
        if role and role not in teachers:error('unknown_school_role','Άγνωστος εκπαιδευτικός σε ρόλο διεύθυνσης.',[role])
    if roles[0] and roles[0]==roles[1]:error('duplicate_school_role','Διευθυντής και υποδιευθυντής πρέπει να είναι διαφορετικοί εκπαιδευτικοί.',[roles[0]])
    for subject in data.subjects:
        if subject.required_room_id and subject.required_room_id not in rooms:
            error('subject_unknown_required_room','Το μάθημα '+subject.name+' απαιτεί άγνωστη αίθουσα.',[subject.id,subject.required_room_id])
    blocked=defaultdict(set);room_blocked=room_unavailable_slots(data)
    for c in rules:
        if not c.is_hard:continue
        scope=c.scope.value
        if is_slot_availability_constraint(c):
            target=getattr(c,scope+'_id','')
            blocked[scope,target].update(blocked_slots_for_constraint(data,c))
        elif scope=='teacher':
            limit=(c.max_period or c.period) if c.constraint_type.value=='teacher_max_period' and c.min_days is None else None
            for di,d in enumerate(days):
                if c.day and d!=c.day.value:continue
                if limit:blocked['teacher',c.teacher_id].update((di,p) for p in range(limit,n))
                if c.constraint_type.value=='teacher_day_off':blocked['teacher',c.teacher_id].update((di,p) for p in range(n))
                if c.constraint_type.value in ['teacher_avoid_first_period','avoid_first_period']:blocked['teacher',c.teacher_id].add((di,0))
                if c.constraint_type.value=='avoid_last_period':blocked['teacher',c.teacher_id].add((di,n-1))
    demands=defaultdict(list);shadow=assignment_shadow_ids(data)
    for req in data.teaching_requirements:
        forced=required_room_id(data,req)
        subject=next((s for s in data.subjects if s.id==req.subject_id),None)
        if subject and subject.required_room_id and req.room_id and req.room_id!=subject.required_room_id:
            error('conflicting_required_rooms','Η ανάθεση '+req.id+' έχει διαφορετική σταθερή αίθουσα από το μάθημα.',[req.id,subject.id])
        if not forced or req.id in shadow:continue
        allowed=set()
        for di,d in enumerate(days):
            for pi in range(n):
                slot=(di,pi)
                if slot in room_blocked.get(forced,set()) or slot in blocked['room',forced]:continue
                if any(slot in blocked['teacher',tid] for tid in {req.teacher_id,req.co_teacher_id}-{None}):continue
                if slot in blocked['subject',req.subject_id] or slot in blocked['section',req.section_id]:continue
                allowed.add(slot)
        demands[forced].extend([allowed]*int(req.hours_per_week))
    for rid,options in demands.items():
        fit=maximum_matching(options)
        if fit<len(options):
            error('required_room_slot_shortfall',f"Η αίθουσα {rooms[rid].name if rid in rooms else rid} χρειάζεται {len(options)} ώρες αλλά χωρούν το πολύ {fit} με τη διαθεσιμότητα αίθουσας και εκπαιδευτικών.",[rid])
    for c in rules:
        kind=c.constraint_type.value
        if kind in ['teacher_max_period','school_early_finish']:
            limit=c.max_period or c.period
            if not limit or limit>n:error('invalid_finish_period','Η τελευταία ώρα πρέπει να ανήκει στο ενεργό ωράριο.',[c.id])
            if c.min_days and c.min_days>len(target_days(data,c)):error('invalid_finish_day_count','Το πλήθος ημερών υπερβαίνει τις επιλεγμένες ημέρες.',[c.id])
            if kind=='school_early_finish' and c.min_daily_periods:
                if c.min_daily_periods>n or (c.is_hard and limit and c.min_daily_periods>limit):
                    error('conflicting_school_daily_minimum','Το ελάχιστο ημερήσιο ωράριο τμήματος υπερβαίνει το διαθέσιμο ή το υποχρεωτικό κοινό ωράριο.',[c.id])
            if kind=='teacher_max_period' and c.is_hard and c.min_days:
                available=sum(any((days.index(d),p) not in blocked['teacher',c.teacher_id] for p in range(min(limit or n,n))) for d in target_days(data,c) if d in days)
                if available<c.min_days:error('early_teaching_day_shortfall','Δεν υπάρχουν αρκετές διαθέσιμες ημέρες διδασκαλίας εντός της ζητημένης ώρας αποχώρησης.',[c.id,c.teacher_id])
        if kind=='teacher_start_period' and not 1<=(c.period or 1)<=n:
            error('invalid_start_period','Η πρώτη ώρα πρέπει να ανήκει στο ενεργό ωράριο.',[c.id])
        if kind=='staff_no_overlap':
            ids=leadership_ids(data,c)
            if len(ids)<2 or len(set(ids))!=len(ids) or any(t not in teachers for t in ids):
                error('invalid_staff_pair','Επίλεξε διαφορετικούς, υπαρκτούς εκπαιδευτικούς για τη μη σύμπτωση.',[c.id])
        if kind=='lesson_adjacency':
            anchor=reqs.get(c.anchor_requirement_id)
            if not anchor or not c.adjacency_links or any(l.requirement_id not in reqs or l.requirement_id==c.anchor_requirement_id for l in c.adjacency_links):
                error('invalid_adjacency_assignments','Επίλεξε υπάρχουσες διαφορετικές αναθέσεις για τη διαδοχή.',[c.id])
            elif c.is_hard and anchor.hours_per_week<len(c.adjacency_links):
                error('adjacency_anchor_shortfall','Οι διαφορετικές διαδοχές χρειάζονται περισσότερες διακριτές εμφανίσεις από τις ώρες της βασικής ανάθεσης.',[c.id,anchor.id])
    return errors
