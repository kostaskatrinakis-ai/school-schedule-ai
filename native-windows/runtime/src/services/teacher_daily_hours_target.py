"""Exactly N occupied teaching periods on one chosen or solver-selected day.

Known external-school teaching participates, as in min/max_daily_hours. Gaps,
travel and duplicate co-teaching entries are not extra teaching hours.
"""
from collections import defaultdict

KIND = "teacher_daily_hours_target"
DAY_NAMES = {"Monday": "Δευτέρα", "Tuesday": "Τρίτη", "Wednesday": "Τετάρτη",
             "Thursday": "Πέμπτη", "Friday": "Παρασκευή"}


def target_hours_error(rule, school):
    if rule.get("constraint_type") != KIND:
        return None
    target = rule.get("target_hours")
    if type(target) is not int or not 1 <= target <= 12:
        return "Επίλεξε ακέραιο στόχο από 1 έως 12 διδακτικές ώρες."
    frame = school.get("schedule_frame", {})
    if target > frame.get("periods_per_day", 7):
        return "Ο στόχος διδακτικών ωρών υπερβαίνει τις ώρες μιας ημέρας του σχολείου."
    if rule.get("day") is not None and rule["day"] not in frame.get("days", []):
        return "Η επιλεγμένη ημέρα δεν περιλαμβάνεται στις ημέρες λειτουργίας του σχολείου."
    return None


def target_hours_description(rule, include_teacher=True):
    day = rule.day.value if rule.day else None
    scope = ("την " + DAY_NAMES.get(day, day)) if day else "σε τουλάχιστον μία οποιαδήποτε ημέρα"
    prefix = rule.teacher_id + " · " if include_teacher else ""
    return (f"{prefix}Ακριβώς {rule.target_hours} διδακτικές ώρες {scope}. "
            "Μετρούν η συνδιδασκαλία και οι γνωστές ώρες σε άλλα σχολεία, χωρίς διπλομέτρηση· όχι τα κενά ή οι μετακινήσεις.")


def teaching_periods(data, schedule):
    occupied = defaultdict(set)
    for entry in schedule.entries():
        for teacher in {entry.teacher_id, entry.co_teacher_id} - {None}:
            occupied[teacher, entry.slot.day.value].add(entry.slot.period)
    from src.services.external_school_calendar import external_calendar
    for key, cell in external_calendar(data).items():
        occupied[key].update(cell["teaching"])
    return occupied


def target_hours_deviation(data, rule, occupied):
    """One distance, not a per-day sum: any-day means at least one exact match."""
    days = [rule.day.value] if rule.day else [day.value for day in data.schedule_frame.days]
    distances = [(abs(len(set(occupied.get((rule.teacher_id, day), ()))) - rule.target_hours), day)
                 for day in days]
    if not distances:
        return rule.target_hours, []
    units = min(amount for amount, _ in distances)
    # On violation show the closest alternatives, rather than blaming every day.
    return units, [day for amount, day in distances if units and amount == units]


def add_teacher_daily_hours_targets(context):
    from src.services.editable_schedule_rules import active_constraints

    terms = []
    for rule in active_constraints(context.payload):
        if rule.constraint_type.value != KIND or rule.teacher_id not in context.teacher_ids:
            continue
        error = target_hours_error(rule.model_dump(mode="json"),
                                   {"schedule_frame": context.payload.schedule_frame.model_dump(mode="json")})
        if error:
            raise ValueError(error)
        indices = [index for index, day in enumerate(context.day_values)
                   if rule.day is None or day == rule.day.value]
        deviations = []
        for index in indices:
            delta = context.model.NewIntVar(0, context.num_periods,
                                            f"daily_target_{rule.id}_{index}")
            context.model.AddAbsEquality(delta,
                context.teacher_daily_loads[rule.teacher_id, index] - rule.target_hours)
            deviations.append(delta)
        if not deviations:
            raise ValueError("Ο στόχος διδακτικών ωρών δεν αντιστοιχεί σε διαθέσιμη ημέρα.")
        closest = context.model.NewIntVar(0, context.num_periods, f"daily_target_best_{rule.id}")
        context.model.AddMinEquality(closest, deviations)
        if rule.is_hard:
            context.model.Add(closest == 0)
        else:
            terms.append(rule.weight * closest)
    return terms
