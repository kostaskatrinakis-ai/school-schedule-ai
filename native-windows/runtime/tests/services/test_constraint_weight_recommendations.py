import json
from copy import deepcopy

import pytest
from src.data_models import SchoolScheduleInput
from src.services.constraint_weight_recommendations import recommend_weights, recommendation_payload, apply_recommendation_payload
from src.services.school_data_store import SchoolDataStore
from src.services.schedule_quality import hard_schedule_errors


def school():
    data=SchoolScheduleInput.model_validate({
        'school_name':'Weight experiments','schedule_frame':{'days':['Monday'],'periods_per_day':5},
        'teachers':[{'id':'T1','name':'Teacher one'},{'id':'T2','name':'Teacher two'}],
        'subjects':[{'id':'M','name':'Math'},{'id':'P','name':'Physics'}],
        'sections':[{'id':'C','name':'Class','grade':'1','count':20}],
        'teaching_requirements':[dict(id='M',teacher_id='T1',subject_id='M',section_id='C',hours_per_week=2),
                                 dict(id='P',teacher_id='T2',subject_id='P',section_id='C',hours_per_week=1)],
        'base_schedule':{'scheduled_assignments':[
            {'requirement_id':'M','entries':[dict(assignment_id='M',teacher_id='T1',subject_id='M',section_id='C',
                slot={'day':'Monday','period':p}) for p in [1,3]]},
            {'requirement_id':'P','entries':[dict(assignment_id='P',teacher_id='T2',subject_id='P',section_id='C',slot={'day':'Monday','period':2})]}]},
        'constraints':[dict(id='SOFT1',scope='teacher',teacher_id='T1',constraint_type='unavailable',periods=[2],weight=60,is_hard=False),
                       dict(id='SOFT2',scope='teacher',teacher_id='T1',constraint_type='specific_period_off',periods=[2],weight=60,is_hard=False),
                       dict(id='HARD1',scope='teacher',teacher_id='T1',constraint_type='unavailable',periods=[4,5]),
                       dict(id='HARD2',scope='teacher',teacher_id='T2',constraint_type='unavailable',periods=[1,4,5])],
        'solver_rules':{'solver_workers':1,'enforce_teacher_daily_presence':False,'avoid_student_gaps':False,
                        'enforce_different_days_for_short_subjects':False,'optimize_fair_distribution':False,
                        'optimize_daily_load_balance':False},
        'wordpress_publish':{'application_password':'SYNTHETIC_PRIVATE_SENTINEL'}})
    data.sync_legacy_from_core()
    return data


def test_solver_proposals_have_measured_improvement_and_do_not_mutate():
    data=school();before=data.model_dump_json()
    result=recommend_weights(data,max_probes=4,probe_seconds=1)
    assert result['status']=='ok'
    assert len(result['proposals'])==2,result
    assert result['control_reference']['total_gaps']==1
    assert all(p['after']['total_gaps']==0 and p['suggested_weight']==30 for p in result['proposals'])
    assert all(not p['is_hard'] for p in result['proposals'])
    assert data.model_dump_json()==before


@pytest.mark.parametrize('update_schedule',[False,True])
def test_combined_selected_weights_revalidated_and_committed_atomically(tmp_path,monkeypatch,update_schedule):
    monkeypatch.chdir(tmp_path)
    data=school();raw=data.model_dump(mode='json');raw['unmodeled_preserved_setting']={'x':1}
    store=SchoolDataStore('school_data.json');store.write(raw,'missing')
    result=recommendation_payload({})
    chosen=[p['constraint_id'] for p in result['proposals']]
    response=apply_recommendation_payload(dict(receipt=result['receipt'],selected_constraint_ids=chosen,update_schedule=update_schedule))
    assert response['status']=='ok',response
    restored,_=store.read()
    weights={r['id']:r['weight'] for r in restored['constraints']}
    assert weights['SOFT1']==weights['SOFT2']==30
    assert restored['constraints'][2:]==raw['constraints'][2:]
    assert restored['unmodeled_preserved_setting']=={'x':1}
    assert restored['wordpress_publish']==raw['wordpress_publish']
    parsed=SchoolScheduleInput.model_validate(restored)
    assert not hard_schedule_errors(parsed,parsed.base_schedule)
    if update_schedule:assert response['after']['total_gaps']==0
    else:assert restored['base_schedule']==raw['base_schedule']


def test_stale_receipt_and_hard_rule_tampering_leave_every_file_unchanged(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    store=SchoolDataStore('school_data.json');store.write(school().model_dump(mode='json'),'missing')
    result=recommendation_payload({});receipt=result['receipt']
    selected=[result['proposals'][0]['constraint_id']]
    original,revision=store.read();changed=deepcopy(original);changed['school_name']='Changed'
    store.write(changed,revision)
    before={p.name:p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    response=apply_recommendation_payload(dict(receipt=receipt,selected_constraint_ids=selected))
    assert response['status']=='error' and 'άλλαξαν' in response['errors'][0]
    assert {p.name:p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}==before
    fresh=recommendation_payload({})['receipt']
    altered=deepcopy(fresh);proposal=deepcopy(altered['proposals'][0]);proposal['constraint_id']='HARD1'
    proposal['current_weight']=original['constraints'][2]['weight'];altered['proposals']=[proposal]
    response=apply_recommendation_payload(dict(receipt=altered,selected_constraint_ids=['HARD1']))
    assert response['status']=='error'
    assert {p.name:p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}==before


def test_incomplete_schedule_does_not_offer_unproved_weight_fixes():
    data=school();data.base_schedule.scheduled_assignments=[];data.sync_legacy_from_core()
    result=recommend_weights(data)
    assert result['proposals']==[] and result['probes']==[]
