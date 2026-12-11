"""Automatic balance uses actual teaching and leaves declared gap rules intact."""
import pytest
from ortools.sat.python import cp_model

from src.data_models import GlobalConstraint, TeacherConstraint
from src.domain.external_school import ExternalSchool, TeacherWorkloadTarget
from src.services.automatic_workload_balance import automatic_balance_profiles, automatic_balance_quality
from src.services.external_school_calendar import external_overview
from src.services.schedule_quality import hard_schedule_errors, schedule_quality
from src.services.timetable_agent_context import school_context, inspect_school
from src.solvers.external_school_constraints import add_workload_targets
from tests.services.test_external_school import school, external, solve


def full_week(local=16):
    data = school(local, ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'))
    external(data, 'Tuesday', [4], travel=0)
    external(data, 'Thursday', [1, 2], travel=0)
    external(data, 'Friday', [2], travel=0)
    return data


def test_profiles_use_actual_local_assignments_and_do_not_store_new_rules():
    data = full_week()
    data.teachers[0].max_weekly_hours = 99
    before = data.model_dump_json()
    profile, = automatic_balance_profiles(data)
    assert (profile['local_hours'], profile['external_hours'], profile['total_hours']) == (16, 4, 20)
    assert profile['target_floor'] == profile['target_ceiling'] == 4
    assert data.model_dump_json() == before and not data.teacher_workload_targets
    assert school_context(data)['automatic_workload_balance'] == [profile]
    assert inspect_school(data, {'collection': 'automatic_workload_balance'})['rows'] == [profile]


def test_automatic_twenty_hours_balance_without_manual_target():
    data = full_week()
    result = solve(data)
    quality = automatic_balance_quality(data, result)
    assert len(result.entries()) == 16
    assert quality['automatic_workload_cost'] == 0
    assert list(quality['automatic_workload_balance'][0]['daily_loads'].values()) == [4]*5
    assert not hard_schedule_errors(data, result)
    assert not data.constraints and not data.teacher_workload_targets
    overview = external_overview(data, schedule=result)['teachers'][0]
    assert overview['automatic_balance']['balanced']
    assert 'Οι δηλωμένοι κανόνες' in overview['automatic_balance']['message']


@pytest.mark.parametrize('kind, gaps', [('teacher_max_gaps', 0), ('teacher_desired_gaps', 1)])
def test_existing_hard_gap_requests_are_obeyed_together_with_balance(kind, gaps):
    data = school(3, ('Monday', 'Tuesday'), periods=4)
    external(data, 'Monday', [1], travel=0)
    data.constraints = [TeacherConstraint(id='GAPS', teacher_id='T', constraint_type=kind,
                                         desired_gaps=gaps, is_hard=True, weight=73)]
    before = data.model_dump_json()
    result = solve(data)
    overview = external_overview(data, schedule=result)['teachers'][0]
    assert [row['teaching_hours'] for row in overview['days']] == [2, 2]
    assert [len(row['gaps']) for row in overview['days']] == [gaps, gaps]
    assert not hard_schedule_errors(data, result)
    assert data.model_dump_json() == before


def test_nondivisible_hours_have_zero_penalty_at_the_best_integer_split():
    data = full_week(15)
    profile, = automatic_balance_profiles(data)
    assert (profile['target_floor'], profile['target_ceiling']) == (3, 4)
    result = solve(data)
    quality = automatic_balance_quality(data, result)
    assert quality['automatic_workload_cost'] == 0
    assert sorted(quality['automatic_workload_balance'][0]['daily_loads'].values()) == [3, 4, 4, 4, 4]


def test_unreachable_ideal_does_not_relax_user_rules_or_make_the_model_infeasible():
    data = school(2, ('Monday', 'Tuesday'), periods=4)
    external(data, 'Monday', [1, 2, 3, 4], travel=0)
    result = solve(data)
    quality = automatic_balance_quality(data, result)
    assert list(quality['automatic_workload_balance'][0]['daily_loads'].values()) == [4, 2]
    assert quality['automatic_workload_cost'] > 0
    assert not hard_schedule_errors(data, result)


def test_explicit_daily_target_overrides_automatic_balance():
    data = full_week()
    data.teacher_workload_targets = [TeacherWorkloadTarget(teacher_id='T', daily_hours=5, weight=61)]
    assert automatic_balance_profiles(data) == []
    assert data.teacher_workload_targets[0].weight == 61


@pytest.mark.parametrize('unknown', [False, True])
def test_only_confirmed_colocation_and_complete_teaching_activate_balance(unknown):
    data = full_week()
    if unknown:
        external(data, 'Wednesday', [], travel=0, all_day=True, teaching_hours_known=False)
    else:
        data.external_schools[0] = ExternalSchool(id='OTHER', name='Άλλο σχολείο', co_located=False, travel_periods=1)
    assert automatic_balance_profiles(data) == []


def test_days_off_and_existing_soft_gap_weights_are_preserved():
    data = full_week()
    data.constraints = [TeacherConstraint(id='OFF', teacher_id='T', constraint_type='teacher_day_off',
                                         day='Monday', is_hard=True),
                        TeacherConstraint(id='GAP', teacher_id='T', constraint_type='teacher_desired_gaps',
                                         desired_gaps=1, is_hard=False, weight=83)]
    before = data.model_dump_json()
    profile, = automatic_balance_profiles(data)
    assert profile['days'] == ['Tuesday', 'Wednesday', 'Thursday', 'Friday']
    assert profile['target_floor'] == profile['target_ceiling'] == 5
    assert data.model_dump_json() == before


def test_declared_soft_gap_request_is_optimized_with_automatic_balance():
    data = full_week()
    data.constraints = [TeacherConstraint(id='GAP', teacher_id='T', constraint_type='teacher_desired_gaps',
                                         desired_gaps=1, is_hard=False, weight=83)]
    original = data.constraints[0].model_dump_json()
    result = solve(data)
    report = schedule_quality(data, result)
    assert report['automatic_workload_cost'] == 0
    assert report['automatic_balance_preference_cost'] == 0
    assert [row['gap_count'] for row in report['teacher_days'] if row['id'] == 'T'] == [1]*5
    assert data.constraints[0].model_dump_json() == original
    assert not hard_schedule_errors(data, result)


def test_acceptance_keeps_the_same_balance_and_gap_priority_as_generation():
    from src.services.solver_continuation import improves_quality
    report = schedule_quality(full_week(), solve(full_week()))
    before = dict(report, automatic_balance_preference_cost=200, weighted_preference_cost=200)
    after = dict(report, automatic_balance_preference_cost=0, weighted_preference_cost=300)
    assert improves_quality(before, after)
    assert not improves_quality(after, before)


def test_quality_handles_school_wide_rules_alongside_teacher_gap_requests():
    data = full_week()
    data.constraints = [GlobalConstraint(id='GLOBAL', constraint_type='school_early_finish',
                                         max_period=6, min_days=1, is_hard=False, weight=23)]
    report = schedule_quality(data, solve(data))
    assert report['automatic_workload_cost'] == report['automatic_balance_preference_cost'] == 0


def test_emergency_cost_only_targets_selected_day_and_skips_absent_teacher():
    data = full_week()
    model = cp_model.CpModel()
    load = model.NewIntVar(0, 7, 'Tuesday')
    terms = add_workload_targets(model, data, {('T', 1): load}, active_day='Tuesday')
    model.Minimize(sum(terms))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 5
    assert solver.Solve(model) == cp_model.OPTIMAL
    assert solver.Value(load) == 4
    assert add_workload_targets(cp_model.CpModel(), data, {}, active_day='Tuesday', absent_teacher_ids={'T'}) == []


def test_quality_ranking_includes_automatic_balance_without_creating_a_gap_request():
    data = full_week()
    report = schedule_quality(data, solve(data))
    assert report['weight_aware_acceptance']
    assert report['automatic_workload_cost'] == 0
    assert not data.constraints
