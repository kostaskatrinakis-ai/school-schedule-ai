"""Pure shared staffing policy; these tests never construct or run a solver."""
from src.data_models import SchoolScheduleInput, TeachingRequirement, Teacher
from src.services.pupil_coverage import unfilled_complementary_base_ids, minimum_pupil_errors, pupil_gap_errors


def fixture(home_hours=0, primary_hours=2, technology_hours=1):
    groups=[dict(id=gid,name=gid,grade='Α',count=count,is_teaching_group=True,
        member_section_ids=['A'],member_student_counts={'A':count},parallel_group_id='STEM',
        group_subject_ids=['IT','TECH','HOME'],
        rotation=dict(primary_subject_id='IT',subject_hours={'IT':2,'TECH':1,'HOME':1}))
        for gid,count in [('GA',13),('GB',12)]]
    requirements=[dict(id=gid+subject,teacher_id='T',subject_id=subject,section_id=gid,hours_per_week=hours)
        for gid in ['GA','GB'] for subject,hours in [('IT',primary_hours),('TECH',technology_hours),('HOME',home_hours)] if hours]
    return SchoolScheduleInput.model_validate(dict(
        sections=[dict(id='A',name='Α1',grade='Α',count=25),dict(id='U',name='Ανεπηρέαστο',grade='Α',count=25)]+groups,
        subjects=[dict(id=s,name=s) for s in ['IT','TECH','HOME']],
        teachers=[dict(id='T',name='Δοκιμή')],teaching_requirements=requirements))


def test_declared_missing_home_applies_to_affected_base_only_without_mutation():
    data=fixture();before=data.model_dump(mode='json')
    assert unfilled_complementary_base_ids(data)=={'A'}
    assert data.model_dump(mode='json')==before


def test_teacher_catalogue_entry_alone_does_not_restore_staffing():
    data=fixture();data.teachers.append(Teacher(id='TH',name='Οικιακή Οικονομία'))
    assert unfilled_complementary_base_ids(data)=={'A'}


def test_partial_then_complete_home_assignments_recalculate_exception():
    data=fixture()
    for gid in ['GA','GB']:
        data.teaching_requirements.append(TeachingRequirement(id=gid+'HOME',teacher_id='T',subject_id='HOME',section_id=gid,hours_per_week=1))
        assert unfilled_complementary_base_ids(data)==({'A'} if gid=='GA' else set())
    data.teaching_requirements=[r for r in data.teaching_requirements if r.id!='GAHOME']
    assert unfilled_complementary_base_ids(data)=={'A'}


def test_primary_shortfall_alone_is_outside_complement_exception():
    assert not unfilled_complementary_base_ids(fixture(home_hours=1,primary_hours=1))


def test_other_declared_complement_shortfall_is_recognized():
    assert unfilled_complementary_base_ids(fixture(home_hours=1,technology_hours=0))=={'A'}


def test_subject_name_without_declared_rotation_does_not_guess_exception():
    data=fixture();data.subjects[2].name='Οικιακή Οικονομία'
    for section in data.sections:section.rotation=None
    assert not unfilled_complementary_base_ids(data)


def test_zero_declared_home_hours_are_not_a_shortfall():
    data=fixture()
    for section in data.sections:
        if section.rotation:section.rotation.subject_hours['HOME']=0
    assert not unfilled_complementary_base_ids(data)


def test_multi_base_rotation_returns_actual_members_without_all_school_expansion():
    data=fixture();raw=data.model_dump(mode='json');raw.pop('assignments',None)
    raw['sections'].insert(1,dict(id='B',name='Β1',grade='Β',count=25))
    for group in raw['sections']:
        if group['id'] in ['GA','GB']:
            group['count']=25;group['member_section_ids']=['A','B']
            group['member_student_counts']={'A':13 if group['id']=='GA' else 12,'B':12 if group['id']=='GA' else 13}
    assert unfilled_complementary_base_ids(SchoolScheduleInput.model_validate(raw))=={'A','B'}


def test_optional_minimum_policy_exempts_all_affected_cohorts_but_not_gaps_or_others():
    rows=[dict(section_id=base,cohort_id=cid,name=cid,count=count,day='Monday',periods=periods,uncertain=False)
        for base,cid,count,periods in [('A','A:STEM:GA',13,[1,2,3]),('A','A:STEM:GB',12,[1,2,3,4]),('U','U',25,[1,2,3])]]
    assert len(minimum_pupil_errors(rows,5))==3  # Existing two-argument API stays strict.
    errors=minimum_pupil_errors(rows,5,data=fixture())
    assert len(errors)==1 and 'U' in errors[0]
    assert len(minimum_pupil_errors(rows,5,data=fixture(home_hours=1)))==3
    rows[0]['periods']=[1,3]
    assert any('A:STEM:GA' in message for message in pupil_gap_errors(rows))


def test_legacy_minimum_call_does_not_require_additional_row_fields():
    row=dict(name='Α1',count=25,day='Monday',periods=[1,2,3],uncertain=False)
    assert len(minimum_pupil_errors([row],5))==1
