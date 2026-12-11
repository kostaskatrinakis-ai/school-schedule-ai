from types import SimpleNamespace
import json
from src.data_models import SchoolScheduleInput
from src.domain.constraints import TeacherConstraint,GlobalConstraint
from src.domain.results import EmergencyPlan
from src.services.emergency_workflow import generate_emergency,checked_plan
from src.services.constraint_weight_recommendations import recommendation_payload,apply_recommendation_payload
from src.services.school_data_store import SchoolDataStore
from src.services.weight_emergency_context import experiment,full_schedule
from test_emergency_day_repair import fixture


def make_school():
    data=fixture()
    data.constraints=[TeacherConstraint(id='WEEKLY',teacher_id='T1',constraint_type='max_gaps_per_week',max_weekly_gaps=0,is_hard=False,weight=20),
        GlobalConstraint(id='SUBJECTS',constraint_type='subject_set_daily_limit',subject_ids=['S1'],section_ids=['A'],max_count=1,is_hard=False,weight=8)]
    data.solver_rules.optimize_gap_fairness=True;data.solver_rules.gap_fairness_weight=7
    data.sync_legacy_from_core()
    response=generate_emergency(dict(day='Monday',absent_teacher_ids=['EAE'],time_budget_seconds=1),SimpleNamespace(data=data),save=False)
    assert response['status']=='ok',response
    plan=EmergencyPlan.model_validate(response['emergency_plan']);data.emergency_plans=[plan]
    return data,plan

def test_emergency_weight_experiments_revalidate_real_day_and_preserve_other_days():
    data,plan=make_school();before=data.model_dump_json()
    schedule,status,candidate=experiment(data,{'WEEKLY':5},[],1,plan)
    assert status in {'OPTIMAL','FEASIBLE'} and candidate.id==plan.id
    assert not candidate.validation['errors']
    assert [(e.assignment_id,e.slot,e.co_teacher_id) for e in schedule.entries() if e.slot.day.value=='Tuesday']==[(e.assignment_id,e.slot,e.co_teacher_id) for e in data.base_schedule.entries() if e.slot.day.value=='Tuesday']
    assert all('EAE' not in {e.teacher_id,e.co_teacher_id} for e in candidate.repaired_schedule.entries())
    assert data.model_dump_json()==before
    # Weight experiments cannot re-enable preferences suspended for an absence.
    assert not candidate.validation['rules']
    assert {r['rule_id'] for r in candidate.validation['ignored_preferences']} == {'WEEKLY', 'SUBJECTS'}

def test_emergency_recommendation_and_stale_receipt_are_readonly(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path);data,plan=make_school();store=SchoolDataStore('school_data.json')
    raw=data.model_dump(mode='json');raw['keep_extra']={'value':1};store.write(raw,'missing')
    before=store.path.read_bytes()
    result=recommendation_payload({'emergency_plan_id':plan.id})
    assert result['status']=='ok',result
    assert result['receipt']['emergency_plan_id']==plan.id
    assert all(p['after']['student_shortfall']<=p['before']['student_shortfall'] for p in result['proposals'])
    assert store.path.read_bytes()==before
    latest,revision=store.read();latest['school_name']='Changed';store.write(latest,revision)
    changed=store.path.read_bytes()
    applied=apply_recommendation_payload({'receipt':result['receipt'],'selected_constraint_ids':['WEEKLY'],'update_schedule':True})
    assert applied['status']=='error' and not applied['saved']
    assert store.path.read_bytes()==changed

def test_emergency_unknown_plan_and_weekly_teacher_locks_are_rejected(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path);data,plan=make_school();store=SchoolDataStore('school_data.json');store.write(data.model_dump(mode='json'),'missing')
    before=store.path.read_bytes()
    for payload in ({'emergency_plan_id':'MISSING'},{'emergency_plan_id':plan.id,'locked_teacher_ids':['T1']}):
        result=recommendation_payload(payload)
        assert result['status']=='error' and not result['saved']
    assert store.path.read_bytes()==before
