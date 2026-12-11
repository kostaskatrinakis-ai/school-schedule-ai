from typing import Any, Optional

from pydantic import BaseModel, Field, StrictInt, model_validator

from src.domain.enums import RoomType, RoomUsageMode
from src.domain.rotations import TeachingRotation


class Teacher(BaseModel):
    id: str = Field(..., description="Unique teacher ID")
    name: str = Field(..., description="Teacher full name")
    specialty: Optional[str] = Field(None, description="Greek specialty code")
    max_weekly_hours: int = Field(23, ge=1, le=40)
    is_special_education: bool = False


class Subject(BaseModel):
    id: str = Field(..., description="Unique subject ID")
    name: str = Field(..., description="Subject name")
    is_lab: bool = Field(False, description="Whether subject requires lab")
    required_room_id: Optional[str] = None


class Section(BaseModel):
    id: str = Field(..., description="Unique section ID")
    name: str = Field(..., description="Section display name")
    grade: str = Field(..., description="Grade identifier")
    count: int = Field(0, ge=0, description="Student count")
    is_teaching_group: bool = Field(False, description="Whether this section is a teaching group/split group")
    member_section_ids: list[str] = Field(default_factory=list, description="Base sections covered by the teaching group")
    member_student_counts: dict[str, int] = Field(
        default_factory=dict,
        description="Per-base-section student counts for this teaching group",
    )
    member_student_numbers: dict[str, list[StrictInt]] = Field(
        default_factory=dict,
        description="Stable anonymous pupil numbers (1...base count), shared across that base class's groups",
    )
    parallel_group_id: Optional[str] = Field(
        None,
        description="Groups with the same parallel_group_id must run at the same time",
    )
    group_subject_ids: list[str] = Field(
        default_factory=list,
        description="Optional subject filter for teaching groups",
    )
    rotation: Optional[TeachingRotation] = None
    responsible_teacher_id: Optional[str] = None


class Room(BaseModel):
    id: str = Field(..., description="Unique room ID")
    name: str = Field(..., description="Room name")
    room_type: RoomType = Field(default=RoomType.CLASSROOM)
    capacity: Optional[int] = Field(default=None, ge=0)
    is_lab: bool = Field(False)
    usage_mode: RoomUsageMode = Field(default=RoomUsageMode.GENERAL)
    assigned_section_id: Optional[str] = Field(default=None)
    supported_subject_ids: list[str] = Field(default_factory=list)
    unavailable_slots: list["TimeSlot"] = Field(default_factory=list)
    availability_enabled: bool = True

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_shape(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        if "assigned_section_id" not in payload and payload.get("section_id"):
            payload["assigned_section_id"] = payload.get("section_id")
        if "usage_mode" not in payload:
            has_section = bool(payload.get("assigned_section_id"))
            has_subjects = bool(payload.get("supported_subject_ids"))
            if has_section and has_subjects:
                payload["usage_mode"] = RoomUsageMode.MIXED.value
            elif has_section:
                payload["usage_mode"] = RoomUsageMode.SECTION_HOME.value
            elif has_subjects:
                payload["usage_mode"] = RoomUsageMode.SUBJECT_SPECIFIC.value
            else:
                payload["usage_mode"] = RoomUsageMode.GENERAL.value
        return payload

    @model_validator(mode="after")
    def validate_usage_mode(self) -> "Room":
        if self.usage_mode == RoomUsageMode.GENERAL:
            self.assigned_section_id = None
            self.supported_subject_ids = []
        elif self.usage_mode == RoomUsageMode.SECTION_HOME:
            if not self.assigned_section_id:
                raise ValueError("assigned_section_id is required for section_home rooms")
            self.supported_subject_ids = []
        elif self.usage_mode == RoomUsageMode.SUBJECT_SPECIFIC:
            self.assigned_section_id = None
            if not self.supported_subject_ids:
                raise ValueError("supported_subject_ids are required for subject_specific rooms")
        elif self.usage_mode == RoomUsageMode.MIXED:
            if not self.assigned_section_id:
                raise ValueError("assigned_section_id is required for mixed rooms")
            if not self.supported_subject_ids:
                raise ValueError("supported_subject_ids are required for mixed rooms")
        return self


from src.domain.scheduling import TimeSlot  # noqa: E402

Room.model_rebuild()
