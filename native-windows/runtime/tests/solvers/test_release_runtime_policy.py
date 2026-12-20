from src.solver_engine import SchoolScheduler, default_solver_max_time_seconds
from src.solvers.ortools_adapter import default_ortools_worker_count


def test_python312_release_runtime_defaults_are_bounded_for_packaging():
    assert default_ortools_worker_count(env={}, python_version=(3, 12), cpu_count=8) == 1
    assert default_solver_max_time_seconds(env={}, python_version=(3, 12)) == 180.0


def test_legacy_python_defaults_keep_parallel_speed_path():
    assert default_ortools_worker_count(env={}, python_version=(3, 9), cpu_count=12) == 8
    assert default_solver_max_time_seconds(env={}, python_version=(3, 9)) == 180.0


def test_solver_runtime_env_overrides_are_respected():
    assert default_ortools_worker_count(env={"SCHOOL_SCHEDULE_SOLVER_WORKERS": "1"}, python_version=(3, 9), cpu_count=12) == 1
    assert default_ortools_worker_count(env={"SCHOOL_SCHEDULE_SOLVER_WORKERS": "3"}, python_version=(3, 12)) == 3
    assert default_ortools_worker_count(env={"SCHOOL_SCHEDULE_SOLVER_WORKERS": "99"}, python_version=(3, 12)) == 8
    assert default_solver_max_time_seconds(env={"SCHOOL_SCHEDULE_SOLVER_MAX_SECONDS": "12.5"}, python_version=(3, 12)) == 180.0


def test_explicit_scheduler_time_limit_is_preserved():
    scheduler = SchoolScheduler(object(), max_time_seconds=7.0)
    assert scheduler.max_time_seconds == 7.0
