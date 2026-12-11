"""Shared validation and targeting for explicit consecutive lesson blocks."""
def consecutive_error(constraint, school):
    block = constraint.get("min_consecutive_periods")
    if block is None:
        return None
    kind = constraint.get("constraint_type")
    if kind not in {"teacher_consecutive_subject", "teacher_break_after_consecutive"}:
        return "Οι συνεχόμενες ώρες ισχύουν μόνο στον αντίστοιχο περιορισμό μαθήματος."
    if block > school.get("schedule_frame", {}).get("periods_per_day", 7):
        return "Οι συνεχόμενες ώρες υπερβαίνουν τις διαθέσιμες ώρες μιας ημέρας."
    if kind == "teacher_break_after_consecutive":
        return None
    matches = [row for row in school.get("teaching_requirements", []) if
               row["teacher_id"] == constraint.get("teacher_id") and
               (not constraint.get("subject_id") or row["subject_id"] == constraint["subject_id"]) and
               (not constraint.get("section_id") or row["section_id"] == constraint["section_id"])]
    if not matches:
        return "Δεν υπάρχει αντίστοιχη ανάθεση για τις συνεχόμενες ώρες."
    if any(row["hours_per_week"] < block for row in matches):
        return "Οι συνεχόμενες ώρες υπερβαίνουν τις εβδομαδιαίες ώρες της ανάθεσης."
    return None
