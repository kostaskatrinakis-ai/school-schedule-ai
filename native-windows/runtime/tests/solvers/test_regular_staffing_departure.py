"""Assigned normal lessons remain intact while unstaffed complements allow departure."""
from collections import Counter
from src.data_models import SchoolScheduleInput, ScheduleEntry, Section, ReplanningRequest, Day
from src.services.emergency_occurrences import schedule_of
from src.services.pupil_coverage import pupil_schedule_rows, unfilled_complementary_base_ids, saved_pupil_messages
from src.services.schedule_quality import hard_schedule_errors
from src.services.emergency_rule_audit import audit_registered_rules
from src.services.constraint_compliance import evaluate_constraint_compliance
from src.solvers.pupil_constraints import pupil_weekly_capacity_errors
from src.solvers.ortools_adapter import ORToolsSolverAdapter


def regular_staff_missing_fixture(full_staff=False):
    days=['Monday','Tuesday','Wednesday'];reqs=[];entries=[]
    groups=[dict(id=gid,name='Ομάδα '+gid,grade='Α',count=count,is_teaching_group=True,
        member_section_ids=['A'],member_student_counts={'A':count},parallel_group_id='ROT',
        group_subject_ids=['IT','TECH','HOME'],rotation=dict(primary_subject_id='IT',subject_hours={'IT':2,'TECH':1,'HOME':1},separate_primary_hours=True))
        for gid,count in [('GA',13),('GB',12)]]
    for period in range(1,5 if full_staff else 4):
        rid=f'C{period}';reqs.append(dict(id=rid,teacher_id='T0',subject_id='SH',section_id='A',hours_per_week=3,room_id='R1'))
        entries.extend(ScheduleEntry(assignment_id=rid,teacher_id='T0',subject_id='SH',section_id='A',room_id='R1',slot=dict(day=day,period=period)) for day in days)
    lessons=[('GA','IT','TI','Monday',5 if full_staff else 4),
        ('GB','TECH','TT','Monday',5 if full_staff else 4),
        ('GB','IT','TI','Monday',6 if full_staff else 5),
        ('GA','IT','TI','Tuesday' if full_staff else 'Wednesday',5 if full_staff else 4),
        ('GB','IT','TI','Wednesday' if full_staff else 'Tuesday',5 if full_staff else 4),
        ('GA','TECH','TT','Wednesday' if full_staff else 'Tuesday',5 if full_staff else 4)]
    if full_staff:lessons += [('GA','HOME','TH','Monday',6),('GB','HOME','TH','Tuesday',5)]
    counts=Counter((gid,subject,teacher) for gid,subject,teacher,_,_ in lessons)
    for (gid,subject,teacher),hours in counts.items():
        reqs.append(dict(id=gid+subject,teacher_id=teacher,subject_id=subject,section_id=gid,hours_per_week=hours,room_id='R1' if gid=='GA' else 'R2'))
    entries.extend(ScheduleEntry(assignment_id=gid+subject,teacher_id=teacher,subject_id=subject,section_id=gid,room_id='R1' if gid=='GA' else 'R2',slot=dict(day=day,period=period))
        for gid,subject,teacher,day,period in lessons)
    data=SchoolScheduleInput.model_validate(dict(school_name='UIQA REGULAR STAFFING',schedule_frame=dict(days=days,periods_per_day=7),
        teachers=[dict(id=t,name=t,max_hours_per_week=30) for t in ['T0','TI','TT','TH']],subjects=[dict(id=s,name=s) for s in ['SH','IT','TECH','HOME']],
        sections=[dict(id='A',name='UIQA Α1',grade='Α',count=25)]+groups,rooms=[dict(id=r,name=r,capacity=25) for r in ['R1','R2']],teaching_requirements=reqs,
        constraints=[dict(id='MIN5',scope='global',constraint_type='school_early_finish',max_period=6,min_days=1,min_daily_periods=5,is_hard=True)],
        solver_rules=dict(solver_workers=1,solver_time_budget_seconds=2,enforce_teacher_daily_presence=False,enforce_max_continuous=False,enforce_different_days_for_short_subjects=False,avoid_student_gaps=False),
        base_schedule=schedule_of(entries).model_dump(mode='json')))
    data.sync_legacy_from_core();return data


def test_regular_idle_three_partner_four_passes_both_validators_and_preserves_all_hours():
    data=regular_staff_missing_fixture();before=data.model_dump(mode='json')
    rows,errors=pupil_schedule_rows(data,data.base_schedule);assert not errors
    assert {r['cohort_id']:r['periods'] for r in rows if r['day']=='Wednesday'}=={'A:ROT:GA':[1,2,3,4],'A:ROT:GB':[1,2,3]}
    assert not pupil_weekly_capacity_errors(data)
    assert not hard_schedule_errors(data,data.base_schedule)
    audit=audit_registered_rules(data,data.base_schedule)
    assert all(r['violation_units']==0 for r in audit if r['is_hard'])
    assert audit[0]['minimum_preference_units']>0
    assert Counter(e.assignment_id for e in data.base_schedule.entries())=={r.id:r.hours_per_week for r in data.teaching_requirements}
    assert data.model_dump(mode='json')==before


def test_compliance_and_saved_warnings_label_staffing_target_without_false_hard_failure():
    data=regular_staff_missing_fixture()
    rows=evaluate_constraint_compliance(data,data.base_schedule)
    preference=next(r for r in rows if r.constraint_id.endswith(':daily_minimum_preference'))
    assert not preference.is_hard and preference.total==3 and preference.satisfied==0
    assert not any(r.is_hard and r.satisfied<r.total for r in rows)
    assert not saved_pupil_messages(data)


def test_missing_staffing_never_masks_unaffected_class_minimum():
    data=regular_staff_missing_fixture();data.sections.append(Section(id='U',name='Ανεπηρέαστο',grade='Α',count=25))
    assert any('Ανεπηρέαστο' in message for message in pupil_weekly_capacity_errors(data))
    report=evaluate_constraint_compliance(data,data.base_schedule)
    strict=next(r for r in report if r.constraint_id.endswith(':daily_minimum'))
    assert strict.is_hard and strict.total==3 and strict.satisfied==0
    assert any('Ανεπηρέαστο' in message for message in hard_schedule_errors(data,data.base_schedule))


def gap_candidate(data):
    schedule=data.base_schedule.model_copy(deep=True)
    for entry in schedule.entries():
        if entry.slot.day.value=='Wednesday' and entry.slot.period>=2:entry.slot.period+=1
    return schedule


def test_staffing_policy_keeps_internal_gaps_hard_even_when_old_toggle_is_off():
    data=regular_staff_missing_fixture();bad=gap_candidate(data)
    assert data.solver_rules.avoid_student_gaps is False
    errors=hard_schedule_errors(data,bad)
    assert any('κενό μαθητών' in message for message in errors)
    assert not any('Ακάλυπτη ώρα' in message for message in errors)


def test_no_later_base_lesson_after_uncovered_rotation_even_if_departing_group_has_no_gap():
    data=regular_staff_missing_fixture();bad=data.base_schedule.model_copy(deep=True)
    entry=next(e for e in bad.entries() if e.assignment_id=='GATECH');entry.slot.day=Day.WEDNESDAY;entry.slot.period=5
    assert any('τελευταία πραγματική ώρα' in message for message in hard_schedule_errors(data,bad))


def test_staffing_policy_does_not_drop_available_lessons_to_make_short_day():
    data=regular_staff_missing_fixture();bad=data.base_schedule.model_copy(deep=True)
    bad.scheduled_assignments=[r for r in bad.scheduled_assignments if r.requirement_id!='GBIT']
    assert any('Δεν καλύπτονται ακριβώς οι πραγματικές αναθέσεις' in message for message in hard_schedule_errors(data,bad))


def test_full_staffing_restores_strict_minimum_and_both_actual_home_lessons():
    data=regular_staff_missing_fixture(full_staff=True)
    assert not unfilled_complementary_base_ids(data)
    assert not pupil_weekly_capacity_errors(data)
    assert not hard_schedule_errors(data,data.base_schedule)
    assert all(r['violation_units']==0 for r in audit_registered_rules(data,data.base_schedule) if r['is_hard'])
    assert len([e for e in data.base_schedule.entries() if e.subject_id=='HOME'])==2
    assert min(len(row['periods']) for row in pupil_schedule_rows(data,data.base_schedule)[0])==5
    assert next(r for r in evaluate_constraint_compliance(data,data.base_schedule) if r.constraint_id.endswith(':daily_minimum')).is_hard


def test_regular_solver_accepts_pinned_staff_missing_three_four_day_with_all_assignments():
    data=regular_staff_missing_fixture()
    pins=ReplanningRequest(base_schedule=data.base_schedule,affected_day='Wednesday',locked_entries=data.base_schedule.entries())
    result=ORToolsSolverAdapter().solve(data,replanning_request=pins,max_time_seconds=2,random_seed=1)
    assert result.feasible,result.diagnostics
    assert Counter(e.assignment_id for e in result.schedule.entries())=={r.id:r.hours_per_week for r in data.teaching_requirements}
    assert not hard_schedule_errors(data,result.schedule)


def test_regular_solver_rejects_pinned_internal_gap_despite_staffing_preference():
    data=regular_staff_missing_fixture();bad=gap_candidate(data)
    pins=ReplanningRequest(base_schedule=bad,affected_day='Wednesday',locked_entries=bad.entries())
    result=ORToolsSolverAdapter().solve(data,replanning_request=pins,max_time_seconds=2)
    assert result.status=='INFEASIBLE'


def test_regular_solver_full_staffed_day_stays_valid_without_departure_exception():
    data=regular_staff_missing_fixture(full_staff=True)
    pins=ReplanningRequest(base_schedule=data.base_schedule,affected_day='Wednesday',locked_entries=data.base_schedule.entries())
    result=ORToolsSolverAdapter().solve(data,replanning_request=pins,max_time_seconds=2)
    assert result.feasible,result.diagnostics
    assert not hard_schedule_errors(data,result.schedule)
