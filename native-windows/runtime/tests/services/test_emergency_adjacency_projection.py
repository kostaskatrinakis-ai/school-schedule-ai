import src
from collections import Counter
import pytest
from src.data_models import SchoolScheduleInput, EmergencyPlan
from src.domain.constraints import GlobalConstraint
from src.services.emergency_occurrences import snapshot_occurrences, schedule_of
from src.services.emergency_rule_projection import project_emergency_adjacency_rules
from src.services.emergency_workflow import generate_emergency, checked_plan
from src.services.emergency_validation import validate_day_candidate
from tests.services.test_emergency_absent_sections import mixed_fixture, Manager


def linked_fixture(day=None, hard=True):
    data=mixed_fixture()
    data.constraints.append(GlobalConstraint(id='ADJ',scope='global',constraint_type='lesson_adjacency',
        day=day,is_hard=hard,anchor_requirement_id='QF',
        adjacency_links=[dict(requirement_id='QA',order='either'),dict(requirement_id='QSA',order='either')]))
    data.solver_rules.enforce_teacher_daily_presence=False
    return data


def test_one_cancelled_endpoint_retains_other_link_and_fixed_weekday_match():
    data=linked_fixture()
    # Cancel only Monday's QA: source fixture still has Tuesday QA, so the
    # registered weekly link stays applicable and Tuesday remains unchanged.
    snapshot=snapshot_occurrences(data,'Monday',['TA'],[])
    projected,changes=project_emergency_adjacency_rules(data,snapshot)
    assert len(changes)==1
    assert len(projected.constraints[-1].adjacency_links)==1
    assert changes[0]['original_anchor']['day']=='Monday'
    assert len(data.constraints[-1].adjacency_links)==2


@pytest.mark.parametrize('hard',[True,False])
def test_day_scoped_missing_anchor_suspends_links_for_teacher_absence(hard):
    data=linked_fixture('Monday',hard)
    data.constraints[-1].adjacency_links=data.constraints[-1].adjacency_links[:1]
    snapshot=snapshot_occurrences(data,'Monday',['TF','EAE'],[])
    projected,changes=project_emergency_adjacency_rules(data,snapshot)
    assert len(changes)==1 and not any(r.id=='ADJ' for r in projected.constraints)
    assert all(c['cancelled_endpoint_occurrences'][0]['assignment_id']=='QF' for c in changes)
    assert len(data.constraints[-1].adjacency_links)==1
    result=generate_emergency(dict(day='Monday',absent_teacher_ids=['TF','EAE'],time_budget_seconds=3),Manager(data))
    assert result['status']=='ok'
    audit = result['emergency_plan']['validation']
    assert len(audit['adjacency_adjustments']) == (1 if hard else 0)
    if not hard:
        assert any(row.get('rule_id') == 'ADJ' for row in audit['ignored_preferences'])


def test_both_present_endpoints_remain_hard_and_validator_rejects_broken_adjacency():
    data=linked_fixture('Monday')
    snapshot=snapshot_occurrences(data,'Monday',[],[])
    projected,changes=project_emergency_adjacency_rules(data,snapshot)
    assert len(projected.constraints[-1].adjacency_links)==1
    assert changes[0]['reason']=='preexisting_adjacency'
    # Both links need distinct anchors; only one QF exists Monday. Preserve a
    # maximum proven original match and explicitly report the inherited deficit.
    result=generate_emergency(dict(day='Monday',absent_teacher_ids=['EAE'],time_budget_seconds=3),Manager(data))
    assert result['status']=='ok'
    assert any(row['reason']=='preexisting_adjacency' for row in result['emergency_plan']['validation']['inherited_deviations'])
    # A single surviving hard link also remains independently validated.
    data.constraints[-1].adjacency_links=data.constraints[-1].adjacency_links[:1]
    result=generate_emergency(dict(day='Monday',absent_teacher_ids=['EAE'],time_budget_seconds=3),Manager(data))
    assert result['status']=='ok'
    plan=EmergencyPlan.model_validate(result['emergency_plan'])
    changed=plan.model_copy(deep=True)
    entries=changed.repaired_schedule.entries()
    # Original A occupies periods1/2/3; swapping QA and QSA keeps every pupil,
    # teacher and room occupied but violates an ordered hard adjacency.
    data.constraints[-1].adjacency_links[0].order='after'
    fresh=generate_emergency(dict(day='Monday',absent_teacher_ids=['EAE'],time_budget_seconds=3),Manager(data))
    assert fresh['status']=='ok'
    plan=EmergencyPlan.model_validate(fresh['emergency_plan'])
    entries=plan.repaired_schedule.entries()
    qa=next(e for e in entries if e.assignment_id=='QA');qs=next(e for e in entries if e.assignment_id=='QSA')
    qa.slot.period,qs.slot.period=qs.slot.period,qa.slot.period
    report=validate_day_candidate(data,'Monday',['EAE'],[],schedule_of(entries))
    assert any('υποχρεωτικός κανόνας' in e for e in report['errors'])


def test_surviving_anchor_on_another_day_does_not_create_phantom_selected_day_endpoint():
    data=linked_fixture()
    # QA now occurs only Monday. QF has both days. QSA retains Tuesday's match.
    entries=[e for e in data.base_schedule.entries() if not (e.assignment_id=='QA' and e.slot.day.value=='Tuesday')]
    data.base_schedule=schedule_of(entries)
    snapshot=snapshot_occurrences(data,'Monday',['TF','EAE'],[])
    projected,changes=project_emergency_adjacency_rules(data,snapshot)
    assert [l.requirement_id for l in projected.constraints[-1].adjacency_links]==['QSA']
    assert len(changes)==1 and changes[0]['target_requirement_id']=='QA'
    assert changes[0]['original_anchor']['day']=='Monday'


def test_inconsistent_original_missing_endpoint_is_not_silently_ignored():
    data=linked_fixture('Monday')
    data.constraints[-1].adjacency_links[0].requirement_id='NONEXISTENT'
    snapshot=snapshot_occurrences(data,'Monday',['TF','EAE'],[])
    projected,changes=project_emergency_adjacency_rules(data,snapshot)
    # No original co-occurrence exists for the malformed link, so it remains
    # strict; only the valid original link affected by absence is suspended.
    assert [l.requirement_id for l in projected.constraints[-1].adjacency_links]==['NONEXISTENT','QSA']
    assert not changes


def test_original_matching_maximizes_surviving_pairs_without_reusing_anchor():
    from itertools import product
    from random import Random
    from src.services.emergency_rule_projection import _maximum_surviving_original_matching
    random=Random(42)
    for count in range(1,5):
        for _ in range(20):
            anchors=[('Monday',p) for p in range(1,count+2)]
            options=[{a:dict(anchor=a,target=('Monday',a[1]+1),survives=bool(random.randrange(2)))
                      for a in anchors if random.randrange(3)} for _ in range(count)]
            possible=[p for p in product(*(row.keys() for row in options)) if len(set(p))==count]
            actual=_maximum_surviving_original_matching(options)
            if not possible:
                assert actual is None
            else:
                expected=max(sum(options[i][a]['survives'] for i,a in enumerate(p)) for p in possible)
                assert actual is not None and sum(p['survives'] for p in actual.values())==expected
                assert len({p['anchor'] for p in actual.values()})==count
