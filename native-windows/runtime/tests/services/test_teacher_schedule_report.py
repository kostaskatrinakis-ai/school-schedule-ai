"""Synthetic reports only: no solver, production state or external service."""
import json
from types import SimpleNamespace

from src.domain.constraints import TeacherConstraint
from src.domain.enums import ConstraintType
from src.domain.requests import SchoolScheduleInput
from src.domain.scheduling import WeeklySchedule
from src.services.schedule_report import build_schedule_report
from src.services.timetable_agent_control import schedule_report_payload


def fixture():
    return SchoolScheduleInput.model_validate(dict(
        school_name='Συνθετικό σχολείο',
        teachers=[dict(id='T1', name='Ελένη', max_weekly_hours=23), dict(id='T2', name='Μαρία'), dict(id='T3', name='Χωρίς τοποθέτηση')],
        subjects=[dict(id='M', name='Μαθηματικά', required_room_id='H'), dict(id='N', name='Μουσική')],
        sections=[dict(id='A', name='Α1', grade='A'), dict(id='B', name='Β1', grade='B')],
        rooms=[dict(id='H', name='Αίθουσα Α', capacity=25, availability_enabled=False, unavailable_slots=[dict(day='Tuesday', period=1)])],
        teaching_requirements=[dict(id='R1', teacher_id='T1', co_teacher_id='T2', is_co_teaching=True, subject_id='M', section_id='A', hours_per_week=4),
                               dict(id='R2', teacher_id='T2', subject_id='N', section_id='B', hours_per_week=1)],
        constraints=[dict(id='NO', teacher_id='T1', constraint_type='teacher_no_gaps', is_hard=False),
                     dict(id='MAX', teacher_id='T1', constraint_type='teacher_max_gaps', desired_gaps=0, is_hard=False, weight=30),
                     dict(id='EXACT', teacher_id='T1', constraint_type='teacher_desired_gaps', desired_gaps=2, is_hard=False),
                     dict(id='OFF', teacher_id='T1', constraint_type='unavailable', day='Monday', period=4),
                     dict(id='DISABLED', teacher_id='T1', constraint_type='unavailable', day='Monday', period=2, is_enabled=False),
                     dict(id='OTHER', teacher_id='T2', constraint_type='unavailable', day='Wednesday', period=2),
                     dict(id='SUB', scope='subject', subject_id='M', constraint_type='subject_unavailable', day='Tuesday', period=1),
                     dict(id='ROOM_DISABLED', scope='room', room_id='H', constraint_type='room_unavailable', day='Tuesday', period=1)],
        base_schedule=dict(scheduled_assignments=[
            dict(requirement_id='R1', entries=[dict(assignment_id='R1', teacher_id='T1', co_teacher_id='T2', subject_id='M', section_id='A', room_id='H',
                                                  slot=dict(day=day, period=period)) for day, period in [('Monday', 2), ('Monday', 5), ('Tuesday', 1)]]),
            dict(requirement_id='R2', entries=[dict(assignment_id='R2', teacher_id='T2', subject_id='N', section_id='B', slot=dict(day='Monday', period=3))])]),
    ))


def teacher(report, tid='T1'):
    return next(row for row in report['teacher_reports'] if row['teacher_id'] == tid)


def test_actual_union_gaps_daily_lessons_co_teaching_and_zero_teachers():
    data = fixture(); report = build_schedule_report(data)
    first, co, empty = [teacher(report, tid) for tid in ['T1', 'T2', 'T3']]
    assert (first['total_hours'], first['total_gaps'], first['days_present']) == (3, 2, 2)
    assert first['days'][0]['lesson_periods'] == [2, 5] and first['days'][0]['gap_periods'] == [3, 4]
    assert first['days'][0]['span_periods'] == 4
    assert first['days'][1]['gap_periods'] == []  # Neither leading nor trailing hours are gaps.
    assert first['days'][0]['lessons'][0]['co_teaching'] is True
    assert (co['total_hours'], co['total_gaps'], co['assigned_hours']) == (4, 1, 5)
    assert (empty['total_hours'], empty['total_gaps'], empty['assigned_hours']) == (0, 0, 0)
    assert len(empty['days']) == 5 and all(row['lessons'] == [] for row in empty['days'])
    assert report['general']['teacher_count'] == 3 and report['gaps']['total'] == 3
    assert sum(row['total_hours'] for row in co['days']) == co['total_hours']


def test_gap_audit_uses_isolated_vs_all_gaps_and_exact_daily_semantics():
    report = build_schedule_report(fixture()); rows = {r['constraint_id']: r for r in teacher(report)['rules']}
    assert rows['NO']['status'] == 'satisfied'  # A two-period hole has no isolated gap.
    assert rows['MAX']['status'] == 'violated' and rows['MAX']['violation_units'] == 2
    assert rows['MAX']['is_hard'] is False and rows['MAX']['weight'] == 30
    assert rows['EXACT']['violation_units'] == 8  # 0 vs desired 2 on the other four days.
    assert rows['OFF']['status'] == 'satisfied' and rows['OFF']['is_hard'] is True
    assert rows['SUB']['status'] == 'violated' and rows['SUB']['relation'] == 'shared'
    assert not {'DISABLED', 'ROOM_DISABLED', 'OTHER'}.intersection(rows)
    assert report['constraint_analysis']['summary']['disabled_count'] == 2


def test_missing_staffing_is_distinct_from_unplaced_assigned_hours():
    report = build_schedule_report(fixture()); row = teacher(report)
    assert row['assigned_hours'] == 4 and row['missing_hours'] == 1
    assert row['assignments'][0]['missing_hours'] == 1
    assert row['staffing_deficits'] and all(d['missing_hours'] > 0 for d in row['staffing_deficits'])
    assert row['staffing_deficits'] == [d for d in row['staffing_deficits'] if d['section'] == 'Α1']
    assert report['difficulties']['unscheduled_total_hours'] == 1
    assert teacher(report, 'T3')['staffing_deficits'] == []


def test_selected_timetable_and_payload_are_read_only_and_fingerprinted():
    data = fixture(); before = data.model_dump_json()
    selected = data.base_schedule.model_copy(deep=True)
    selected.scheduled_assignments[0].entries = selected.scheduled_assignments[0].entries[:1]
    selected.scheduled_assignments[0].entries[0].slot.period = 6
    current, chosen = build_schedule_report(data), build_schedule_report(data, selected)
    assert teacher(chosen)['total_hours'] == 1 and teacher(current)['total_hours'] == 3
    assert chosen['report_basis']['schedule_digest'] != current['report_basis']['schedule_digest']
    manager = SimpleNamespace(data=data, get_validation_issue_counts=lambda **kw: {})
    result = schedule_report_payload({'schedule': selected.model_dump(mode='json')}, state_manager=manager)
    assert result['status'] == 'ok' and result['saved'] is False
    assert result['schedule_entry_count'] == chosen['general']['schedule_entry_count'] == 2
    assert teacher(result['report'])['total_hours'] == 1 and data.model_dump_json() == before
    invalid = schedule_report_payload({'school_json': {'secret': 'PRIVATE'}}, state_manager=manager)
    assert invalid['status'] == 'error' and 'PRIVATE' not in json.dumps(invalid)


def test_unknown_rule_and_failed_evaluator_cannot_count_as_satisfied(monkeypatch):
    data = fixture()
    data.constraints.append(TeacherConstraint(id='FUTURE', teacher_id='T1', constraint_type=ConstraintType.TEACHER_FAIR_DISTRIBUTION))
    report = build_schedule_report(data); analysis = report['constraint_analysis']
    assert any(row['constraint_id'] == 'FUTURE' for row in analysis['unevaluated'])
    assert all(row['constraint_id'] != 'FUTURE' for row in analysis['satisfied'])
    assert next(r for r in teacher(report)['rules'] if r['constraint_id'] == 'FUTURE')['status'] == 'not_evaluated'
    import src.services.report_rule_evidence as module
    def broken(*args, **kwargs): raise RuntimeError('PRIVATE_EVALUATOR_DETAILS')
    monkeypatch.setattr(module, 'audit_registered_rules', broken)
    failed = build_schedule_report(data)
    assert failed['constraint_analysis']['satisfied'] == []
    assert failed['constraint_analysis']['summary']['unevaluated_count'] == 7
    assert 'PRIVATE_EVALUATOR_DETAILS' not in json.dumps(failed)


def test_overlap_union_metrics_extra_hours_and_cancelled_co_teaching():
    data = fixture()
    data.base_schedule.scheduled_assignments[0].entries.append(data.base_schedule.scheduled_assignments[0].entries[0].model_copy(deep=True))
    data.base_schedule.scheduled_assignments[0].entries[-1].co_teacher_id = None
    row = teacher(build_schedule_report(data))
    assert row['total_hours'] == 3 and row['lesson_entry_count'] == 4
    assert row['days'][0]['collision_periods'] == [2]
    assert next(r for r in row['rules'] if r['constraint_type'] == 'enforce_teacher_conflicts')['status'] == 'violated'
    assert teacher(build_schedule_report(data), 'T2')['missing_hours'] == 1


def test_active_room_calendar_and_rules_digest_change_with_inputs():
    data = fixture(); original = build_schedule_report(data)
    data.rooms[0].availability_enabled = True
    active = build_schedule_report(data); rows = teacher(active)['rules']
    assert active['report_basis']['rules_digest'] != original['report_basis']['rules_digest']
    assert next(r for r in rows if r['constraint_type'] == 'room_calendar:H')['status'] == 'violated'
    assert next(r for r in rows if r['constraint_id'] == 'ROOM_DISABLED')['status'] == 'violated'
    assert all(r['status'] == 'satisfied' for r in rows if r['constraint_type'] == 'subject_room:M')


def test_fairness_and_objectives_do_not_claim_causation_or_optimality():
    report = build_schedule_report(fixture())
    assert report['report_basis']['evidence_level'] == 'observed_schedule'
    reasons = ' '.join(reason for row in report['fairness']['above_average'] for reason in row['reasons'])
    assert 'ανάγκασαν' not in reasons and 'δεν ήταν πλήρως εφικτό' not in reasons
    assert 'Δεν έχει αποδειχθεί' in reasons
    assert 'Δεν υπάρχει πιστοποιημένο κάτω όριο' in teacher(report)['proof_limit']
    assert all({'key', 'label', 'enabled', 'message'} == set(row) for row in report['objectives'])
    reversed_schedule = fixture().base_schedule
    reversed_schedule.scheduled_assignments.reverse()
    assert build_schedule_report(fixture(), reversed_schedule)['report_basis']['schedule_digest'] == report['report_basis']['schedule_digest']


def test_legacy_assignment_audit_cannot_replace_selected_schedule_or_mutate_inputs():
    from src.data_models import SchoolScheduleInput as LegacyInput
    data = LegacyInput.model_validate(fixture().model_dump(mode='json'))
    before = data.model_dump_json()
    selected = data.base_schedule.model_copy(deep=True)
    selected.scheduled_assignments[0].entries = selected.scheduled_assignments[0].entries[:1]
    selected.scheduled_assignments[0].entries[0].slot.period = 6
    selected_before = selected.model_dump_json()
    report = build_schedule_report(data, selected)
    assert teacher(report)['total_hours'] == 1
    assert teacher(report)['days'][0]['lesson_periods'] == [6]
    assert report['general']['schedule_entry_count'] == 2
    assert report['gaps']['per_teacher'][0]['total_gaps'] == 2  # Co-teacher works at periods 3 and 6.
    assert data.model_dump_json() == before and selected.model_dump_json() == selected_before
    assert build_schedule_report(data)['report_basis']['schedule_digest'] != report['report_basis']['schedule_digest']


def test_native_report_loading_never_opens_state_manager_or_writes_storage(tmp_path, monkeypatch):
    import src.services.timetable_agent_control as control
    monkeypatch.chdir(tmp_path)
    def forbidden(): raise AssertionError('StateManager must not initialize for a report')
    monkeypatch.setattr(control, 'StateManager', forbidden)
    school = tmp_path / 'school_data.json'; school.write_text(fixture().model_dump_json())
    database = tmp_path / 'app_data.sqlite3'; database.write_bytes(b'UNCHANGED_SYNTHETIC_MIRROR')
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    result = control.run_control_command('schedule-report', '')
    assert result['status'] == 'ok' and result['saved'] is False
    assert teacher(result['report'])['total_hours'] == 3
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before
    school.write_text('INVALID_SYNTHETIC_DATA')
    failed = control.run_control_command('schedule-report', '')
    assert failed['status'] == 'error' and 'INVALID_SYNTHETIC_DATA' not in json.dumps(failed)
    assert database.read_bytes() == before['app_data.sqlite3']


def test_staffing_daily_minimum_preference_is_separate_from_satisfied_hard_rule():
    import runpy
    from pathlib import Path
    fixture_path = Path(__file__).parents[1] / 'solvers/test_regular_staffing_departure.py'
    data = runpy.run_path(str(fixture_path))['regular_staff_missing_fixture']()
    row = teacher(build_schedule_report(data), 'TI')
    hard = next(rule for rule in row['rules'] if rule['constraint_id'] == 'MIN5')
    preference = next(rule for rule in row['rules'] if rule['constraint_id'] == 'MIN5:staffing_minimum_preference')
    assert hard['is_hard'] and hard['status'] == 'satisfied' and hard['violation_units'] == 0
    assert not preference['is_hard'] and preference['status'] == 'violated' and preference['violation_units'] > 0
    assert preference['relation'] == 'shared'


def test_observed_participants_are_not_reconstructed_from_legacy_assignment_identity():
    from src.data_models import SchoolScheduleInput as LegacyInput
    data = LegacyInput.model_validate(fixture().model_dump(mode='json'))
    selected = data.base_schedule.model_copy(deep=True)
    selected.scheduled_assignments[0].entries = selected.scheduled_assignments[0].entries[:1]
    selected.scheduled_assignments[0].entries[0].teacher_id = 'T3'
    selected.scheduled_assignments[0].entries[0].co_teacher_id = None
    report = build_schedule_report(data, selected)
    first, co, unexpected = [teacher(report, tid) for tid in ['T1', 'T2', 'T3']]
    assert first['total_hours'] == 0 and first['missing_hours'] == 4
    assert co['total_hours'] == 1 and co['missing_hours'] == 4
    assert unexpected['total_hours'] == 1 and unexpected['assigned_hours'] == 0 and unexpected['extra_hours'] == 1
    assert next(rule for rule in unexpected['rules'] if rule['constraint_type'] == 'entry_identity')['status'] == 'violated'
    assert any(rule['constraint_id'] == 'SUB' for rule in unexpected['rules'])
    assert unexpected['staffing_deficits'] and unexpected['days'][0]['lessons'][0]['subject'] == 'Μαθηματικά'
    assert data.base_schedule.scheduled_assignments[0].entries[0].teacher_id == 'T1'
