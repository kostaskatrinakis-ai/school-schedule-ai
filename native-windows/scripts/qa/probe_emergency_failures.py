"""Diagnostic counterfactuals on in-memory copies, never production rule changes."""
import sys,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2] / "runtime"))
from src.data_models import SchoolScheduleInput
from src.services.emergency_workflow import generate_emergency
from src.services.emergency_occurrences import snapshot_occurrences
from run_emergency_scenario_audit import Memory
from emergency_scenario_checks import audit

root=Path(sys.argv[1]);data=SchoolScheduleInput.model_validate_json((root/'school.json').read_text())
rows=json.loads((root/'summary.json').read_text());findings=[]
for row in rows:
    if row.get('solver_status')!='INFEASIBLE':continue
    p=row['payload'];case=dict(id=row['id'],probes=[])
    # Find which hard rule is decisive, toggling only one on a detached copy.
    types={'teacher_consecutive_subject','school_early_finish','teacher_max_period'}
    for rule in data.constraints:
        if not rule.is_hard or rule.constraint_type.value not in types:continue
        clone=data.model_copy(deep=True)
        next(r for r in clone.constraints if r.id==rule.id).is_enabled=False
        response=generate_emergency(p,Memory(clone))
        if response['status']=='ok':
            checked=audit(clone,p,response['emergency_plan']);assert not checked['errors'],checked
            (root/(row['id']+'-without-'+rule.id+'.json')).write_text(json.dumps(response,ensure_ascii=False,indent=2))
            case['probes'].append(dict(kind='one_rule_disabled_in_copy',audit=checked,rule=rule.model_dump(mode='json',exclude_none=True),status=response['solver_status']))
    # Attempt the same request with later departure permitted, all rules unchanged.
    if p.get('absent_teacher_periods'):
        response=generate_emergency(dict(p,allow_day_extension=True),Memory(data))
        checked=audit(data,dict(p,allow_day_extension=True),response['emergency_plan']) if response['status']=='ok' else None
        if checked:
            assert not checked['errors'],checked
            (root/(row['id']+'-with-extension.json')).write_text(json.dumps(response,ensure_ascii=False,indent=2))
        case['probes'].append(dict(kind='allow_day_extension',status=response.get('solver_status'),audit=checked))
    findings.append(case)
(root/'failure-probes.json').write_text(json.dumps(findings,ensure_ascii=False,indent=2))
for row in findings:print(row['id'],[(p['kind'],p.get('rule',{}).get('id'),p['status']) for p in row['probes']],flush=True)

# Prove the partial-cover omission using the actual Monday teacher/lesson data.
def allow_cover(*args,**kwargs):
    snap=snapshot_occurrences(*args,**kwargs)
    lost=set(args[2]);partial=snap.absent_teacher_periods or {}
    changes=[c for c in snap.changes if c['kind']!='cancelled']
    for entry,change in zip(snap.surviving,changes):
        if entry.co_teacher_id and entry.co_teacher_id not in lost and entry.slot.period in partial.get(entry.teacher_id,[]):
            original=entry.teacher_id;entry.teacher_id=entry.co_teacher_id;entry.co_teacher_id=None
            change.update(kind='primary_replaced',reason='Diagnostic partial-cover witness',original_teacher_id=original,replacement_teacher_id=entry.teacher_id)
    return snap
witnesses=[]
for row in rows:
    if row['id'] not in ['Monday-partial-early','Monday-partial-middle','Wednesday-partial-early']:continue
    with patch('src.services.emergency_workflow.snapshot_occurrences',allow_cover),patch('src.services.emergency_validation.snapshot_occurrences',allow_cover):
        response=generate_emergency(row['payload'],Memory(data))
    witness=dict(id=row['id'],status=response.get('solver_status'),errors=response.get('errors'))
    if 'emergency_plan' in response:
        plan=response['emergency_plan'];changes=[c for c in plan['changes'] if c.get('reason')=='Diagnostic partial-cover witness']
        witness['replacements']=changes
        witness['cover_only_during_primary_absence']=all(c['new_period'] in row['payload']['absent_teacher_periods'][c['original_teacher_id']] for c in changes)
        (root/(row['id']+'-cover-witness.json')).write_text(json.dumps(response,ensure_ascii=False,indent=2))
    witnesses.append(witness)
(root/'partial-cover-probes.json').write_text(json.dumps(witnesses,ensure_ascii=False,indent=2))
print('Partial cover probes:',json.dumps(witnesses,ensure_ascii=False),flush=True)
