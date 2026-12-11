"""A two-group rotation describes pupil hours, independently of teacher load."""
from pydantic import BaseModel, model_validator


class TeachingRotation(BaseModel):
    primary_subject_id: str
    subject_hours: dict[str, int]
    separate_primary_hours: bool = True

    @model_validator(mode="after")
    def validate_hours(self):
        if not self.primary_subject_id or self.primary_subject_id not in self.subject_hours:
            raise ValueError("Η εναλλαγή χρειάζεται κύριο μάθημα με εβδομαδιαίες ώρες.")
        if len(self.subject_hours) < 2 or any(not key or hours < 1 for key, hours in self.subject_hours.items()):
            raise ValueError("Κάθε μάθημα εναλλαγής χρειάζεται θετικό αριθμό ωρών.")
        primary = self.subject_hours[self.primary_subject_id]
        if sum(self.subject_hours.values()) != 2 * primary:
            raise ValueError("Οι ώρες των απέναντι μαθημάτων πρέπει να ισούνται με τις ώρες του κύριου μαθήματος.")
        return self
