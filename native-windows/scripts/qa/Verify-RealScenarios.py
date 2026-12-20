"""Exercise actual Windows runtime against the isolated imported school profile."""
import hashlib, json, os, sys, time
from pathlib import Path
runtime, evidence = map(Path, sys.argv[1:])
os.chdir(runtime)
sys.path.insert(0, str(runtime))
os.environ['SCHOOL_SCHEDULE_DESKTOP_BRIDGE_DIR'] = str(runtime.parent)
from src.state_manager import StateManager
from src.services.emergency_workflow import generate_emergency, accept_emergency, checked_plan
from src.data_models import EmergencyPlan
from src.services.timetable_agent_control import assistant_local_payload

manager = StateManager()
original = manager.data.model_copy(deep=True)
weekly = original.base_schedule.model_dump(mode='json')
monday = {e.teacher_id for e in original.base_schedule.entries() if e.slot.day.value == 'Monday'}
requested = os.environ.get('SSA_QA_TEACHER_ID')
teacher = next((t for t in original.teachers if t.id in monday and (not requested or t.id == requested)), None)
if teacher is None:
    raise ValueError('The test needs a teacher scheduled on Monday in the isolated profile.')
section = next(s for s in original.sections if s.name == 'Α1' and not s.is_teaching_group)
combined = original.emergency_plans[0]
checked_plan(original, combined)
(evidence/'real-school-emergency-ui-plan.json').write_text(combined.model_dump_json(indent=2), encoding='utf-8')
results = {'weekly_entries': len(original.base_schedule.entries()), 'cases': []}
for label, teachers, sections in [('teacher_only', [teacher.id], []), ('section_only', [], [section.id])]:
    started = time.monotonic()
    response = generate_emergency({'day': 'Monday', 'absent_teacher_ids': teachers, 'absent_section_ids': sections, 'solver_workers': 1, 'time_budget_seconds': 60}, manager, save=False)
    if 'emergency_plan' not in response:
        results['cases'].append({'case': label, 'status': response.get('status'), 'errors': response.get('errors'), 'failed': True})
    else:
        plan = checked_plan(manager.data, EmergencyPlan.model_validate(response['emergency_plan']))
        accepted = accept_emergency({'emergency_plan': response['emergency_plan']}, manager)
        assert accepted['saved'], accepted.get('errors')
        assert manager.data.base_schedule.model_dump(mode='json') == weekly, 'Emergency altered weekly schedule'
        assert not any(e.teacher_id in teachers and e.slot.day.value == 'Monday' for e in plan.repaired_schedule.entries()), 'Absent teacher still teaches'
        results['cases'].append({'case': label, 'status': response['status'], 'solver_status': plan.solver_status, 'saved': accepted['saved'],
                                'teacher_absences': len(teachers), 'section_absences': len(sections), 'validation_errors': plan.validation.get('errors', []),
                                'metrics': plan.replanning_metrics.model_dump(mode='json') if plan.replanning_metrics else None, 'elapsed_seconds': round(time.monotonic()-started,2), 'weekly_unchanged': True})
    (evidence/'real-school-emergency-scenarios.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
    print(label, json.dumps(results['cases'][-1], ensure_ascii=False), flush=True)

before = manager.data.model_copy(deep=True)
prompt = f'Ο {teacher.name} δεν είναι διαθέσιμος τη Δευτέρα 1η και 2η ώρα'
try:
    preview = assistant_local_payload({'prompt': prompt, 'preview_actions': True}, state_manager=manager)
    pending = preview.get('pending_intent')
    assert pending, {'status': preview.get('status'), 'message': preview.get('message')}
    assert len(manager.data.constraints) == len(before.constraints), 'Preview wrote a rule'
    applied = assistant_local_payload({'confirm_intent': pending}, state_manager=manager)
    assert applied['saved'], applied.get('errors')
    added = [c for c in manager.data.constraints if c.id not in {x.id for x in before.constraints}]
    assert added and all(c.teacher_id == teacher.id for c in added)
    result = {'path': 'local deterministic parser and app-control engine (not authenticated Codex chat)', 'prompt': prompt,
              'preview_saved': preview.get('saved'), 'confirmed_saved': applied['saved'], 'new_constraints': [c.model_dump(mode='json') for c in added], 'restored_after_test': True}
    (evidence/'real-school-local-constraint.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Natural-language local constraint: preview, confirmation and persistence passed', flush=True)
finally:
    manager.save_data(before)
