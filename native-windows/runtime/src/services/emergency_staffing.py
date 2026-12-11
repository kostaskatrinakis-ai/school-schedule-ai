"""Resolve actual staffing at the candidate hour, including hourly cover."""
from collections import defaultdict
from src.services.emergency_occurrences import participants


def staffed_entry(entry, period, partial):
    result = entry.model_copy(deep=True)
    result.slot.period = period
    if period in partial.get(entry.teacher_id, ()):
        if not entry.co_teacher_id or period in partial.get(entry.co_teacher_id, ()):
            return None
        result.teacher_id = entry.co_teacher_id
        result.co_teacher_id = None
    elif period in partial.get(entry.co_teacher_id, ()):
        result.co_teacher_id = None
    return result


def lesson_identity(entry):
    return entry.assignment_id, entry.subject_id, entry.section_id, entry.room_id


def align_staffed_occurrences(snapshot, actual):
    """Exact per-occurrence matching; never authorize arbitrary replacement staff.

    Repeated appearances may have different co-teachers. Find a complete match
    with minimum movements, rather than greedily consuming an ambiguous row.
    """
    expected, received = defaultdict(list), defaultdict(list)
    for i, entry in enumerate(snapshot.surviving): expected[lesson_identity(entry)].append(i)
    for entry in actual: received[lesson_identity(entry)].append(entry)
    if {k: len(v) for k, v in expected.items()} != {k: len(v) for k, v in received.items()}:
        return None
    aligned = [None] * len(snapshot.surviving)
    for key, indices in expected.items():
        rows = received[key]
        options = {}
        for i in indices:
            original = snapshot.surviving[i]
            options[i] = []
            for j, entry in enumerate(rows):
                allowed = staffed_entry(original, entry.slot.period, snapshot.absent_teacher_periods or {})
                if allowed is not None and (allowed.teacher_id, allowed.co_teacher_id) == (entry.teacher_id, entry.co_teacher_id):
                    options[i].append(j)
        order = sorted(indices, key=lambda i: len(options[i]))
        best, best_cost = None, len(indices)+1
        def search(pos, used, chosen, cost):
            nonlocal best, best_cost
            if cost >= best_cost: return
            if pos == len(order):
                best, best_cost = dict(chosen), cost
                return
            i = order[pos]
            for j in sorted(options[i], key=lambda j: (rows[j].slot.period != snapshot.surviving[i].slot.period, rows[j].slot.period)):
                if j in used: continue
                chosen[i] = j
                search(pos+1, used | {j}, chosen, cost + (rows[j].slot.period != snapshot.surviving[i].slot.period))
        search(0, set(), {}, 0)
        if best is None: return None
        for i, j in best.items(): aligned[i] = rows[j]
    return aligned


def excused_hourly_participants(snapshot, aligned):
    return set().union(*(participants(original) - participants(actual)
        for original, actual in zip(snapshot.surviving, aligned, strict=True))) if aligned else set()
