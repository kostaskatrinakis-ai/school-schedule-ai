import json
import sqlite3
from collections import defaultdict
from unittest.mock import patch
import pytest
from src.services.pupil_membership import explicit_membership_errors, parse_numbers
from src.services.pupil_membership_editor import pupil_memberships
from src.services.pupil_coverage import pupil_schedule_rows
from src.services.emergency_workflow import generate_emergency, checked_plan
from src.data_models import EmergencyPlan
from tests.services.test_emergency_day_repair import MemoryManager
from tests.services.test_emergency_cross_partition_input import two_partitions, DAYS


def with_memberships(data, variant):
    count = data.sections[0].count
    for family in ['LANG', 'LAB']:
        order = list(range(1, count + 1))
        if family == 'LAB':
            if variant == 'reversed': order.reverse()
            if variant == 'interleaved': order = order[::2] + order[1::2]
        offset = 0
        for group in [s for s in data.sections if s.parallel_group_id == family]:
            group.member_student_numbers = {'BASE': sorted(order[offset:offset+group.count])}
            offset += group.count
    return data


def independent_pupil_review(data, plan):
    """Oracle enumerates each pupil; never uses production cohort construction."""
    absent = set(plan.absent_teacher_ids)
    base = data.sections[0]
    sections = {s.id:s for s in data.sections}
    timetable = defaultdict(set)
    for e in plan.repaired_schedule.entries():
        assert e.teacher_id not in absent
        assert 1 <= e.slot.period <= 7
        members = sections[e.section_id].member_student_numbers['BASE']
        for number in members:
            assert e.slot.period not in timetable[number], ('double booking',number,e)
            timetable[number].add(e.slot.period)
    rows, errors = pupil_schedule_rows(data, plan.repaired_schedule)
    assert not errors
    for r in rows:
        if r['day'] == plan.day.value:
            for number in r['student_numbers']:
                assert r['periods'] == sorted(timetable[number])
    warnings = defaultdict(int)
    for gap in plan.supervision_gaps:
        warnings[gap['period']] += gap['student_count']
    end = max((p for periods in timetable.values() for p in periods), default=0)
    for period in range(1, end + 1):
        assert warnings[period] == sum(period not in timetable[n] for n in range(1,base.count+1))


@pytest.mark.parametrize('day', DAYS)
@pytest.mark.parametrize('count', [18,23,31])
@pytest.mark.parametrize('periods', [5,6,7])
@pytest.mark.parametrize('variant', ['aligned','reversed','interleaved'])
def test_known_cross_partition_absences_have_exact_practical_coverage(day,count,periods,variant):
    data = with_memberships(two_partitions(count,periods), variant)
    assert not explicit_membership_errors(data)
    before = data.model_dump_json()
    result = generate_emergency(dict(day=day,absent_teacher_ids=['TLANG1','TLAB1'],
        allow_day_extension=True,time_budget_seconds=3,solver_workers=1),MemoryManager(data))
    assert result['status'] == 'ok',result
    plan = checked_plan(data,EmergencyPlan.model_validate(result['emergency_plan']))
    independent_pupil_review(data,plan)
    assert data.model_dump_json() == before


@pytest.mark.parametrize('text', ['1-3,3', '0', '20', '4-2', '1.5', 'x', '1--3'])
def test_number_parser_rejects_bad_declarations(text):
    with pytest.raises(ValueError): parse_numbers(text,18)


def test_atomic_editor_checks_counts_overlap_staleness_and_preserves_storage(tmp_path):
    data = two_partitions(18,7)
    path = tmp_path/'school_data.json';path.write_text(data.model_dump_json())
    loaded = pupil_memberships(dict(base_id='BASE'),path)
    request = dict(action='save',base_id='BASE',expected_revision=loaded['expected_revision'],
        memberships=dict(LANG0='1-9',LANG1='10-18',LAB0='1-6',LAB1='7-18'))
    before = path.read_bytes()
    for changes in [dict(LANG0='1-8'),dict(LANG1='9-17'),dict(LAB0='1-5,19')]:
        invalid = {**request,'memberships':{**request['memberships'],**changes}}
        assert pupil_memberships(invalid,path)['status'] == 'error'
        assert path.read_bytes() == before
    saved = pupil_memberships(request,path)
    assert saved['saved'],saved
    stored = json.loads(path.read_text())
    assert stored['base_schedule'] == json.loads(before)['base_schedule']
    assert stored['sections'][1]['member_student_numbers'] == {'BASE':list(range(1,10))}
    with sqlite3.connect(tmp_path/'app_data.sqlite3') as connection:
        value = connection.execute('SELECT member_student_numbers FROM sections WHERE id=?',('LANG0',)).fetchone()[0]
        assert json.loads(value) == {'BASE':list(range(1,10))}
    assert pupil_memberships(request,path)['status'] == 'error'
    fresh = {**request,'expected_revision':saved['expected_revision']}
    with patch('src.services.school_data_store.sync_app_database',side_effect=RuntimeError('write failure')):
        frozen = path.read_bytes()
        assert pupil_memberships(fresh,path)['status'] == 'error'
        assert path.read_bytes() == frozen


@pytest.mark.parametrize('variant,expected',[('reversed','ok'),('aligned','needs_attention')])
def test_different_partitions_share_a_period_only_when_no_pupil_overlaps(variant,expected):
    from src.domain.entities import Room
    from src.services.emergency_occurrences import schedule_of
    data = with_memberships(two_partitions(18,7),variant)
    data.rooms.append(Room(id='EXTRA',name='Ανεξάρτητη αίθουσα',capacity=30))
    for r in data.teaching_requirements:
        if r.section_id == 'LAB0': r.room_id = 'EXTRA'
    entries = data.base_schedule.entries()
    for e in entries:
        if e.section_id == 'LAB0': e.room_id = 'EXTRA'
    data.base_schedule = schedule_of(entries)
    data.sync_legacy_from_core()
    result = generate_emergency(dict(day='Monday',absent_teacher_ids=['TLANG1','TLAB1'],
        absent_teacher_periods={'TLAB0':[2,3,4,5,6,7]},allow_day_extension=True,
        time_budget_seconds=3,solver_workers=1),MemoryManager(data))
    assert result['status'] == expected,result
    if expected == 'ok':
        plan=checked_plan(data,EmergencyPlan.model_validate(result['emergency_plan']))
        assert {e.slot.period for e in plan.repaired_schedule.entries()} == {1}
        independent_pupil_review(data,plan)
    else: assert result['solver_status'] == 'INFEASIBLE'


def test_cancelled_minimums_follow_each_pupil_in_both_partitions():
    from src.domain.constraints import GlobalConstraint
    data=with_memberships(two_partitions(18,7),'aligned')
    data.constraints.append(GlobalConstraint(id='MINIMUM',scope='global',constraint_type='school_early_finish',min_daily_periods=2,is_hard=True))
    result=generate_emergency(dict(day='Monday',absent_teacher_ids=['TLANG1','TLAB1'],allow_day_extension=True,time_budget_seconds=3),MemoryManager(data))
    assert result['status']=='ok',result
    plan=checked_plan(data,EmergencyPlan.model_validate(result['emergency_plan']))
    independent_pupil_review(data,plan)
    adjustments=plan.validation['daily_minimum_adjustments']
    assert {r['effective_minimum'] for r in adjustments if r['day']=='Monday'}=={0,1}
    assert all(r['cohort_id']!='BASE:pupils:1,2,3,4,5,6' for r in adjustments)


def test_supervision_distinguishes_departed_pupils_when_the_whole_class_is_free():
    from src.services.emergency_supervision import supervision_report
    data=with_memberships(two_partitions(18,7),'aligned')
    rows=[dict(section_id='BASE',cohort_id='a',name='A',count=9,day='Monday',periods=[1],uncertain=False),
          dict(section_id='BASE',cohort_id='b',name='B',count=9,day='Monday',periods=[3],uncertain=False)]
    report=supervision_report(data,rows,'Monday')
    assert {(r['kind'],r['student_count']) for r in report if r['period']==2}=={('early_finish',9),('gap_before_lesson',9)}


def test_exact_membership_weekly_constraints_and_native_storage_paths():
    from ortools.sat.python import cp_model
    from src.solvers.pupil_constraints import regular_pupil_plan,add_pupil_working
    from src.services.section_identity import prepare_section_rows
    from src.services.excel_export import export_sections
    from io import BytesIO
    from openpyxl import load_workbook
    data=with_memberships(two_partitions(18,7),'reversed')
    partitions,plan=regular_pupil_plan(data)
    model=cp_model.CpModel()
    working=add_pupil_working(model,data,{('LANG0',0,0):1,('LAB0',0,0):1},partitions,plan)
    solver=cp_model.CpSolver();assert solver.Solve(model)==cp_model.OPTIMAL
    for r in partitions.exact['BASE']:
        assert solver.Value(working[r['cohort_id'],0,0])==int(bool({'LANG0','LAB0'} & set(r['group_ids'])))
    rows=prepare_section_rows([s.model_dump() for s in data.sections])
    assert rows[1]['member_student_numbers']==data.sections[1].member_student_numbers
    workbook=load_workbook(BytesIO(export_sections(data)))
    values=list(workbook.active.values);column=values[0].index('member_student_numbers')
    assert json.loads(values[2][column])==data.sections[1].member_student_numbers


def test_optional_membership_schema_preserves_existing_emergency_source_digests():
    import hashlib
    from src.services.emergency_occurrences import source_digest
    data=two_partitions(18,7);raw=data.model_dump(mode='json')
    keys=['base_schedule','schedule_frame','teachers','subjects','sections','rooms','teaching_requirements','constraints','solver_rules','director_teacher_id','deputy_teacher_id']
    for section in raw['sections']:section.pop('member_student_numbers')
    old=hashlib.sha256(json.dumps({k:raw.get(k) for k in keys},sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    assert source_digest(data)==old
    with_memberships(data,'aligned');assert source_digest(data)!=old
