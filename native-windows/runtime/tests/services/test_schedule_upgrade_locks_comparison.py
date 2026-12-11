from copy import deepcopy
from types import SimpleNamespace

import pytest
from src.data_models import SchoolScheduleInput
from src.services.schedule_comparison import compare_schedules, comparison_payload
from src.services.teacher_schedule_locks import locked_teacher_entries, lock_errors
from src.services.schedule_editor_optimizer import optimize_editor_payload
from src.services.schedule_editor_workflow import editor_schedule_payload
from src.services.schedule_quality import hard_schedule_errors
from test_schedule_editor_workflow import sample


def data():
    result=SchoolScheduleInput.model_validate(sample())
    result.solver_rules.solver_time_budget_seconds=2
    result.solver_rules.solver_workers=1
    result.solver_rules.enforce_different_days_for_short_subjects=False
    result.teaching_requirements[0].is_co_teaching=True
    result.teaching_requirements[0].co_teacher_id='T3'
    for e in result.base_schedule.entries_for_assignment('M'):e.co_teacher_id='T3'
    result.sync_legacy_from_core()
    return result


def test_coteacher_lock_freezes_entire_shared_assignments_and_every_fact():
    school=data()
    locked=locked_teacher_entries(school,school.base_schedule,['T3'])
    assert {e.assignment_id for e in locked}=={'M','FR'}
    assert len(locked)==3
    changed=school.base_schedule.model_copy(deep=True)
    changed.entries_for_assignment('M')[0].room_id='ROOM'
    assert lock_errors(school.base_schedule,changed,['T3'])
    with pytest.raises(ValueError,match='Άγνωστοι'):
        locked_teacher_entries(school,school.base_schedule,['UNKNOWN'])
    changed.scheduled_assignments=[]
    with pytest.raises(ValueError,match='πλήρες'):
        locked_teacher_entries(school,changed,['T3'])


def test_real_optimizer_accepts_teacher_locks_without_manual_moves(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    school=data();before=school.model_dump_json()
    value=dict(source_data=school.model_dump(mode='json'),source_kind='base',edit_scope='week',
        schedule=school.base_schedule.model_dump(mode='json'),moves=[],locked_teacher_ids=['T3'],save=False)
    result=optimize_editor_payload(value)
    assert result['status']=='ok',result
    from src.services.schedule_quality import normalize_schedule_payload
    proposed=normalize_schedule_payload(school,result['base_schedule'])
    assert not lock_errors(school.base_schedule,proposed,['T3'])
    assert not hard_schedule_errors(school,proposed)
    assert result['locked_teacher_entry_count']==3
    assert school.model_dump_json()==before
    assert not (tmp_path/'school_data.json').exists()
    assert not (tmp_path/'schedule_archives').exists()

def test_real_archive_comparison_uses_frozen_names_without_restoring(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from src.services.schedule_archive import archive_base_schedule
    from src.services.schedule_comparison import comparison_payload
    monkeypatch.chdir(tmp_path);school=data()
    path=archive_base_schedule(school)
    school.teachers[0].name='Νέο όνομα'
    school.base_schedule.entries_for_assignment('M')[0].slot.period=3
    school.sync_legacy_from_core();before=school.model_dump_json()
    result=comparison_payload(dict(before={'source':'archive','path':str(path.path)},after={'source':'base'},teacher_id='T1'),SimpleNamespace(data=school))
    assert result['status']=='ok',result
    assert result['changes'][0]['before']['teacher']=='Εκπαιδευτικός 1'
    assert result['changes'][0]['after']['teacher']=='Νέο όνομα'
    assert school.model_dump_json()==before

def test_acceptance_rejects_stale_or_moved_teacher_locks(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from src.services.timetable_agent_control import accept_schedule_candidate_payload
    from src.services.constraint_weight_recommendations import origin_digest
    monkeypatch.chdir(tmp_path);school=data()
    candidate=dict(base_schedule=school.base_schedule.model_dump(mode='json'),locked_teacher_ids=['T3'],
        origin_digest=origin_digest(school),lock_reference_schedule=school.base_schedule.model_dump(mode='json'))
    changed=school.model_copy(deep=True);changed.teachers[0].name='Later edit'
    result=accept_schedule_candidate_payload(candidate,state_manager=SimpleNamespace(data=changed))
    assert result['status']=='error' and not result['saved']
    candidate['base_schedule']['scheduled_assignments'][0]['entries'][0]['slot']['period']=3
    result=accept_schedule_candidate_payload(candidate,state_manager=SimpleNamespace(data=school))
    assert result['status']=='error' and any('κλειδωμένο' in e for e in result['errors'])
    assert not (tmp_path/'school_data.json').exists()


def test_locked_move_and_swap_are_rejected_without_writes():
    school=data()
    value=dict(source_data=school.model_dump(mode='json'),source_kind='base',edit_scope='week',
        schedule=school.base_schedule.model_dump(mode='json'),locked_teacher_ids=['T3'],save=False)
    move=dict(assignment_id='M',entry_index=0,day='Monday',period=2,scope='section')
    response=editor_schedule_payload(dict(value,action='move',move=move))
    assert response['status']=='error' and 'κλειδωμένο' in response['errors'][0]
    # Moving an unlocked teacher into a locked teacher's lesson must not swap it.
    move=dict(assignment_id='H',entry_index=0,day='Monday',period=1,scope='section')
    response=editor_schedule_payload(dict(value,action='move',move=move))
    assert response['status']=='error'


def test_comparison_reports_before_after_room_changes_additions_and_filters():
    school=data();before=school.base_schedule
    after=before.model_copy(deep=True)
    after.entries_for_assignment('M')[0].slot.period=3
    after.entries_for_assignment('M')[1].room_id='ROOM'
    after.scheduled_assignments=[a for a in after.scheduled_assignments if a.requirement_id!='H']
    moved=after.entries_for_assignment('FR')[0].model_copy(deep=True)
    from src.data_models import Day
    moved.slot.day=Day.MONDAY
    after.scheduled_assignments[-1].entries.append(moved)
    other=school.model_copy(deep=True);other.teachers[0].name='Renamed teacher'
    result=compare_schedules(school,before,other,after)
    assert result['summary']==dict(changed=2,removed=2,added=1)
    row=next(r for r in result['changes'] if r['before'] and r['before']['assignment_id']=='M')
    assert row['before']['teacher']=='Εκπαιδευτικός 1' and row['after']['teacher']=='Renamed teacher'
    filtered=compare_schedules(school,before,other,after,teacher_id='T3')
    assert filtered['summary']==dict(changed=2,removed=0,added=1)
    grouped=compare_schedules(school,before,other,after,section_id='OPAQUE_B')
    assert grouped['summary']['added']==1
    unchanged=compare_schedules(school,before,school,before)
    assert unchanged['changes']==[] and unchanged['unchanged_count']==5


def test_comparison_payload_does_not_save_or_mutate():
    school=data();before=school.model_dump_json()
    result=comparison_payload(dict(before=dict(source='base'),after=dict(source='schedule',
        schedule=school.base_schedule.model_dump(mode='json'))),SimpleNamespace(data=school))
    assert result['status']=='ok' and result['saved'] is False
    assert school.model_dump_json()==before
