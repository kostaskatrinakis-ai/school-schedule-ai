"""Synthetic workflow, strict improvement and application checkpoint regressions."""
import json
from types import SimpleNamespace

import pytest

from src.data_models import Assignment, SchoolScheduleInput, TeacherConstraint, WeeklySchedule, SolveResult
from src.services.action_executor import ActionExecutionResult
from src.services.input_validator import validate_school_input, validation_issue_counts
from src.services.preference_memory import PreferenceMemory
from src.services.schedule_quality import hard_schedule_errors, schedule_quality
from src.services.solver_continuation import (WeeklySearchJob, input_fingerprint, record_incumbent,
                                               validated_checkpoint, workflow_state)
from src.services.timetable_improvement import improve_schedule_candidate
from src.services.timetable_improvement_plan import plan_improvement, validate_improvement_intent
from tests.solvers.test_quality_upgrade import fixture


class Manager:
    def __init__(self, data, folder):
        self.data = data.model_copy(deep=True)
        self.file_path = str(folder / "school_data.json")
        self.preference_memory = PreferenceMemory()
        self.saves = 0
        self.persisted = self.data.model_copy(deep=True)
    def get_validation_issues(self, *, input_data=None):
        return validate_school_input(input_data or self.data)
    def validation_issue_counts(self, *, input_data=None):
        return validation_issue_counts(self.get_validation_issues(input_data=input_data))
    def load_data(self):
        return self.persisted.model_copy(deep=True)
    def save_data(self, data):
        self.saves += 1
        self.data = data.model_copy(deep=True)
        self.persisted = self.data.model_copy(deep=True)


def gap_fixture():
    data = fixture()
    data.schedule_frame.days = data.schedule_frame.days[:1]
    data.schedule_frame.periods_per_day = 3
    data.teaching_requirements[0].hours_per_week = 2
    entry = data.base_schedule.entries_for_assignment("R1")[0].model_copy(deep=True)
    last = entry.model_copy(deep=True); last.slot.period = 3
    middle = data.base_schedule.entries_for_assignment("R2")[0].model_copy(deep=True)
    middle.slot.day = entry.slot.day; middle.slot.period = 2
    data.base_schedule = data.base_schedule.with_assignment_entries("R1", [entry, last])
    data.base_schedule = data.base_schedule.with_assignment_entries("R2", [middle])
    data.solver_rules.enforce_different_days_for_short_subjects = False
    data.solver_rules.solver_workers = 1
    data.solver_rules.solver_time_budget_seconds = 2
    data.sync_legacy_from_core()
    return data


def better_schedule(data):
    schedule = data.base_schedule.model_copy(deep=True)
    schedule.entries_for_assignment("R1")[1].slot.period = 2
    schedule.entries_for_assignment("R2")[0].slot.period = 3
    assert not hard_schedule_errors(data, schedule)
    return schedule


@pytest.fixture(autouse=True)
def isolated_archive(monkeypatch):
    import src.services.timetable_agent_control as control
    monkeypatch.setattr(control, "_archive_base_schedule_safely", lambda *a, **k: None)


def test_generate_then_improve_is_the_only_transition_for_valid_schedule(tmp_path, monkeypatch):
    import src.services.timetable_agent_control as control
    manager = Manager(fixture(), tmp_path)
    assert workflow_state(manager.data)["has_valid_schedule"]
    monkeypatch.setattr(control, "_run_solver", lambda *a, **k: pytest.fail("Create must not run again"))
    for generate in (control.generate_schedule, control.generate_schedule_candidate):
        result = generate(state_manager=manager)
        assert not result["saved"] and not result["schedule_generated"]
        assert "Βελτίωση" in result["message"]
    assert manager.saves == 0


def test_empty_schedule_allows_create_and_cannot_improve(tmp_path):
    data = fixture(); data.base_schedule = WeeklySchedule(); data.sync_legacy_from_core()
    availability = workflow_state(data)
    assert availability["can_create"] and not availability["can_improve"]
    manager = Manager(data, tmp_path)
    result = improve_schedule_candidate({"prompt": ""}, manager)
    assert not result["schedule_generated"] and manager.saves == 0


def test_new_hard_constraint_invalidates_workflow_without_deleting_schedule():
    data = fixture(); before = data.base_schedule.model_dump_json()
    data.constraints.append(TeacherConstraint(id="OFF", teacher_id="T1",
                                               constraint_type="teacher_day_off", day="Monday", is_hard=True))
    availability = workflow_state(data)
    assert not availability["has_valid_schedule"] and availability["can_create"] and availability["can_improve"]
    assert data.base_schedule.model_dump_json() == before


@pytest.mark.parametrize("changes", [
    {"enforce_assignment_coverage": False}, {"enforce_teacher_conflicts": False},
    {"solver_time_budget_seconds": 3600}, {"solver_workers": 8}, {"solver_engine": "fet"},
    {"optimize_teacher_gaps": 1}])
def test_plan_cannot_change_coverage_hard_enforcement_runtime_or_engine(changes):
    with pytest.raises(ValueError):
        validate_improvement_intent({"actions": [{"action_type": "update_solver_rules", "solver_rules": changes}]}, fixture())


@pytest.mark.parametrize("kind,field", [("delete_constraint", "constraint"), ("delete_teacher", "teacher"),
                                       ("create_assignment", "assignment"), ("generate_schedule", "solver_rules")])
def test_plan_cannot_change_records_delete_rules_or_run_solver(kind, field):
    with pytest.raises(ValueError):
        validate_improvement_intent({"actions": [{"action_type": kind, field: {"id": "T1"}}]}, fixture())


def test_plan_rejects_missing_identity_out_of_frame_and_undeclared_hardness():
    for payload in ({"teacher_id": "MISSING", "day": "Monday", "is_hard": True},
                    {"teacher_id": "T1", "day": "Monday", "period": 12, "is_hard": True},
                    {"teacher_id": "T1", "day": "Monday"}):
        with pytest.raises(ValueError):
            validate_improvement_intent({"actions": [{"action_type": "create_constraint", "constraint": {
                "constraint_type": "teacher_unavailable", **payload}}]}, fixture())


def test_unknown_extra_fields_and_unbounded_actions_rejected():
    with pytest.raises(ValueError): validate_improvement_intent({"actions": [], "shell": "echo bad"}, fixture())
    action = {"action_type": "update_solver_rules", "solver_rules": {"optimize_teacher_gaps": True}}
    with pytest.raises(ValueError): validate_improvement_intent({"actions": [action] * 13}, fixture())


def test_existing_agent_observes_then_returns_restricted_plan(tmp_path):
    manager = Manager(fixture(), tmp_path)
    class Agent:
        def __init__(self): self.calls = []
        def run_streamed(self, prompt, **kwargs):
            self.calls.append(kwargs)
            command = {"command": "inspect-school", "payload": {"collection": "teachers"}} if len(self.calls) == 1 else {
                "command": "plan-schedule-improvement", "payload": {"actions": []}}
            yield {"type": "chunk", "content": "```codex-app-control\n" + json.dumps({"commands": [command]}) + "\n```"}
    agent = Agent()
    intent, trace = plan_improvement(manager, "Δοκίμασε άλλη ισορροπία με τα ίδια δεδομένα", engine=agent)
    assert intent.actions == [] and len(agent.calls) == 2 and trace["step_limit"] == 3
    assert all(not call["network_access"] and call["sandbox_mode"] == "read-only" for call in agent.calls)
    assert manager.saves == 0


def test_planner_rejects_a_mutating_tool_command(tmp_path):
    class Agent:
        def run_streamed(self, *a, **k):
            yield {"type": "chunk", "content": '```codex-app-control\n{"commands":[{"command":"clear-schedule"}]}\n```'}
    with pytest.raises(ValueError): plan_improvement(Manager(fixture(), tmp_path), "Δοκίμασε άλλη λύση", engine=Agent())


def test_improvement_keeps_strict_incumbent_and_does_not_save(tmp_path, monkeypatch):
    import src.services.timetable_agent_control as control
    manager = Manager(fixture(), tmp_path); before = manager.data.model_dump_json(); seen = []
    def solver(_, data, execution, **kwargs):
        seen.append(data.model_copy(deep=True))
        assert kwargs["allow_best_effort_fallback"] is False
        return data, execution, True
    monkeypatch.setattr(control, "_run_solver", solver)
    result = improve_schedule_candidate({"prompt": ""}, manager)
    assert result["schedule_generated"] and seen[0].base_schedule == manager.data.base_schedule
    assert seen[0].solver_rules.enforce_assignment_coverage
    assert not result["saved"] and manager.saves == 0 and manager.data.model_dump_json() == before
    assert result["continuation"]["internal_search_resumed"] is False
    assert result["continuation"]["search_mode"] == "fresh_hinted_run"


def test_failed_improvement_preserves_accepted_baseline(tmp_path, monkeypatch):
    import src.services.timetable_agent_control as control
    manager = Manager(fixture(), tmp_path); before = manager.data.model_dump_json()
    def solver(_, data, execution, **kwargs):
        execution.errors.append("No solution")
        data.base_schedule = WeeklySchedule()
        return data, execution, False
    monkeypatch.setattr(control, "_run_solver", solver)
    result = improve_schedule_candidate({"prompt": ""}, manager)
    assert not result["schedule_generated"] and result["base_schedule"] is None
    assert manager.data.model_dump_json() == before and manager.saves == 0
    assert validated_checkpoint(tmp_path / "solver_jobs/weekly.json", manager.data) == manager.data.base_schedule


def test_cancelled_improvement_checkpoint_is_a_fresh_hinted_restart(tmp_path, monkeypatch):
    import src.services.timetable_agent_control as control
    manager = Manager(gap_fixture(), tmp_path); before = manager.data.model_dump_json()
    def cancelled(_, data, execution, *, continuation_job, **kwargs):
        record_incumbent(continuation_job.path, data, better_schedule(data), elapsed_seconds=0.1)
        raise KeyboardInterrupt()
    monkeypatch.setattr(control, "_run_solver", cancelled)
    with pytest.raises(KeyboardInterrupt): improve_schedule_candidate({"prompt": ""}, manager)
    assert manager.data.model_dump_json() == before and manager.saves == 0
    restarted = WeeklySearchJob(manager, manager.data.model_copy(deep=True))
    receipt = restarted.receipt()
    assert receipt["source"] == "checkpoint" and receipt["previous_status"] == "running"
    assert receipt["attempts"] == 2 and not receipt["internal_search_resumed"]


def test_checkpoint_never_accepts_worse_invalid_or_stale_solution(tmp_path):
    data = gap_fixture(); manager = Manager(data, tmp_path)
    job = WeeklySearchJob(manager, data)
    record_incumbent(job.path, data, better_schedule(data))
    record_incumbent(job.path, data, manager.data.base_schedule)
    best = validated_checkpoint(job.path, data, accepted_schedule=manager.data.base_schedule)
    assert schedule_quality(data, best)["teacher_gap_periods"] == 0
    corrupt = best.model_copy(deep=True); corrupt.entries()[0].slot.period = 99
    record_incumbent(job.path, data, corrupt)
    assert validated_checkpoint(job.path, data, accepted_schedule=manager.data.base_schedule) == best
    changed = manager.data.model_copy(deep=True); changed.constraints.append(TeacherConstraint(
        id="SOFT", teacher_id="T1", constraint_type="teacher_day_off", day="Monday", is_hard=False))
    assert validated_checkpoint(job.path, changed) is None
    changed = manager.data.model_copy(deep=True); changed.base_schedule = better_schedule(changed)
    changed.base_schedule.entries()[0].slot.period = 3
    assert validated_checkpoint(job.path, changed) is None


def test_workers_budget_changes_revalidate_and_reuse_schedule_but_not_search(tmp_path):
    data = gap_fixture(); manager = Manager(data, tmp_path); job = WeeklySearchJob(manager, data)
    record_incumbent(job.path, data, better_schedule(data))
    data.solver_rules.solver_workers = 8; data.solver_rules.solver_time_budget_seconds = 600
    assert validated_checkpoint(job.path, data, accepted_schedule=manager.data.base_schedule)
    restarted = WeeklySearchJob(manager, data)
    assert restarted.receipt()["configured_budget_seconds"] == 600
    assert restarted.receipt()["configured_workers"] == 8
    assert restarted.receipt()["source"] == "checkpoint"


def test_stage_bound_is_not_a_teacher_optimality_certificate(tmp_path):
    data = gap_fixture(); job = WeeklySearchJob(Manager(data, tmp_path), data)
    record_incumbent(job.path, data, better_schedule(data), stage_diagnostic={"objective": 10, "best_bound": 5})
    stage = json.loads(job.path.read_text())["stage_diagnostic"]
    assert stage["proof_scope"] == "stage_only" and not stage["usable_as_optimality_certificate"]
    assert "stage_diagnostic" not in job.receipt()


def test_accepts_only_snapshot_matched_restricted_plan(tmp_path, monkeypatch):
    import src.services.timetable_agent_control as control
    manager = Manager(fixture(), tmp_path)
    manager.data.solver_rules.optimize_teacher_gaps = False
    manager.persisted = manager.data.model_copy(deep=True)
    monkeypatch.setattr(control, "_run_solver", lambda _, data, result, **kw: (data, result, True))
    result = improve_schedule_candidate({"prompt": "Απόφυγε κενά για τους καθηγητές"}, manager)
    assert result["schedule_generated"]
    candidate = result["candidate_data"]
    accepted = control.accept_schedule_candidate_payload({"candidate_data": candidate}, state_manager=manager)
    assert accepted["saved"] and manager.saves == 1
    assert manager.data.solver_rules.optimize_teacher_gaps
    manager.data.teachers[0].name = "Changed after preview"
    rejected = control.accept_schedule_candidate_payload({"candidate_data": candidate}, state_manager=manager)
    assert rejected["status"] == "error" and not rejected["saved"] and manager.saves == 1


def test_cp_sat_checkpoint_for_single_worker_is_valid_and_isolated(tmp_path):
    from src.solvers.ortools_adapter import ORToolsSolverAdapter
    data = gap_fixture(); job = WeeklySearchJob(Manager(data, tmp_path), data)
    result = ORToolsSolverAdapter().solve(data, max_time_seconds=0.25, random_seed=job.seed,
                                         checkpoint_path=str(job.path))
    assert result.feasible and not hard_schedule_errors(data, result.schedule)
    checkpoint = validated_checkpoint(job.path, data)
    assert checkpoint is not None and not hard_schedule_errors(data, checkpoint)


def test_fingerprint_and_workflow_do_not_mutate_core_or_legacy_input():
    data = gap_fixture()
    data.base_schedule = better_schedule(data)
    original = data.base_schedule.model_dump_json()
    legacy = json.dumps([assignment.model_dump(mode="json") for assignment in data.assignments])
    input_fingerprint(data)
    workflow_state(data)
    assert data.base_schedule.model_dump_json() == original
    assert json.dumps([assignment.model_dump(mode="json") for assignment in data.assignments]) == legacy


@pytest.mark.parametrize("workers", [1, 2, 4, 8])
def test_improvement_phases_share_current_total_budget(tmp_path, monkeypatch, workers):
    import time
    import src.services.timetable_agent_control as control
    import src.services.schedule_local_improvement as local
    from src.solver_engine import SchoolScheduler
    from src.solvers.common import build_solve_result
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(time, "monotonic", lambda: clock.now)
    data = gap_fixture(); data.solver_rules.solver_time_budget_seconds = 30
    data.solver_rules.solver_workers = workers
    manager = Manager(data, tmp_path); calls = []
    def solve(scheduler):
        budget = scheduler.max_time_seconds
        calls.append((clock.now, budget))
        assert 0 < budget <= 30 - clock.now + 1e-8
        clock.now += budget
        return build_solve_result(scheduler.input, scheduler.input.base_schedule, [], "FEASIBLE", True, "ortools", None)
    def improve(data, schedule, deadline, *args):
        assert deadline <= 30 + 1e-8
        if clock.now < deadline:
            clock.now = deadline
            return better_schedule(data), {"accepted": 1}
        return schedule, {"accepted": 0}
    monkeypatch.setattr(SchoolScheduler, "solve", solve)
    monkeypatch.setattr(local, "improve_schedule_locally", improve)
    result = improve_schedule_candidate({"prompt": ""}, manager)
    assert result["schedule_generated"] and calls
    assert sum(budget for _, budget in calls) <= 30
    assert clock.now <= 30 + 1e-8
    assert manager.saves == 0


def test_corrupted_or_unknown_version_checkpoint_is_ignored(tmp_path):
    data = gap_fixture(); job = WeeklySearchJob(Manager(data, tmp_path), data)
    job.path.write_text("broken json")
    assert validated_checkpoint(job.path, data) is None
    job.path.write_text(json.dumps({"version": 100, "best_schedule": {}}))
    assert validated_checkpoint(job.path, data) is None


def test_parallel_callback_keeps_durable_checkpoint_after_temporary_folder_cleanup(tmp_path, monkeypatch):
    from src.solvers.ortools_adapter import ORToolsSolverAdapter
    monkeypatch.delenv("SCHOOL_SCHEDULE_SOLVER_WORKERS", raising=False)
    monkeypatch.delenv("SCHOOL_SCHEDULE_WORKER_CHILD", raising=False)
    data = gap_fixture(); data.solver_rules.solver_workers = 2
    job = WeeklySearchJob(Manager(data, tmp_path), data)
    result = ORToolsSolverAdapter().solve(data, max_time_seconds=10, random_seed=job.seed,
                                         checkpoint_path=str(job.path))
    assert result.feasible and not hard_schedule_errors(data, result.schedule)
    assert validated_checkpoint(job.path, data) is not None
    assert job.path.exists()


def test_agent_revision_change_rejects_plan_without_saving(tmp_path):
    manager = Manager(fixture(), tmp_path)
    class Agent:
        def run_streamed(self, *args, **kwargs):
            manager.persisted.teachers[0].name = "Concurrent edit"
            yield {"type": "chunk", "content": '```codex-app-control\n{"commands":[{"command":"plan-schedule-improvement","payload":{"actions":[]}}]}\n```'}
    with pytest.raises(ValueError):
        plan_improvement(manager, "Δοκίμασε άλλη λύση", engine=Agent())
    assert manager.saves == 0


def test_create_success_transitions_to_improve_only(tmp_path, monkeypatch):
    import src.services.timetable_agent_control as control
    source = fixture(); data = fixture(); data.base_schedule = WeeklySchedule(); data.sync_legacy_from_core()
    manager = Manager(data, tmp_path); calls = []
    def solve(_, candidate, result, **kwargs):
        calls.append(True)
        candidate.base_schedule = source.base_schedule.model_copy(deep=True)
        candidate.sync_legacy_from_core()
        return candidate, result, True
    monkeypatch.setattr(control, "_run_solver", solve)
    created = control.generate_schedule(state_manager=manager)
    assert created["saved"] and created["schedule_workflow"]["has_valid_schedule"]
    assert not control.generate_schedule(state_manager=manager)["schedule_generated"]
    assert calls == [True] and manager.saves == 1


def test_invalidated_baseline_still_survives_failed_repair(tmp_path, monkeypatch):
    import src.services.timetable_agent_control as control
    data = fixture(); data.constraints.append(TeacherConstraint(id="OFF", teacher_id="T1",
        constraint_type="teacher_day_off", day="Monday", is_hard=True))
    manager = Manager(data, tmp_path); before = manager.data.model_dump_json()
    def fail(_, candidate, result, **kwargs):
        assert not candidate.base_schedule.entries()  # No invalid full incumbent is reused.
        result.errors.append("INFEASIBLE")
        return candidate, result, False
    monkeypatch.setattr(control, "_run_solver", fail)
    result = improve_schedule_candidate({"prompt": ""}, manager)
    assert not result["schedule_generated"] and manager.saves == 0
    assert manager.data.model_dump_json() == before


def test_soft_rule_compliance_can_improve_without_worsening_existing_quality(tmp_path):
    from src.services.solver_continuation import improvement_quality, improves_quality
    data = fixture(); data.constraints.append(TeacherConstraint(id="PREF", teacher_id="T1",
        constraint_type="teacher_day_off", day="Monday", is_hard=False, weight=10))
    other = data.base_schedule.model_copy(deep=True)
    other.entries_for_assignment("R1")[0].slot.day = data.schedule_frame.days[1]
    other.entries_for_assignment("R2")[0].slot.day = data.schedule_frame.days[0]
    assert not hard_schedule_errors(data, other)
    before, after = improvement_quality(data, data.base_schedule), improvement_quality(data, other)
    assert before["soft_violation_cost"] > after["soft_violation_cost"]
    assert improves_quality(before, after) and not improves_quality(after, before)
    job = WeeklySearchJob(Manager(data, tmp_path), data)
    record_incumbent(job.path, data, other)
    assert validated_checkpoint(job.path, data) == other


def test_refine_preserves_pending_incumbent_and_origin_metadata(tmp_path, monkeypatch):
    import src.services.timetable_agent_control as control
    manager = Manager(fixture(), tmp_path); seen = []
    def solve(_, data, result, **kwargs):
        seen.append(data.base_schedule.model_dump_json())
        return data, result, True
    monkeypatch.setattr(control, "_run_solver", solve)
    first = improve_schedule_candidate({"prompt": ""}, manager)
    refined = control.refine_schedule_candidate_payload({"feedback": "Απόφυγε κενά για τους καθηγητές",
        "candidate_data": first["candidate_data"], "base_schedule": first["base_schedule"]}, state_manager=manager)
    assert refined["schedule_generated"] and len(seen) == 2 and seen[0] == seen[1]
    assert refined["candidate_data"]["_improvement_proposal"]["plan"]["actions"]
    assert not refined["saved"] and manager.saves == 0
    assert control.accept_schedule_candidate_payload({"candidate_data": refined["candidate_data"]}, state_manager=manager)["saved"]


def test_replacing_preview_schedule_at_acceptance_is_rejected(tmp_path, monkeypatch):
    import src.services.timetable_agent_control as control
    manager = Manager(fixture(), tmp_path)
    monkeypatch.setattr(control, "_run_solver", lambda _, data, result, **kw: (data, result, True))
    preview = improve_schedule_candidate({"prompt": ""}, manager)
    changed = manager.data.base_schedule.model_copy(deep=True)
    changed.entries_for_assignment("R1")[0].slot.day = manager.data.schedule_frame.days[1]
    changed.entries_for_assignment("R2")[0].slot.day = manager.data.schedule_frame.days[0]
    result = control.accept_schedule_candidate_payload({"candidate_data": preview["candidate_data"],
        "base_schedule": changed.model_dump(mode="json")}, state_manager=manager)
    assert result["status"] == "error" and not result["saved"] and manager.saves == 0


def test_leadership_change_invalidates_semantic_identity():
    data = fixture(); before = input_fingerprint(data)
    data.director_teacher_id = "T1"
    assert input_fingerprint(data) != before


def test_fet_or_missing_cp_sat_never_claims_a_hinted_search(tmp_path, monkeypatch):
    from src.solvers import base
    data = fixture(); manager = Manager(data, tmp_path)
    data.solver_rules.solver_engine = "fet"
    job = WeeklySearchJob(manager, data)
    assert job.receipt()["search_mode"] == "fresh_run"
    data.solver_rules.solver_engine = "ortools"
    monkeypatch.setattr(base, "HAS_ORTOOLS", False)
    job = WeeklySearchJob(manager, data)
    assert job.receipt()["search_mode"] == "fresh_run"
    assert not job.receipt()["internal_search_resumed"]


def test_soft_preference_cannot_transfer_shortfall_to_another_pupil_cohort():
    from src.services.solver_continuation import improvement_quality, improves_quality
    before = improvement_quality(fixture(), fixture().base_schedule)
    before.update(student_shortfall_squared=1, soft_violation_cost=10,
                  student_coverage_balance=[{"id": "A", "shortfall_squared": 0}, {"id": "B", "shortfall_squared": 1}])
    after = dict(before, soft_violation_cost=0,
                 student_coverage_balance=[{"id": "A", "shortfall_squared": 1}, {"id": "B", "shortfall_squared": 0}])
    assert not improves_quality(before, after)
