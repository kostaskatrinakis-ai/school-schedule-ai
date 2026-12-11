import pytest
from src.data_models import SchoolScheduleInput
from src.services.emergency_relaxation import relaxation_choices, relaxation_proposal, approved_input
from tests.services.test_emergency_cross_partition_input import two_partitions


@pytest.mark.parametrize('rule', [
    dict(scope='section', section_id='LANG0', constraint_type='section_early_finish', max_period=5),
    dict(scope='subject', subject_id='S', constraint_type='subject_spread'),
    dict(scope='teacher', teacher_id='TLAB0', subject_id='S', section_id='LAB0', constraint_type='teacher_consecutive_subject', min_consecutive_periods=2),
    dict(scope='global', constraint_type='lesson_adjacency', anchor_requirement_id='QLAB0', adjacency_links=[dict(requirement_id='QLAB1')]),
    dict(scope='global', constraint_type='subject_set_daily_limit', subject_ids=['S'], section_ids=['LANG0'], max_count=1),
])
def test_group_rules_cannot_be_offered_or_forged_as_approved_exceptions(rule):
    raw=two_partitions(24,7).model_dump(mode='json')
    raw['constraints'].append(dict(rule,id='GROUP_LOCK',is_hard=True,is_enabled=True))
    data=SchoolScheduleInput.model_validate(raw)
    choices=relaxation_choices(data,'Monday')
    assert 'rule:GROUP_LOCK' not in {row['id'] for row in choices}
    assert 'rule:FIRST' in {row['id'] for row in choices}
    request=dict(day='Monday')
    proposal=relaxation_proposal(data,request)
    assert 'ομάδων' in proposal['message']
    request['relaxation_approval']=dict(confirmed=True,source_digest=proposal['source_digest'],request_digest=proposal['request_digest'],selected_ids=['rule:GROUP_LOCK'])
    with pytest.raises(ValueError,match='δεν είναι διαθέσιμη'):
        approved_input(data,request)
    assert next(r for r in data.constraints if r.id=='GROUP_LOCK').is_hard
