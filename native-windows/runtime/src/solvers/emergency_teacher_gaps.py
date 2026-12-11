"""Exact emergency teacher idle periods, including actual co-teachers."""
from types import SimpleNamespace


def teacher_gap_objectives(model, teachers, working, day_index, periods, transit_slots=()):
    counts = []
    for teacher in teachers:
        cells = [working[teacher.id, day_index, p] for p in range(periods)]
        # Span minus actual load equals all empty periods between lessons.
        # This is also exact for long gaps and needs only four variables per
        # teacher instead of separate before/after indicators at every hour.
        active = model.NewBoolVar(f'teacher_active_{teacher.id}')
        model.AddMaxEquality(active, cells or [0])
        first = model.NewIntVar(1, periods + 1, f'teacher_first_{teacher.id}')
        last = model.NewIntVar(0, periods, f'teacher_last_{teacher.id}')
        model.AddMinEquality(first, [p + 1 + periods * (1 - cell) for p, cell in enumerate(cells)] + [periods + 1])
        model.AddMaxEquality(last, [(p + 1) * cell for p, cell in enumerate(cells)] or [0])
        count = model.NewIntVar(0, max(0, periods - 2), f'teacher_gap_count_{teacher.id}')
        transit_gaps = [value for (tid,di,_),value in (transit_slots or {}).items() if tid==teacher.id and di==day_index]
        model.Add(count == last - first + 1 - sum(cells) + periods * (1 - active) - sum(transit_gaps))
        counts.append(count)
    maximum = model.NewIntVar(0, max(0, periods - 2), 'maximum_teacher_gap_count')
    model.AddMaxEquality(maximum, counts or [0])
    return SimpleNamespace(total=sum(counts), maximum=maximum)
