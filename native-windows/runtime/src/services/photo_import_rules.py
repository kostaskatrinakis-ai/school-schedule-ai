"""Map explicit source restrictions to enforceable domain constraints."""
from src.domain.constraints import TeacherConstraint
from src.services.photo_import_matching import NeedsReview, resolve


def add_rule(trial, created, record):
    frame = trial.get("schedule_frame", {})
    active_days = frame.get("days", ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
    last_period = frame.get("periods_per_day", 7)
    days = list(dict.fromkeys(record.days or ([record.day] if record.day else [])))
    if any(day not in active_days for day in days):
        raise NeedsReview("Η ημέρα του περιορισμού δεν είναι ενεργή στο σχολείο.")
    if record.kind == "working_days":
        raise NeedsReview("Ποιες συγκεκριμένες ημέρες μπορεί να εργάζεται αυτός ο καθηγητής;")
    if record.kind == "other":
        raise NeedsReview("Ο περιορισμός δεν υποστηρίζεται αυτόματα σε αυτή τη μορφή. Διευκρίνισε τη ρύθμιση ή επίλεξε «Αργότερα».")
    teacher = resolve(trial, "teachers", record.teacher, created)
    common = {"teacher_id": teacher["id"]}
    parameters = []
    if record.kind == "max_period":
        if record.value is None or record.value > last_period:
            raise NeedsReview("Ποια είναι η τελευταία επιτρεπτή διδακτική ώρα;")
        # Day-specific slot exclusions are honored by every scheduling path;
        # the older max-period type applies to the whole week.
        if days:
            parameters = [dict(common, constraint_type="unavailable", periods=list(range(record.value + 1, last_period + 1)), day=day)
                          for day in days if record.value < last_period]
        else:
            parameters = [dict(common, constraint_type="teacher_max_period", max_period=record.value)]
    elif record.kind == "avoid_first":
        parameters = ([dict(common, constraint_type="unavailable", periods=[1], day=day) for day in days]
                      if days else [dict(common, constraint_type="teacher_avoid_first_period")])
    elif record.kind in {"day_off", "available_days"}:
        if not days:
            raise NeedsReview("Ποιες ημέρες αφορά ο περιορισμός;")
        excluded = [day for day in active_days if day not in days] if record.kind == "available_days" else days
        parameters = [dict(common, constraint_type="teacher_day_off", day=day) for day in excluded]
    elif record.kind == "unavailable":
        if not record.periods or any(type(value) is not int or not 1 <= value <= last_period for value in record.periods):
            raise NeedsReview("Ποιες διδακτικές ώρες δεν είναι διαθέσιμος ο καθηγητής;")
        parameters = [dict(common, constraint_type="unavailable", day=day, periods=sorted(set(record.periods))) for day in days or active_days]
    elif record.kind == "consecutive":
        if not record.subject:
            raise NeedsReview("Ποιο μάθημα πρέπει να γίνεται συνεχόμενο;")
        if not record.sections:
            raise NeedsReview("Σε ποια τμήματα πρέπει να γίνεται συνεχόμενο το μάθημα;")
        subject = resolve(trial, "subjects", record.subject, created)
        block = record.value or 2
        if block < 2 or block > last_period:
            raise NeedsReview("Πόσες συνεχόμενες διδακτικές ώρες χρειάζονται;")
        for name in record.sections:
            section = resolve(trial, "sections", name, created)
            matches = [row for row in trial.get("teaching_requirements", []) if row["teacher_id"] == teacher["id"]
                       and row["subject_id"] == subject["id"] and row["section_id"] == section["id"]]
            if len(matches) != 1 or matches[0]["hours_per_week"] < block:
                raise NeedsReview("Χρειάζεται πρώτα επιβεβαιωμένη ανάθεση με αρκετές εβδομαδιαίες ώρες για το συνεχόμενο μάθημα.")
            parameters.append(dict(common, constraint_type="teacher_consecutive_subject", subject_id=subject["id"],
                                   section_id=section["id"], min_consecutive_periods=block))
        if days:
            raise NeedsReview("Ο συνεχόμενος περιορισμός αφορά συγκεκριμένη ημέρα. Ρύθμισε πρώτα την ημέρα της ανάθεσης.")
    else:
        raise NeedsReview("Ο περιορισμός χρειάζεται διευκρίνιση.")
    count = 0
    for params in parameters:
        if any(all(old.get(key) == value for key, value in params.items()) and old.get("is_hard", True)
               for old in trial["constraints"]):
            continue
        if record.kind == "max_period" and any(old.get("teacher_id") == teacher["id"] and
                old.get("constraint_type") == "teacher_max_period" and old.get("day") == params.get("day")
                for old in trial["constraints"]):
            raise NeedsReview("Υπάρχει ήδη διαφορετικός περιορισμός τελευταίας ώρας.")
        trial["constraints"].append(TeacherConstraint(**params).model_dump(mode="json"))
        count += 1
    return count
