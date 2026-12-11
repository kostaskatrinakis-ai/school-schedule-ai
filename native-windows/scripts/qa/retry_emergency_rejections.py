"""Audit generic, explicitly authorized retries without altering a school.

Usage: script SCHOOL_JSON STRICT_SUMMARY OUTPUT_DIRECTORY
The final mode is a counterfactual: permanent availability must actually change
before that result may be used. Emergency absences and group rules stay hard.
"""
import hashlib
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'runtime'))
from src.data_models import SchoolScheduleInput
from src.services.emergency_group_rules import is_protected_group_rule
from src.services.emergency_relaxation import approved_input, relaxation_proposal
from run_emergency_scenario_audit import audit_one

MODES = ('within-seven', 'preferences-original', 'preferences-within-seven',
         'changed-availability-within-seven')


def requests(data, rejected, mode):
    protected = {r.id: r.model_dump(mode='json') for r in data.constraints
                 if is_protected_group_rule(data, r)}
    rows = []
    for original in rejected:
        payload = dict(original['payload'])
        payload.pop('relaxation_approval', None)
        payload['allow_day_extension'] = mode != 'preferences-original'
        catalog = []
        if mode != 'within-seven':
            proposal = relaxation_proposal(data, payload)
            if proposal:
                catalog = [c for c in proposal['choices'] if c['kind'] != 'availability'
                           or mode == 'changed-availability-within-seven']
                if catalog:
                    payload['relaxation_approval'] = dict(confirmed=True,
                        source_digest=proposal['source_digest'],
                        request_digest=proposal['request_digest'],
                        selected_ids=sorted(c['id'] for c in catalog))
        effective, _ = approved_input(data, payload)
        assert protected == {r.id: r.model_dump(mode='json') for r in effective.constraints
                             if r.id in protected}, 'A protected group rule changed'
        assert effective.sections == data.sections, 'Group composition changed'
        assert effective.schedule_frame == data.schedule_frame, 'School hours changed'
        rows.append(dict(id=original['id'], payload=payload, offered_exceptions=catalog,
            availability_counterfactual=mode == 'changed-availability-within-seven'))
    return rows


def main():
    source, strict, root = map(Path, sys.argv[1:4])
    raw = source.read_bytes()
    data = SchoolScheduleInput.model_validate_json(raw)
    rejected = [r for r in json.loads(strict.read_text()) if r.get('solver_status') == 'INFEASIBLE']
    assert rejected and len({r['id'] for r in rejected}) == len(rejected)
    root.mkdir(parents=True, exist_ok=True)
    workers = int(os.environ.get('EMERGENCY_AUDIT_WORKERS', '2'))
    for mode in MODES:
        folder = root / mode
        folder.mkdir(parents=True, exist_ok=True)
        matrix = requests(data, rejected, mode)
        (folder / 'school.json').write_bytes(raw)
        (folder / 'scenarios.json').write_text(json.dumps(matrix, ensure_ascii=False, indent=2))
        (folder / 'scope.json').write_text(json.dumps(dict(mode=mode, read_only=True,
            source_sha256=hashlib.sha256(raw).hexdigest(), protected_group_rules=True,
            maximum_period=7, emergency_absences_immutable=True,
            protected_rule_ids=[r.id for r in data.constraints if is_protected_group_rule(data, r)]), indent=2))
        results = []
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for item in pool.map(audit_one, ((raw, row, folder) for row in matrix)):
                if item['status'] == 'ok':
                    response = json.loads((folder / (item['id'] + '.json')).read_text())
                    plan = response['emergency_plan']
                    periods = [e['slot']['period'] for row in plan['repaired_schedule']['scheduled_assignments']
                               for e in row['entries']]
                    # Native and independent practical audits also check every row.
                    assert all(1 <= period <= 7 for period in periods)
                results.append(item)
                (folder / 'summary.json').write_text(json.dumps(results, ensure_ascii=False, indent=2))
                print(json.dumps(dict(mode=mode, completed=len(results), id=item['id'],
                    solver=item.get('solver_status'), errors=item.get('audit', {}).get('errors', []))), flush=True)
        assert source.read_bytes() == raw, 'Source changed'
        assert not [r for r in results if r['status'] == 'EXCEPTION' or r.get('audit', {}).get('errors')]
        (folder / 'completed.json').write_text(json.dumps(dict(cases=len(results), source_unchanged=True)))


if __name__ == '__main__':
    main()
