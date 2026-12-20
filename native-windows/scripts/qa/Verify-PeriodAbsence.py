"""Isolated real-school regressions, including lossless partial absences and cold weekly generation."""
import json
import os
from pathlib import Path
import sys
import time

runtime, source, scratch, evidence = map(Path, sys.argv[1:])
scratch.mkdir(parents=True, exist_ok=False)
evidence.mkdir(parents=True, exist_ok=True)
os.chdir(scratch)
sys.path.insert(0, str(runtime))
from src.data_models import SchoolScheduleInput
from src.services.emergency_workflow import generate_emergency, checked_plan
from src.services.emergency_request import prepare_emergency_request
from src.data_models import EmergencyPlan
from src.services.schedule_quality import hard_schedule_errors
from types import SimpleNamespace

data = SchoolScheduleInput.model_validate_json(source.read_text(encoding='utf-8-sig'))
original = data.model_dump(mode='json')
manager = SimpleNamespace(data=data)
# This regression expects a particular three-teacher absence with a supervision gap.
# Supply those IDs locally for the selected fixture. Never commit school identifiers.
absent_ids = [x.strip() for x in os.environ.get('SSA_QA_ABSENT_TEACHER_IDS', '').split(',') if x.strip()]
if len(absent_ids) != 3 or len(set(absent_ids)) != 3 or not set(absent_ids) <= {t.id for t in data.teachers}:
    raise ValueError('Set SSA_QA_ABSENT_TEACHER_IDS to three distinct teacher IDs from the test profile.')
requested = os.environ.get('SSA_QA_TEACHER_ID')
for teacher in data.teachers:
    if not teacher.name.strip() or (requested and teacher.id != requested):
        continue
    prepared = prepare_emergency_request(data, {'text': f'αυριο θα λειπει ο {teacher.name.split()[0]} τις 2 πρωτες ωρες βγαλε ενα εκτακτο προγραμμα'})
    if prepared.get('status') == 'ok' and prepared['interpretation']['teacher_id'] == teacher.id:
        break
else:
    raise ValueError('No unambiguous teacher found in the test profile for tomorrow.')
(evidence/'real-request.json').write_text(json.dumps(prepared, ensure_ascii=False, indent=2), encoding='utf-8')
assert prepared['status'] == 'ok', prepared
payload = prepared['payload'] | dict(time_budget_seconds=90, solver_workers=1)
partial = generate_emergency(payload, manager)
(evidence/'real-partial.json').write_text(json.dumps(partial, ensure_ascii=False, indent=2), encoding='utf-8')
assert partial['status'] == 'ok', partial.get('errors')
plan = checked_plan(data, EmergencyPlan.model_validate(partial['emergency_plan']))
expected = [e for e in data.base_schedule.entries() if e.slot.day.value == payload['day']]
assert len(plan.repaired_schedule.entries()) == len(expected)
for entry in plan.repaired_schedule.entries():
    for teacher in (entry.teacher_id, entry.co_teacher_id):
        assert entry.slot.period not in payload['absent_teacher_periods'].get(teacher, [])
assert data.model_dump(mode='json') == original

full = generate_emergency(dict(day='Monday', absent_teacher_ids=absent_ids,
    solver_workers=1, time_budget_seconds=90), manager)
(evidence/'real-full-day.json').write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding='utf-8')
assert full['status'] == 'ok', full.get('errors')
assert any(g['section_name'] == 'Α2' for g in full['emergency_plan']['supervision_gaps']), full['emergency_plan']['supervision_gaps']
assert data.model_dump(mode='json') == original

# Generate a regular timetable independently, from actual requirements and rules.
raw = json.loads(source.read_text(encoding='utf-8-sig'))
raw['base_schedule'] = {'scheduled_assignments': []}
raw['emergency_plans'] = []
raw['solver_rules']['solver_workers'] = 1
raw['solver_rules']['solver_time_budget_seconds'] = 180
Path('school_data.json').write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
from src.state_manager import StateManager
from src.services.timetable_agent_control import generate_schedule_candidate, accept_schedule_candidate_payload
regular_manager = StateManager()
started = time.monotonic()
regular = generate_schedule_candidate(state_manager=regular_manager)
regular['qa_elapsed_seconds'] = round(time.monotonic() - started, 2)
(evidence/'regular-candidate.json').write_text(json.dumps(regular, ensure_ascii=False, indent=2), encoding='utf-8')
assert regular.get('base_schedule'), regular.get('errors')
accepted = accept_schedule_candidate_payload({'base_schedule': regular['base_schedule'], 'candidate_data': regular.get('candidate_data')}, state_manager=regular_manager)
assert accepted.get('saved'), accepted.get('errors')
final = regular_manager.load_data()
entries = final.base_schedule.entries()
expected_hours = sum(r.hours_per_week for r in final.teaching_requirements)
assert len(entries) == expected_hours
assert not hard_schedule_errors(final, final.base_schedule)
Path(evidence/'regular-school.json').write_text(final.model_dump_json(indent=2), encoding='utf-8')
summary = dict(partial_day=payload['day'], partial_date=payload['target_date'], partial_entries=len(expected),
    partial_solver_status=plan.solver_status, full_day_status=full['solver_status'],
    supervision=full['emergency_plan']['supervision_gaps'], regular_entries=len(entries), expected_hours=expected_hours,
    regular_hard_errors=[], normal_user_data_unchanged=True)
(evidence/'real-regression-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(summary, ensure_ascii=False), flush=True)
