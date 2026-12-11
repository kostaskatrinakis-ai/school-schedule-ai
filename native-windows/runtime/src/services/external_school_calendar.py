"""One calendar used by solvers, reports and validation; never creates lessons."""
from collections import defaultdict

_DAY_NAMES = dict(Monday="Δευτέρα", Tuesday="Τρίτη", Wednesday="Τετάρτη",
                  Thursday="Πέμπτη", Friday="Παρασκευή", Saturday="Σάββατο", Sunday="Κυριακή")


def commitment_periods(row):
    return set(row.periods) - set(row.excluded_periods)


def commitment_blocked_periods(row, periods_per_day):
    return set(range(1, periods_per_day+1) if row.all_day else row.periods) - set(row.excluded_periods)


def external_configuration_warnings(data):
    unknown = {s.id for s in data.external_schools if not s.details_known}
    if any(r.school_id in unknown for r in data.external_teaching):
        return ["Υπάρχουν ώρες σε άλλο σχολείο χωρίς συμπληρωμένα στοιχεία. Μετρούν ως διδασκαλία, αλλά δεν έχει δηλωθεί αν χρειάζεται μετακίνηση· όρισε τις ώρες μετακίνησης ή συμπλήρωσε τα στοιχεία του σχολείου."]
    return []


def external_calendar(data):
    schools = {school.id: school for school in data.external_schools}
    result = {}
    n = data.schedule_frame.periods_per_day
    for row in data.external_teaching:
        cell = result.setdefault((row.teacher_id, row.day.value), {
            "teaching": set(), "blocked": set(), "travel": set(), "schools": {}, "complete": True, "manual_travel": set()})
        cell["blocked"].update(commitment_blocked_periods(row,n))
        if row.teaching_hours_known:
            cell["teaching"].update(commitment_periods(row))
        else:
            cell["complete"] = False
        for period in commitment_periods(row):
            cell["schools"][period] = row.school_id
            school = schools.get(row.school_id)
            travel = 0 if school is None or school.co_located else school.travel_periods
            cell["travel"].update(p for p in range(max(1, period-travel), min(n, period+travel)+1)
                                  if p != period)
    for row in data.teacher_travel:
        cell = result.setdefault((row.teacher_id, row.day.value), {
            "teaching": set(), "blocked": set(), "travel": set(), "schools": {}, "complete": True, "manual_travel": set()})
        cell["manual_travel"].update(row.periods)
        cell["travel"].update(row.periods)
    for cell in result.values():
        cell["travel"] -= cell["blocked"]
    return result


def external_input_errors(data):
    if not (data.external_schools or data.external_teaching or data.teacher_workload_targets or data.teacher_travel):
        return []
    errors = []
    schools = {s.id: s for s in data.external_schools}
    teachers = {t.id: t.name for t in data.teachers}
    days = {d.value for d in data.schedule_frame.days}
    n = data.schedule_frame.periods_per_day
    for label, rows, key in [("σχολείου", data.external_schools, "id"),
                              ("εξωτερικής διδασκαλίας", data.external_teaching, "id"),
                              ("χειροκίνητης μετακίνησης", data.teacher_travel, "id"),
                              ("στόχου ωραρίου", data.teacher_workload_targets, "teacher_id")]:
        values = [getattr(r, key) for r in rows]
        if len(values) != len(set(values)):
            errors.append(f"Υπάρχουν διπλοί κωδικοί {label}.")
    occupied = defaultdict(dict)
    for row in data.external_teaching:
        teacher = teachers.get(row.teacher_id, "Ο εκπαιδευτικός")
        day = _DAY_NAMES.get(row.day.value, row.day.value)
        school_name = schools[row.school_id].name if row.school_id in schools else "άλλο σχολείο"
        if row.teacher_id not in teachers:
            errors.append("Δεν βρέθηκε ο εκπαιδευτικός αυτής της δήλωσης. Επίλεξε ξανά εκπαιδευτικό.")
        if row.school_id not in schools:
            errors.append(f"{teacher} — {day}: δεν βρέθηκε το άλλο σχολείο. Επίλεξε ξανά σχολείο.")
        if row.day.value not in days or any(p > n for p in [*row.periods,*row.excluded_periods]):
            errors.append(f"{teacher} — {day}: η ημέρα ή οι ώρες στο «{school_name}» είναι εκτός σχολικού ωραρίου.")
        cell = occupied[row.teacher_id, row.day.value]
        if not commitment_blocked_periods(row,n):
            errors.append(f"{teacher} — {day}: η δήλωση στο «{school_name}» δεν περιλαμβάνει ενεργές ώρες.")
        for period in sorted(commitment_blocked_periods(row,n)):
            if period in cell:
                previous = schools.get(cell[period])
                previous_name = previous.name if previous else "άλλο σχολείο"
                if cell[period] == row.school_id:
                    errors.append(f"{teacher} — {day}, {period}η ώρα: η ώρα υπάρχει ήδη στο «{school_name}». "
                                  "Άνοιξε «Σχολείο & ώρες» για να αλλάξεις την υπάρχουσα δήλωση.")
                else:
                    errors.append(f"{teacher} — {day}, {period}η ώρα: οι δηλώσεις στα «{previous_name}» και «{school_name}» συμπίπτουν. "
                                  "Ο εκπαιδευτικός δεν μπορεί να βρίσκεται σε δύο σχολεία την ίδια ώρα. Διόρθωσε μία από τις δύο δηλώσεις.")
            cell[period] = row.school_id
    travel_occupied = defaultdict(set)
    for row in data.teacher_travel:
        teacher = teachers.get(row.teacher_id, "Ο εκπαιδευτικός")
        day = _DAY_NAMES.get(row.day.value, row.day.value)
        if row.teacher_id not in teachers:
            errors.append("Δεν βρέθηκε ο εκπαιδευτικός της μετακίνησης. Επίλεξε ξανά εκπαιδευτικό.")
        if row.day.value not in days or any(p > n for p in row.periods):
            errors.append(f"{teacher} — {day}: η ημέρα ή οι ώρες μετακίνησης είναι εκτός σχολικού ωραρίου.")
        key = (row.teacher_id, row.day.value)
        if travel_occupied[key].intersection(row.periods):
            errors.append(f"{teacher} — {day}: η ίδια ώρα μετακίνησης έχει δηλωθεί δύο φορές. Διόρθωσε την υπάρχουσα μετακίνηση.")
        travel_occupied[key].update(row.periods)
        if set(row.periods).intersection(occupied[key]):
            hours = ", ".join(f"{p}η" for p in sorted(set(row.periods).intersection(occupied[key])))
            errors.append(f"{teacher} — {day}: η μετακίνηση συμπίπτει με διδασκαλία σε άλλο σχολείο ({hours} ώρα). Επίλεξε άλλες ώρες μετακίνησης.")
    for (tid, day), cells in occupied.items():
        items = sorted(cells.items())
        for (first, aid), (second, bid) in zip(items, items[1:]):
            if aid == bid or aid not in schools or bid not in schools:
                continue
            a, b = schools[aid], schools[bid]
            travel = transfer_periods(data, aid, bid)
            if second-first-1 < travel:
                errors.append(f"{teachers.get(tid, 'Ο εκπαιδευτικός')} — {_DAY_NAMES.get(day, day)}: δεν επαρκεί ο χρόνος μετακίνησης "
                              f"ανάμεσα στα «{a.name}» ({first}η ώρα) και «{b.name}» ({second}η ώρα). "
                              f"Χρειάζονται {travel} ελεύθερες διδακτικές περίοδοι ανάμεσά τους.")
    for target in data.teacher_workload_targets:
        if target.teacher_id not in teachers:
            errors.append("Ο στόχος ημερήσιου ωραρίου αφορά ανύπαρκτο εκπαιδευτικό.")
        if target.daily_hours > n:
            errors.append("Ο στόχος ημερήσιου ωραρίου ξεπερνά το σχολικό ωράριο.")
        if target.hard and any(r.teacher_id == target.teacher_id and not r.teaching_hours_known for r in data.external_teaching):
            errors.append("Για υποχρεωτικό ημερήσιο σύνολο πρέπει πρώτα να δηλωθούν οι ακριβείς ώρες στο άλλο σχολείο.")
    return list(dict.fromkeys(errors))


def external_schedule_errors(data, schedule, *, day=None):
    if not (data.external_teaching or data.teacher_travel):
        return []
    calendar = external_calendar(data)
    names = {t.id: t.name for t in data.teachers}
    errors = []
    for entry in schedule.entries():
        current_day = entry.slot.day.value
        if day is not None and current_day != getattr(day, "value", day):
            continue
        for tid in {entry.teacher_id, entry.co_teacher_id} - {None}:
            cell = calendar.get((tid, current_day), {})
            period = entry.slot.period
            if period in cell.get("blocked", set()):
                errors.append(f"{names.get(tid, tid)}: μάθημα στο τοπικό και σε άλλο σχολείο την ίδια ώρα ({_DAY_NAMES.get(current_day, current_day)}, {period}η).")
            elif period in cell.get("travel", set()):
                errors.append(f"{names.get(tid, tid)}: η {period}η ώρα ({_DAY_NAMES.get(current_day, current_day)}) απαιτείται για μετακίνηση σε άλλο σχολείο.")
    return list(dict.fromkeys(errors))


def external_teaching_hours(data, teacher_id):
    return sum(len(cell["teaching"]) for (tid, _), cell in external_calendar(data).items() if tid == teacher_id)


def external_overview(data, teacher_id=None, schedule=None):
    schedule = schedule or data.base_schedule
    from src.services.automatic_workload_balance import automatic_balance_quality
    balance = {row["teacher_id"]: row for row in automatic_balance_quality(data, schedule)["automatic_workload_balance"]}
    calendar = external_calendar(data)
    local = defaultdict(set)
    for entry in schedule.entries():
        for tid in {entry.teacher_id, entry.co_teacher_id} - {None}:
            local[tid, entry.slot.day.value].add(entry.slot.period)
    teachers = []
    for teacher in data.teachers:
        if teacher_id and teacher.id != teacher_id:
            continue
        day_rows = []
        complete = True
        for day in data.schedule_frame.days:
            cell = calendar.get((teacher.id, day.value), {})
            local_periods = local[teacher.id, day.value]
            external = cell.get("teaching", set())
            total = local_periods | external
            # Only a transit inside the actual teaching span is a journey.
            interior = set(range(min(total), max(total)+1)) if total else set()
            travel = actual_transit_periods(data, cell, total)
            gaps = interior - total - travel
            complete = complete and cell.get("complete", True)
            day_rows.append({"day": day.value, "local_periods": sorted(local_periods),
                "external_periods": sorted(external), "blocked_periods": sorted(cell.get("blocked", set())),
                "travel_periods": sorted(travel), "manual_travel_periods": sorted(cell.get("manual_travel", set())), "reserved_travel_periods": sorted(cell.get("travel", set())), "teaching_hours": len(total), "gaps": sorted(gaps),
                "load_complete": cell.get("complete", True), "schools_by_period": cell.get("schools", {})})
        local_hours = sum(len(r["local_periods"]) for r in day_rows)
        external_hours = sum(len(r["external_periods"]) for r in day_rows)
        teachers.append({"teacher_id": teacher.id, "teacher_name": teacher.name, "local_hours": local_hours,
            "external_hours": external_hours, "total_hours": local_hours+external_hours,
            "load_complete": complete, "days": day_rows,
            "automatic_balance": balance.get(teacher.id)})
    return {"schools": [s.model_dump(mode="json") for s in data.external_schools],
            "commitments": [r.model_dump(mode="json") for r in data.external_teaching if not teacher_id or r.teacher_id == teacher_id],
            "teacher_travel": [t.model_dump(mode="json") for t in data.teacher_travel if not teacher_id or t.teacher_id == teacher_id],
            "targets": [t.model_dump(mode="json") for t in data.teacher_workload_targets if not teacher_id or t.teacher_id == teacher_id],
            "warnings": external_configuration_warnings(data), "teachers": teachers}


def idle_periods(work, transit=()):
    work = set(work)
    return set(range(min(work), max(work)+1)) - work - set(transit) if work else set()


def transfer_periods(data, first_school, last_school):
    if first_school == last_school:
        return 0
    schools = {s.id:s for s in data.external_schools}
    # Each configured duration is relative to the local school. Without an
    # explicit direct route, travelling via it is the conservative safe route.
    return sum(school.travel_periods if not school.co_located else 0
               for school in (schools[sid] for sid in [first_school,last_school] if sid in schools))


def actual_transit_periods(data, cell, teaching_periods):
    periods = sorted(teaching_periods)
    interior = set(range(min(periods)+1, max(periods))) if periods else set()
    result = cell.get("manual_travel", set()) & interior - set(periods)
    for first,last in zip(periods,periods[1:]):
        a,b = cell.get("schools",{}).get(first),cell.get("schools",{}).get(last)
        count = transfer_periods(data,a,b)
        if count and last-first-1 >= count:
            result.update(range(first+1,first+count+1) if a is not None and b is None else range(last-count,last))
    return result


def external_target_errors(data, schedule, *, day=None, absent_teacher_ids=()):
    if not any(target.hard for target in data.teacher_workload_targets):
        return []
    rows = {r["teacher_id"]:r for r in external_overview(data,schedule=schedule)["teachers"]}
    errors = []
    for target in data.teacher_workload_targets:
        if not target.hard or target.teacher_id in absent_teacher_ids:
            continue
        row = rows.get(target.teacher_id)
        if row and any(d["teaching_hours"] != target.daily_hours for d in row["days"]
                       if day is None or d["day"] == getattr(day,"value",day)):
            errors.append(f"Δεν τηρείται το συνολικό ημερήσιο διδακτικό ωράριο: {row['teacher_name']}.")
    return errors


def workload_target_quality(data, schedule):
    """Weighted target deviations; local assignment coverage stays independent."""
    if not data.teacher_workload_targets:
        return dict(workload_target_cost=0,workload_targets=[])
    overview = {row["teacher_id"]: row for row in external_overview(data,schedule=schedule)["teachers"]}
    rows = []
    cost = 0
    for target in data.teacher_workload_targets:
        teacher = overview.get(target.teacher_id)
        if teacher is None:
            continue
        loads = {day["day"]: day["teaching_hours"] for day in teacher["days"] if day["load_complete"]}
        deviation = sum(abs(hours-target.daily_hours) for hours in loads.values())
        if not target.hard:
            cost += target.weight*deviation
        rows.append(dict(teacher_id=target.teacher_id,daily_hours=target.daily_hours,
            hard=target.hard,weight=target.weight,deviation=deviation,daily_loads=loads,
            load_complete=teacher["load_complete"]))
    return dict(workload_target_cost=cost,workload_targets=rows)
