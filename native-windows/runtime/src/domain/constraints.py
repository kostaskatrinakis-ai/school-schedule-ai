import uuid
from typing import Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

from src.domain.enums import ConstraintScope, ConstraintType, Day


class BaseConstraint(BaseModel):
    # Αυτο-παραγόμενο id αν δεν δοθεί ρητά, ώστε καμία δημιουργία constraint να
    # μην αποτυγχάνει με «id field required».
    id: str = Field(default_factory=lambda: f"CTR_{uuid.uuid4().hex[:10].upper()}")
    scope: ConstraintScope
    constraint_type: ConstraintType
    weight: int = Field(10, ge=1, le=100)
    is_hard: bool = True
    is_enabled: bool = True


class _SlotConstraintMixin(BaseModel):
    day: Optional[Day] = None
    period: Optional[int] = Field(default=None, ge=1, le=12)
    periods: Optional[list[int]] = None

    @model_validator(mode="after")
    def validate_period_shape(self) -> "_SlotConstraintMixin":
        if self.period is not None and self.periods:
            normalized = sorted({int(value) for value in self.periods if int(value) > 0})
            if normalized != [int(self.period)]:
                raise ValueError("period and periods must not conflict")
        if self.periods is not None:
            normalized = sorted({int(value) for value in self.periods if int(value) > 0})
            self.periods = normalized or None
        return self


class TeacherConstraint(BaseConstraint, _SlotConstraintMixin):
    scope: Literal[ConstraintScope.TEACHER] = ConstraintScope.TEACHER
    teacher_id: str
    max_period: Optional[int] = Field(default=None, ge=1, le=12)
    subject_id: Optional[str] = None
    section_id: Optional[str] = None
    desired_gaps: Optional[int] = Field(default=None, ge=0, le=6)
    max_weekly_gaps: Optional[int] = Field(default=None, ge=0, le=60)
    max_hours: Optional[int] = Field(default=None, ge=1, le=12)
    min_hours: Optional[int] = Field(default=None, ge=1, le=12)
    target_hours: Optional[int] = Field(default=None, ge=1, le=12, strict=True)
    min_days_apart: Optional[int] = Field(default=None, ge=1, le=5)
    min_consecutive_periods: Optional[int] = Field(default=None, ge=2, le=12)
    min_days: Optional[int] = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def validate_weekly_gaps(self):
        if self.constraint_type == ConstraintType.TEACHER_DAILY_HOURS_TARGET:
            if self.target_hours is None:
                raise ValueError("Ο στόχος διδακτικών ωρών χρειάζεται target_hours.")
            if self.period is not None or self.periods or self.subject_id or self.section_id:
                raise ValueError("Ο στόχος ωρών αφορά όλες τις διδασκαλίες του εκπαιδευτικού, χωρίς επιλογή ώρας, μαθήματος ή τμήματος.")
        if self.constraint_type == ConstraintType.TEACHER_BREAK_AFTER_CONSECUTIVE:
            if self.min_consecutive_periods is None:
                raise ValueError("Το κενό μετά από συνεχόμενη διδασκαλία χρειάζεται πλήθος συνεχόμενων ωρών.")
            if self.period is not None or self.periods or self.subject_id or self.section_id:
                raise ValueError("Το κενό μετά από συνεχόμενη διδασκαλία αφορά όλες τις αναθέσεις του εκπαιδευτικού.")
        if self.constraint_type == ConstraintType.MAX_GAPS_PER_WEEK:
            if self.max_weekly_gaps is None:
                raise ValueError("Ο εβδομαδιαίος περιορισμός χρειάζεται max_weekly_gaps.")
            if self.day is not None or self.period is not None or self.periods:
                raise ValueError("Το εβδομαδιαίο όριο κενών αφορά ολόκληρη την εβδομάδα.")
        return self


class SubjectConstraint(BaseConstraint, _SlotConstraintMixin):
    scope: Literal[ConstraintScope.SUBJECT] = ConstraintScope.SUBJECT
    subject_id: str
    min_days_apart: Optional[int] = Field(default=None, ge=1, le=5)


class SectionConstraint(BaseConstraint, _SlotConstraintMixin):
    scope: Literal[ConstraintScope.SECTION] = ConstraintScope.SECTION
    section_id: str
    sequence_requirement_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_subject_sequence(self):
        if self.constraint_type == ConstraintType.SECTION_SUBJECT_SEQUENCE:
            if not 2 <= len(self.sequence_requirement_ids) <= 12 or any(not key.strip() for key in self.sequence_requirement_ids):
                raise ValueError("Η σειρά χρειάζεται από 2 έως 12 επιλεγμένα μαθήματα.")
            if self.periods:
                raise ValueError("Η σειρά μαθημάτων χρειάζεται μία ώρα έναρξης, όχι λίστα ωρών.")
        return self


class RoomConstraint(BaseConstraint, _SlotConstraintMixin):
    scope: Literal[ConstraintScope.ROOM] = ConstraintScope.ROOM
    room_id: str


class AdjacencyLink(BaseModel):
    requirement_id: str
    order: Literal["either", "before", "after"] = "either"


class RelationTimeSlot(BaseModel):
    day: Day
    period: int = Field(ge=1, le=12)


class GlobalConstraint(BaseConstraint, _SlotConstraintMixin):
    scope: Literal[ConstraintScope.GLOBAL] = ConstraintScope.GLOBAL
    max_period: Optional[int] = Field(default=None, ge=1, le=12)
    min_days: Optional[int] = Field(default=None, ge=1, le=5)
    min_daily_periods: Optional[int] = Field(default=None, ge=1, le=12)
    teacher_ids: list[str] = Field(default_factory=list)
    use_school_leadership: bool = True
    anchor_requirement_id: Optional[str] = None
    adjacency_links: list[AdjacencyLink] = Field(default_factory=list)
    subject_ids: list[str] = Field(default_factory=list)
    section_ids: list[str] = Field(default_factory=list)
    time_slots: list[RelationTimeSlot] = Field(default_factory=list)
    max_count: Optional[int] = Field(default=None, ge=0, le=12)
    max_days: Optional[int] = Field(default=None, ge=0, le=5)

    @model_validator(mode="after")
    def validate_relation(self):
        if self.constraint_type == ConstraintType.SUBJECT_SET_DAILY_LIMIT:
            if not self.subject_ids or not self.section_ids or self.max_count is None:
                raise ValueError("Το κοινό ημερήσιο όριο χρειάζεται μαθήματα, τμήματα και max_count.")
        if self.constraint_type == ConstraintType.TEACHER_TIME_REGION_DAYS:
            if not self.teacher_ids or not self.time_slots or self.max_days is None:
                raise ValueError("Το όριο ημερών στη χρονική περιοχή χρειάζεται καθηγητές, χρονικό χάρτη και max_days.")
        if self.constraint_type in {ConstraintType.SUBJECT_SET_DAILY_LIMIT, ConstraintType.TEACHER_TIME_REGION_DAYS}:
            if self.day is not None or self.period is not None or self.periods:
                raise ValueError("Οι σύνθετες σχέσεις χρησιμοποιούν μόνο τον time_slots για το χρονικό πεδίο.")
            for key in ("teacher_ids", "subject_ids", "section_ids"):
                setattr(self, key, list(dict.fromkeys(getattr(self, key))))
            self.time_slots = list({(s.day, s.period): s for s in self.time_slots}.values())
        return self


ConstraintModel = Union[
    TeacherConstraint,
    SubjectConstraint,
    SectionConstraint,
    RoomConstraint,
    GlobalConstraint,
]


SUPPORTED_CONSTRAINT_TYPES_BY_SCOPE: dict[ConstraintScope, set[ConstraintType]] = {
    ConstraintScope.TEACHER: {
        ConstraintType.UNAVAILABLE,
        ConstraintType.MANDATORY_OFF,
        ConstraintType.SPECIFIC_PERIOD_OFF,
        ConstraintType.TEACHER_DAY_OFF,
        ConstraintType.TEACHER_MAX_PERIOD,
        ConstraintType.TEACHER_START_PERIOD,
        ConstraintType.TEACHER_NO_GAPS,
        ConstraintType.TEACHER_AVOID_FIRST_PERIOD,
        ConstraintType.AVOID_FIRST_PERIOD,
        ConstraintType.AVOID_LAST_PERIOD,
        ConstraintType.MAX_DAILY_HOURS,
        ConstraintType.MIN_DAILY_HOURS,
        ConstraintType.TEACHER_DAILY_HOURS_TARGET,
        ConstraintType.MIN_DAYS_BETWEEN_SUBJECT,
        ConstraintType.TEACHER_CONSECUTIVE_SUBJECT,
        ConstraintType.TEACHER_BREAK_AFTER_CONSECUTIVE,
        ConstraintType.TEACHER_SECTION_DAY,
        ConstraintType.TEACHER_DESIRED_GAPS,
        ConstraintType.TEACHER_MAX_GAPS,
        ConstraintType.MAX_GAPS_PER_WEEK,
    },
    ConstraintScope.SUBJECT: {
        ConstraintType.SUBJECT_UNAVAILABLE,
        ConstraintType.SUBJECT_SPREAD,
        ConstraintType.MIN_DAYS_BETWEEN_SUBJECT,
    },
    ConstraintScope.SECTION: {
        ConstraintType.SECTION_UNAVAILABLE,
        ConstraintType.SECTION_EARLY_FINISH,
        ConstraintType.SECTION_SUBJECT_SEQUENCE,
    },
    ConstraintScope.ROOM: {
        ConstraintType.ROOM_UNAVAILABLE,
    },
    ConstraintScope.GLOBAL: {ConstraintType.STAFF_NO_OVERLAP, ConstraintType.SCHOOL_EARLY_FINISH, ConstraintType.LESSON_ADJACENCY,
                            ConstraintType.SUBJECT_SET_DAILY_LIMIT, ConstraintType.TEACHER_TIME_REGION_DAYS},
}


# Τύποι που σκόπιμα δεν μοντελοποιούνται ξεχωριστά γιατί υπάρχει ισοδύναμος
# μηχανισμός. Το guidance εμφανίζεται σε validation και pre-solve warnings,
# ώστε ο χρήστης να ξέρει με τι να τους αντικαταστήσει.
UNSUPPORTED_CONSTRAINT_TYPE_GUIDANCE: dict[ConstraintType, str] = {
    ConstraintType.MAX_CONTINUOUS_HOURS: "Χρησιμοποίησε τον global κανόνα solver «Μέγιστες συνεχόμενες ώρες» (enforce_max_continuous).",
    ConstraintType.NO_GAPS_DAILY: "Χρησιμοποίησε τον περιορισμό teacher_no_gaps για τον συγκεκριμένο εκπαιδευτικό.",
    ConstraintType.MAX_DAILY_SUBJECT_REPETITION: "Χρησιμοποίησε τον περιορισμό subject_spread στο μάθημα.",
    ConstraintType.BALANCE_DAILY_LOAD: "Χρησιμοποίησε τον global κανόνα solver «Ισορροπία ημερήσιου φόρτου» (optimize_daily_load_balance).",
    ConstraintType.PREFER_CONSECUTIVE_LAB: "Χρησιμοποίησε τον περιορισμό teacher_consecutive_subject για το εργαστηριακό μάθημα.",
    ConstraintType.TEACHER_FAIR_DISTRIBUTION: "Χρησιμοποίησε τον global κανόνα solver «Δίκαιη κατανομή» (optimize_fair_distribution).",
    ConstraintType.ROOM_REQUIRED: "Όρισε αίθουσα απευθείας πάνω στην ανάθεση (room_id) ή supported_subject_ids στην αίθουσα.",
    ConstraintType.LAB_REQUIRED: "Μάρκαρε το μάθημα ως εργαστηριακό (is_lab) και άφησε ενεργό το enforce_lab_compatibility.",
}


def supported_constraint_types_for_scope(scope: ConstraintScope) -> set[ConstraintType]:
    return set(SUPPORTED_CONSTRAINT_TYPES_BY_SCOPE.get(scope, set()))


def is_supported_constraint(constraint: BaseConstraint) -> bool:
    return constraint.constraint_type in supported_constraint_types_for_scope(constraint.scope)


def unsupported_constraint_guidance(constraint: BaseConstraint) -> Optional[str]:
    if is_supported_constraint(constraint):
        return None
    return UNSUPPORTED_CONSTRAINT_TYPE_GUIDANCE.get(
        constraint.constraint_type,
        "Ο τύπος δεν μοντελοποιείται από τον solver και θα αγνοηθεί στη δημιουργία προγράμματος.",
    )
