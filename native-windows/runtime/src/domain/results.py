from typing import Optional

from pydantic import BaseModel, Field, StrictInt, StrictBool

from src.domain.enums import ConstraintScope, ConstraintType, Day, ReviewSeverity, ValidationSeverity
from src.domain.scheduling import WeeklySchedule


class ValidationIssue(BaseModel):
    code: str
    message: str
    severity: ValidationSeverity = ValidationSeverity.ERROR
    related_ids: list[str] = Field(default_factory=list)


class ConstraintViolation(BaseModel):
    constraint_id: Optional[str] = None
    constraint_type: Optional[ConstraintType] = None
    scope: Optional[ConstraintScope] = None
    related_entity_ids: list[str] = Field(default_factory=list)
    message: str
    severity: ValidationSeverity = ValidationSeverity.ERROR


class ScheduleMetrics(BaseModel):
    total_requirements: int = 0
    scheduled_requirements: int = 0
    unscheduled_requirements: int = 0
    teacher_conflicts: int = 0
    section_conflicts: int = 0
    room_conflicts: int = 0
    fairness_score: float = 0.0
    gap_score: float = 0.0
    load_balance_score: float = 0.0


class ScoreBreakdown(BaseModel):
    hard_score: int = 0
    soft_score: int = 0
    teacher_gap_penalty: int = 0
    section_gap_penalty: int = 0
    load_balance_penalty: int = 0
    fairness_penalty: int = 0
    room_penalty: int = 0
    first_last_period_penalty: int = 0


class ReplanningMetrics(BaseModel):
    preserved_entries: int = 0
    changed_entries: int = 0
    cancelled_entries: int = 0
    added_entries: int = 0
    teacher_disruption_score: float = 0.0
    section_disruption_score: float = 0.0


class ScheduleReview(BaseModel):
    id: str
    schedule_kind: str
    schedule_id: Optional[str] = None
    rating: int = Field(..., ge=1, le=5)
    comment: str = ""
    diagnostics: list[str] = Field(default_factory=list)
    metrics: Optional[ScheduleMetrics] = None
    score_breakdown: Optional[ScoreBreakdown] = None
    replanning_metrics: Optional[ReplanningMetrics] = None
    solver_rules_snapshot: dict = Field(default_factory=dict)
    extracted_preferences: list[str] = Field(default_factory=list)
    preference_weight_updates: dict[str, float] = Field(default_factory=dict)
    preference_explanation: str = ""
    preference_severity: ReviewSeverity = ReviewSeverity.MEDIUM


class PreferenceProfile(BaseModel):
    positive_keywords: dict[str, int] = Field(default_factory=dict)
    negative_keywords: dict[str, int] = Field(default_factory=dict)
    objective_weights: dict[str, float] = Field(default_factory=dict)
    preferred_metrics: dict[str, float] = Field(default_factory=dict)
    review_count: int = 0


class PreferenceFeedbackIntent(BaseModel):
    keywords_positive: list[str] = Field(default_factory=list)
    keywords_negative: list[str] = Field(default_factory=list)
    recommended_weight_updates: dict[str, float] = Field(default_factory=dict)
    severity: ReviewSeverity = ReviewSeverity.MEDIUM
    explanation: str = ""


class EmergencyPlan(BaseModel):
    relaxation_approval: Optional[dict] = None
    id: str
    day: Day
    absent_teacher_ids: list[str] = Field(default_factory=list)
    absent_section_ids: list[str] = Field(default_factory=list)
    absent_teacher_periods: dict[str, list[StrictInt]] = Field(default_factory=dict)
    allow_day_extension: StrictBool = False
    target_date: Optional[str] = None
    supervision_gaps: list[dict] = Field(default_factory=list)
    solver_workers: int = Field(1, ge=1, le=8)
    time_budget_seconds: float = Field(60, gt=0, le=3600)
    solver_execution: dict = Field(default_factory=dict)
    unavailable_room_ids: list[str] = Field(default_factory=list)
    modified_sections: list[str] = Field(default_factory=list)
    feedback_history: list[str] = Field(default_factory=list)
    diagnostics: list[str] = Field(default_factory=list)
    repaired_schedule: WeeklySchedule = Field(default_factory=WeeklySchedule)
    replanning_metrics: Optional[ReplanningMetrics] = None
    format_version: int = 1
    source_digest: Optional[str] = None
    solver_status: Optional[str] = None
    changes: list[dict] = Field(default_factory=list)
    pupil_coverage: list[dict] = Field(default_factory=list)
    validation: dict = Field(default_factory=dict)


class SolveResult(BaseModel):
    status: str
    feasible: bool
    schedule: WeeklySchedule = Field(default_factory=WeeklySchedule)
    unscheduled_requirement_ids: list[str] = Field(default_factory=list)
    violations: list[ConstraintViolation] = Field(default_factory=list)
    diagnostics: list[str] = Field(default_factory=list)
    metrics: ScheduleMetrics = Field(default_factory=ScheduleMetrics)
    score_breakdown: Optional[ScoreBreakdown] = None
    replanning_metrics: Optional[ReplanningMetrics] = None
