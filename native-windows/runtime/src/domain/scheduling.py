from collections import defaultdict
from typing import Optional

from pydantic import BaseModel, Field, model_validator

from src.domain.enums import AssignmentType, Day


class TimeSlot(BaseModel):
    day: Day
    period: int = Field(..., ge=1, le=12)


class ScheduleEntry(BaseModel):
    assignment_id: str
    teacher_id: str
    subject_id: str
    section_id: str
    slot: TimeSlot
    room_id: Optional[str] = None
    co_teacher_id: Optional[str] = None


class ScheduledAssignment(BaseModel):
    requirement_id: str
    entries: list[ScheduleEntry] = Field(default_factory=list)


class WeeklySchedule(BaseModel):
    scheduled_assignments: list[ScheduledAssignment] = Field(default_factory=list)

    def entries(self) -> list[ScheduleEntry]:
        flattened: list[ScheduleEntry] = []
        for scheduled in self.scheduled_assignments:
            flattened.extend(scheduled.entries)
        return flattened

    def entries_by_assignment(self) -> dict[str, list[ScheduleEntry]]:
        grouped: dict[str, list[ScheduleEntry]] = defaultdict(list)
        for entry in self.entries():
            grouped[entry.assignment_id].append(entry)
        return {assignment_id: list(entries) for assignment_id, entries in grouped.items()}

    def entries_for_assignment(self, assignment_id: str) -> list[ScheduleEntry]:
        return list(self.entries_by_assignment().get(assignment_id, []))

    def with_assignment_entries(self, assignment_id: str, entries: list[ScheduleEntry]) -> "WeeklySchedule":
        existing = [sa for sa in self.scheduled_assignments if sa.requirement_id != assignment_id]
        existing.append(ScheduledAssignment(requirement_id=assignment_id, entries=list(entries)))
        return WeeklySchedule(scheduled_assignments=existing)


class ScheduleFrame(BaseModel):
    days: list[Day] = Field(
        default_factory=lambda: [
            Day.MONDAY,
            Day.TUESDAY,
            Day.WEDNESDAY,
            Day.THURSDAY,
            Day.FRIDAY,
        ]
    )
    periods_per_day: int = Field(7, ge=1, le=12)


class TeachingRequirement(BaseModel):
    id: str = Field(..., description="Unique requirement ID")
    teacher_id: str
    subject_id: str
    section_id: str
    hours_per_week: int = Field(..., ge=1)
    assignment_type: AssignmentType = Field(default=AssignmentType.A_B)
    is_co_teaching: bool = False
    co_teacher_id: Optional[str] = None
    room_id: Optional[str] = None

    @model_validator(mode="after")
    def validate_co_teaching(self) -> "TeachingRequirement":
        if self.is_co_teaching and not self.co_teacher_id:
            raise ValueError("co_teacher_id is required when is_co_teaching is True")
        if not self.is_co_teaching:
            self.co_teacher_id = None
        if self.teacher_id and self.co_teacher_id and self.teacher_id == self.co_teacher_id:
            raise ValueError("teacher_id and co_teacher_id must be different")
        return self


class PlanningLesson(BaseModel):
    id: str
    requirement_id: str
    teacher_id: str
    subject_id: str
    section_id: str
    occupied_section_ids: list[str] = Field(default_factory=list)
    parallel_group_id: Optional[str] = None
    room_required: bool = False
    lab_required: bool = False
