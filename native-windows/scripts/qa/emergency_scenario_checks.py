"""Independent occurrence/resource checks; no calls to the solver's snapshot builder."""
from collections import Counter, defaultdict
from io import BytesIO
from openpyxl import load_workbook
from src.data_models import EmergencyPlan
from src.services.emergency_workflow import checked_plan
from src.services.emergency_excel import export_emergency_plan


def identity(e):
    return (e.assignment_id, e.teacher_id, e.co_teacher_id, e.subject_id, e.section_id, e.room_id)


def audit(data, payload, raw):
    errors = []
    plan = EmergencyPlan.model_validate(raw)
    original = [e for e in data.base_schedule.entries() if e.slot.day.value == payload['day']]
    absent = set(payload.get('absent_teacher_ids', []))
    closed = set(payload.get('unavailable_room_ids', []))
    absent_sections = set(payload.get('absent_section_ids', []))
    partial = payload.get('absent_teacher_periods', {})
    sections = {s.id: s for s in data.sections}
    expected = []
    for e in original:
        section = sections[e.section_id]
        members = set(section.member_section_ids) if section.is_teaching_group else {section.id}
        if not members - absent_sections or e.room_id in closed:
            continue
        if e.teacher_id in absent:
            if not e.co_teacher_id or e.co_teacher_id in absent:
                continue
            e = e.model_copy(update={'teacher_id': e.co_teacher_id, 'co_teacher_id': None})
        elif e.co_teacher_id in absent:
            e = e.model_copy(update={'co_teacher_id': None})
        expected.append(e)
    entries = plan.repaired_schedule.entries()
    stable = lambda e: (e.assignment_id, e.subject_id, e.section_id, e.room_id)
    if Counter(map(stable, expected)) != Counter(map(stable, entries)):
        errors.append('Occurrence multiset differs: missing/extra lesson or unauthorized group/room change')
    matches = {}
    def authorized(original, actual):
        if stable(original) != stable(actual): return False
        primary, cover = original.teacher_id, original.co_teacher_id
        period = actual.slot.period
        if period in partial.get(primary, []):
            if not cover or period in partial.get(cover, []): return False
            primary, cover = cover, None
        elif period in partial.get(cover, []):
            cover = None
        return (primary, cover) == (actual.teacher_id, actual.co_teacher_id)
    def match(i, seen):
        for j, entry in enumerate(entries):
            if j in seen or not authorized(expected[i], entry): continue
            seen.add(j)
            if j not in matches or match(matches[j], seen):
                matches[j] = i
                return True
        return False
    if any(not match(i, set()) for i in range(len(expected))):
        errors.append('Unauthorized staffing at the actual lesson period')
    teacher_cells, room_cells, group_cells = Counter(), Counter(), Counter()
    for e in entries:
        period = e.slot.period
        if e.slot.day.value != payload['day']: errors.append('Wrong weekday')
        if not 1 <= period <= data.schedule_frame.periods_per_day: errors.append('Outside school hours')
        for tid in {e.teacher_id, e.co_teacher_id} - {None, ''}:
            if tid in absent: errors.append('Absent teacher teaches')
            if period in partial.get(tid, []): errors.append('Teacher teaches during partial absence')
            teacher_cells[tid, period] += 1
        if e.room_id in closed: errors.append('Closed room used')
        if e.room_id: room_cells[e.room_id, period] += 1
        group_cells[e.section_id, period] += 1
    for label, cells in [('teacher', teacher_cells), ('room', room_cells), ('group', group_cells)]:
        if any(v > 1 for v in cells.values()): errors.append('Simultaneous '+label+' collision')
    # Recompute all pupil partitions, horizons, weekly/registered rules and acceptance checks.
    try: checked_plan(data, plan)
    except Exception as exc: errors.append('Acceptance validation: '+str(exc))
    if plan.validation.get('errors'): errors.append('Returned audit contains errors')
    if plan.absent_teacher_ids != sorted(absent): errors.append('Absence request lost')
    if plan.absent_teacher_periods != partial: errors.append('Period absence request lost')
    if set(plan.absent_section_ids) != absent_sections: errors.append('Section absence request lost')
    if set(plan.unavailable_room_ids) != closed: errors.append('Room closure request lost')
    # Exercise every successful plan's export through the production path.
    try:
        workbook = load_workbook(BytesIO(export_emergency_plan(data, plan)), read_only=True)
        if 'Αλλαγές και κάλυψη' not in workbook.sheetnames: errors.append('Missing export change ledger')
        for sheet in workbook:
            for row in sheet.iter_rows():
                if any(c.data_type == 'e' for c in row): errors.append('Excel error cell')
        workbook.close()
    except Exception as exc: errors.append('Excel export: '+str(exc))
    return dict(errors=sorted(set(errors)), lessons=len(entries),
        cancelled=sum(c['kind']=='cancelled' for c in plan.changes),
        replacements=sum(c['kind']=='primary_replaced' for c in plan.changes),
        pupil_gap_periods=plan.validation.get('pupil_gap_periods'),
        inherited_deviations=len(plan.validation.get('inherited_deviations', [])),
        pupil_gap_minimum_proven=plan.validation.get('optimization', {}).get('pupil_gap_minimum_proven'))
