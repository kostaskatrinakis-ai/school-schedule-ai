"""Read-only JSON/SQLite checks after actual UI saves to the isolated QA school."""
import json
import os
from pathlib import Path
import sqlite3
import sys

label, ordered_ids = sys.argv[1:3]
expected_original_id = sys.argv[3] if len(sys.argv) > 3 else ''
assert label.replace('-', '').isalnum()
qa_root = Path(os.environ['LOCALAPPDATA']) / 'SchoolScheduleAI-QA-Sequence-20261017' / 'runtime'
school_path = qa_root / 'school_data.json'
data = json.loads(school_path.read_text(encoding='utf-8-sig'))
assert data['school_name'] == 'My School'
assert {teacher['id'] for teacher in data['teachers']} == {'QA_T1', 'QA_T2', 'QA_T3'}
assert {assignment['id'] for assignment in data['teaching_requirements']} == {'R1', 'R2', 'R3'}
rules = data['constraints']
assert len(rules) == 1, f'Expected one saved sequence, got {len(rules)}'
rule = rules[0]
assert rule['scope'] == 'section' and rule['constraint_type'] == 'section_subject_sequence'
assert rule['section_id'] == 'A'
assert rule['sequence_requirement_ids'] == ordered_ids.split(',')
assert rule['day'] == 'Tuesday' and rule['period'] == 1
assert rule['is_hard'] is True and rule['is_enabled'] is True
if expected_original_id:
    assert rule['id'] == expected_original_id, 'Editing changed the saved rule ID'
with sqlite3.connect((qa_root / 'app_data.sqlite3').as_uri() + '?mode=ro', uri=True) as connection:
    stored = connection.execute('SELECT raw_json FROM constraints').fetchall()
    document = json.loads(connection.execute("SELECT value_json FROM app_documents WHERE key='school_data'").fetchone()[0])
assert len(stored) == 1, 'SQLite contains duplicate constraints'
assert json.loads(stored[0][0]) == rule, 'SQLite sequence differs from JSON'
assert document == data, 'SQLite full-school document differs from JSON'
evidence = Path(__file__).with_name('evidence')
(evidence / (label + '-data.json')).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
result = dict(status='passed', stage=label, rule_id=rule['id'], sequence=rule['sequence_requirement_ids'],
              day=rule['day'], first_period=rule['period'], json_constraints=len(rules), sqlite_constraints=len(stored),
              json_sqlite_agree=True, identity_preserved=bool(expected_original_id))
(evidence / (label + '-storage.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(result, ensure_ascii=False))
