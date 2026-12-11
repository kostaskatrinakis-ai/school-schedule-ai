"""Independent per-pupil oracle, separate from production cohort algorithms."""
from collections import Counter, defaultdict


def review(data, payload, plan):
    sections = {s.id:s for s in data.sections}
    day = payload['day']; absent_bases = set(payload.get('absent_section_ids', []))
    absent = set(payload.get('absent_teacher_ids', [])); closed = set(payload.get('unavailable_room_ids', []))
    entries = [e for a in plan['repaired_schedule']['scheduled_assignments'] for e in a['entries']]
    originals = [e for e in data.base_schedule.entries() if e.slot.day.value == day]
    errors, bases = [], {}
    for base in data.sections:
        if base.is_teaching_group or base.id in absent_bases:
            continue
        memberships = {base.id:set(range(1,base.count+1))}
        for group in data.sections:
            if not group.is_teaching_group or base.id not in group.member_section_ids:continue
            count = group.member_student_counts.get(base.id,group.count if len(group.member_section_ids)==1 else -1)
            if base.id in group.member_student_numbers:memberships[group.id]=set(group.member_student_numbers[base.id])
            elif count == base.count:memberships[group.id]=set(range(1,base.count+1))
            elif count == 0:memberships[group.id]=set()
            else:break
        else:
            actual=defaultdict(Counter);expected=defaultdict(Counter);original_ends=defaultdict(int)
            for e in originals:
                for number in memberships.get(e.section_id,[]):
                    original_ends[number]=max(original_ends[number],e.slot.period)
                    if e.room_id not in closed and (e.teacher_id not in absent or (e.co_teacher_id and e.co_teacher_id not in absent)):
                        expected[number][e.assignment_id]+=1
            periods=defaultdict(set)
            for e in entries:
                period=e['slot']['period']
                for number in memberships.get(e['section_id'],[]):
                    if period in periods[number]:errors.append(f'{base.id}: pupil {number} has simultaneous lessons at {period}')
                    periods[number].add(period);actual[number][e['assignment_id']]+=1
            for number in range(1,base.count+1):
                if expected[number] != actual[number]:errors.append(f'{base.id}: pupil {number} lost/gained a non-cancelled lesson')
                if not payload.get('allow_day_extension') and max(periods[number],default=0)>original_ends[number]:
                    errors.append(f'{base.id}: pupil {number} leaves after original end')
            warnings=Counter()
            for g in plan.get('supervision_gaps',[]):
                if g['section_id']==base.id:warnings[g['period'],g['kind']]+=g['student_count']
            end=max((p for row in periods.values() for p in row),default=0)
            required=Counter()
            for number in range(1,base.count+1):
                for period in range(1,end+1):
                    if period not in periods[number]:required[period,'gap_before_lesson' if any(p>period for p in periods[number]) else 'early_finish']+=1
            if warnings != required:errors.append(f'{base.id}: supervision/departure counts disagree with individual pupil timetables: {dict(warnings)} != {dict(required)}')
            bases[base.id]=dict(name=base.name, pupils={str(n):sorted(periods[n]) for n in range(1,base.count+1)},
                original_end={str(n):original_ends[n] for n in range(1,base.count+1)},
                supervision=[dict(period=p,kind=k,count=c) for (p,k),c in sorted(required.items())])
    return dict(errors=sorted(set(errors)),base_classes=bases,pupils_checked=sum(len(b['pupils']) for b in bases.values()))
