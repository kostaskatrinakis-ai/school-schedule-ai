"""Project adjacency onto surviving original occurrences; never edit saved rules."""
from collections import defaultdict
from src.services.editable_schedule_rules import target_days


def _maximum_surviving_original_matching(options, *, require_full=True):
    """Maximum original matching with maximum surviving pairs (min-cost flow).

    Distinct anchor appearances are part of the saved rule. A cancelled anchor
    cannot be demanded twice just because its requirement survives on another
    day. Polynomial matching also avoids guessing which ambiguous original
    pairing should be lost: preserve as many actual original pairs as possible.
    """
    anchors = sorted({anchor for row in options for anchor in row})
    if require_full and len(anchors) < len(options):
        return None
    count = 2 + len(options) + len(anchors)
    source, sink = count-2, count-1
    graph = [[] for _ in range(count)]
    def edge(left, right, cost):
        forward = [right, len(graph[right]), 1, cost]
        reverse = [left, len(graph[left]), 0, -cost]
        graph[left].append(forward); graph[right].append(reverse)
        return forward
    choices = {}
    for index, row in enumerate(options):
        edge(source, index, 0)
        for anchor, pair in row.items():
            choices[index, anchor] = edge(index, len(options)+anchors.index(anchor), -int(pair['survives']))
    for index in range(len(anchors)):
        edge(len(options)+index, sink, 0)
    for _ in options:
        distances = [float('inf')]*count; distances[source] = 0
        previous = [None]*count
        for _ in range(count-1):
            changed = False
            for left in range(count):
                for index, item in enumerate(graph[left]):
                    right, _, capacity, cost = item
                    if capacity and distances[left]+cost < distances[right]:
                        distances[right] = distances[left]+cost
                        previous[right] = left, index; changed = True
            if not changed: break
        if previous[sink] is None:
            if require_full: return None
            break
        right = sink
        while right != source:
            left, index = previous[right]; item = graph[left][index]
            item[2] -= 1; graph[right][item[1]][2] += 1; right = left
    return {index: options[index][anchor] for (index, anchor), item in choices.items() if item[2] == 0}


def project_emergency_adjacency_rules(data, snapshot):
    """Preserve surviving original matches; suspend references to cancelled pairs.

    Hard rules preserve every surviving link in a maximum original matching.
    Its unmatched links are proven inherited deviations, reported separately
    from actual cancelled pairs. Malformed references stay strict. Soft rules
    keep their existing preference semantics. Both model and validator derive
    the same obligations from authoritative originals, never candidate slots.
    """
    if not any(rule.is_enabled and rule.constraint_type.value == 'lesson_adjacency'
               for rule in getattr(data, 'constraints', [])):
        return data, []
    originals, present = defaultdict(set), defaultdict(set)
    for entry in snapshot.fixed + snapshot.originals:
        originals[entry.assignment_id].add((entry.slot.day.value, entry.slot.period))
    for entry in snapshot.fixed + snapshot.surviving:
        present[entry.assignment_id].add((entry.slot.day.value, entry.slot.period))
    cancelled = [row for row in snapshot.changes if row['kind'] == 'cancelled']
    requirements = {r.id: r for r in data.teaching_requirements}
    names = {item.id: item.name for rows in [data.sections, data.subjects, data.teachers] for item in rows}
    def label(requirement_id):
        req = requirements[requirement_id]
        return ' · '.join(names.get(key, key) for key in [req.section_id, req.subject_id, req.teacher_id])
    projected_rules, adjustments = [], []
    for rule in data.constraints:
        if not rule.is_enabled or rule.constraint_type.value != 'lesson_adjacency':
            projected_rules.append(rule); continue
        eligible = set(target_days(data, rule))
        anchor_id = rule.anchor_requirement_id
        options = []
        for link in rule.adjacency_links:
            row = {}
            offsets = [1] if link.order == 'before' else [-1] if link.order == 'after' else [-1, 1]
            for anchor in sorted(originals[anchor_id]):
                day, period = anchor
                if day not in eligible: continue
                for offset in offsets:
                    target = day, period+offset
                    if target not in originals[link.requirement_id]: continue
                    survives = anchor in present[anchor_id] and target in present[link.requirement_id]
                    pair = dict(anchor=anchor, target=target, survives=survives)
                    if anchor not in row or survives: row[anchor] = pair
            options.append(row)
        matches = _maximum_surviving_original_matching(options)
        if matches is None:
            references = [anchor_id, *(link.requirement_id for link in rule.adjacency_links)]
            if not rule.is_hard or any(rid not in requirements for rid in references):
                projected_rules.append(rule); continue
            matches = _maximum_surviving_original_matching(options, require_full=False)
        kept = []
        for index, link in enumerate(rule.adjacency_links):
            if index not in matches:
                adjustments.append(dict(rule_id=rule.id, anchor_requirement_id=anchor_id,
                    target_requirement_id=link.requirement_id, link_index=index, order=link.order,
                    original_required_matches=len(rule.adjacency_links), original_achieved_matches=len(matches),
                    original_anchor_occurrences=[dict(day=d, period=p) for d, p in sorted(originals[anchor_id]) if d in eligible],
                    original_target_occurrences=[dict(day=d, period=p) for d, p in sorted(originals[link.requirement_id]) if d in eligible],
                    retained_original_pairs=[dict(link_index=i, target_requirement_id=rule.adjacency_links[i].requirement_id,
                        original_anchor=dict(day=pair['anchor'][0], period=pair['anchor'][1]),
                        original_target=dict(day=pair['target'][0], period=pair['target'][1]), survives=pair['survives'])
                        for i, pair in sorted(matches.items())],
                    reason='preexisting_adjacency',
                    message=f"Προϋπάρχουσα απόκλιση γειτνίασης: {label(anchor_id)} ↔ {label(link.requirement_id)}. "
                        f"Η αρχική εβδομάδα καλύπτει {len(matches)}/{len(rule.adjacency_links)} διαφορετικές συνδέσεις. "
                        "Το έκτακτο διατηρεί τις αποδεδειγμένες συνδέσεις που επιβιώνουν· δεν επινοεί ελλείπον μάθημα. "
                        "Ο κανόνας της κανονικής εβδομάδας παραμένει αυστηρός."))
                continue
            pair = matches[index]
            if pair['survives']:
                kept.append(link); continue
            lost = [row for row in cancelled if any(
                row['assignment_id'] == requirement_id and snapshot.day == slot[0] and row['original_period'] == slot[1]
                for requirement_id, slot in [(anchor_id, pair['anchor']), (link.requirement_id, pair['target'])])]
            if not lost:
                kept.append(link); continue
            labels = ' / '.join(dict.fromkeys(row['label'] for row in lost))
            adjustments.append(dict(rule_id=rule.id, anchor_requirement_id=anchor_id,
                target_requirement_id=link.requirement_id, link_index=index, order=link.order,
                original_anchor=dict(day=pair['anchor'][0], period=pair['anchor'][1]),
                original_target=dict(day=pair['target'][0], period=pair['target'][1]),
                cancelled_endpoint_occurrences=[dict(occurrence_id=row['occurrence_id'],
                    assignment_id=row['assignment_id'], original_period=row['original_period'],
                    reason=row['reason']) for row in lost], reason='cancelled_endpoint',
                message=f"Στο έκτακτο δεν εφαρμόζεται η συγκεκριμένη σύνδεση γειτνίασης: ακυρώθηκε το μάθημα {labels}. Οι συνδέσεις με δύο διαθέσιμα μαθήματα διατηρούνται."))
        if kept: projected_rules.append(rule.model_copy(update={'adjacency_links': kept}))
    if not adjustments: return data, []
    projected = data.model_copy(deep=True)
    projected.constraints = projected_rules
    return projected, adjustments
