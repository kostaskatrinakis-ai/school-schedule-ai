"""Validated gap preferences; daily and weekly limits can coexist."""
import uuid

from src.domain.constraints import TeacherConstraint
from src.domain.enums import ConstraintType


def set_teacher_gap_preference(data, parsed):
    teacher_id = str(parsed.get("teacher_id") or "").strip()
    if teacher_id not in {teacher.id for teacher in data.teachers}:
        raise ValueError("Επίλεξε έναν υπάρχοντα καθηγητή.")
    mode = str(parsed.get("mode") or parsed.get("rule") or "none").strip().lower()
    kinds = {"no_gaps": ConstraintType.TEACHER_NO_GAPS,
             "max_gaps": ConstraintType.TEACHER_MAX_GAPS,
             "desired_gaps": ConstraintType.TEACHER_DESIRED_GAPS,
             "max_weekly_gaps": ConstraintType.MAX_GAPS_PER_WEEK}
    if mode not in {"none", *kinds}:
        raise ValueError("Μη υποστηριζόμενη προτίμηση κενών.")
    daily = {ConstraintType.TEACHER_NO_GAPS, ConstraintType.TEACHER_MAX_GAPS,
             ConstraintType.TEACHER_DESIRED_GAPS}
    affected = {ConstraintType.MAX_GAPS_PER_WEEK} if mode == "max_weekly_gaps" else daily
    if mode == "none":
        affected = daily | {ConstraintType.MAX_GAPS_PER_WEEK}
    options = {}
    value = None
    if mode in {"max_gaps", "desired_gaps", "max_weekly_gaps"}:
        key = "max_per_week" if mode == "max_weekly_gaps" else "max_per_day"
        value = int(parsed.get(key, parsed.get("value", 1)))
        maximum = 60 if mode == "max_weekly_gaps" else 6
        if not 0 <= value <= maximum:
            raise ValueError(f"Το όριο κενών πρέπει να είναι από 0 έως {maximum}.")
        options["max_weekly_gaps" if mode == "max_weekly_gaps" else "desired_gaps"] = value
    weight = int(parsed.get("weight", 50 if mode == "no_gaps" else 30))
    if not 1 <= weight <= 100:
        raise ValueError("Το βάρος πρέπει να είναι από 1 έως 100.")
    updated = data.model_copy(deep=True)
    matching = [c for c in updated.constraints if getattr(c, "teacher_id", None) == teacher_id
                and c.constraint_type in affected]
    updated.constraints = [c for c in updated.constraints if c not in matching]
    if mode == "none":
        return updated, "Αφαιρέθηκαν οι προτιμήσεις κενών του καθηγητή."
    existing = next((c for c in matching if c.constraint_type == kinds[mode]), None)
    updated.constraints.append(TeacherConstraint(
        id=existing.id if existing else f"CTR_GAP_{uuid.uuid4().hex[:10].upper()}",
        teacher_id=teacher_id, constraint_type=kinds[mode], is_hard=False, weight=weight, **options))
    if mode == "max_weekly_gaps":
        message = f"Ορίστηκε προτίμηση έως {value} κενά/εβδομάδα."
    elif mode == "no_gaps":
        message = "Ορίστηκε προτίμηση χωρίς μεμονωμένα κενά."
    elif mode == "desired_gaps":
        message = f"Ορίστηκε προτίμηση {value} κενά/μέρα."
    else:
        message = f"Ορίστηκε προτίμηση έως {value} κενά/μέρα."
    return updated, message
