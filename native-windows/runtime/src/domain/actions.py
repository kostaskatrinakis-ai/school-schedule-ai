from typing import Optional

from pydantic import BaseModel, Field

from src.domain.enums import ActionType, ConstraintType, Day, RoomType, RoomUsageMode, SchoolType
from src.domain.rotations import TeachingRotation
from src.domain.constraints import AdjacencyLink


class TeacherActionPayload(BaseModel):
    id: Optional[str] = None
    name: Optional[str] = None
    specialty: Optional[str] = None
    max_weekly_hours: Optional[int] = Field(None, ge=1, le=40)
    is_special_education: Optional[bool] = None


class SubjectActionPayload(BaseModel):
    required_room_id: Optional[str] = None
    id: Optional[str] = None
    name: Optional[str] = None
    is_lab: Optional[bool] = None


class SchoolConfigActionPayload(BaseModel):
    director_teacher_id: Optional[str] = None
    deputy_teacher_id: Optional[str] = None
    school_name: Optional[str] = None
    school_type: Optional[SchoolType] = None
    schedule_days: Optional[list[Day]] = None
    periods_per_day: Optional[int] = Field(None, ge=1, le=12)


class SectionActionPayload(BaseModel):
    responsible_teacher_id: Optional[str] = None
    id: Optional[str] = None
    name: Optional[str] = None
    grade: Optional[str] = None
    count: Optional[int] = None
    is_teaching_group: Optional[bool] = None
    member_section_ids: Optional[list[str]] = None
    parallel_group_id: Optional[str] = None
    group_subject_ids: Optional[list[str]] = None
    member_student_counts: Optional[dict[str, int]] = None
    rotation: Optional[TeachingRotation] = None


class RoomActionPayload(BaseModel):
    availability_enabled: Optional[bool] = None
    id: Optional[str] = None
    name: Optional[str] = None
    room_type: Optional[RoomType] = None
    usage_mode: Optional[RoomUsageMode] = None
    section_id: Optional[str] = None
    section_name: Optional[str] = None
    subject_ids: Optional[list[str]] = None
    subject_names: Optional[list[str]] = None
    capacity: Optional[int] = Field(None, ge=0)
    is_lab: Optional[bool] = None
    unavailable_slots: Optional[list[str]] = None


class TeachingRequirementActionPayload(BaseModel):
    id: Optional[str] = None
    teacher_id: Optional[str] = None
    teacher_name: Optional[str] = None
    subject_id: Optional[str] = None
    subject_name: Optional[str] = None
    section_id: Optional[str] = None
    section_name: Optional[str] = None
    hours_per_week: Optional[int] = None
    assignment_type: Optional[str] = None
    is_co_teaching: Optional[bool] = None
    co_teacher_id: Optional[str] = None
    co_teacher_name: Optional[str] = None
    room_id: Optional[str] = None
    room_name: Optional[str] = None


class ConstraintActionPayload(BaseModel):
    subject_ids: list[str] = Field(default_factory=list)
    section_ids: list[str] = Field(default_factory=list)
    time_slots: list[dict] = Field(default_factory=list)
    max_count: Optional[int] = Field(None, ge=0, le=12)
    max_days: Optional[int] = Field(None, ge=0, le=5)
    max_weekly_gaps: Optional[int] = Field(None, ge=0, le=60)
    id: Optional[str] = None
    scope: Optional[str] = None
    is_enabled: bool = True
    min_days: Optional[int] = Field(None, ge=1, le=5)
    min_daily_periods: Optional[int] = Field(None, ge=1, le=12)
    teacher_ids: list[str] = Field(default_factory=list)
    use_school_leadership: bool = True
    anchor_requirement_id: Optional[str] = None
    adjacency_links: list[AdjacencyLink] = Field(default_factory=list)
    sequence_requirement_ids: list[str] = Field(default_factory=list)
    teacher_id: Optional[str] = None
    teacher_name: Optional[str] = None
    section_id: Optional[str] = None
    room_id: Optional[str] = None
    constraint_type: Optional[ConstraintType] = None
    day: Optional[Day] = None
    period: Optional[int] = Field(None, ge=1, le=12)
    periods: Optional[list[int]] = None
    weight: Optional[int] = 10
    is_hard: Optional[bool] = True
    max_period: Optional[int] = Field(None, ge=1, le=12)
    max_hours: Optional[int] = Field(None, ge=1, le=12)
    min_hours: Optional[int] = Field(None, ge=1, le=12)
    target_hours: Optional[int] = Field(None, ge=1, le=12, strict=True)
    min_days_apart: Optional[int] = Field(None, ge=1, le=5)
    subject_id: Optional[str] = None
    desired_gaps: Optional[int] = Field(None, ge=0, le=6)
    min_consecutive_periods: Optional[int] = Field(None, ge=2, le=12)


class SolverRulesActionPayload(BaseModel):
    optimize_gap_fairness: Optional[bool] = None
    gap_fairness_weight: Optional[int] = Field(None, ge=1, le=100)
    solver_time_budget_seconds: Optional[int] = Field(None, ge=0, le=3600)
    solver_workers: Optional[int] = Field(None, ge=1, le=8)
    solver_engine: Optional[str] = None
    fet_executable: Optional[str] = None
    enforce_teacher_conflicts: Optional[bool] = None
    enforce_section_conflicts: Optional[bool] = None
    enforce_room_conflicts: Optional[bool] = None
    enforce_assignment_coverage: Optional[bool] = None
    enforce_lab_compatibility: Optional[bool] = None
    enforce_max_continuous: Optional[bool] = None
    avoid_student_gaps: Optional[bool] = None
    enforce_teacher_daily_presence: Optional[bool] = None
    enforce_different_days_for_short_subjects: Optional[bool] = None
    max_continuous_hours: Optional[int] = Field(None, ge=1, le=8)
    optimize_teacher_gaps: Optional[bool] = None
    optimize_section_gaps: Optional[bool] = None
    optimize_fair_distribution: Optional[bool] = None
    optimize_daily_load_balance: Optional[bool] = None
    optimize_first_last_period_distribution: Optional[bool] = None


from src.domain.external_school import TeacherWorkloadTarget


class AssistantAction(BaseModel):
    action_type: ActionType
    teacher: Optional[TeacherActionPayload] = None
    subject: Optional[SubjectActionPayload] = None
    section: Optional[SectionActionPayload] = None
    room: Optional[RoomActionPayload] = None
    assignment: Optional[TeachingRequirementActionPayload] = None
    constraint: Optional[ConstraintActionPayload] = None
    school_config: Optional[SchoolConfigActionPayload] = None
    solver_rules: Optional[SolverRulesActionPayload] = None
    teacher_workload_target: Optional[TeacherWorkloadTarget] = None


class AssistantIntent(BaseModel):
    assistant_text: str = Field("", description="Final text reply to show in chat.")
    actions: list[AssistantAction] = Field(default_factory=list)
    needs_clarification: bool = Field(False)
    clarification_question: Optional[str] = Field(None)
