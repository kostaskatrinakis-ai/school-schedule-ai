from __future__ import annotations

import os
import sys
import time
from typing import Optional

from src.data_models import PreferenceProfile, ReplanningRequest, SchoolScheduleInput, SolveResult
from src.services.preference_scorer import score_schedule_for_preferences
from src.solvers import GreedySolverAdapter, HAS_ORTOOLS, ORToolsSolverAdapter


class SolverDependencyError(RuntimeError):
    pass


def default_solver_max_time_seconds(
    *,
    env: Optional[dict[str, str]] = None,
    python_version: Optional[tuple[int, int]] = None,
) -> float:
    values = env if env is not None else os.environ
    configured = values.get("SCHOOL_SCHEDULE_SOLVER_MAX_SECONDS")
    if configured:
        try:
            parsed = float(configured)
            if parsed > 0:
                return max(180.0, parsed)
        except ValueError:
            pass

    return 180.0


def default_solver_seed_count(*, env: Optional[dict[str, str]] = None) -> int:
    """Πόσα ανεξάρτητα CP-SAT candidates (διαφορετικό random seed) ανά solve.

    Default 1 = ίδια συμπεριφορά με πριν. Τιμές >1 δίνουν διαφορετικές εφικτές
    λύσεις, ώστε το preference reranking να έχει πραγματικές εναλλακτικές.
    """
    values = env if env is not None else os.environ
    configured = values.get("SCHOOL_SCHEDULE_SOLVER_SEEDS")
    if configured:
        try:
            parsed = int(configured)
            if parsed > 0:
                return max(1, min(parsed, 5))
        except ValueError:
            pass
    return 1


class SchoolScheduler:
    def __init__(
        self,
        input_data: SchoolScheduleInput,
        max_time_seconds: Optional[float] = None,
        preference_profile: Optional[PreferenceProfile] = None,
        replanning_request: Optional[ReplanningRequest] = None,
        checkpoint_path: Optional[str] = None,
        random_seed_base: Optional[int] = None,
    ):
        self.input = input_data
        self.max_time_seconds = (
            float(max_time_seconds)
            if max_time_seconds is not None
            else self._configured_max_time_seconds(input_data)
        )
        self.preference_profile = preference_profile
        self.replanning_request = replanning_request
        self.checkpoint_path = checkpoint_path
        self.random_seed_base = random_seed_base

    @staticmethod
    def _configured_max_time_seconds(input_data) -> float:
        # The saved UI duration is authoritative; legacy automatic settings
        # resolve to the displayed three-minute default, independently of workers.
        configured = int(getattr(getattr(input_data, "solver_rules", None), "solver_time_budget_seconds", 0) or 0)
        if configured > 0:
            return float(configured)
        return default_solver_max_time_seconds(env={})

    def _candidate_adapters(self):
        from src.solvers.fet_source import require_native_engine
        require_native_engine(self.input)
        if self.input.solver_rules.solver_engine == "fet":
            from src.solvers.fet_adapter import FETSolverAdapter
            return [FETSolverAdapter()]
        adapters = []
        if HAS_ORTOOLS:
            adapters.append(ORToolsSolverAdapter())
        # Explicit lesson blocks and their scoped exceptions to day spreading
        # are modeled by CP-SAT. A greedy candidate cannot verify that contract.
        requires_blocks = any(
            constraint.is_hard and getattr(constraint, "min_consecutive_periods", None)
            for constraint in self.input.constraints
        )
        requires_sync = any(section.parallel_group_id for section in self.input.sections)
        if not requires_blocks and not requires_sync:
            adapters.append(GreedySolverAdapter())
        elif not HAS_ORTOOLS:
            raise SolverDependencyError("Οι συνεχόμενες ώρες και ο συγχρονισμός ομάδων χρειάζονται τον ενσωματωμένο επιλυτή OR-Tools.")
        return adapters

    def _ensure_assignment_slot_keys(self, result: SolveResult) -> None:
        for requirement in self.input.teaching_requirements:
            result.assignment_slots.setdefault(requirement.id, [])

    def solve(self) -> SolveResult:
        self.input.sync_core_from_legacy()
        candidates: list[SolveResult] = []
        seed_count = default_solver_seed_count()
        deadline = time.monotonic() + max(0.0, self.max_time_seconds)
        for adapter in self._candidate_adapters():
            adapter_seeds: list[Optional[int]] = [None]
            if adapter.name == "ortools" and seed_count > 1:
                adapter_seeds = [(self.random_seed_base or 1) + seed_index for seed_index in range(seed_count)]
            elif adapter.name == "ortools" and self.random_seed_base is not None:
                adapter_seeds = [self.random_seed_base]
            for seed_index, seed in enumerate(adapter_seeds):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                adapter_budget = remaining / (len(adapter_seeds) - seed_index)
                try:
                    continuation = ({"checkpoint_path": self.checkpoint_path}
                                    if adapter.name == "ortools" and self.checkpoint_path else {})
                    result = adapter.solve(
                        payload=self.input,
                        replanning_request=self.replanning_request,
                        preference_profile=self.preference_profile,
                        max_time_seconds=adapter_budget,
                        random_seed=seed,
                        **continuation,
                    )
                except Exception as exc:
                    result = SolveResult(
                        status="ERROR",
                        feasible=False,
                        diagnostics=[f"Adapter {adapter.name} failed: {exc}"],
                        candidate_id=adapter.name,
                    )
                if seed is not None:
                    result.candidate_id = f"{adapter.name}-seed-{seed}"
                    result.diagnostics.append(f"Candidate από random seed {seed}.")
                self._ensure_assignment_slot_keys(result)
                candidates.append(result)

        ortools_infeasible = next(
            (
                candidate
                for candidate in candidates
                if str(candidate.candidate_id or "").startswith("ortools") and candidate.status == "INFEASIBLE"
            ),
            None,
        )
        strict_coverage_required = bool(self.input.solver_rules.enforce_assignment_coverage)
        if ortools_infeasible is not None and any(
            candidate.feasible and str(candidate.candidate_id or "").startswith("ortools")
            for candidate in candidates
        ):
            # Με multi-seed, ένα timeout seed δεν πρέπει να μπλοκάρει feasible seed.
            ortools_infeasible = None
        if ortools_infeasible is not None and strict_coverage_required:
            ortools_infeasible.diagnostics.append(
                "OR-Tools proved the strict hard-constraint model infeasible; greedy fallback was not used."
            )
            ortools_infeasible.sync_legacy_from_core()
            self._ensure_assignment_slot_keys(ortools_infeasible)
            return ortools_infeasible
        if ortools_infeasible is not None:
            ortools_infeasible.diagnostics.append(
                "OR-Tools could not prove a feasible soft-coverage model; evaluating best-effort fallback."
            )

        feasible_candidates = [candidate for candidate in candidates if candidate.feasible]
        if not feasible_candidates:
            failed = candidates[0] if candidates else SolveResult(status="UNKNOWN", feasible=False)
            failed.sync_legacy_from_core()
            self._ensure_assignment_slot_keys(failed)
            return failed

        def hard_constraint_violations(candidate: SolveResult) -> int:
            # Ο greedy fallback δεν μοντελοποιεί όλους τους τύπους περιορισμών·
            # candidate που παραβιάζει hard constraints δεν πρέπει να κερδίζει
            # ποτέ candidate που τους σέβεται.
            try:
                from src.services.constraint_compliance import evaluate_constraint_compliance

                compliance = evaluate_constraint_compliance(self.input, candidate.schedule)
                return sum(
                    max(0, item.total - item.satisfied)
                    for item in compliance
                    if item.is_hard
                )
            except Exception:
                return 0

        def sort_key(candidate: SolveResult):
            preference_score = score_schedule_for_preferences(
                candidate.metrics,
                candidate.score_breakdown,
                self.preference_profile,
            )
            hard_score = candidate.score_breakdown.hard_score if candidate.score_breakdown else -10_000
            soft_score = candidate.score_breakdown.soft_score if candidate.score_breakdown else -10_000
            adapter_bonus = 0.1 if str(candidate.candidate_id or "").startswith("ortools") else 0.0
            from src.services.schedule_quality import schedule_quality, quality_key
            report = schedule_quality(self.input, candidate.schedule)
            quality = quality_key(report)
            priorities = tuple(-value for value in quality) if self.input.solver_rules.optimize_daily_load_balance or report.get('weight_aware_acceptance') else ()
            return (-hard_constraint_violations(candidate), *priorities,
                    preference_score + adapter_bonus, hard_score, soft_score)

        winner = sorted(feasible_candidates, key=sort_key, reverse=True)[0]
        if len(feasible_candidates) > 1:
            winner.diagnostics.append(
                "Multiple feasible candidates evaluated and reranked using learned preferences."
            )
        else:
            winner.diagnostics.append(
                "Only one feasible candidate was available; preference memory influenced scoring only."
            )
        winner.sync_legacy_from_core()
        self._ensure_assignment_slot_keys(winner)
        return winner


def apply_solution_to_input(
    input_data: SchoolScheduleInput,
    solve_result: SolveResult,
    overwrite: bool = True,
) -> int:
    if not solve_result.feasible:
        return 0

    if overwrite:
        input_data.base_schedule = solve_result.schedule
    else:
        merged_schedule = input_data.base_schedule
        for scheduled_assignment in solve_result.schedule.scheduled_assignments:
            merged_schedule = merged_schedule.with_assignment_entries(
                scheduled_assignment.requirement_id,
                list(scheduled_assignment.entries),
            )
        input_data.base_schedule = merged_schedule

    input_data.sync_legacy_from_core()
    
    total_written = 0
    for scheduled in solve_result.schedule.scheduled_assignments:
        total_written += len(scheduled.entries)
    
    return total_written
