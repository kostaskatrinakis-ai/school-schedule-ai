"""Named pupil supervision periods; no invented membership or optimality claims."""
from collections import defaultdict


def supervision_report(data, pupil_rows, day, absent_sections=()):
    sections = {s.id: s for s in data.sections}
    selected = [r for r in pupil_rows if r['day'] == day and not r['uncertain']
                and r['section_id'] not in absent_sections and r['count'] > 0]
    by_base = defaultdict(list)
    for row in selected:
        by_base[row['section_id']].append(row)
    result = []
    for base, rows in by_base.items():
        if any(r.get('potential') for r in rows):
            from src.services.pupil_possible_paths import possible_supervision
            result.extend(possible_supervision(sections, base, rows))
            continue
        end = max((max(r['periods'], default=0) for r in rows), default=0)
        for period in range(1, end + 1):
            missing = [r for r in rows if period not in r['periods']]
            if not missing:
                continue
            # Combine only when the entire class is free; otherwise retain each
            # declared subgroup's exact name and pupil count.
            full = len(missing) == len(rows) and all(period <= max(r['periods'], default=0) for r in missing)
            display = [dict(name=sections[base].name, count=sum(r['count'] for r in missing), cohort_id=base)] if full else missing
            for row in display:
                name = row['name']
                label = name if full or name.startswith(sections[base].name) else f'{sections[base].name} · {name}'
                early_finish = not full and period > max(row["periods"], default=0)
                detail = "Νωρίτερη λήξη για την ομάδα· προγραμματίστε αποχώρηση ή επίβλεψη." if early_finish else "Κενό πριν από επόμενο μάθημα· χρειάζεται προγραμματισμός επίβλεψης."
                message = f"{label} · {period}η ώρα: χωρίς μάθημα ({row['count']} μαθητές). {detail}"
                result.append(dict(section_id=base, section_name=sections[base].name,
                    cohort_id=row['cohort_id'], group_name=name, period=period,
                    student_count=row['count'], whole_section=full, kind="early_finish" if early_finish else "gap_before_lesson", message=message))
    return result
