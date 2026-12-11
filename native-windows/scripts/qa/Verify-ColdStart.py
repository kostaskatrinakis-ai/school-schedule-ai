"""Generate the imported real school without a timetable, archive or solver checkpoint."""
import json, os, sys, time
from pathlib import Path


def main():
    runtime, source, scratch, report = map(Path, sys.argv[1:])
    scratch.mkdir(parents=True, exist_ok=False)
    school = json.loads(source.read_text(encoding='utf-8-sig'))
    school['base_schedule'] = {'scheduled_assignments': []}
    school['emergency_plans'] = []
    school['solver_rules']['solver_workers'] = 4
    school['solver_rules']['solver_time_budget_seconds'] = 180
    (scratch / 'school_data.json').write_text(json.dumps(school, ensure_ascii=False), encoding='utf-8')
    os.chdir(scratch)
    sys.path.insert(0, str(runtime))
    from src.state_manager import StateManager
    from src.services.timetable_agent_control import generate_schedule_candidate, accept_schedule_candidate_payload
    started = time.monotonic()
    manager = StateManager()
    result = generate_schedule_candidate(state_manager=manager)
    result['qa_elapsed_seconds'] = round(time.monotonic() - started, 2)
    result['qa_cold_start'] = True
    if result.get('base_schedule'):
        accepted = accept_schedule_candidate_payload({'base_schedule': result['base_schedule'], 'candidate_data': result.get('candidate_data')}, state_manager=manager)
        result['qa_accepted'] = accepted.get('saved', False)
        result['qa_accept_errors'] = accepted.get('errors', [])
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k:result.get(k) for k in ['status', 'schedule_entry_count', 'schedule_generated', 'generation_mode', 'qa_accepted', 'qa_elapsed_seconds', 'errors']}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
