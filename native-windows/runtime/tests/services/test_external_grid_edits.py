"""Five-state teacher cell changes are one atomic save of the staged grid."""
import pytest
from src.domain.external_school import ExternalSchool, ExternalTeaching, TeacherTravel
from src.services.external_school_calendar import external_calendar, external_overview
from src.services.timetable_agent_control import set_availability_grid_payload
from tests.services.test_external_school import school,external,solve
from tests.services.test_emergency_day_repair import MemoryManager


def save(manager,states,*,changes=True,scope='teacher'):
    payload={'scope':scope,'target_id':'T','grid':{'Monday':{str(p):s for p,s in states.items()}}}
    if changes is not False:
        payload['external_changes']=[{'day':'Monday','period':p,'status':s} for p,s in (states if changes is True else changes).items()]
    return set_availability_grid_payload(payload,state_manager=manager)


def test_changing_one_external_cell_preserves_other_hours_and_display_metadata():
    data = school()
    external(data, periods=[1, 2, 3], travel=0, subject_name='Μαθηματικά', section_name='Γ2')
    manager = MemoryManager(data)
    result = save(manager, {1: 'external', 2: 'travel', 3: 'external'}, changes={2: 'travel'})
    assert result['status'] == 'ok', result
    row = manager.data.external_teaching[0]
    assert row.periods == [1, 3]
    assert (row.subject_name, row.section_name) == ('Μαθηματικά', 'Γ2')


def test_five_states_save_together_generic_external_counts_but_local_hours_do_not_change():
    manager=MemoryManager(school(16,('Monday','Tuesday','Wednesday','Thursday','Friday')))
    original=manager.data.model_copy(deep=True)
    result=save(manager,{1:'allowed',2:'blocked',3:'conditional',4:'external',5:'travel'})
    assert result['status']=='ok' and result['saved'] and result['warnings']
    data=manager.data
    assert data.teachers[0].max_weekly_hours==16
    assert data.teaching_requirements==original.teaching_requirements and data.base_schedule==original.base_schedule
    assert [(c.periods,c.is_hard) for c in data.constraints]==[([2],True),([3],False)]
    assert data.external_teaching[0].periods==[4]
    assert data.teacher_travel[0].periods==[5]
    other=data.external_schools[0]
    assert other.name=='Άλλο σχολείο' and not other.details_known and not other.co_located and other.travel_periods==0
    assert external_overview(data)['teachers'][0]['external_hours']==1


def test_single_cell_cycles_through_all_states_and_back_with_no_leftover_records():
    manager=MemoryManager(school())
    for status in ['blocked','conditional','external','travel','allowed']:
        result=save(manager,{2:status})
        assert result['status']=='ok',result
        cell=external_calendar(manager.data).get(('T','Monday'),{})
        assert (2 in cell.get('teaching',set()))==(status=='external')
        assert (2 in cell.get('manual_travel',set()))==(status=='travel')
    assert not manager.data.external_teaching and not manager.data.teacher_travel and not manager.data.constraints


def test_one_cell_replacement_keeps_other_hours_and_named_school_details():
    data=school();external(data,periods=[1,2,3],travel=0)
    manager=MemoryManager(data)
    result=save(manager,{1:'external',2:'travel',3:'external'},changes={2:'travel'})
    assert result['status']=='ok',result
    assert manager.data.external_teaching[0].periods==[1,3]
    assert manager.data.external_teaching[0].school_id=='OTHER'
    assert manager.data.teacher_travel[0].periods==[2]
    original=manager.data.external_teaching[0].model_dump_json()
    result=save(manager,{1:'external',2:'travel',3:'external'},changes={1:'external'})
    assert result['status']=='ok' and manager.data.external_teaching[0].model_dump_json()==original


@pytest.mark.parametrize('known',[False,True])
def test_one_cell_release_from_whole_day_preserves_unknown_vs_known_teaching(known):
    data=school(2,('Monday','Tuesday'))
    external(data,periods=[1,2] if known else [],travel=0,all_day=True,teaching_hours_known=known)
    manager=MemoryManager(data)
    states={p:('allowed' if p==1 else 'external') for p in range(1,8)}
    result=save(manager,states,changes={1:'allowed'})
    assert result['status']=='ok',result
    row=manager.data.external_teaching[0]
    assert row.all_day and row.excluded_periods==[1] and row.teaching_hours_known==known
    day=external_overview(manager.data)['teachers'][0]['days'][0]
    assert day['blocked_periods']==[2,3,4,5,6,7]
    assert day['external_periods']==([2] if known else [])
    assert day['load_complete']==known
    result=save(manager,{p:'allowed' for p in range(1,8)},changes={p:'allowed' for p in range(2,8)})
    assert result['status']=='ok' and not manager.data.external_teaching


def test_unknown_day_explicit_teaching_cell_counts_only_the_new_known_hour():
    data=school();external(data,periods=[],travel=0,all_day=True,teaching_hours_known=False)
    manager=MemoryManager(data)
    result=save(manager,{p:'external' for p in range(1,8)},changes={2:'external'})
    assert result['status']=='ok',result
    day=external_overview(manager.data)['teachers'][0]['days'][0]
    assert day['external_periods']==[2] and not day['load_complete']
    assert len(manager.data.external_teaching)==2


def test_automatic_travel_cannot_be_cleared_without_releasing_its_origin_atomically():
    data=school();external(data,periods=[4],travel=1);manager=MemoryManager(data)
    before=manager.data.model_dump_json()
    response=save(manager,{3:'allowed',4:'external',5:'travel'},changes={3:'allowed'})
    assert response['status']=='error' and 'αυτόματη' in response['errors'][0]
    assert manager.data.model_dump_json()==before
    # Stale, unchanged travel projection at5 disappears naturally when its origin is removed.
    response=save(manager,{3:'allowed',4:'allowed',5:'travel'},changes={3:'allowed',4:'allowed'})
    assert response['status']=='ok' and not manager.data.external_teaching


def test_batch_failure_never_saves_ordinary_constraints_or_an_earlier_external_edit():
    data=school();external(data,periods=[4],travel=1);manager=MemoryManager(data)
    before=manager.data.model_dump_json()
    response=save(manager,{1:'blocked',2:'external',3:'allowed',4:'external',5:'travel'},changes={1:'blocked',2:'external',3:'allowed'})
    assert response['status']=='error'
    assert manager.data.model_dump_json()==before


@pytest.mark.parametrize('scope',['subject','section','room'])
def test_external_and_travel_statuses_are_rejected_for_non_teacher_grids(scope):
    manager=MemoryManager(school());before=manager.data.model_dump_json()
    for status in ['external','travel']:
        response=save(manager,{1:status},changes=False,scope=scope)
        assert response['status']=='error' and manager.data.model_dump_json()==before


def test_legacy_grid_save_without_cell_changes_preserves_all_external_and_travel_rows():
    data=school();external(data,periods=[1,2],travel=0)
    data.teacher_travel=[TeacherTravel(id='TR',teacher_id='T',day='Monday',periods=[3,4])]
    manager=MemoryManager(data)
    before=(data.external_teaching.copy(),data.teacher_travel.copy())
    assert save(manager,{5:'blocked'},changes=False)['status']=='ok'
    assert manager.data.external_teaching==before[0] and manager.data.teacher_travel==before[1]


def test_new_projection_without_explicit_changes_and_inconsistent_payload_are_rejected():
    manager=MemoryManager(school())
    assert save(manager,{1:'external'},changes=False)['status']=='error'
    assert save(manager,{1:'external'},changes={1:'travel'})['status']=='error'
    assert not manager.data.external_teaching and not manager.data.teacher_travel


def test_released_hour_from_unknown_full_day_can_receive_local_lesson_without_invented_external_load():
    from src.data_models import TeacherConstraint
    from src.services.schedule_quality import hard_schedule_errors
    data=school(1,('Monday','Tuesday'));external(data,periods=[],travel=0,all_day=True,teaching_hours_known=False)
    manager=MemoryManager(data)
    assert save(manager,{p:('allowed' if p==1 else 'external') for p in range(1,8)},changes={1:'allowed'})['status']=='ok'
    data=manager.data
    data.constraints.append(TeacherConstraint(id='TUESDAY',teacher_id='T',constraint_type='unavailable',day='Tuesday',periods=list(range(1,8)),is_hard=True))
    schedule=solve(data)
    assert [(e.slot.day.value,e.slot.period) for e in schedule.entries()]==[('Monday',1)]
    row=external_overview(data,schedule=schedule)['teachers'][0]
    assert row['local_hours']==1 and row['external_hours']==0 and not row['load_complete']
    assert not hard_schedule_errors(data,schedule)
