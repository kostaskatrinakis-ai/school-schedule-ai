"""Synthetic task2/task3/task5 integration contracts; run in own merged copy."""
import json

from src.services import subject_distribution as policy
from src.services.schedule_report import build_schedule_report
from src.services.schedule_quality import hard_schedule_errors
from src.services.solver_continuation import (input_fingerprint, schedule_fingerprint, validated_checkpoint, workflow_state, INPUT_KEYS, _digest)
from tests.solvers.test_subject_distribution import fixture, placed, block, DAYS


def test_current_hard_policy_rejects_clustered_incumbent_without_altering_it():
    data=fixture(); data.base_schedule=placed(data,{'RA1':[('Monday',1),('Monday',2),('Tuesday',1),('Tuesday',2)]})
    data.sync_legacy_from_core(); before=data.model_dump(mode='json')
    state=workflow_state(data)
    assert state['has_schedule'] and not state['has_valid_schedule'] and state['can_create']
    assert any('Υποχρεωτική κατανομή' in e for e in state['validation_errors'])
    assert data.model_dump(mode='json')==before


def test_policy_version_invalidates_old_semantic_checkpoint_and_never_rewrites_it(tmp_path,monkeypatch):
    data=fixture(); schedule=placed(data,{'RA1':[(d,1) for d in DAYS[:4]]})
    data.base_schedule=schedule; data.sync_legacy_from_core()
    assert workflow_state(data)['has_valid_schedule'] and not hard_schedule_errors(data,schedule)
    path=tmp_path/'weekly.json'
    checkpoint=dict(version=1,input_fingerprint=input_fingerprint(data),origin_schedule_fingerprint=schedule_fingerprint(schedule),best_schedule=schedule.model_dump(mode='json'))
    path.write_text(json.dumps(checkpoint)); before=path.read_bytes()
    assert validated_checkpoint(path,data) is not None
    original=input_fingerprint(data)
    monkeypatch.setattr(policy,'POLICY_VERSION',2)
    assert input_fingerprint(data)!=original and validated_checkpoint(path,data) is None
    assert path.read_bytes()==before
    monkeypatch.setattr(policy,'POLICY_VERSION',1)
    raw=data.model_dump(mode='json'); old={key:raw[key] for key in INPUT_KEYS}
    old['solver_rules']={key:value for key,value in old['solver_rules'].items() if key not in {'solver_workers','solver_time_budget_seconds'}}
    checkpoint['input_fingerprint']=_digest(old); path.write_text(json.dumps(checkpoint)); before=path.read_bytes()
    assert validated_checkpoint(path,data) is None and path.read_bytes()==before


def teacher(report,tid):
    return next(row for row in report['teacher_reports'] if row['teacher_id']==tid)


def test_teacher_and_root_reports_audit_all_hours_with_the_same_units():
    data=fixture(); data.base_schedule=placed(data,{'RA1':[('Monday',1),('Monday',2),('Tuesday',1),('Tuesday',2)]}); data.sync_legacy_from_core()
    before=data.model_dump(mode='json'); report=build_schedule_report(data)
    observed=report['subject_distribution']['rows'][0]
    row=next(r for r in teacher(report,'TA1')['rules'] if r['constraint_type']=='weekly_subject_distribution')
    assert report['subject_distribution']['policy_version']==row['policy_version']==1
    assert row['status']==observed['status']=='violated' and row['is_hard']
    assert row['violation_units']==observed['violation_units']==4
    assert row['missing_days']==observed['missing_days']==2 and row['excess_periods']==observed['excess_periods']==2
    assert row['relation']=='shared' and row['daily_loads']==observed['daily_loads']
    assert data.model_dump(mode='json')==before


def test_report_double_exception_does_not_mask_distribution_of_another_class():
    data=fixture(classes=('A1','B1')); block(data)
    data.base_schedule=placed(data,{'RA1':[('Monday',1),('Monday',2),('Tuesday',1),('Tuesday',2)],'RB1':[(d,1) for d in DAYS[:4]]}); data.sync_legacy_from_core()
    assert not hard_schedule_errors(data,data.base_schedule)
    report=build_schedule_report(data)
    rows={r['section_id']:r for r in report['subject_distribution']['rows']}
    assert rows['A1']['minimum_days']==2 and rows['B1']['minimum_days']==4
    for tid in ['TA1','TB1']:
        row=next(r for r in teacher(report,tid)['rules'] if r['constraint_type']=='weekly_subject_distribution')
        assert row['status']=='satisfied' and row['violation_units']==0


def test_bounded_parallel_distribution_reaches_valid_durable_checkpoint(tmp_path,monkeypatch):
    from src.services.solver_continuation import WeeklySearchJob
    from src.solvers.ortools_adapter import ORToolsSolverAdapter
    from tests.services.test_timetable_improvement import Manager
    monkeypatch.delenv('SCHOOL_SCHEDULE_SOLVER_WORKERS',raising=False)
    monkeypatch.delenv('SCHOOL_SCHEDULE_WORKER_CHILD',raising=False)
    data=fixture(); data.base_schedule=placed(data,{'RA1':[(d,1) for d in DAYS[:4]]}); data.sync_legacy_from_core()
    data.solver_rules.solver_workers=2
    job=WeeklySearchJob(Manager(data,tmp_path),data)
    result=ORToolsSolverAdapter().solve(data,max_time_seconds=2.0,random_seed=job.seed,checkpoint_path=str(job.path))
    assert result.feasible, result.diagnostics
    assert not hard_schedule_errors(data,result.schedule)
    assert validated_checkpoint(job.path,data,accepted_schedule=data.base_schedule) is not None
    assert all(row['used_days']==4 for row in policy.audit_subject_distribution(data,result.schedule))


def test_week_editor_preserves_rejected_distribution_draft_and_both_stores(tmp_path, monkeypatch):
    from copy import deepcopy
    from pathlib import Path
    from openpyxl import load_workbook
    from src.services.school_data_store import SchoolDataStore
    from src.services.schedule_editor_workflow import editor_schedule_payload
    monkeypatch.chdir(tmp_path)
    data=fixture(); data.base_schedule=placed(data,{'RA1':[(d,1) for d in DAYS[:4]]}); data.sync_legacy_from_core()
    raw=data.model_dump(mode='json'); rev=SchoolDataStore('school_data.json').write(raw,'missing')
    before={p:Path(p).read_bytes() for p in ['school_data.json','app_data.sqlite3']}
    value=dict(source_data=deepcopy(raw),source_kind='base',expected_revision=rev,edit_scope='week',schedule=deepcopy(raw['base_schedule']))
    result=editor_schedule_payload(dict(value,action='move',move=dict(assignment_id='RA1',entry_index=0,day='Tuesday',period=2,scope='section')))
    assert result['status']=='ok' and any('Υποχρεωτική κατανομή' in e for e in result['validation'])
    draft=deepcopy(result['schedule'])
    saved=editor_schedule_payload(dict(value,action='save',schedule=draft))
    assert saved['status']=='error' and result['schedule']==draft
    exported=editor_schedule_payload(dict(value,action='export',schedule=draft,is_draft=True,output_path='invalid-draft.xlsx'))
    assert exported['status']=='ok'
    book=load_workbook(exported['output_path'])
    try:
        values=[str(c.value or '') for sheet in book for row in sheet for c in row]
        assert any('Υποχρεωτική κατανομή' in v for v in values)
        assert any('Μη αποθηκευμένο draft' in v for v in values)
    finally:book.close()
    assert {p:Path(p).read_bytes() for p in before}==before
    assert value['schedule']==raw['base_schedule']


def test_selected_emergency_editor_keeps_cancellation_projection_and_regular_week(tmp_path, monkeypatch):
    from copy import deepcopy
    from pathlib import Path
    from src.services.school_data_store import SchoolDataStore
    from src.services.schedule_editor_workflow import editor_schedule_payload
    from src.services.emergency_workflow import generate_emergency
    from tests.services.test_emergency_adjacency_projection import linked_fixture,Manager
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr('src.services.schedule_archive.ARCHIVE_ROOT',tmp_path/'schedule_archives')
    data=linked_fixture('Monday',True);data.constraints[-1].adjacency_links=data.constraints[-1].adjacency_links[:1]
    generated=generate_emergency(dict(day='Monday',absent_teacher_ids=['TF'],time_budget_seconds=3),Manager(data))
    assert generated['status']=='ok',generated
    raw=data.model_dump(mode='json');raw['emergency_plans']=[generated['emergency_plan']]
    rev=SchoolDataStore('school_data.json').write(raw,'missing')
    plan=raw['emergency_plans'][0];schedule=plan['repaired_schedule'];entry=schedule['scheduled_assignments'][0]['entries'][0]
    value=dict(source_data=deepcopy(raw),source_kind='emergency',plan_id=plan['id'],expected_revision=rev,edit_scope='day',day='Monday',schedule=deepcopy(schedule))
    result=editor_schedule_payload(dict(value,action='move',move=dict(assignment_id=entry['assignment_id'],entry_index=0,day='Monday',period=entry['slot']['period'],scope='section')))
    assert result['status']=='ok' and not result['validation'],result
    before={p:Path(p).read_bytes() for p in ['school_data.json','app_data.sqlite3']}
    for _ in range(2):
        exported=editor_schedule_payload(dict(value,action='export',schedule=result['schedule'],is_draft=True,output_path='cancelled-day.xlsx'))
        assert exported['status']=='ok',exported
        assert {p:Path(p).read_bytes() for p in before}==before
    saved=editor_schedule_payload(dict(value,action='save',schedule=result['schedule']))
    assert saved['status']=='ok',saved
    restored=json.loads(Path('school_data.json').read_text())
    assert {k:v for k,v in restored.items() if k!='emergency_plans'}=={k:v for k,v in raw.items() if k!='emergency_plans'}
    after=restored['emergency_plans'][0]
    assert after['repaired_schedule']==result['schedule'] and after['validation']['manual_edit']
    assert all(row['violation_units']==0 for row in after['validation']['subject_distribution'])
    assert all(row['subject_id']=='F' and row['minimum_days']==1 for row in after['validation']['subject_distribution_adjustments'])
