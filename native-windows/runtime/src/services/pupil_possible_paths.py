"""Conservative pupil paths from aggregate partitions, without assigning pupils.

Every real pupil follows one of these paths. Requiring each path to satisfy a
rule is safe for every composition consistent with the declared group counts.
The paths are alternatives, not a roster; their upper counts must never be added
and presented as a measured number of pupils.
"""
from itertools import product
import hashlib


def possible_pupil_paths(partitions, base, partial_families):
    total = partitions.sections[base].count
    alternatives = []
    for family in sorted(partial_families):
        groups = partitions.families[base][family]
        options = [(gid, count) for gid, count in sorted(groups.items()) if count]
        remainder = total - sum(groups.values())
        if remainder:
            options.append((None, remainder))
        alternatives.append(options)
    size = 1
    for options in alternatives:
        size *= len(options)
    if size > 4096:
        raise ValueError('Οι διαφορετικοί χωρισμοί του ' + partitions.sections[base].name +
                         ' δημιουργούν υπερβολικά πολλούς συνδυασμούς για συντηρητικό έλεγχο.')
    rows = []
    families = sorted(partial_families)
    for combination in product(*alternatives):
        group_ids = [gid for gid, _ in combination if gid is not None]
        signature = repr(list(zip(families, [gid for gid, _ in combination])))
        key = hashlib.sha256(signature.encode()).hexdigest()[:20]
        labels = [partitions.sections[gid].name if gid else 'υπόλοιποι μαθητές' for gid, _ in combination]
        rows.append(dict(cohort_id=f'{base}:possible:{key}',
            name=partitions.sections[base].name + ' · πιθανός συνδυασμός: ' + ' / '.join(labels),
            count=min(count for _, count in combination), group_ids=group_ids,
            family_choices={family: [gid, count] for family, (gid, count) in zip(families, combination)},
            potential=True, count_is_upper_bound=True))
    return rows


def possible_supervision(sections, base, rows):
    """Report safe upper bounds, without double-counting possible intersections."""
    result = []
    end = max((max(r['periods'], default=0) for r in rows), default=0)
    total = sections[base].count
    for period in range(1, end + 1):
        for kind in ['gap_before_lesson', 'early_finish']:
            missing = [r for r in rows if period not in r['periods'] and
                (period > max(r['periods'], default=0)) == (kind == 'early_finish')]
            if not missing:
                continue
            full = len(missing) == len(rows)
            upper = total if full else min(total, sum(r['count'] for r in missing))
            # A declared marginal wholly outside this event reduces its upper
            # bound. Disjoint choices within one family can be added safely.
            outside = {}
            for row in rows:
                for family, (gid, count) in row['family_choices'].items():
                    key = (family, gid)
                    if key not in outside:
                        outside[key] = count if all(r not in missing for r in rows
                            if r['family_choices'][family][0] == gid) else 0
            upper = min(upper, total - max((sum(count for (f, _), count in outside.items() if f == family)
                        for family in row['family_choices']), default=0))
            amount = str(total) if full else 'έως ' + str(upper)
            detail = ('Νωρίτερη λήξη· προγραμματίστε αποχώρηση ή επίβλεψη.' if kind == 'early_finish' else
                      'Πιθανό κενό πριν από επόμενο μάθημα· προβλέψτε επίβλεψη.')
            message = f'{sections[base].name} · {period}η ώρα: χωρίς μάθημα ({amount} μαθητές). {detail}'
            result.append(dict(section_id=base, section_name=sections[base].name,
                cohort_id=f'{base}:possible:{period}:{kind}', group_name=sections[base].name,
                period=period, student_count=upper, student_count_is_upper_bound=not full,
                conservative=True, whole_section=full, kind=kind, message=message))
    return result
