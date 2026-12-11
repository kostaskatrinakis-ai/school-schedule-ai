from __future__ import annotations

from typing import Optional, Protocol

from src.data_models import PreferenceProfile, ReplanningRequest, SchoolScheduleInput, SolveResult

try:
    from ortools.sat.python import cp_model  # noqa: F401

    HAS_ORTOOLS = True
except ImportError:
    HAS_ORTOOLS = False


class SolverAdapter(Protocol):
    name: str

    def solve(
        self,
        payload: SchoolScheduleInput,
        replanning_request: Optional[ReplanningRequest] = None,
        preference_profile: Optional[PreferenceProfile] = None,
        max_time_seconds: float = 20.0,
    ) -> SolveResult:
        ...
