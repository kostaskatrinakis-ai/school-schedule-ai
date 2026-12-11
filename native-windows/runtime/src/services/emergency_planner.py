"""Compatibility entry point; unsafe original-hour fallback has been removed."""
from ortools.sat.python import cp_model
from src.services.emergency_occurrences import snapshot_occurrences, schedule_of, weekly_overlay
from src.services.emergency_validation import validate_day_candidate
from src.solvers.emergency_day_model import build_day_model, read_day_solution


def build_emergency_repaired_schedule(data, day_value, absent_teacher_ids, unavailable_room_ids):
    snapshot = snapshot_occurrences(data, day_value, absent_teacher_ids, unavailable_room_ids)
    built = build_day_model(data, snapshot, absent_teacher_ids, unavailable_room_ids)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = data.solver_rules.solver_time_budget_seconds or 60
    solver.parameters.num_search_workers = 1
    status = solver.Solve(built.model)
    if status not in [cp_model.OPTIMAL, cp_model.FEASIBLE]:
        raise ValueError("Δεν υπάρχει ελεγμένη έκτακτη λύση: " + solver.StatusName(status))
    entries = read_day_solution(built, solver)
    result = validate_day_candidate(data, day_value, absent_teacher_ids, unavailable_room_ids, schedule_of(entries))
    if result["errors"]: raise ValueError("\n".join(result["errors"]))
    return weekly_overlay(data, day_value, entries)
