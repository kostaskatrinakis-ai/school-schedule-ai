from __future__ import annotations

import uuid
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.domain.actions import (
    AssistantAction,
    AssistantIntent,
    ConstraintActionPayload,
    SchoolConfigActionPayload,
    RoomActionPayload,
    SectionActionPayload,
    SolverRulesActionPayload,
    SubjectActionPayload,
    TeacherActionPayload,
    TeachingRequirementActionPayload,
)
from src.domain.constraints import (
    GlobalConstraint as CoreGlobalConstraint,
    RoomConstraint as CoreRoomConstraint,
    SectionConstraint as CoreSectionConstraint,
    SubjectConstraint as CoreSubjectConstraint,
    TeacherConstraint as CoreTeacherConstraint,
)
from src.domain.entities import Room, Section, Subject, Teacher
from src.domain.enums import (
    ActionType,
    AssignmentType,
    ConstraintScope,
    ConstraintType,
    Day,
    ReviewSeverity,
    RoomUsageMode,
    RoomType,
    SchoolType,
    ValidationSeverity,
)
from src.domain.requests import ReplanningRequest, SchoolScheduleInput as CoreSchoolScheduleInput, SolverRules
from src.domain.results import (
    ConstraintViolation,
    EmergencyPlan as CoreEmergencyPlan,
    PreferenceFeedbackIntent,
    PreferenceProfile,
    ReplanningMetrics,
    ScheduleMetrics,
    ScheduleReview,
    ScoreBreakdown,
    SolveResult as CoreSolveResult,
    ValidationIssue,
)
from src.domain.scheduling import (
    PlanningLesson,
    ScheduleEntry,
    ScheduleFrame,
    ScheduledAssignment,
    TeachingRequirement,
    TimeSlot,
    WeeklySchedule,
)


def _normalize_assignment_type(value: Any) -> AssignmentType:
    value_str = str(value or "").strip().upper()
    if value_str in {"A", "Α"}:
        return AssignmentType.A
    if value_str in {"B", "Β"}:
        return AssignmentType.B
    if value_str in {"C", "Γ"}:
        return AssignmentType.C
    return AssignmentType.A_B


def _assignment_type_to_legacy(value: AssignmentType) -> str:
    if value == AssignmentType.A:
        return "A"
    if value == AssignmentType.B:
        return "B"
    if value == AssignmentType.C:
        return "C"
    return "A/B"


def _slot_dict_from_entry(entry: ScheduleEntry) -> dict[str, Any]:
    return {
        "day": entry.slot.day.value if isinstance(entry.slot.day, Day) else str(entry.slot.day),
        "period": int(entry.slot.period),
        "room_id": entry.room_id,
        "co_teacher_id": entry.co_teacher_id,
    }


def _entry_from_slot_dict(
    assignment_id: str,
    teacher_id: str,
    subject_id: str,
    section_id: str,
    slot_dict: dict[str, Any],
    co_teacher_id: Optional[str] = None,
    default_room_id: Optional[str] = None,
) -> Optional[ScheduleEntry]:
    day_value = slot_dict.get("day")
    period_value = slot_dict.get("period")
    if not day_value or period_value in (None, ""):
        return None
    try:
        period = int(period_value)
    except Exception:
        return None
    try:
        day = day_value if isinstance(day_value, Day) else Day(str(day_value))
    except Exception:
        return None
    if not (1 <= period <= 12):
        return None
    return ScheduleEntry(
        assignment_id=assignment_id,
        teacher_id=teacher_id,
        subject_id=subject_id,
        section_id=section_id,
        slot=TimeSlot(day=day, period=period),
        room_id=slot_dict.get("room_id") or default_room_id,
        co_teacher_id=slot_dict.get("co_teacher_id") or co_teacher_id,
    )


class Assignment(BaseModel):
    id: str = Field(..., description="Unique association ID")
    teacher_id: str
    subject_id: str
    section_id: str
    hours_per_week: int
    assignment_type: str = Field("", description="Greek assignment type: A, B or A/B")
    is_co_teaching: bool = False
    co_teacher_id: Optional[str] = None
    schedule_entries: list[dict[str, Any]] = Field(default_factory=list)
    room_id: Optional[str] = None

    @field_validator("assignment_type", mode="before")
    @classmethod
    def normalize_assignment_type(cls, value: Any) -> str:
        return _assignment_type_to_legacy(_normalize_assignment_type(value))

    @model_validator(mode="after")
    def validate_co_teaching(self) -> "Assignment":
        if self.is_co_teaching and not self.co_teacher_id:
            raise ValueError("co_teacher_id is required when is_co_teaching is True")
        if not self.is_co_teaching:
            self.co_teacher_id = None
        if self.teacher_id and self.co_teacher_id and self.teacher_id == self.co_teacher_id:
            raise ValueError("teacher_id and co_teacher_id must be different")
        return self

    def to_teaching_requirement(self) -> TeachingRequirement:
        return TeachingRequirement(
            id=self.id,
            teacher_id=self.teacher_id,
            subject_id=self.subject_id,
            section_id=self.section_id,
            hours_per_week=int(self.hours_per_week),
            assignment_type=_normalize_assignment_type(self.assignment_type),
            is_co_teaching=bool(self.is_co_teaching),
            co_teacher_id=self.co_teacher_id,
            room_id=self.room_id,
        )


class TeacherConstraint(CoreTeacherConstraint):
    id: str = Field(default_factory=lambda: f"CTR_{uuid.uuid4().hex[:10].upper()}")


class SubjectConstraint(CoreSubjectConstraint):
    id: str = Field(default_factory=lambda: f"CTR_{uuid.uuid4().hex[:10].upper()}")


class SectionConstraint(CoreSectionConstraint):
    id: str = Field(default_factory=lambda: f"CTR_{uuid.uuid4().hex[:10].upper()}")


class RoomConstraint(CoreRoomConstraint):
    id: str = Field(default_factory=lambda: f"CTR_{uuid.uuid4().hex[:10].upper()}")


class GlobalConstraint(CoreGlobalConstraint):
    id: str = Field(default_factory=lambda: f"CTR_{uuid.uuid4().hex[:10].upper()}")


def _build_weekly_schedule_from_assignments(assignments: list[Assignment]) -> WeeklySchedule:
    scheduled_assignments: list[ScheduledAssignment] = []
    for assignment in assignments:
        entries: list[ScheduleEntry] = []
        for slot_dict in assignment.schedule_entries:
            entry = _entry_from_slot_dict(
                assignment_id=assignment.id,
                teacher_id=assignment.teacher_id,
                subject_id=assignment.subject_id,
                section_id=assignment.section_id,
                slot_dict=slot_dict,
                co_teacher_id=assignment.co_teacher_id,
                default_room_id=assignment.room_id,
            )
            if entry is not None:
                entries.append(entry)
        scheduled_assignments.append(
            ScheduledAssignment(requirement_id=assignment.id, entries=entries)
        )
    return WeeklySchedule(scheduled_assignments=scheduled_assignments)


def _build_assignments_from_core(
    requirements: list[TeachingRequirement],
    schedule: WeeklySchedule,
) -> list[Assignment]:
    entries_by_assignment = schedule.entries_by_assignment()
    assignments: list[Assignment] = []
    for requirement in requirements:
        slot_dicts = [
            _slot_dict_from_entry(entry)
            for entry in entries_by_assignment.get(requirement.id, [])
        ]
        assignments.append(
            Assignment(
                id=requirement.id,
                teacher_id=requirement.teacher_id,
                subject_id=requirement.subject_id,
                section_id=requirement.section_id,
                hours_per_week=requirement.hours_per_week,
                assignment_type=_assignment_type_to_legacy(requirement.assignment_type),
                is_co_teaching=requirement.is_co_teaching,
                co_teacher_id=requirement.co_teacher_id,
                schedule_entries=slot_dicts,
                room_id=requirement.room_id,
            )
        )
    return assignments


def _build_weekly_schedule_from_assignment_slots(
    assignment_slots: dict[str, list[dict[str, Any]]],
    requirements_by_id: dict[str, TeachingRequirement],
) -> WeeklySchedule:
    scheduled_assignments: list[ScheduledAssignment] = []
    for assignment_id, slot_dicts in assignment_slots.items():
        requirement = requirements_by_id.get(assignment_id)
        if requirement is None:
            continue
        entries: list[ScheduleEntry] = []
        for slot_dict in slot_dicts:
            entry = _entry_from_slot_dict(
                assignment_id=assignment_id,
                teacher_id=requirement.teacher_id,
                subject_id=requirement.subject_id,
                section_id=requirement.section_id,
                slot_dict=slot_dict,
                co_teacher_id=requirement.co_teacher_id,
                default_room_id=requirement.room_id,
            )
            if entry is not None:
                entries.append(entry)
        scheduled_assignments.append(ScheduledAssignment(requirement_id=assignment_id, entries=entries))
    return WeeklySchedule(scheduled_assignments=scheduled_assignments)


def _coerce_weekly_schedule_payload(value: Any) -> Any:
    if value is None:
        return WeeklySchedule()
    if isinstance(value, WeeklySchedule):
        return value
    if hasattr(value, "model_dump"):
        try:
            return value.model_dump(mode="json")
        except TypeError:
            return value.model_dump()
    return value


class EmergencyPlan(CoreEmergencyPlan):
    assignment_slots: dict[str, list[dict[str, Any]]] = Field(default_factory=dict, exclude=True)

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_slots(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        legacy_slots = payload.get("assignment_slots") or {}
        if legacy_slots and "repaired_schedule" not in payload:
            payload["repaired_schedule"] = _build_weekly_schedule_from_assignment_slots(
                legacy_slots,
                {},
            )
        return payload

    @field_validator("repaired_schedule", mode="before")
    @classmethod
    def normalize_repaired_schedule(cls, value: Any) -> Any:
        return _coerce_weekly_schedule_payload(value)

    def model_post_init(self, __context: Any) -> None:
        if not self.assignment_slots:
            self.sync_legacy_from_core()

    def sync_core_from_legacy(self, requirements_by_id: dict[str, TeachingRequirement]) -> None:
        if self.assignment_slots and not self.repaired_schedule.scheduled_assignments:
            self.repaired_schedule = _build_weekly_schedule_from_assignment_slots(
                self.assignment_slots,
                requirements_by_id,
            )

    def sync_legacy_from_core(self) -> None:
        slots: dict[str, list[dict[str, Any]]] = {}
        for scheduled in self.repaired_schedule.scheduled_assignments:
            slots[scheduled.requirement_id] = [_slot_dict_from_entry(entry) for entry in scheduled.entries]
        self.assignment_slots = slots


class WordPressPublishSettings(BaseModel):
    """Inert legacy document fields, retained for lossless data compatibility."""
    enabled: bool = False
    site_url: str = ""
    page_id: str = ""
    username: str = ""
    application_password: str = Field(default="", repr=False)
    publish_status: str = "publish"

    @model_validator(mode="after")
    def normalize_values(self) -> "WordPressPublishSettings":
        self.site_url = str(self.site_url or "").strip().rstrip("/")
        self.page_id = str(self.page_id or "").strip()
        self.username = str(self.username or "").strip()
        self.application_password = str(self.application_password or "").strip()
        status = str(self.publish_status or "publish").strip().lower()
        self.publish_status = status if status in {"publish", "draft"} else "publish"
        return self



class AssistantSettings(BaseModel):
    provider: str = "codex_sdk_auth0"
    codex_require_auth0: bool = True
    codex_admin_write: bool = True
    codex_allow_network: bool = True
    telegram_relay_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_last_update_id: int = 0

    @model_validator(mode="after")
    def normalize_values(self) -> "AssistantSettings":
        # Migrate old local-provider settings while preserving all other preferences.
        self.provider = "codex_sdk_auth0"
        self.codex_require_auth0 = bool(self.codex_require_auth0)
        self.codex_admin_write = bool(self.codex_admin_write)
        self.codex_allow_network = bool(self.codex_allow_network)
        self.telegram_relay_enabled = bool(self.telegram_relay_enabled)
        self.telegram_bot_token = str(self.telegram_bot_token or "").strip()
        self.telegram_chat_id = str(self.telegram_chat_id or "").strip()
        try:
            self.telegram_last_update_id = max(int(self.telegram_last_update_id or 0), 0)
        except (TypeError, ValueError):
            self.telegram_last_update_id = 0
        return self


class SchoolScheduleInput(CoreSchoolScheduleInput):
    fet_source: Optional[dict[str, Any]] = Field(default=None, repr=False)
    emergency_plans: list[EmergencyPlan] = Field(default_factory=list)
    wordpress_publish: WordPressPublishSettings = Field(default_factory=WordPressPublishSettings)
    assistant_settings: AssistantSettings = Field(default_factory=AssistantSettings)
    assignments: list[Assignment] = Field(default_factory=list, exclude=True)
    days: list[Day] = Field(default_factory=list, exclude=True)
    periods_per_day: int = Field(default=7, exclude=True)

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_shape(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        payload = dict(data)

        school_type = payload.get("school_type")
        if isinstance(school_type, str):
            normalized = school_type.strip().lower()
            if normalized not in {member.value for member in SchoolType}:
                payload["school_type"] = SchoolType.OTHER.value

        if "schedule_frame" not in payload:
            payload["schedule_frame"] = {
                "days": payload.get("days") or Day.list(),
                "periods_per_day": int(payload.get("periods_per_day") or 7),
            }

        if "rooms" not in payload:
            payload["rooms"] = []

        if "constraints" in payload:
            migrated_constraints = []
            for index, raw_constraint in enumerate(payload.get("constraints", []), start=1):
                if hasattr(raw_constraint, "model_dump"):
                    constraint_payload = raw_constraint.model_dump(mode="json")
                elif isinstance(raw_constraint, dict):
                    constraint_payload = dict(raw_constraint)
                else:
                    continue
                constraint_payload.setdefault("id", f"LEGACY_CTR_{index}")
                constraint_payload.setdefault("scope", ConstraintScope.TEACHER.value)
                migrated_constraints.append(constraint_payload)
            payload["constraints"] = migrated_constraints

        if "base_schedule" not in payload and "assignments" in payload:
            assignments = [Assignment.model_validate(item) for item in payload.get("assignments", [])]
            payload["base_schedule"] = _build_weekly_schedule_from_assignments(assignments)

        if "teaching_requirements" not in payload and "assignments" in payload:
            assignments = [Assignment.model_validate(item) for item in payload.get("assignments", [])]
            payload["teaching_requirements"] = [assignment.to_teaching_requirement() for assignment in assignments]

        return payload

    def model_post_init(self, __context: Any) -> None:
        self.sync_legacy_from_core()

    def sync_core_from_legacy(self) -> None:
        self.schedule_frame = ScheduleFrame(
            days=list(self.days or self.schedule_frame.days),
            periods_per_day=int(self.periods_per_day or self.schedule_frame.periods_per_day),
        )
        self.teaching_requirements = [assignment.to_teaching_requirement() for assignment in self.assignments]
        self.base_schedule = _build_weekly_schedule_from_assignments(self.assignments)
        requirements_by_id = {requirement.id: requirement for requirement in self.teaching_requirements}
        for plan in self.emergency_plans:
            if isinstance(plan, EmergencyPlan):
                plan.sync_core_from_legacy(requirements_by_id)

    def sync_legacy_from_core(self) -> None:
        self.days = list(self.schedule_frame.days)
        self.periods_per_day = int(self.schedule_frame.periods_per_day)
        self.assignments = _build_assignments_from_core(self.teaching_requirements, self.base_schedule)
        for plan in self.emergency_plans:
            if isinstance(plan, EmergencyPlan):
                plan.sync_legacy_from_core()

    def model_dump(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.sync_core_from_legacy()
        exclude_arg = kwargs.pop("exclude", None)
        exclude = set(exclude_arg or set())
        exclude.update({"assignments", "days", "periods_per_day"})
        return super().model_dump(*args, exclude=exclude, **kwargs)

    def model_dump_json(self, *args: Any, **kwargs: Any) -> str:
        self.sync_core_from_legacy()
        exclude_arg = kwargs.pop("exclude", None)
        exclude = set(exclude_arg or set())
        exclude.update({"assignments", "days", "periods_per_day"})
        return super().model_dump_json(*args, exclude=exclude, **kwargs)

    def model_copy(self, *args: Any, **kwargs: Any) -> "SchoolScheduleInput":
        self.sync_core_from_legacy()
        copied = super().model_copy(*args, **kwargs)
        copied.sync_legacy_from_core()
        return copied


class SolveResult(CoreSolveResult):
    assignment_slots: dict[str, list[dict[str, Any]]] = Field(default_factory=dict, exclude=True)
    candidate_id: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def migrate_assignment_slots(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        if "schedule" not in payload and payload.get("assignment_slots"):
            payload["schedule"] = WeeklySchedule()
        return payload

    @field_validator("schedule", mode="before")
    @classmethod
    def normalize_schedule(cls, value: Any) -> Any:
        return _coerce_weekly_schedule_payload(value)

    def model_post_init(self, __context: Any) -> None:
        if not self.assignment_slots:
            self.sync_legacy_from_core()

    def sync_legacy_from_core(self) -> None:
        slots: dict[str, list[dict[str, Any]]] = {}
        for scheduled in self.schedule.scheduled_assignments:
            slots[scheduled.requirement_id] = [_slot_dict_from_entry(entry) for entry in scheduled.entries]
        self.assignment_slots = slots


AssignmentActionPayload = TeachingRequirementActionPayload

__all__ = [
    "ActionType",
    "Assignment",
    "AssignmentActionPayload",
    "AssignmentType",
    "AssistantAction",
    "AssistantSettings",
    "AssistantIntent",
    "ConstraintActionPayload",
    "ConstraintScope",
    "ConstraintType",
    "ConstraintViolation",
    "Day",
    "EmergencyPlan",
    "GlobalConstraint",
    "PlanningLesson",
    "PreferenceFeedbackIntent",
    "PreferenceProfile",
    "ReplanningMetrics",
    "ReplanningRequest",
    "ReviewSeverity",
    "Room",
    "RoomActionPayload",
    "RoomUsageMode",
    "RoomConstraint",
    "RoomType",
    "ScheduleEntry",
    "ScheduleFrame",
    "ScheduleMetrics",
    "ScheduleReview",
    "ScheduledAssignment",
    "SchoolScheduleInput",
    "SchoolType",
    "ScoreBreakdown",
    "Section",
    "SectionActionPayload",
    "SectionConstraint",
    "SolveResult",
    "SolverRules",
    "SchoolConfigActionPayload",
    "SolverRulesActionPayload",
    "Subject",
    "SubjectActionPayload",
    "SubjectConstraint",
    "Teacher",
    "TeacherActionPayload",
    "TeacherConstraint",
    "TeachingRequirement",
    "TeachingRequirementActionPayload",
    "TimeSlot",
    "ValidationIssue",
    "ValidationSeverity",
    "WeeklySchedule",
    "WordPressPublishSettings",
]
