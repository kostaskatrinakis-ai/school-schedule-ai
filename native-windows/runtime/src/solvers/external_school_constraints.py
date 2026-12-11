"""Fixed external teaching and protected travel in regular/emergency CP models."""
from src.services.external_school_calendar import external_calendar


def add_external_occupancy(model, data, local_working, *, active_day=None):
    calendar = external_calendar(data)
    total = dict(local_working)
    for (teacher, di, pi), local in local_working.items():
        day = data.schedule_frame.days[di].value
        cell = calendar.get((teacher, day), {})
        # In emergency mode historical weekdays stay frozen; only the selected
        # day can be corrected if a recently entered commitment conflicts.
        if active_day is None or day == getattr(active_day, "value", active_day):
            if pi+1 in cell.get("blocked", set()) | cell.get("travel", set()):
                model.Add(local == 0)
        if pi+1 in cell.get("teaching", set()):
            total[teacher, di, pi] = 1
    return total


def add_workload_targets(model, data, loads, *, active_day=None, absent_teacher_ids=(), automatic_terms=None, include_preferences=True):
    calendar = external_calendar(data)
    terms = []
    for target in data.teacher_workload_targets:
        if not target.hard and not include_preferences:
            continue
        if target.teacher_id in absent_teacher_ids:
            continue
        for di, day in enumerate(data.schedule_frame.days):
            if active_day is not None and day.value != getattr(active_day, "value", active_day):
                continue
            if not calendar.get((target.teacher_id, day.value), {}).get("complete", True):
                continue
            load = loads[target.teacher_id, di]
            if target.hard:
                model.Add(load == target.daily_hours)
            else:
                deviation = model.NewIntVar(0, data.schedule_frame.periods_per_day, f"external_target_{target.teacher_id}_{di}")
                model.AddAbsEquality(deviation, load-target.daily_hours)
                terms.append(target.weight*deviation)
    if not include_preferences:
        return terms
    from src.services.automatic_workload_balance import automatic_balance_profiles
    for profile in automatic_balance_profiles(data):
        teacher = profile["teacher_id"]
        if teacher in absent_teacher_ids:
            continue
        for di, day in enumerate(data.schedule_frame.days):
            if day.value not in profile["days"] or (active_day is not None and day.value != getattr(active_day, "value", active_day)):
                continue
            deviation = model.NewIntVar(0, max(profile["total_hours"], data.schedule_frame.periods_per_day),
                                        f"automatic_load_deviation_{teacher}_{di}")
            model.AddMaxEquality(deviation, [0, profile["target_floor"]-loads[teacher, di],
                                            loads[teacher, di]-profile["target_ceiling"]])
            terms.append(profile["weight"]*deviation)
            if automatic_terms is not None:
                automatic_terms.append(terms[-1])
    return terms


def teacher_transit_slots(data):
    days = [d.value for d in data.schedule_frame.days]
    return {(tid, days.index(day), period-1) for (tid, day), cell in external_calendar(data).items()
            if day in days for period in cell["travel"]}


def add_teacher_transit(model, data, working):
    """Count actual campus changes, never every reserved availability buffer."""
    from src.services.external_school_calendar import transfer_periods
    calendar = external_calendar(data)
    days = [d.value for d in data.schedule_frame.days]
    result = {}
    n = data.schedule_frame.periods_per_day
    for (teacher, day), cell in calendar.items():
        if day not in days:
            continue
        di = days.index(day)
        possible = {}
        for first in range(1,n+1):
            for last in range(first+1,n+1):
                a, b = cell["schools"].get(first), cell["schools"].get(last)
                count = transfer_periods(data,a,b)
                if count == 0 or last-first-1 < count:
                    continue
                left, right = working[teacher,di,first-1], working[teacher,di,last-1]
                inside = [working[teacher,di,p-1] for p in range(first+1,last)]
                journey = model.NewBoolVar(f"journey_{teacher}_{di}_{first}_{last}")
                model.Add(journey <= left)
                model.Add(journey <= right)
                for item in inside:
                    model.Add(journey + item <= 1)
                model.Add(journey >= left+right-1-sum(inside))
                # Leave an external school immediately; otherwise travel just
                # before the fixed external appointment.
                slots = range(first+1,first+count+1) if a is not None and b is None else range(last-count,last)
                for period in slots:
                    possible.setdefault(period,[]).append(journey)
        for period in cell.get("manual_travel", set()):
            before = [working[teacher,di,p-1] for p in range(1,period)]
            after = [working[teacher,di,p-1] for p in range(period+1,n+1)]
            if not before or not after:
                continue
            left = model.NewBoolVar(f"manual_travel_before_{teacher}_{di}_{period}")
            right = model.NewBoolVar(f"manual_travel_after_{teacher}_{di}_{period}")
            transit = model.NewBoolVar(f"manual_travel_inside_{teacher}_{di}_{period}")
            model.AddMaxEquality(left,before)
            model.AddMaxEquality(right,after)
            model.AddMinEquality(transit,[left,right])
            possible.setdefault(period,[]).append(transit)
        for period, journeys in possible.items():
            travel = model.NewBoolVar(f"actual_transit_{teacher}_{di}_{period}")
            model.AddMaxEquality(travel,journeys)
            result[teacher,di,period-1] = travel
    return result
