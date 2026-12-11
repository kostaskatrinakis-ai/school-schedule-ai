"""Local worker entry point and atomically persisted feasible incumbents."""
from __future__ import annotations
import json, os, sys, time
from pathlib import Path
from collections import defaultdict
from src.data_models import SchoolScheduleInput, ReplanningRequest, PreferenceProfile, ScheduleEntry, TimeSlot, WeeklySchedule, ScheduledAssignment
from src.solvers.common import build_solve_result


def atomic_result(path, result):
    target = Path(path)
    temporary = target.with_suffix('.tmp')
    temporary.write_text(result.model_dump_json())
    os.replace(temporary, target)


def save_checkpoint(path, payload, solution, lessons, requirements, options, variables,
                    locked, shadow_ids, profile, first_feasible, started, *, durable_path=None):
    # Every callback is a full solution; the fixed-hint feasibility stage runs
    # first. The parent independently checks hard constraints before using it.
    entries = defaultdict(list)
    for identifier, values in locked.items():
        entries[identifier].extend(values)
    for lesson in lessons:
        requirement = requirements[lesson.requirement_id]
        if requirement.id in shadow_ids:
            continue
        if locked.get(requirement.id) and len(entries[requirement.id]) >= int(requirement.hours_per_week):
            continue
        for day, period, room in options.get(lesson.id, []):
            if solution.BooleanValue(variables[(lesson.id, day, period, room)]):
                entries[requirement.id].append(ScheduleEntry(
                    assignment_id=requirement.id, teacher_id=requirement.teacher_id,
                    subject_id=requirement.subject_id, section_id=requirement.section_id,
                    slot=TimeSlot(day=payload.schedule_frame.days[day], period=period+1),
                    room_id=room, co_teacher_id=requirement.co_teacher_id))
                break
    schedule = WeeklySchedule(scheduled_assignments=[ScheduledAssignment(requirement_id=k, entries=v) for k,v in entries.items()])
    result = build_solve_result(payload, schedule,
        [f'Checkpoint: first_feasible_seconds={first_feasible}, elapsed={time.monotonic()-started:.3f}s, objective={solution.ObjectiveValue()}, bound={solution.BestObjectiveBound()}.'],
        'FEASIBLE', True, 'ortools', profile)
    if result.feasible:
        if path:
            atomic_result(path, result)
        if durable_path:
            from src.services.solver_continuation import record_incumbent
            record_incumbent(durable_path, payload, schedule,
                             elapsed_seconds=time.monotonic()-started,
                             stage_diagnostic={"objective": solution.ObjectiveValue(),
                                               "best_bound": solution.BestObjectiveBound()})


def main():
    folder = Path(sys.argv[1])
    raw = json.loads((folder/'request.json').read_text())
    from src.solvers.ortools_adapter import ORToolsSolverAdapter
    result = ORToolsSolverAdapter().solve(
        SchoolScheduleInput.model_validate(raw['payload']),
        ReplanningRequest.model_validate(raw['replanning_request']) if raw['replanning_request'] else None,
        PreferenceProfile.model_validate(raw['preference_profile']) if raw['preference_profile'] else None,
        max_time_seconds=(max(0.0, float(raw['deadline'])-time.monotonic())
                          if 'deadline' in raw else raw['seconds']), random_seed=raw['seed'],
        **({"checkpoint_path": raw['checkpoint_path']} if raw.get('checkpoint_path') else {}))
    atomic_result(folder/'result.json', result)


if __name__ == '__main__':
    main()
