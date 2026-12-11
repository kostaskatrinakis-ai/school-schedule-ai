"""Supervise parallel CP-SAT outside the controlling Python process."""
from __future__ import annotations
import json, os, subprocess, sys, tempfile, time
from pathlib import Path
from src.data_models import SolveResult
from src.solvers.common import build_solve_result
from src.services.schedule_quality import hard_schedule_errors


def stop_child(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1)


def solve_parallel(payload, replanning_request, preference_profile, seconds, seed, workers, *, checkpoint_path=None):
    started = time.monotonic()
    deadline = started + max(0.0, float(seconds))
    with tempfile.TemporaryDirectory(prefix='school-solver-') as directory:
        folder = Path(directory)
        request = dict(payload=payload.model_dump(mode='json'),
                       replanning_request=replanning_request.model_dump(mode='json') if replanning_request else None,
                       preference_profile=preference_profile.model_dump(mode='json') if preference_profile else None,
                       seconds=float(seconds), deadline=deadline, seed=seed, checkpoint_path=checkpoint_path)
        (folder/'request.json').write_text(json.dumps(request))
        environment = dict(os.environ, SCHOOL_SCHEDULE_WORKER_CHILD='1',
                           SCHOOL_SCHEDULE_SOLVER_WORKERS=str(workers),
                           SCHOOL_SCHEDULE_WORKER_CHECKPOINT=str(folder/'checkpoint.json'),
                           PYTHONDONTWRITEBYTECODE='1')
        runtime = Path(__file__).resolve().parents[2]
        environment['PYTHONPATH'] = str(runtime)
        timed_out = False
        with (folder/'stderr.log').open('w') as error_log:
            process = subprocess.Popen([sys.executable, '-X', 'utf8', '-B', '-m', 'src.solvers.worker_process', str(folder)],
                                       env=environment, cwd=runtime, stdout=subprocess.DEVNULL, stderr=error_log)
            try:
                process.wait(timeout=max(0.0, deadline-time.monotonic())+3)
            except subprocess.TimeoutExpired:
                timed_out = True
            finally:
                stop_child(process)
        result = None
        for filename in ('result.json', 'checkpoint.json'):
            path = folder/filename
            if not path.exists():
                continue
            try:
                candidate = SolveResult.model_validate_json(path.read_text())
            except (ValueError, OSError):
                continue
            if candidate.feasible and replanning_request is None and hard_schedule_errors(
                    payload, candidate.schedule, require_coverage=payload.solver_rules.enforce_assignment_coverage):
                continue
            if candidate.feasible or filename == 'result.json':
                result = candidate
                if candidate.feasible:
                    break
        if result is None or (not result.feasible and timed_out):
            if replanning_request is None and not hard_schedule_errors(payload, payload.base_schedule):
                result = build_solve_result(payload, payload.base_schedule, [], 'FEASIBLE', True, 'ortools', preference_profile)
            else:
                result = SolveResult(status='UNKNOWN', feasible=False, candidate_id='ortools')
        result.diagnostics.append(f'Parallel supervision: workers={workers}, budget={seconds:.1f}s, elapsed={time.monotonic()-started:.3f}s, timed_out={timed_out}, child_exit={process.returncode}.')
        if timed_out:
            result.diagnostics.append('Ο παράλληλος solver τερματίστηκε στο εξωτερικό όριο. Διατηρήθηκε η τελευταία ελεγμένη λύση, εφόσον υπήρχε.')
        return result
