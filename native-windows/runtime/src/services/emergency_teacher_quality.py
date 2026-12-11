"""Recompute actual daily teacher idle periods independently of the solver."""
from collections import defaultdict


def teacher_gap_metrics(entries, day, data=None):
    work = defaultdict(set)
    for entry in entries:
        if entry.slot.day.value != day:
            continue
        for teacher in {entry.teacher_id, entry.co_teacher_id} - {None, ''}:
            work[teacher].add(entry.slot.period)
    from src.services.external_school_calendar import external_calendar, actual_transit_periods
    calendar = external_calendar(data) if data is not None else {}
    for (teacher, current_day), cell in calendar.items():
        if current_day == day:
            work[teacher].update(cell["teaching"])
    rows = [dict(teacher_id=teacher, teaching_periods=sorted(periods),
                 gap_periods=[p for p in range(min(periods), max(periods) + 1) if p not in periods and p not in (actual_transit_periods(data,calendar.get((teacher,day),{}),periods) if data is not None else set())])
            for teacher, periods in sorted(work.items()) if periods]
    return dict(teacher_gap_periods=sum(len(row['gap_periods']) for row in rows),
        maximum_teacher_gap_periods=max((len(row['gap_periods']) for row in rows), default=0),
        teacher_gap_details=rows)
