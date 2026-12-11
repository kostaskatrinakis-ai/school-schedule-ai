import unittest
from collections import Counter
from types import SimpleNamespace

from ortools.sat.python import cp_model
from pydantic import ValidationError

from src.data_models import (Assignment, ConstraintType, Day, SchoolScheduleInput, Section, Subject,
    Teacher, TeacherConstraint, ScheduledAssignment, WeeklySchedule, TimeSlot, ScheduleEntry,
    ConstraintActionPayload, AssistantAction, AssistantIntent, ActionType)
from src.domain.constraints import unsupported_constraint_guidance
from src.services.teacher_daily_hours_target import (add_teacher_daily_hours_targets, target_hours_error,
    target_hours_description, target_hours_deviation, teaching_periods)
from src.services.constraint_compliance import evaluate_constraint_compliance
from src.services.emergency_rule_audit import audit_registered_rules
from src.services.editable_schedule_rules import extended_schedule_errors
from src.services.solver_continuation import improvement_quality
from src.services.report_rule_evidence import audit_rule_evidence
from src.services.action_executor import execute_assistant_intent
from src.services.record_editing import edited_school
from src.services.input_validator import validate_school_input
from src.solver_engine import SchoolScheduler


def school(target=5, day=None, hard=False, enabled=True):
    return SchoolScheduleInput(teachers=[Teacher(id="T1", name="Teacher"), Teacher(id="T2", name="Co-teacher")],
        subjects=[Subject(id="S1", name="Subject")], sections=[Section(id="A1", name="A1", grade="1")],
        assignments=[Assignment(id="R1", teacher_id="T1", co_teacher_id="T2", is_co_teaching=True,
            subject_id="S1", section_id="A1", hours_per_week=8)],
        days=[Day.MONDAY, Day.TUESDAY], periods_per_day=7,
        constraints=[TeacherConstraint(id="TARGET", teacher_id="T2", constraint_type=ConstraintType.TEACHER_DAILY_HOURS_TARGET,
            target_hours=target, is_hard=hard, weight=10, day=day, is_enabled=enabled)])


def timetable(mon=4, tue=4):
    return WeeklySchedule(scheduled_assignments=[ScheduledAssignment(requirement_id="R1", entries=[
        ScheduleEntry(assignment_id="R1", teacher_id="T1", co_teacher_id="T2", subject_id="S1", section_id="A1",
            slot=TimeSlot(day=day, period=p)) for day, count in [(Day.MONDAY, mon), (Day.TUESDAY, tue)]
        for p in range(1, count + 1)])])


def fixed_model(data, loads):
    model = cp_model.CpModel()
    context = SimpleNamespace(model=model, payload=data, teacher_ids={"T1", "T2"},
        teacher_daily_loads={(tid, di): count for tid in ["T1", "T2"] for di, count in enumerate(loads)},
        day_values=[d.value for d in data.schedule_frame.days], num_periods=7)
    model.Minimize(sum(add_teacher_daily_hours_targets(context)))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 3
    status = solver.Solve(model)
    return status, solver


class TeacherDailyHoursTargetTests(unittest.TestCase):
    def test_any_day_accepts_one_exact_match_not_every_day(self):
        status, solver = fixed_model(school(hard=True), [3, 5])
        self.assertEqual(status, cp_model.OPTIMAL)
        self.assertEqual(solver.ObjectiveValue(), 0)

    def test_specific_day_cannot_be_satisfied_on_another_day(self):
        status, _ = fixed_model(school(day=Day.MONDAY, hard=True), [3, 5])
        self.assertEqual(status, cp_model.INFEASIBLE)

    def test_exact_not_minimum(self):
        status, _ = fixed_model(school(hard=True), [6, 6])
        self.assertEqual(status, cp_model.INFEASIBLE)

    def test_soft_any_day_penalty_is_closest_distance_once(self):
        status, solver = fixed_model(school(), [2, 4])
        self.assertEqual(status, cp_model.OPTIMAL)
        self.assertEqual(solver.ObjectiveValue(), 10)
        _, solver = fixed_model(school(day=Day.MONDAY), [2, 4])
        self.assertEqual(solver.ObjectiveValue(), 30)

    def test_disabled_rule_is_not_enforced_or_measured(self):
        data = school(hard=True, enabled=False)
        status, solver = fixed_model(data, [4, 4])
        self.assertEqual(status, cp_model.OPTIMAL)
        self.assertEqual(solver.ObjectiveValue(), 0)
        self.assertEqual(evaluate_constraint_compliance(data, timetable()), [])
        self.assertEqual(audit_registered_rules(data, timetable()), [])

    def test_off_day_is_not_automatically_exempt(self):
        status, _ = fixed_model(school(day=Day.MONDAY, hard=True), [0, 5])
        self.assertEqual(status, cp_model.INFEASIBLE)

    def test_co_teaching_and_independent_reports_agree_with_solver(self):
        for day in [None, Day.MONDAY, Day.TUESDAY]:
            data = school(day=day)
            schedule = timetable(3, 5)
            _, solver = fixed_model(data, [3, 5])
            cost = solver.ObjectiveValue()
            compliance = evaluate_constraint_compliance(data, schedule)[0]
            audit = audit_registered_rules(data, schedule)[0]
            evidence = audit_rule_evidence(data, schedule)[0]
            self.assertEqual((compliance.total - compliance.satisfied) * 10, cost)
            self.assertEqual(audit['violation_units'] * 10, cost)
            self.assertEqual(evidence['violation_units'] * 10, cost)
            self.assertEqual(improvement_quality(data, schedule)['soft_violation_cost'], cost)
            self.assertIn('Ακριβώς 5', evidence['detail'])

    def test_independent_hard_validation_rejects_mismatch(self):
        data = school(hard=True)
        errors = extended_schedule_errors(data, timetable())
        self.assertTrue(any('στόχου διδακτικών' in error for error in errors))
        self.assertFalse(any('στόχου διδακτικών' in error for error in extended_schedule_errors(data, timetable(3, 5))))

    def test_repeated_entries_do_not_count_extra_teacher_hours(self):
        data = school()
        schedule = timetable(4, 4)
        occupied = teaching_periods(data, schedule)
        occupied['T2', 'Monday'] = [1, 2, 3, 4, 4]
        self.assertEqual(target_hours_deviation(data, data.constraints[0], occupied)[0], 1)

    def test_model_requires_positive_integer_target_and_whole_teacher_scope(self):
        for value in [None, 0, 13, 5.5, True]:
            with self.assertRaises(ValidationError):
                TeacherConstraint(teacher_id='T1', constraint_type=ConstraintType.TEACHER_DAILY_HOURS_TARGET,
                                  target_hours=value)
        with self.assertRaises(ValidationError):
            TeacherConstraint(teacher_id='T1', constraint_type=ConstraintType.TEACHER_DAILY_HOURS_TARGET,
                              target_hours=5, subject_id='S1')
        self.assertIsNone(unsupported_constraint_guidance(school().constraints[0]))

    def test_target_must_fit_school_frame_and_selected_day(self):
        data = school(target=6)
        data.schedule_frame.periods_per_day = 5
        data.sync_legacy_from_core()
        issues = validate_school_input(data)
        self.assertTrue(any(issue.code == 'invalid_teacher_daily_hours_target' for issue in issues))
        self.assertIsNotNone(target_hours_error({'constraint_type':'teacher_daily_hours_target', 'target_hours':5,
            'day':'Friday'}, {'schedule_frame': {'periods_per_day':7, 'days':['Monday','Tuesday']}}))

    def test_json_roundtrip_and_native_record_edit_preserve_target(self):
        data = school()
        copy = SchoolScheduleInput.model_validate_json(data.model_dump_json())
        self.assertEqual(copy.constraints[0].target_hours, 5)
        raw = data.model_dump(mode='json')
        changed = edited_school(raw, {'kind':'constraints', 'original':raw['constraints'][0],
            'changes':{'target_hours':6, 'day':'Tuesday'}})
        self.assertEqual(changed['constraints'][0]['target_hours'], 6)
        self.assertEqual(changed['constraints'][0]['day'], 'Tuesday')
        with self.assertRaises(ValueError):
            edited_school(raw, {'kind':'constraints', 'original':raw['constraints'][0], 'changes':{'target_hours':8}})

    def test_assistant_payload_keeps_target_and_rejects_out_of_frame(self):
        for target, expected in [(6, True), (8, False)]:
            data = school(); data.constraints = []
            intent = AssistantIntent(actions=[AssistantAction(action_type=ActionType.CREATE_CONSTRAINT,
                constraint=ConstraintActionPayload(scope='teacher', teacher_id='T1',
                    constraint_type=ConstraintType.TEACHER_DAILY_HOURS_TARGET, target_hours=target,
                    day=Day.TUESDAY, is_hard=False))])
            candidate, execution = execute_assistant_intent(data, intent)
            self.assertEqual(not bool(execution.errors), expected)
            if expected:self.assertEqual(candidate.constraints[0].target_hours, target)

    def test_known_external_teaching_counts_but_travel_does_not(self):
        from src.domain.external_school import ExternalSchool, ExternalTeaching, TeacherTravel
        data = school(day=Day.MONDAY)
        data.external_schools = [ExternalSchool(id='EXT', name='Other school', co_located=False, travel_periods=1)]
        data.external_teaching = [ExternalTeaching(id='EXT1', teacher_id='T2', school_id='EXT',
            day=Day.MONDAY, periods=[6, 7])]
        schedule = timetable(3, 5)
        occupied = teaching_periods(data, schedule)
        self.assertEqual(occupied['T2', 'Monday'], {1, 2, 3, 6, 7})
        self.assertEqual(target_hours_deviation(data, data.constraints[0], occupied)[0], 0)
        self.assertEqual(evaluate_constraint_compliance(data, schedule)[0].percentage, 100)
        self.assertEqual(audit_registered_rules(data, schedule)[0]['violation_units'], 0)
        self.assertFalse(any('στόχου διδακτικών' in e for e in extended_schedule_errors(data, schedule)))

    def test_soft_solver_moves_load_to_hit_one_day_target(self):
        data = school(target=6)
        model = cp_model.CpModel()
        loads = [model.NewIntVar(1, 7, f'load_{i}') for i in range(2)]
        model.Add(sum(loads) == 8)
        context = SimpleNamespace(model=model, payload=data, teacher_ids={'T2'},
            teacher_daily_loads={('T2', i): load for i, load in enumerate(loads)},
            day_values=['Monday', 'Tuesday'], num_periods=7)
        model.Minimize(sum(add_teacher_daily_hours_targets(context)))
        solver = cp_model.CpSolver(); solver.parameters.num_search_workers = 1
        solver.parameters.max_time_in_seconds = 3
        self.assertEqual(solver.Solve(model), cp_model.OPTIMAL)
        self.assertEqual(sorted(solver.Value(load) for load in loads), [2, 6])
        self.assertEqual(solver.ObjectiveValue(), 0)

    def test_full_scheduler_preserves_all_assignments_and_meets_selected_day(self):
        for day in [None, Day.TUESDAY]:
            data = school(target=5, day=day, hard=True)
            data.subjects = [Subject(id=f'S{i}', name=f'Subject {i}') for i in range(8)]
            data.teaching_requirements = [Assignment(id=f'R{i}', teacher_id='T1', co_teacher_id='T2',
                is_co_teaching=True, subject_id=f'S{i}', section_id='A1', hours_per_week=1) for i in range(8)]
            data.solver_rules.enforce_max_continuous = False
            data.solver_rules.avoid_student_gaps = False
            data.solver_rules.solver_time_budget_seconds = 3
            data.solver_rules.solver_workers = 1
            data.sync_legacy_from_core()
            result = SchoolScheduler(data).solve()
            self.assertTrue(result.feasible, result.diagnostics)
            entries = result.schedule.entries()
            self.assertEqual(len(entries), 8)
            self.assertEqual(Counter(e.assignment_id for e in entries), {f'R{i}':1 for i in range(8)})
            self.assertEqual(evaluate_constraint_compliance(data, result.schedule)[0].percentage, 100)
            if day:
                self.assertEqual(sum(e.slot.day == day for e in entries), 5)


if __name__ == '__main__':
    unittest.main()
