"""Small isolated automatic improvement/activation regressions; no live profiles."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from src.data_models import SchoolScheduleInput, TeacherConstraint, WeeklySchedule
from src.services import timetable_agent_control as control
from src.services.improvement_report import last_improvement_result_payload, preference_comparison, RESULT_FILENAME
from src.services.schedule_quality import hard_schedule_errors
from src.services.solver_continuation import WeeklySearchJob, record_incumbent, input_fingerprint, schedule_fingerprint, improvement_quality
from src.services.timetable_improvement import improve_schedule_candidate, activate_improvement_checkpoint
from src.services.school_data_store import SchoolDataError
from tests.services.test_timetable_improvement import Manager
from tests.solvers.test_quality_upgrade import fixture


def data():
    value = fixture()
    value.solver_rules.solver_workers = 1
    value.solver_rules.solver_time_budget_seconds = 2
    value.solver_rules.optimize_gap_fairness = False
    value.constraints.append(TeacherConstraint(id='SOFT', teacher_id='T1', constraint_type='teacher_day_off', day='Monday', is_hard=False, weight=20))
    value.sync_legacy_from_core()
    # Match real StateManager loading: deserialize persisted domain models.
    return SchoolScheduleInput.model_validate(value.model_dump(mode="json"))


def better(value):
    schedule = value.base_schedule.model_copy(deep=True)
    schedule.entries_for_assignment('R1')[0].slot.day = value.schedule_frame.days[1]
    schedule.entries_for_assignment('R2')[0].slot.day = value.schedule_frame.days[0]
    assert not hard_schedule_errors(value, schedule)
    return schedule


@pytest.fixture(autouse=True)
def no_global_archive(monkeypatch):
    monkeypatch.setattr(control, '_archive_base_schedule_safely', lambda *args, **kwargs: None)


def mock_solver(monkeypatch, transform=None):
    def solve(manager, value, execution, **kwargs):
        assert kwargs['allow_best_effort_fallback'] is False
        if transform:
            value.base_schedule = transform(value)
            value.sync_legacy_from_core()
        return value, execution, True
    monkeypatch.setattr(control, '_run_solver', solve)


def test_auto_apply_saves_better_result_without_second_accept_and_persists_matching_receipt(tmp_path, monkeypatch):
    manager = Manager(data(), tmp_path)
    original = input_fingerprint(manager.data, include_runtime=True)
    mock_solver(monkeypatch, better)
    result = improve_schedule_candidate({'auto_apply': True, 'prompt': ''}, manager)
    assert result['saved'] is True and result['schedule_activated'] is True and result['improved'] is True, result
    assert result['improvement_status'] == 'improved' and manager.saves == 1
    assert not hard_schedule_errors(manager.data, manager.data.base_schedule)
    assert input_fingerprint(manager.data, include_runtime=True) == original
    assert Path(result['previous_schedule_archive']).is_file()
    report = result['improvement_report']
    assert report['before']['weighted_cost'] == 20 and report['after']['weighted_cost'] == 0
    assert report['before']['satisfied'] == 0 and report['after']['satisfied'] == 1
    receipt = last_improvement_result_payload(path=manager.file_path, data=manager.data)
    assert receipt['improvement_result']['saved'] is True
    manager.data.teachers[0].name = 'Changed'
    assert last_improvement_result_payload(path=manager.file_path, data=manager.data)['improvement_result'] is None


def test_unchanged_never_saves_or_claims_improvement(tmp_path, monkeypatch):
    manager = Manager(data(), tmp_path); before = deepcopy(manager.data)
    mock_solver(monkeypatch)
    result = improve_schedule_candidate({'auto_apply': True}, manager)
    assert result['improvement_status'] == 'unchanged' and result['improved'] is False
    assert result['saved'] is False and result['schedule_activated'] is False and manager.saves == 0
    assert manager.data == before
    assert not (tmp_path / RESULT_FILENAME).exists()


def test_pending_better_than_saved_activates_even_without_further_gain(tmp_path, monkeypatch):
    manager = Manager(data(), tmp_path)
    pending = deepcopy(manager.data); pending.base_schedule = better(pending); pending.sync_legacy_from_core()
    mock_solver(monkeypatch)
    result = improve_schedule_candidate({'auto_apply': True, 'candidate_data': pending.model_dump(mode='json'),
                                         'base_schedule': pending.base_schedule.model_dump(mode='json')}, manager)
    assert result['saved'] is True and result['schedule_activated'] is True and result['improved'] is False, result
    assert result['improvement_status'] == 'unchanged' and manager.saves == 1
    assert result['activation_report']['after']['weighted_cost'] < result['activation_report']['before']['weighted_cost']
    assert manager.data.base_schedule == pending.base_schedule


def test_empty_accepted_schedule_can_activate_valid_pending_source_without_new_gain(tmp_path, monkeypatch):
    pending = data(); original = deepcopy(pending); original.base_schedule = WeeklySchedule(); original.sync_legacy_from_core()
    manager = Manager(original, tmp_path); mock_solver(monkeypatch)
    result = improve_schedule_candidate({'auto_apply': True, 'candidate_data': pending.model_dump(mode='json'),
                                         'base_schedule': pending.base_schedule.model_dump(mode='json')}, manager)
    assert result['saved'] is True and result['schedule_activated'] is True, result
    assert not result['improved'] and manager.data.base_schedule == pending.base_schedule


def test_stale_pending_fails_before_solver_and_preserves_everything(tmp_path, monkeypatch):
    manager = Manager(data(), tmp_path); pending = deepcopy(manager.data); pending.teachers[0].name = 'Stale'
    monkeypatch.setattr(control, '_run_solver', lambda *args, **kwargs: pytest.fail('Must fail before search'))
    result = improve_schedule_candidate({'auto_apply': True, 'candidate_data': pending.model_dump(mode='json')}, manager)
    assert not result['saved'] and not result['schedule_generated'] and manager.saves == 0
    assert manager.data.teachers[0].name != 'Stale'


def test_saved_better_than_displayed_source_is_never_replaced(tmp_path, monkeypatch):
    pending = data(); saved = deepcopy(pending); saved.base_schedule = better(saved); saved.sync_legacy_from_core()
    manager = Manager(saved, tmp_path); mock_solver(monkeypatch)
    result = improve_schedule_candidate({'auto_apply': True, 'candidate_data': pending.model_dump(mode='json')}, manager)
    assert not result['saved'] and not result['improved'] and manager.saves == 0
    assert manager.data.base_schedule == saved.base_schedule


def test_failure_keeps_recoverable_source_and_no_save(tmp_path, monkeypatch):
    manager = Manager(data(), tmp_path)
    def fail(_, value, execution, **kwargs):
        execution.errors.append('Synthetic search failure')
        return value, execution, False
    monkeypatch.setattr(control, '_run_solver', fail)
    result = improve_schedule_candidate({'auto_apply': True}, manager)
    assert result['improvement_status'] == 'failed' and not result['saved']
    assert result['message'].startswith('Δεν ολοκληρώθηκε η βελτίωση.')
    assert 'αποδοχ' not in result['message'].casefold()
    assert result['candidate_recoverable'] and result['base_schedule'] and result['candidate_data']
    assert manager.saves == 0


def test_data_changed_during_search_is_not_overwritten_and_result_is_recoverable(tmp_path, monkeypatch):
    manager = Manager(data(), tmp_path)
    def solve(_, value, execution, **kwargs):
        value.base_schedule = better(value); value.sync_legacy_from_core()
        manager.persisted.teachers[0].name = 'Concurrent edit'
        return value, execution, True
    monkeypatch.setattr(control, '_run_solver', solve)
    result = improve_schedule_candidate({'auto_apply': True}, manager)
    assert result['improvement_status'] == 'stale' and not result['saved'] and manager.saves == 0
    assert result['candidate_recoverable'] and result['candidate_data']
    assert manager.persisted.teachers[0].name == 'Concurrent edit'


def test_cas_or_io_save_failure_retains_valid_result(tmp_path, monkeypatch):
    manager = Manager(data(), tmp_path); mock_solver(monkeypatch, better)
    monkeypatch.setattr(manager, 'save_data', lambda value: (_ for _ in ()).throw(SchoolDataError('Synthetic revision race')))
    result = improve_schedule_candidate({'auto_apply': True}, manager)
    assert result['improvement_status'] == 'save_failed' and not result['saved'] and not result['schedule_activated']
    assert result['candidate_recoverable'] and result['candidate_data']
    assert not (tmp_path / RESULT_FILENAME).exists()


def test_legacy_api_remains_preview_only(tmp_path, monkeypatch):
    manager = Manager(data(), tmp_path); mock_solver(monkeypatch, better)
    result = improve_schedule_candidate({'prompt': ''}, manager)
    assert result['schedule_generated'] and not result['saved'] and manager.saves == 0


def test_all_supported_soft_costs_count_once_and_disabled_unsupported_are_excluded():
    value = data()
    value.constraints += [TeacherConstraint(id='FIRST', teacher_id='T1', constraint_type='teacher_avoid_first_period', is_hard=False, weight=30),
                          TeacherConstraint(id='DISABLED', teacher_id='T1', constraint_type='teacher_day_off', day='Monday', is_hard=False, weight=99, is_enabled=False),
                          TeacherConstraint(id='UNSUPPORTED', teacher_id='T1', constraint_type='no_gaps_daily', is_hard=False, weight=99)]
    value.sync_legacy_from_core()
    report = preference_comparison(value, value.base_schedule, value.base_schedule)
    assert report['before']['weighted_cost'] == 50
    quality = improvement_quality(value, value.base_schedule)
    assert quality['weighted_preference_cost'] == 50  # zero gaps; no duplicate soft-cost addition
    assert {row['id'] for row in report['excluded_rules']} == {'DISABLED', 'UNSUPPORTED'}
    assert report['before']['total'] == 2


def test_completed_checkpoint_activates_without_solver_and_read_receipt_does_not_write(tmp_path, monkeypatch):
    manager = Manager(data(), tmp_path); work = deepcopy(manager.data)
    job = WeeklySearchJob(manager, work); record_incumbent(job.path, work, better(work))
    work.base_schedule = better(work); work.sync_legacy_from_core(); job.finish(work, 'completed')
    monkeypatch.setattr(control, '_run_solver', lambda *args, **kwargs: pytest.fail('Checkpoint activation must never solve'))
    result = activate_improvement_checkpoint(manager)
    assert result['saved'] and result['schedule_activated'] and manager.saves == 1, result
    Path(manager.file_path).write_text(manager.data.model_dump_json(), encoding='utf-8')
    before = {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    response = last_improvement_result_payload(path=manager.file_path)
    assert response['improvement_result']['improved'] is True
    assert {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()} == before
    repeated = activate_improvement_checkpoint(manager)
    assert not repeated['saved'] and manager.saves == 1


def test_checkpoint_activation_uses_one_completed_snapshot_if_a_new_search_replaces_file(tmp_path, monkeypatch):
    from src.services import solver_continuation
    manager = Manager(data(), tmp_path); work = deepcopy(manager.data)
    expected = better(work)
    job = WeeklySearchJob(manager, work); record_incumbent(job.path, work, expected)
    work.base_schedule = expected; work.sync_legacy_from_core(); job.finish(work, 'completed')
    real_read = solver_continuation._read
    reads = []

    def read_then_replace(path):
        captured = real_read(path)
        reads.append(Path(path))
        if len(reads) == 1:
            running = deepcopy(captured)
            running['status'] = 'running'
            running['best_schedule'] = manager.data.base_schedule.model_dump(mode='json')
            Path(path).write_text(json.dumps(running), encoding='utf-8')
        return captured

    monkeypatch.setattr(solver_continuation, '_read', read_then_replace)
    monkeypatch.setattr(control, '_run_solver', lambda *args, **kwargs: pytest.fail('Checkpoint activation must never solve'))
    result = activate_improvement_checkpoint(manager)
    assert result['saved'] and result['schedule_activated'] and manager.saves == 1, result
    assert reads == [job.path]
    assert schedule_fingerprint(manager.data.base_schedule) == schedule_fingerprint(expected)
    assert json.loads(job.path.read_text())['status'] == 'running'


@pytest.mark.parametrize('kind', ['running', 'stale', 'invalid'])
def test_checkpoint_activation_rejects_noncompleted_stale_or_hard_invalid(tmp_path, kind):
    manager = Manager(data(), tmp_path); work = deepcopy(manager.data)
    job = WeeklySearchJob(manager, work); record_incumbent(job.path, work, better(work))
    state = json.loads(job.path.read_text()); state['status'] = 'completed'
    if kind == 'running': state['status'] = 'running'
    elif kind == 'stale': state['input_fingerprint'] = 'old'
    else: state['best_schedule']['scheduled_assignments'][0]['entries'][0]['slot']['period'] = 99
    job.path.write_text(json.dumps(state))
    result = activate_improvement_checkpoint(manager)
    assert not result['saved'] and not result['schedule_activated'] and manager.saves == 0


def test_real_tiny_solver_improves_ordinary_soft_rule_with_two_seconds_one_worker(tmp_path):
    manager = Manager(data(), tmp_path)
    before_rules = deepcopy(manager.data.constraints)
    result = improve_schedule_candidate({'auto_apply': True}, manager)
    assert result['saved'] and result['schedule_activated'] and result['improved'], result
    assert result['improvement_report']['after']['weighted_cost'] == 0
    assert manager.data.constraints == before_rules and manager.data.solver_rules.solver_workers == 1
    assert not hard_schedule_errors(manager.data, manager.data.base_schedule)


def test_legacy_empty_plan_keeps_origin_and_can_be_accepted_after_actual_change(tmp_path, monkeypatch):
    manager = Manager(data(), tmp_path)
    origin = schedule_fingerprint(manager.data.base_schedule)
    mock_solver(monkeypatch, better)
    preview = improve_schedule_candidate({'prompt': ''}, manager)
    metadata = preview['candidate_data']['_improvement_proposal']
    assert metadata['origin_schedule_fingerprint'] == origin
    assert metadata['proposed_schedule_fingerprint'] != origin
    assert schedule_fingerprint(manager.data.base_schedule) == origin
    accepted = control.accept_schedule_candidate_payload({'candidate_data': preview['candidate_data']}, state_manager=manager)
    assert accepted['saved'] and accepted['schedule_activated'] and manager.saves == 1


def test_auto_apply_reuses_better_checkpoint_when_search_finds_no_additional_gain(tmp_path, monkeypatch):
    manager = Manager(data(), tmp_path); work = deepcopy(manager.data)
    job = WeeklySearchJob(manager, work); record_incumbent(job.path, work, better(work))
    work.base_schedule = better(work); work.sync_legacy_from_core(); job.finish(work, 'completed')
    mock_solver(monkeypatch)
    result = improve_schedule_candidate({'auto_apply': True}, manager)
    assert result['saved'] and result['schedule_activated'], result
    assert result['continuation']['source'] == 'checkpoint'
    assert result['improvement_report']['after']['weighted_cost'] == 0


def test_pending_locks_use_the_displayed_source_not_empty_saved_schedule(tmp_path, monkeypatch):
    pending = data(); original = deepcopy(pending); original.base_schedule = WeeklySchedule(); original.sync_legacy_from_core()
    manager = Manager(original, tmp_path); mock_solver(monkeypatch)
    result = improve_schedule_candidate({'auto_apply': True, 'locked_teacher_ids': ['T1'],
        'candidate_data': pending.model_dump(mode='json'), 'base_schedule': pending.base_schedule.model_dump(mode='json')}, manager)
    assert result['saved'] and result['schedule_activated'], result
    assert manager.data.base_schedule.entries_for_assignment('R1') == pending.base_schedule.entries_for_assignment('R1')


def test_receipt_write_failure_does_not_misreport_successful_commit(tmp_path, monkeypatch):
    import src.services.improvement_report as report_module
    manager = Manager(data(), tmp_path); mock_solver(monkeypatch, better)
    monkeypatch.setattr(report_module, 'persist_improvement_result', lambda *args: (_ for _ in ()).throw(OSError('No space')))
    result = improve_schedule_candidate({'auto_apply': True}, manager)
    assert result['saved'] and result['schedule_activated'] and manager.saves == 1
    assert any('σύνοψη' in warning for warning in result['warnings'])


def test_receipt_command_is_read_only_and_remote_cannot_activate_with_write_disabled(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from src.services.action_catalog import risk_for_command
    from src.services.codex_action_bridge import execute_plan
    manager = Manager(data(), tmp_path); manager.data.assistant_settings.codex_admin_write = False
    assert risk_for_command('activate-improvement-checkpoint') == 'mutate'
    assert risk_for_command('last-improvement-result') == 'read'
    run = Mock()
    denied = execute_plan({'commands': [{'command': 'activate-improvement-checkpoint'}]}, manager, run)
    assert not denied['saved']; run.assert_not_called()
    monkeypatch.chdir(tmp_path)
    Path('school_data.json').write_text(manager.data.model_dump_json(), encoding='utf-8')
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    monkeypatch.setattr(control, 'StateManager', lambda *args, **kwargs: pytest.fail('Read command must never construct StateManager'))
    assert control.run_control_command('last-improvement-result')['improvement_result'] is None
    assert {p: p.read_bytes() for p in tmp_path.iterdir()} == before



def test_report_separates_rule_cost_from_total_weighted_objective_without_double_count():
    from tests.services.test_timetable_improvement import gap_fixture
    value = gap_fixture()
    value.constraints = [TeacherConstraint(id='PREF', teacher_id='T1', constraint_type='unavailable', day='Monday', period=1, is_hard=False, weight=20)]
    value.sync_legacy_from_core()
    report = preference_comparison(value, value.base_schedule, value.base_schedule)
    assert report['before']['rule_weighted_cost'] == 20
    assert report['before']['teacher_gap_periods'] == 1
    assert report['before']['weighted_cost'] == 120
