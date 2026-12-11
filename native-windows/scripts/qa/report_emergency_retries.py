"""Readable operational evidence for every retry and selected timetable."""
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

MODES = ('within-seven', 'preferences-original', 'preferences-within-seven',
         'changed-availability-within-seven', 'selected-scoped')
DAYS = dict(Monday='Δευτέρα', Tuesday='Τρίτη', Wednesday='Τετάρτη', Thursday='Πέμπτη', Friday='Παρασκευή')


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2))


def entries(schedule):
    return [e for a in schedule['scheduled_assignments'] for e in a['entries']]


def operational(folder, row, data, request):
    plan = read(folder / (row['id'] + '.json'))['emergency_plan']
    practical = read(folder / (row['id'] + '-practical.json'))
    names = {x['id']: x['name'] for kind in ('teachers', 'subjects', 'sections', 'rooms') for x in data[kind]}
    schedules = defaultdict(dict)
    for entry in entries(plan['repaired_schedule']):
        for teacher in {entry.get('teacher_id'), entry.get('co_teacher_id')} - {None, ''}:
            period = entry['slot']['period']
            assert period not in schedules[teacher], 'Teacher double booking'
            schedules[teacher][period] = dict(section=names[entry['section_id']], subject=names[entry['subject_id']],
                room=names.get(entry.get('room_id'), ''), role='κύριος' if teacher == entry['teacher_id'] else 'επίκουρος')
    teacher_rows = []
    for teacher, cells in sorted(schedules.items(), key=lambda item: names[item[0]]):
        periods = sorted(cells)
        assert teacher not in plan['absent_teacher_ids']
        assert not set(periods) & set(plan.get('absent_teacher_periods', {}).get(teacher, []))
        teacher_rows.append(dict(id=teacher, name=names[teacher], cells=cells, teaching_periods=len(periods),
            waiting_periods=[p for p in range(min(periods), max(periods) + 1) if p not in cells]))
    late_moves = [c for c in plan['changes'] if c['kind'] == 'moved' and c['original_period'] in (6, 7)
        and c.get('new_period') in (1, 2) and set(plan.get('absent_teacher_periods', {}).get(c['teacher_id'], [])) & {6, 7}]
    late_paths = [dict(section=base['name'], **path) for base in practical['bases'].values()
                  for path in base['paths'] if max(path['periods'], default=0) > path['original_end']]
    result = dict(id=row['id'], source_mode=request['source_mode'],
        availability_counterfactual=request['availability_counterfactual'],
        selected_exceptions=plan.get('relaxation_approval') or {},
        actual_exceptions=plan['validation'].get('exception_messages', []),
        teachers=teacher_rows, supervision=plan['supervision_gaps'],
        pupils=practical['bases'], later_departure_paths=late_paths, early_replacements=late_moves,
        cancelled_lessons=[c for c in plan['changes'] if c['kind'] == 'cancelled'])
    write(folder / (row['id'] + '-operational.json'), result)
    lines = [row['id'] + ' — ' + DAYS[plan['day']], '',
        'Υπόθεση αλλαγμένης πάγιας διαθεσιμότητας: ' + ('ΝΑΙ — απαιτεί πραγματική επιβεβαίωση.' if request['availability_counterfactual'] else 'όχι.'),
        'Εξαιρέσεις: ' + (' | '.join(result['actual_exceptions']) or 'καμία'),
        'Ολοήμερες απουσίες: ' + (', '.join(names[t] for t in plan['absent_teacher_ids']) or 'καμία'),
        'Ωριαίες απουσίες: ' + ('; '.join(names[t] + ': ' + ', '.join(map(str, hours)) for t, hours in plan.get('absent_teacher_periods', {}).items()) or 'καμία'),
        'Απόντα τμήματα: ' + (', '.join(names[s] for s in plan.get('absent_section_ids', [])) or 'κανένα'),
        'Κλειστές αίθουσες: ' + (', '.join(names[s] for s in plan['unavailable_room_ids']) or 'καμία'),
        'Ακυρώσεις: ' + str(len(result['cancelled_lessons'])),
        'Πιθανές μαθητικές διαδρομές με μεταγενέστερη λήξη, πάντοτε έως την 7η: ' + str(len(late_paths)),
        '', 'ΠΡΑΚΤΙΚΕΣ ΠΑΡΑΤΗΡΗΣΕΙΣ']
    lines += [g['message'] for g in plan['supervision_gaps']] or ['Δεν προκύπτει αναμονή μαθητών ή διαφορετική ώρα λήξης ομάδων.']
    lines += ['', 'Τα κενά πριν από μάθημα απαιτούν οργάνωση επιτήρησης. Δεν έχει ανατεθεί αυτόματα επιτηρητής.',
              'Οι νωρίτερες αποχωρήσεις χρειάζονται συνεννόηση αν οι μαθητές πρέπει να περιμένουν μεταφορά.',
              '', 'ΑΝΑ ΕΚΠΑΙΔΕΥΤΙΚΟ — ΠΡΑΓΜΑΤΙΚΕΣ ΑΝΑΘΕΣΕΙΣ']
    for teacher in teacher_rows:
        lines.append(teacher['name'] + ' | ' + ' | '.join(f"{p}η: {c['section']} / {c['subject']} / {c['room']} ({c['role']})" for p, c in sorted(teacher['cells'].items())))
        if teacher['waiting_periods']: lines.append('  Ενδιάμεσες ώρες χωρίς διδασκαλία: ' + ', '.join(map(str, teacher['waiting_periods'])))
    lines += ['', 'ΑΝΑ ΤΜΗΜΑ ΚΑΙ ΠΙΘΑΝΟ ΣΥΝΔΥΑΣΜΟ ΟΜΑΔΩΝ',
              'Οι διαδρομές είναι όλοι οι δυνατοί συνδυασμοί των δηλωμένων ομάδων, όχι κατάλογος συγκεκριμένων μαθητών.']
    for base in practical['bases'].values():
        for path in base['paths']:
            groups = ', '.join(names[g] for g in path['groups']) or 'ολόκληρο τμήμα'
            lines.append(f"{base['name']} — {groups}: ώρες {', '.join(map(str, path['periods']))}; αρχική λήξη {path['original_end']}η")
    lines += ['', 'ΑΚΥΡΩΜΕΝΑ ΜΑΘΗΜΑΤΑ'] + [c['label'] + ': ' + c['reason'] for c in result['cancelled_lessons']]
    (folder / (row['id'] + '-πρακτικός-έλεγχος.txt')).write_text('\n'.join(lines) + '\n')
    return result


def main():
    root = Path(sys.argv[1])
    manifest = dict(platforms={}, parity={}, live_data_unchanged=False)
    for platform in ('macos', 'windows'):
        platform_root = root / platform
        total = Counter(); modes = {}; operational_rows = []
        for mode in MODES:
            folder = platform_root / mode
            rows = read(folder / 'summary.json')
            success = [r for r in rows if r['status'] == 'ok']
            practical = read(folder / 'practical-summary.json')
            native = read(folder / 'native-projection.json')
            assert len(success) == len(practical) == native['checked'] and not native['errors']
            assert not any(r.get('audit', {}).get('errors') for r in rows)
            assert not any(r['errors'] for r in practical)
            assert all(r['solver_status'] in ('OPTIMAL', 'INFEASIBLE') for r in rows)
            modes[mode] = dict(attempts=len(rows), solved=len(success), infeasible=len(rows)-len(success),
                possible_paths=sum(r['possible_paths'] for r in practical), native_checked=native['checked'])
            total.update(modes[mode])
            if mode != 'selected-scoped': continue
            data = read(folder / 'school.json')
            requests = {r['id']: r for r in read(folder / 'scenarios.json')}
            for row in success:
                operational_rows.append(operational(folder, row, data, requests[row['id']]))
        statistics = dict(with_waiting=sum(any(g['kind'] == 'gap_before_lesson' for g in r['supervision']) for r in operational_rows),
            with_early_finish=sum(any(g['kind'] == 'early_finish' for g in r['supervision']) for r in operational_rows),
            with_early_replacement=sum(bool(r['early_replacements']) for r in operational_rows),
            with_later_departure=sum(bool(r['later_departure_paths']) for r in operational_rows),
            with_four_teacher_free_periods=sum(any(len(t['waiting_periods']) >= 4 for t in r['teachers']) for r in operational_rows),
            maximum_teacher_internal_free_periods=max((len(t['waiting_periods']) for r in operational_rows for t in r['teachers']), default=0),
            rules_per_plan=dict(Counter(len(r['selected_exceptions'].get('selected_ids', [])) for r in operational_rows)))
        write(platform_root / 'operational-summary.json', operational_rows)
        manifest['platforms'][platform] = dict(modes=modes, total=dict(total), selected=statistics)
    for mode in MODES:
        mac = root / 'macos' / mode; win = root / 'windows' / mode
        a = read(mac / 'summary.json'); b = {r['id']: r for r in read(win / 'summary.json')}
        equivalent = []
        for row in a:
            assert row['solver_status'] == b[row['id']]['solver_status']
            if row['status'] != 'ok': continue
            p = read(mac / (row['id'] + '.json'))['emergency_plan']
            q = read(win / (row['id'] + '.json'))['emergency_plan']
            if p['repaired_schedule'] != q['repaired_schedule']:
                objectives = lambda x: [(r['name'], r.get('objective')) for r in x['validation']['optimization']['phases']]
                assert objectives(p) == objectives(q), 'Different optimization results'
                equivalent.append(row['id'])
        manifest['parity'][mode] = dict(identical_statuses=True, alternative_equal_optima=equivalent)
    baseline = read(root / 'live-data-before.json')
    after = {path: hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in baseline}
    assert baseline == after, 'Live school data changed'
    write(root / 'live-data-after.json', after)
    manifest['live_data_unchanged'] = True
    write(root / 'verification-overview.json', manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
