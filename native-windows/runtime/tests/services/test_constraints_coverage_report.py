"""Coverage is an observed, read-only check, not a solver proof."""
from types import SimpleNamespace
from src.domain.scheduling import WeeklySchedule
from src.services.constraints_coverage_report import build_constraints_coverage_report, constraints_coverage_report_payload
from tests.services.test_teacher_schedule_report import fixture


def test_all_registered_rules_and_observed_facts_without_mutation():
    data = fixture(); before = data.model_dump_json()
    report = build_constraints_coverage_report(data)
    assert data.model_dump_json() == before
    rows = report['rows']
    assert set(r.id for r in data.constraints) <= {r['constraint_id'] for r in rows}
    own = {r['constraint_id']: r for r in rows if r['teacher_id'] == 'T1'}
    assert own['NO']['status'] == 'satisfied'
    assert own['MAX']['status'] == 'violated'
    assert '3, 4' in own['MAX']['actual']
    assert 'διαφορετική τοποθέτηση είναι αδύνατη' in own['MAX']['explanation']
    assert own['DISABLED']['status'] == 'inactive'
    assert all(r['status'] == 'inactive' for r in rows if r['constraint_id'] == 'ROOM_DISABLED')
    shared = [r for r in rows if r['constraint_id'] == 'SUB']
    assert {r['teacher_id'] for r in shared} == {'T1', 'T2'}
    assert all(r['relation'] == 'shared' and r['status'] == 'violated' for r in shared)
    assert report['summary']['total'] == len(rows)


def test_missing_schedule_never_claims_satisfaction():
    data = fixture(); data.base_schedule = WeeklySchedule()
    report = build_constraints_coverage_report(data)
    assert not report['has_schedule']
    assert {r['status'] for r in report['rows']} <= {'not_evaluated', 'inactive'}


def test_endpoint_read_only_envelope_and_reject_unexpected_input():
    data = fixture(); manager = SimpleNamespace(data=data, get_validation_issue_counts=lambda: {})
    result = constraints_coverage_report_payload(state_manager=manager)
    assert result['status'] == 'ok' and result['saved'] is False
    assert result['report']['has_schedule']
    rejected = constraints_coverage_report_payload({'schedule': {}}, state_manager=manager)
    assert rejected['status'] == 'error' and rejected['saved'] is False


def test_requested_rule_semantics_are_readable_and_day_specific():
    from src.domain.constraints import TeacherConstraint, GlobalConstraint
    from src.services.constraints_coverage_report import _detail
    data = fixture()
    daily = TeacherConstraint(teacher_id='T1', constraint_type='teacher_max_gaps', desired_gaps=0, day='Tuesday')
    text = _detail(data, daily)
    assert 'Τρίτη' in text and 'μόνο την επιλεγμένη ημέρα' in text
    assert 'κάθε ημέρα του πλαισίου' not in text
    every = TeacherConstraint(teacher_id='T1', constraint_type='teacher_max_period', max_period=5)
    assert 'Κάθε ημέρα με διδασκαλία' in _detail(data, every)
    every.min_days = 2
    assert 'τουλάχιστον 2 ημέρες' in _detail(data, every)
    start = TeacherConstraint(teacher_id='T1', constraint_type='teacher_start_period', period=3)
    assert 'ακριβώς την 3η' in _detail(data, start)
    link = GlobalConstraint(constraint_type='lesson_adjacency', anchor_requirement_id='R1', adjacency_links=[dict(requirement_id='R2',order='before')])
    text = _detail(data, link)
    assert 'Μαθηματικά / Α1 / Ελένη πριν από Μουσική / Β1 / Μαρία' in text
    assert 'R1' not in text and 'R2' not in text
