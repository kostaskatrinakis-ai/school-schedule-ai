"""Run against the installed Windows engine, using only synthetic temporary data."""
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile

runtime = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(runtime))
from src.data_models import AssistantIntent, SchoolScheduleInput
from src.services.action_executor import execute_assistant_intent
from src.services.constraint_compliance import evaluate_constraint_compliance
from src.services.school_data_store import SchoolDataStore
from src.services.section_subject_sequence import sequence_matches, schedule_requirement_slots
from src.solvers.ortools_adapter import ORToolsSolverAdapter

fixture = Path(__file__).with_name('fixture.json')
school = SchoolScheduleInput.model_validate_json(fixture.read_text(encoding='utf-8'))
checks = []

def check(condition, name):
    if not condition:
        raise AssertionError(name)
    checks.append(name)

def save(data, action, rule):
    intent = AssistantIntent(actions=[dict(action_type=action, constraint=rule)])
    result, status = execute_assistant_intent(data, intent)
    check(not status.errors, f'{action}: {status.errors}')
    return result

rule = dict(id='QA_SEQUENCE', scope='section', constraint_type='section_subject_sequence',
            section_id='A', sequence_requirement_ids=['R1', 'R2'], day='Tuesday', period=1)
school = save(school, 'create_constraint', rule)
school = save(school, 'create_constraint', rule)
check(len(school.constraints) == 1, 'Repeated save keeps one rule')
for ids in (['R1', 'R2'], ['R1', 'R2', 'R3'], ['R3', 'R1']):
    school = save(school, 'update_constraint', dict(id='QA_SEQUENCE', sequence_requirement_ids=ids))
    solved = ORToolsSolverAdapter().solve(school, max_time_seconds=5)
    check(solved.feasible, 'Actual Windows OR-Tools produces a schedule')
    check(sequence_matches(school.constraints[0], schedule_requirement_slots(solved.schedule)) == [('Tuesday', 1)],
          'The complete ordered sequence starts Tuesday first period')
    check(evaluate_constraint_compliance(school, solved.schedule)[0].percentage == 100, 'Sequence compliance is 100 percent')
    with tempfile.TemporaryDirectory(prefix='SchoolSequence-') as scratch:
        store = SchoolDataStore(Path(scratch) / 'school_data.json')
        revision = store.write(school.model_dump(mode='json'), 'missing')
        loaded, loaded_revision = store.read()
        check(loaded_revision == revision, 'Storage revision retained')
        check(loaded['constraints'][0]['sequence_requirement_ids'] == ids, 'JSON ordered list retained')
        with closing(sqlite3.connect(store.database)) as connection:
            raw = json.loads(connection.execute('SELECT raw_json FROM constraints WHERE id=?', ('QA_SEQUENCE',)).fetchone()[0])
        check(raw['sequence_requirement_ids'] == ids, 'SQLite ordered list agrees')
check(school.constraints[0].id == 'QA_SEQUENCE', 'Editing preserves identity')
school = save(school, 'delete_constraint', dict(id='QA_SEQUENCE'))
check(not school.constraints, 'Delete removes the sequence')
print(json.dumps(dict(status='passed', checks=len(checks), details=checks), ensure_ascii=False, indent=2))
