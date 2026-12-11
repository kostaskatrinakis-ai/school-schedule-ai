"""Reduce approval to exceptions used by a verified candidate; prove capacity failures.

This does not claim a globally minimal exception set. It retains a feasible
witness while removing permissions the witness does not need, then emits fresh
solver requests. No school names, teachers, groups or weekdays are hardcoded.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'runtime'))
from src.data_models import SchoolScheduleInput, EmergencyPlan
from src.services.emergency_occurrences import snapshot_occurrences, participants
from src.services.emergency_relaxation import approved_input, relaxation_proposal
from src.services.emergency_workflow import checked_plan
from src.solvers.emergency_day_model import build_day_model
from diagnose_emergency_rejections import matching_size

PREFERRED = ('within-seven', 'preferences-original', 'preferences-within-seven',
             'changed-availability-within-seven')


def reduced_request(data, row, response):
    plan = EmergencyPlan.model_validate(response['emergency_plan'])
    selected = set((plan.relaxation_approval or {}).get('selected_ids', []))
    original_count = len(selected)
    rejected_removals = []
    for candidate in sorted(selected):
        remaining = selected - {candidate}
        approval = dict(plan.relaxation_approval, selected_ids=sorted(remaining)) if remaining else None
        trial = plan.model_copy(update={'relaxation_approval': approval}, deep=True)
        try:
            checked_plan(data, trial)
        except ValueError as exc:
            rejected_removals.append(dict(id=candidate, reason=str(exc)))
        else:
            plan = trial
            selected = remaining
    checked_plan(data, plan)
    payload = dict(row['payload'])
    payload.pop('relaxation_approval', None)
    if selected:
        proposal = relaxation_proposal(data, payload)
        payload['relaxation_approval'] = dict(confirmed=True, selected_ids=sorted(selected),
            source_digest=proposal['source_digest'], request_digest=proposal['request_digest'])
    return dict(id=row['id'], payload=payload, originally_authorized=original_count,
        retained_exceptions=sorted(selected), removal_evidence=rejected_removals)


def capacity_proofs(data, payload):
    effective, approval = approved_input(data, payload)
    absent = payload.get('absent_teacher_ids', [])
    closed = payload.get('unavailable_room_ids', [])
    snapshot = snapshot_occurrences(effective, payload['day'], absent, closed,
        payload.get('absent_section_ids', []), payload.get('absent_teacher_periods', {}),
        payload.get('allow_day_extension', False))
    built = build_day_model(effective, snapshot, absent, closed, presence_data=data,
        priority_rule_ids=[i[5:] for i in approval.get('selected_ids', []) if i.startswith('rule:')],
        approved_exception_ids=approval.get('selected_ids', []))
    domains = defaultdict(list)
    lessons = defaultdict(list)
    proofs = []
    for index in range(built.fixed_count, len(built.entries)):
        options = built.options[index]
        entry = built.entries[index]
        if not options:
            proofs.append(dict(kind='no_permitted_hour', lesson=entry.model_dump(mode='json')))
            continue
        mandatory = set.intersection(*(participants(built.option_entries[index, pi]) for _, pi, _ in options))
        for teacher in mandatory:
            domain = {pi + 1 for _, pi, _ in options}
            domains[teacher].append(domain)
            lessons[teacher].append(dict(assignment_id=entry.assignment_id, section_id=entry.section_id,
                subject_id=entry.subject_id, original_period=entry.slot.period, permitted_hours=sorted(domain)))
    names = {t.id: t.name for t in data.teachers}
    for teacher, possible in domains.items():
        capacity = matching_size(possible)
        if capacity < len(possible):
            proofs.append(dict(kind='insufficient_distinct_teacher_hours', teacher_id=teacher,
                teacher_name=names[teacher], required_lessons=len(possible), maximum_assignable=capacity,
                permitted_hours=sorted(set.union(*possible)), lessons=lessons[teacher]))
    return proofs


def main():
    root = Path(sys.argv[1])
    data = SchoolScheduleInput.model_validate_json((root / PREFERRED[0] / 'school.json').read_bytes())
    results = {mode: {r['id']: r for r in json.loads((root / mode / 'summary.json').read_text())}
               for mode in PREFERRED}
    matrix, rejected = [], []
    for case in results[PREFERRED[0]]:
        mode = next((m for m in PREFERRED if results[m][case]['status'] == 'ok'), None)
        if mode:
            response = json.loads((root / mode / (case + '.json')).read_text())
            row = reduced_request(data, results[mode][case], response)
            row['source_mode'] = mode
            row['availability_counterfactual'] = mode == PREFERRED[-1]
            matrix.append(row)
        else:
            payload = results[PREFERRED[-1]][case]['payload']
            proofs = capacity_proofs(data, payload)
            assert proofs, 'No explanatory proof found: ' + case
            rejected.append(dict(id=case, payload=payload, proofs=proofs))
    (root / 'scoped-scenarios.json').write_text(json.dumps(matrix, ensure_ascii=False, indent=2))
    (root / 'remaining-capacity-proofs.json').write_text(json.dumps(rejected, ensure_ascii=False, indent=2))
    print(json.dumps(dict(selected=len(matrix), capacity_rejections=len(rejected),
        granted_before=sum(r['originally_authorized'] for r in matrix),
        granted_after=sum(len(r['retained_exceptions']) for r in matrix)), ensure_ascii=False))


if __name__ == '__main__':
    main()
