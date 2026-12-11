"""Remove only the isolated synthetic fixture after its app has closed."""
import json
import os
from pathlib import Path
import shutil

root = Path(os.environ['LOCALAPPDATA']) / 'SchoolScheduleAI-QA-Sequence-20261017'
assert root.name == 'SchoolScheduleAI-QA-Sequence-20261017'
data = json.loads((root / 'runtime' / 'school_data.json').read_text(encoding='utf-8-sig'))
assert data['school_name'] == 'My School'
assert sorted(item['id'] for item in data['teachers']) == ['QA_T1', 'QA_T2', 'QA_T3']
shutil.rmtree('\\\\?\\' + str(root))

# Exact scratch directory left by the first check's unclosed SQLite handle.
scratch = Path(os.environ['TEMP']) / 'SchoolSequence-c1he7rxy'
if scratch.exists():
    scratch_data = json.loads((scratch / 'school_data.json').read_text(encoding='utf-8-sig'))
    assert sorted(item['id'] for item in scratch_data['teachers']) == ['QA_T1', 'QA_T2', 'QA_T3']
    shutil.rmtree('\\\\?\\' + str(scratch))
