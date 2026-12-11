"""Protected slots reject manual drops and both directions of swaps atomically."""
from copy import deepcopy
import pytest
from src.data_models import SchoolScheduleInput, EmergencyPlan
from src.services.emergency_occurrences import schedule_of, source_digest
from src.services.schedule_editor_workflow import editor_schedule_payload
from src.services.school_data_store import SchoolDataStore
from tests.services.test_schedule_editor_workflow import sample


def fixture(kind, participant, direction, scope, emergency=False):
    raw = sample()
    raw['schedule_frame']['periods_per_day'] = 7
    target = 4
    rows = raw['base_schedule']['scheduled_assignments']
    rows[1]['entries'][0]['slot']['period'] = target
    if scope == 'teacher':
        raw['teaching_requirements'][1]['teacher_id'] = 'T1'
        for e in rows[1]['entries']: e['teacher_id'] = 'T1'
    rid = 0 if direction == 'forward' else 1
    tid = raw['teaching_requirements'][rid]['teacher_id']
    if participant == 'co':
        tid = 'T3'
        raw['teaching_requirements'][rid].update(co_teacher_id=tid, is_co_teaching=True)
        for e in rows[rid]['entries']: e['co_teacher_id'] = tid
    period = target if direction == 'forward' else 1
    raw['external_schools'] = [dict(id='X', name='Άλλο σχολείο', co_located=kind != 'automatic', travel_periods=1 if kind == 'automatic' else 0)]
    if kind == 'manual':
        raw['teacher_travel'] = [dict(id='TR',teacher_id=tid,day='Monday',periods=[period])]
    else:
        raw['external_teaching'] = [dict(id='EXT',teacher_id=tid,school_id='X',day='Monday',
            periods=[] if kind == 'all_day' else [period + 1 if kind == 'automatic' else period], all_day=kind == 'all_day',
            teaching_hours_known=kind != 'all_day')]
    data = SchoolScheduleInput.model_validate(raw)
    data.sync_legacy_from_core()
    schedule = data.base_schedule
    value = dict(action='move',source_kind='base',edit_scope='week',
        move=dict(assignment_id='M',entry_index=0,day='Monday',period=target,scope=scope))
    if emergency:
        schedule = schedule_of([e for e in schedule.entries() if e.slot.day.value == 'Monday'])
        plan = EmergencyPlan(id='P',day='Monday',format_version=3,source_digest=source_digest(data),
            solver_status='FEASIBLE',repaired_schedule=schedule)
        data.emergency_plans = [plan]
        value.update(source_kind='emergency',plan_id='P',edit_scope='day',day='Monday')
    value.update(source_data=data.model_dump(mode='json'),schedule=schedule.model_dump(mode='json'))
    return value


@pytest.mark.parametrize('kind',['external','manual','automatic','all_day'])
@pytest.mark.parametrize('participant',['primary','co'])
@pytest.mark.parametrize('direction',['forward','reverse'])
@pytest.mark.parametrize('scope',['section','teacher'])
@pytest.mark.parametrize('emergency',[False,True])
def test_swap_rejects_protected_destination(kind,participant,direction,scope,emergency,tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    value = fixture(kind,participant,direction,scope,emergency)
    before = deepcopy(value)
    result = editor_schedule_payload(value)
    assert result['status'] == 'error', result
    assert 'απορρίφθηκε' in result['errors'][0]
    assert 'schedule' not in result
    assert value == before
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('kind',['external','manual','automatic','all_day'])
@pytest.mark.parametrize('participant',['primary','co'])
@pytest.mark.parametrize('unplaced',[False,True])
def test_empty_drop_and_unplaced_reject(kind,participant,unplaced):
    value = fixture(kind,participant,'forward','section')
    value['schedule']['scheduled_assignments'][1]['entries'][0]['slot']['period'] = 6
    if unplaced:
        value['schedule']['scheduled_assignments'][0]['entries'].pop(0)
        value['move']['entry_index'] = 1
    assert editor_schedule_payload(value)['status'] == 'error'


@pytest.mark.parametrize('kind',['external','manual','automatic'])
@pytest.mark.parametrize('scope',['section','teacher'])
def test_valid_drop_and_swap_remain_possible(kind,scope):
    value = fixture(kind,'co','forward',scope)
    value['move']['period'] = 7
    result = editor_schedule_payload(value)
    assert result['status'] == 'ok', result
    value['schedule']['scheduled_assignments'][1]['entries'][0]['slot']['period'] = 7
    result = editor_schedule_payload(value)
    assert result['status'] == 'ok', result
    assert result['schedule']['scheduled_assignments'][1]['entries'][0]['slot']['period'] == 1


def test_unrelated_existing_error_does_not_block_repair():
    value = fixture('manual','primary','forward','section')
    # Two existing invalid occurrences; moving one away must remain possible.
    rows = value['schedule']['scheduled_assignments']
    rows[0]['entries'][0]['slot']['period'] = 4
    rows[1]['entries'][0]['teacher_id'] = 'T1'
    value['move']['period'] = 7
    result = editor_schedule_payload(value)
    assert result['status'] == 'ok', result
    assert result['validation']


@pytest.mark.parametrize('kind',['external','manual','automatic','all_day'])
def test_save_rejects_tampered_draft_without_disk_changes(kind,tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    value = fixture(kind,'co','forward','section')
    store = SchoolDataStore('school_data.json')
    value['expected_revision'] = store.write(value['source_data'],'missing')
    before = {p.name:p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    value['schedule']['scheduled_assignments'][0]['entries'][0]['slot']['period'] = 4
    result = editor_schedule_payload(dict(value,action='save'))
    assert result['status'] == 'error', result
    assert {p.name:p.read_bytes() for p in tmp_path.iterdir() if p.is_file()} == before


@pytest.mark.parametrize('kind',['external','manual','automatic','all_day'])
@pytest.mark.parametrize('direction',['forward','reverse'])
def test_automatic_adjustment_cannot_override_protected_drop(kind,direction):
    from src.services.schedule_editor_optimizer import optimize_editor_payload
    value = fixture(kind,'co',direction,'section')
    value['moves'] = [value['move']]
    result = optimize_editor_payload(value)
    assert result['status'] == 'error', result
    assert 'απορρίφθηκε' in result['errors'][0]


def test_excluded_external_period_is_available():
    value = fixture('external','primary','forward','section')
    value['source_data']['external_teaching'][0]['excluded_periods'] = [4]
    assert editor_schedule_payload(value)['status'] == 'ok'


def test_cross_day_drop_checks_destination_day():
    value = fixture('manual','primary','forward','section')
    value['source_data']['teacher_travel'][0]['day'] = 'Tuesday'
    value['move']['day'] = 'Tuesday'
    assert editor_schedule_payload(value)['status'] == 'error'
    value['move']['day'] = 'Monday'
    assert editor_schedule_payload(value)['status'] == 'ok'
