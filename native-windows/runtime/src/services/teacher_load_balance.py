"""Teacher load targets over declared available days; no invented instruction."""
from src.solvers.common import assignment_shadow_ids, blocked_slots_for_constraint, is_slot_availability_constraint


def available_teacher_days(data, teacher_id):
    days=[d.value for d in data.schedule_frame.days]
    blocked=set();off=set()
    from src.services.editable_schedule_rules import active_constraints
    for constraint in active_constraints(data):
        if not constraint.is_hard or getattr(constraint, "teacher_id", None) != teacher_id:
            continue
        if constraint.constraint_type.value == 'teacher_day_off' and constraint.day:
            off.add(constraint.day.value)
        if is_slot_availability_constraint(constraint):
            blocked.update(blocked_slots_for_constraint(data,constraint))
    from src.services.external_school_calendar import external_calendar
    calendar = external_calendar(data)
    available = []
    for i, day in enumerate(days):
        cell = calendar.get((teacher_id, day), {})
        if not cell.get("complete", True):
            continue
        protected = cell.get("blocked", set()) | cell.get("travel", set())
        local_available = day not in off and any(
            (i, p) not in blocked and p + 1 not in protected
            for p in range(data.schedule_frame.periods_per_day))
        # Known external lessons satisfy teaching presence; travel never does.
        if cell.get("teaching") or local_available:
            available.append(day)
    return available


def assigned_teacher_hours(data, teacher_id):
    shadow=assignment_shadow_ids(data)
    return sum(int(r.hours_per_week) for r in data.teaching_requirements
               if r.id not in shadow and teacher_id in {r.teacher_id,r.co_teacher_id})


def total_assigned_teacher_hours(data, teacher_id):
    from src.services.external_school_calendar import external_teaching_hours
    return assigned_teacher_hours(data, teacher_id) + external_teaching_hours(data, teacher_id)


def teacher_load_report(data, schedule):
    occupied={}
    for entry in schedule.entries():
        for teacher in {entry.teacher_id,entry.co_teacher_id}-{None}:
            occupied.setdefault((teacher,entry.slot.day.value),set()).add(entry.slot.period)
    from src.services.external_school_calendar import external_calendar, external_teaching_hours
    calendar = external_calendar(data)
    rows=[]
    for teacher in sorted(data.teachers,key=lambda t:t.id):
        days=available_teacher_days(data,teacher.id)
        hours=assigned_teacher_hours(data,teacher.id)
        external_hours = external_teaching_hours(data, teacher.id)
        loads={day:len(occupied.get((teacher.id,day),set()) | calendar.get((teacher.id,day),{}).get("teaching",set())) for day in days}
        target=(hours+external_hours)/len(days) if days else 0
        deviation=sum(abs(value-target) for value in loads.values())
        rows.append(dict(id=teacher.id,name=teacher.name,assigned_hours=hours,
                         local_hours=hours, external_hours=external_hours, total_hours=hours+external_hours,
                         load_complete=all(c["complete"] for (tid,_),c in calendar.items() if tid==teacher.id),
                         declared_weekly_hours=getattr(teacher,'max_weekly_hours',None),
                         available_days=days,target_per_day=target,daily_loads=loads,
                         absolute_deviation=round(deviation,6)))
    return rows


def teacher_balance_terms(model, loads, assigned_hours, periods, name, weight):
    count=len(loads)
    terms=[]
    for day,load in enumerate(loads):
        difference=model.NewIntVar(-assigned_hours,count*periods,f'{name}_diff_{day}')
        model.Add(difference==count*load-assigned_hours)
        absolute=model.NewIntVar(0,max(assigned_hours,count*periods),f'{name}_absolute_{day}')
        model.AddAbsEquality(absolute,difference)
        terms.append(absolute*weight)
    return terms
