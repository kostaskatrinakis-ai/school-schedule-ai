"""Compare actual timetables and every possible pupil path with a saved baseline."""
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'runtime'))
from ortools.sat.python import cp_model
from src.data_models import SchoolScheduleInput
from src.services.emergency_relaxation import approved_input
from src.services.emergency_occurrences import snapshot_occurrences
from src.solvers.emergency_day_model import build_day_model
from report_emergency_retries import operational


def read(path):
    return json.loads(path.read_text())


def teacher_rows(plan):
    work = defaultdict(set)
    for assignment in plan['repaired_schedule']['scheduled_assignments']:
        for e in assignment['entries']:
            for t in {e['teacher_id'], e.get('co_teacher_id')} - {None, ''}:
                work[t].add(e['slot']['period'])
    return {t: dict(periods=sorted(p), gaps=sorted(set(range(min(p), max(p) + 1)) - p)) for t, p in work.items()}


def model_for(data, payload):
    effective, approval = approved_input(data, payload)
    absent = payload.get('absent_teacher_ids', [])
    closed = payload.get('unavailable_room_ids', [])
    snapshot = snapshot_occurrences(effective, payload['day'], absent, closed,
        payload.get('absent_section_ids', []), payload.get('absent_teacher_periods', {}),
        payload.get('allow_day_extension', False))
    return build_day_model(effective, snapshot, absent, closed, presence_data=data,
        priority_rule_ids=[x[5:] for x in approval.get('selected_ids', []) if x.startswith('rule:')],
        approved_exception_ids=approval.get('selected_ids', []))


def prove_remaining(data, payload, old, maximum):
    proofs = []
    for keep_pupil_limit in (True, False):
        built = model_for(data, payload)
        built.model.Add(built.teacher_gap_maximum <= maximum - 1)
        if keep_pupil_limit:
            built.model.Add(built.pupil_gap_total <= old['validation']['pupil_gap_periods'])
        # Preserve the allowed exceptions and their previously achieved cost.
        previous = next((p['objective'] for p in old['validation']['optimization']['phases']
                         if p['name'] == 'minimize_approved_rule_exceptions'), None)
        if built.exception_cost is not None and previous is not None:
            built.model.Add(built.exception_cost <= previous)
        built.model.Minimize(built.pupil_gap_total)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        solver.parameters.max_time_in_seconds = 30
        status = solver.Solve(built.model)
        result = dict(maximum_teacher_gaps=maximum - 1, preserve_pupil_gaps=keep_pupil_limit,
            status=solver.StatusName(status), diagnostic_only=True)
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            result.update(pupil_gaps=round(solver.ObjectiveValue()), lower_bound=round(solver.BestObjectiveBound()))
        proofs.append(result)
    return proofs


def main():
    old_root, new_root = map(Path, sys.argv[1:3])
    data_raw = read(new_root / 'school.json')
    data = SchoolScheduleInput.model_validate(data_raw)
    names = {t.id: t.name for t in data.teachers}
    requests = {r['id']: r for r in read(new_root / 'scenarios.json')}
    reports = []
    for row in read(new_root / 'summary.json'):
        assert row['status'] == 'ok' and not row['audit']['errors'], row
        case = row['id']
        old = read(old_root / (case + '.json'))['emergency_plan']
        new = read(new_root / (case + '.json'))['emergency_plan']
        before, after = teacher_rows(old), teacher_rows(new)
        total = lambda rows: sum(len(t['gaps']) for t in rows.values())
        maximum = lambda rows: max((len(t['gaps']) for t in rows.values()), default=0)
        report = dict(id=case, solver_status=row['solver_status'],
            teacher_gaps_before=total(before), teacher_gaps_after=total(after),
            maximum_before=maximum(before), maximum_after=maximum(after),
            pupil_gaps_before=old['validation']['pupil_gap_periods'],
            pupil_gaps_after=new['validation']['pupil_gap_periods'],
            original_four_gap_teachers=[dict(id=t, name=names[t], before=before[t],
                after=after.get(t, dict(periods=[], gaps=[]))) for t in before if len(before[t]['gaps']) >= 4],
            pupil_paths_checked=0, pupils_worse=[], departures_later=[])
        assert total(after) < total(before) and maximum(after) <= maximum(before), report
        assert new['validation']['teacher_gap_periods'] == total(after)
        assert new['validation']['maximum_teacher_gap_periods'] == maximum(after)
        assert old.get('relaxation_approval') == new.get('relaxation_approval')
        for key in ('absent_teacher_ids', 'absent_teacher_periods', 'absent_section_ids', 'unavailable_room_ids'):
            assert old.get(key) == new.get(key), key
        a = read(old_root / (case + '-practical.json'))
        b = read(new_root / (case + '-practical.json'))
        assert not b['errors']
        for section, old_base in a['bases'].items():
            new_paths = {tuple(p['groups']): p for p in b['bases'][section]['paths']}
            for path in old_base['paths']:
                other = new_paths[tuple(path['groups'])]
                gap = lambda p: max(p['periods'], default=0) - len(p['periods'])
                if gap(other) > gap(path): report['pupils_worse'].append(dict(section=section, before=path, after=other))
                if max(other['periods'], default=0) > max(path['periods'], default=0): report['departures_later'].append(section)
                report['pupil_paths_checked'] += 1
        assert not report['pupils_worse'] and not report['departures_later'], report
        report['teacher_optimality'] = {k: v for k, v in new['validation']['optimization'].items()
                                       if 'teacher' in k}
        if maximum(after) == maximum(before):
            report['remaining_gap_proof'] = prove_remaining(data, row['payload'], old, maximum(before))
        operational(new_root, row, data_raw, requests[case])
        (new_root / (case + '-comparison.json')).write_text(json.dumps(report, ensure_ascii=False, indent=2))
        reports.append(report)
    (new_root / 'comparison-summary.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2))
    print(json.dumps(dict(programs=len(reports), before=sum(r['teacher_gaps_before'] for r in reports),
        after=sum(r['teacher_gaps_after'] for r in reports), reduced_maximum=sum(r['maximum_after'] < r['maximum_before'] for r in reports),
        pupil_paths_checked=sum(r['pupil_paths_checked'] for r in reports), worsened_pupils=0), ensure_ascii=False))


if __name__ == '__main__':
    main()
