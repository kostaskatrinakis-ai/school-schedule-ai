from pydantic import BaseModel, Field
from typing import Literal, Optional

from src.domain.constraints import ConstraintModel
from src.domain.duties import DutyAssignment, DutyPost
from src.domain.entities import Room, Section, Subject, Teacher
from src.domain.external_school import ExternalSchool, ExternalTeaching, TeacherWorkloadTarget, TeacherTravel
from src.domain.enums import SchoolType
from src.domain.results import EmergencyPlan
from src.domain.scheduling import ScheduleEntry, ScheduleFrame, TeachingRequirement, WeeklySchedule


class SolverRules(BaseModel):
    enforce_teacher_conflicts: bool = True
    enforce_section_conflicts: bool = True
    enforce_room_conflicts: bool = True
    enforce_assignment_coverage: bool = True
    enforce_lab_compatibility: bool = True
    enforce_max_continuous: bool = True
    avoid_student_gaps: bool = True
    enforce_teacher_daily_presence: bool = True
    # Legacy persisted key: now distributes every subject over the active week.
    # False still disables this general hard rule; explicit constraints survive.
    enforce_different_days_for_short_subjects: bool = True
    max_continuous_hours: int = Field(3, ge=1, le=8)
    optimize_teacher_gaps: bool = True
    optimize_gap_fairness: bool = False
    gap_fairness_weight: int = Field(10, ge=1, le=100)
    optimize_section_gaps: bool = True
    optimize_fair_distribution: bool = True
    optimize_daily_load_balance: bool = True
    optimize_first_last_period_distribution: bool = True
    # Χρονικό όριο solver σε δευτερόλεπτα (0 = αυτόματο runtime default).
    # Shared search budget, including all workers.
    solver_time_budget_seconds: int = Field(0, ge=0, le=3600)
    solver_workers: int = Field(1, ge=1, le=8)
    solver_engine: Literal["ortools", "fet"] = "ortools"
    fet_executable: Optional[str] = None


class ReplanningRequest(BaseModel):
    base_schedule: WeeklySchedule
    affected_day: "Day"
    absent_teacher_ids: list[str] = Field(default_factory=list)
    unavailable_room_ids: list[str] = Field(default_factory=list)
    locked_entries: list[ScheduleEntry] = Field(default_factory=list)
    affected_day_only: bool = False


class SchoolScheduleInput(BaseModel):
    school_name: str = Field("My School")
    director_teacher_id: Optional[str] = None
    deputy_teacher_id: Optional[str] = None
    school_type: SchoolType = Field(default=SchoolType.GYMNASIUM)
    schedule_frame: ScheduleFrame = Field(default_factory=ScheduleFrame)
    teachers: list[Teacher] = Field(default_factory=list)
    external_schools: list[ExternalSchool] = Field(default_factory=list)
    external_teaching: list[ExternalTeaching] = Field(default_factory=list)
    teacher_travel: list[TeacherTravel] = Field(default_factory=list)
    teacher_workload_targets: list[TeacherWorkloadTarget] = Field(default_factory=list)
    subjects: list[Subject] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    rooms: list[Room] = Field(default_factory=list)
    teaching_requirements: list[TeachingRequirement] = Field(default_factory=list)
    constraints: list[ConstraintModel] = Field(default_factory=list)
    solver_rules: SolverRules = Field(default_factory=SolverRules)
    emergency_plans: list[EmergencyPlan] = Field(default_factory=list)
    base_schedule: WeeklySchedule = Field(default_factory=WeeklySchedule)
    duty_posts: list[DutyPost] = Field(default_factory=list)
    duty_assignments: list[DutyAssignment] = Field(default_factory=list)
    duty_excluded_teacher_ids: list[str] = Field(default_factory=list)


from src.domain.enums import Day  # noqa: E402

ReplanningRequest.model_rebuild()
