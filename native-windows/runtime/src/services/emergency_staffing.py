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


def align_parallel_occurrences(snapshot, aligned):
    """Rematch repeats whose independent minimum split an original parallel lesson.

    A repeated assignment can have different parallel partners in each hour.
    Its independent match is still a lower bound on moves. Keep it wherever
    legal and search only sets of bundles linked by a repeated lesson. Each
    such set belongs to one parallel group on one day (at most seven hours).
    """
    result = list(aligned)
    keys = [lesson_identity(e) for e in snapshot.surviving]
    linked = defaultdict(set)
    for b, indices in enumerate(snapshot.bundles):
        for i in indices:
            linked[keys[i]].add(b)

    for b, indices in enumerate(snapshot.bundles):
        if len({result[i].slot.period for i in indices}) <= 1:
            continue
        # Include singletons left by cancellations and currently intact bundles
        # if they compete for the same candidate occurrence.
        component, pending = set(), {b}
        while pending:
            current = pending.pop()
            component.add(current)
            for i in snapshot.bundles[current]:
                pending.update(linked[keys[i]] - component)
        bundles = [snapshot.bundles[k] for k in sorted(component)]
        if not _match_parallel_hours(snapshot, bundles, keys, result):
            return None
    return result


def _match_parallel_hours(snapshot, bundles, keys, rows):
    """Choose one staffed hour per bundle and use each candidate row once."""
    candidates = defaultdict(dict)
    for indices in bundles:
        for i in indices:
            period = rows[i].slot.period
            if period in candidates[keys[i]]:
                return False  # The same section cannot take this lesson twice in one hour.
            candidates[keys[i]][period] = i

    choices = []
    for indices in bundles:
        common = set.intersection(*(set(candidates[keys[i]]) for i in indices))
        options = []
        for period in sorted(common):
            selected = tuple(candidates[keys[i]][period] for i in indices)
            if len(set(selected)) != len(indices):
                return False
            for i, j in zip(indices, selected, strict=True):
                staffed = staffed_entry(snapshot.surviving[i], period, snapshot.absent_teacher_periods or {})
                if staffed is None or (staffed.teacher_id, staffed.co_teacher_id) != (rows[j].teacher_id, rows[j].co_teacher_id):
                    break
            else:
                moves = sum(snapshot.surviving[i].slot.period != period for i in indices)
                options.append((moves, selected))
        if not options:
            return False
        choices.append((indices, sorted(options, key=lambda option: option[0])))
    choices.sort(key=lambda choice: len(choice[1]))
    best, minimum = None, len(rows) + 1

    def search(pos, used, picks, cost):
        nonlocal best, minimum
        if cost >= minimum:
            return
        if pos == len(choices):
            best, minimum = picks, cost
            return
        indices, options = choices[pos]
        for moves, selected in options:
            if used.isdisjoint(selected):
                search(pos + 1, used.union(selected), picks + list(zip(indices, selected, strict=True)), cost + moves)

    search(0, set(), [], 0)
    if best is None:
        return False
    # Read before replacing so swaps retain both actual entries.
    replacements = {i: rows[j] for i, j in best}
    for i, entry in replacements.items():
        rows[i] = entry
    return True


def excused_hourly_participants(snapshot, aligned):
    return set().union(*(participants(original) - participants(actual)
        for original, actual in zip(snapshot.surviving, aligned, strict=True))) if aligned else set()
