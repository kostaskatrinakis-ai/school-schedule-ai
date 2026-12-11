"""Enrich a stopped app's existing proposal with verified supervision metadata only."""
import json
from pathlib import Path
import sys

runtime, school_file, draft_file, receipt_file = map(Path, sys.argv[1:])
sys.path.insert(0, str(runtime))
from src.data_models import SchoolScheduleInput, EmergencyPlan
from src.services.emergency_workflow import checked_plan

receipt = {'updated': False}
if draft_file.exists():
    draft = json.loads(draft_file.read_text(encoding='utf-8-sig'))
    candidate = draft.get('emergency_candidate')
    if isinstance(candidate, dict) and candidate.get('emergency_plan'):
        try:
            data = SchoolScheduleInput.model_validate_json(school_file.read_text(encoding='utf-8-sig'))
            plan = checked_plan(data, EmergencyPlan.model_validate(candidate['emergency_plan']))
            # Preserve every original plan field and the exact schedule.
            candidate['emergency_plan']['supervision_gaps'] = plan.supervision_gaps
            candidate['emergency_plan']['validation'] = plan.validation
            temporary = draft_file.with_suffix('.verified.tmp')
            temporary.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding='utf-8')
            temporary.replace(draft_file)
            receipt = {'updated': True, 'plan_id': plan.id, 'supervision_gaps': plan.supervision_gaps}
        except ValueError as error:
            receipt = {'updated': False, 'reason': str(error)}
receipt_file.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'updated': receipt['updated']}))
