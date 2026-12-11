"""Deterministic real-school coverage: every weekday and mixed disruptions."""
from collections import Counter
import os
import random


def scenarios(data):
    rows = []
    bases = [s.id for s in data.sections if not s.is_teaching_group]
    for index, day in enumerate(data.schedule_frame.days):
        entries = [e for e in data.base_schedule.entries() if e.slot.day == day]
        active = sorted({t for e in entries for t in [e.teacher_id, e.co_teacher_id] if t})
        random.Random(20261013+index).shuffle(active)
        primary = next(e for e in entries if e.co_teacher_id)
        room = Counter(e.room_id for e in entries if e.room_id).most_common(1)[0][0]
        section = bases[index % len(bases)]
        def add(label, **kwargs):
            rows.append(dict(id=f'{day.value}-{label}', payload=dict(day=day.value,
                solver_workers=1, time_budget_seconds=8, random_seed=23, **kwargs)))
        add('control')
        for n in [1, 2, 3, 4]: add(f'{n}-full-day', absent_teacher_ids=active[:n])
        add('primary-absent', absent_teacher_ids=[primary.teacher_id])
        add('support-absent', absent_teacher_ids=[primary.co_teacher_id])
        add('both-absent', absent_teacher_ids=[primary.teacher_id,primary.co_teacher_id])
        add('partial-early', absent_teacher_periods={active[0]: [1,2]})
        add('partial-late', absent_teacher_periods={active[1]: [6,7]})
        add('partial-middle', absent_teacher_periods={active[2]: [3,4]})
        add('three-partial', absent_teacher_periods={active[0]:[1,2],active[1]:[3,4],active[2]:[6,7]})
        add('section-absent', absent_section_ids=[section])
        add('two-sections-absent', absent_section_ids=[section,bases[(index+1)%len(bases)]])
        add('room-closed', unavailable_room_ids=[room])
        add('one-full-plus-partial', absent_teacher_ids=active[:1], absent_teacher_periods={active[1]:[1,2]})
        mix=dict(absent_teacher_ids=active[:3], absent_teacher_periods={active[3]:[1,2]}, absent_section_ids=[section], unavailable_room_ids=[room])
        add('three-full-mixed', **mix)
        add('three-full-mixed-extended', **mix, allow_day_extension=True)
        add('four-full-mixed', absent_teacher_ids=active[:4],absent_teacher_periods={active[4]:[3,4],active[5]:[6,7]},absent_section_ids=[section],unavailable_room_ids=[room])
        add('all-sections-absent', absent_section_ids=bases)
        add('all-teachers-absent', absent_teacher_ids=active)
        add('partial-primary-with-cover', absent_teacher_periods={primary.teacher_id:[primary.slot.period]})
    # Optionally reproduce reported cases for specific teachers. The names come from the
    # local environment (comma-separated name fragments), so no school data lives in the code:
    #   SCHOOL_QA_NAMED_TEACHERS="first,second,third,fourth"
    # The first name is tested alone, the rest as a group, then all of them together.
    named = [n.strip() for n in os.environ.get('SCHOOL_QA_NAMED_TEACHERS', '').split(',') if n.strip()]
    if named:
        def tid(name): return next(t.id for t in data.teachers if name in t.name)
        first = tid(named[0]); rest = [tid(n) for n in named[1:]]
        cases = [('named-first', dict(absent_teacher_ids=[first]))]
        if rest:
            cases += [('named-rest', dict(absent_teacher_ids=rest)), ('named-all', dict(absent_teacher_ids=rest+[first]))]
        for day in ['Monday','Tuesday','Wednesday','Thursday','Friday']:
            for label, extra in cases:
                rows.append(dict(id=f'{day}-{label}',payload=dict(day=day,solver_workers=1,time_budget_seconds=8,random_seed=23,**extra)))
    return rows
