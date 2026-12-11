"""Explicit teaching commitments outside the local school's lesson inventory."""
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from src.domain.enums import Day


class ExternalSchool(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=200)
    details_known: bool = True
    co_located: bool = True
    travel_periods: int = Field(0, ge=0, le=8)

    @model_validator(mode="after")
    def coherent_travel(self):
        self.id, self.name = self.id.strip(), self.name.strip()
        if not self.id or not self.name:
            raise ValueError("Συμπλήρωσε κωδικό και όνομα σχολείου.")
        if not self.details_known and (self.co_located or self.travel_periods):
            raise ValueError("Για σχολείο χωρίς στοιχεία δεν δηλώνεται αυτόματα συστέγαση ή χρόνος μετακίνησης.")
        if self.co_located and self.travel_periods:
            raise ValueError("Τα συστεγαζόμενα σχολεία δεν χρειάζονται ώρα μετακίνησης.")
        return self


class ExternalTeaching(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=120)
    teacher_id: str = Field(min_length=1)
    school_id: str = Field(min_length=1)
    day: Day
    periods: list[int] = Field(default_factory=list)
    excluded_periods: list[StrictInt] = Field(default_factory=list)
    all_day: bool = False
    teaching_hours_known: bool = True
    # Display metadata only; these are never local subjects or assignments.
    subject_name: str = Field(default="", max_length=200)
    section_name: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def coherent_periods(self):
        self.subject_name = self.subject_name.strip()
        self.section_name = self.section_name.strip()
        if any(isinstance(p, bool) or p < 1 or p > 12 for p in self.periods):
            raise ValueError("Οι διδακτικές ώρες πρέπει να είναι από 1 έως 12.")
        if len(set(self.periods)) != len(self.periods):
            raise ValueError("Η ίδια ώρα εμφανίζεται δύο φορές.")
        if len(set(self.excluded_periods)) != len(self.excluded_periods) or any(p < 1 or p > 12 for p in self.excluded_periods):
            raise ValueError("Οι εξαιρούμενες ώρες πρέπει να είναι μοναδικές, από 1 έως 12.")
        self.excluded_periods = sorted(self.excluded_periods)
        self.periods = sorted(self.periods)
        if self.teaching_hours_known and not self.periods:
            raise ValueError("Επίλεξε τις πραγματικές ώρες διδασκαλίας.")
        if not self.teaching_hours_known and (not self.all_day or self.periods):
            raise ValueError("Άγνωστο διδακτικό ωράριο επιτρέπεται μόνο για ολόκληρη ημέρα, χωρίς επινοημένες ώρες.")
        return self


class TeacherWorkloadTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    teacher_id: str = Field(min_length=1)
    daily_hours: int = Field(ge=1, le=12)
    hard: bool = False
    weight: int = Field(100, ge=1, le=100)


class TeacherTravel(BaseModel):
    """An explicit protected journey, never a teaching assignment."""
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=120)
    teacher_id: str = Field(min_length=1)
    day: Day
    periods: list[StrictInt] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_periods(self):
        if any(p < 1 or p > 12 for p in self.periods):
            raise ValueError("Οι ώρες μετακίνησης πρέπει να είναι από 1 έως 12.")
        if len(set(self.periods)) != len(self.periods):
            raise ValueError("Η ίδια ώρα μετακίνησης εμφανίζεται δύο φορές.")
        self.periods = sorted(self.periods)
        return self
