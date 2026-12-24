"""Our XML file-format adapter; no FET/AGPL engine code is embedded."""
import json
from collections import defaultdict
from xml.etree import ElementTree as ET
from src.solvers.common import resolve_room_candidates,assignment_shadow_ids
from src.data_models import WeeklySchedule,ScheduledAssignment,ScheduleEntry,TimeSlot
from src.services.schedule_quality import hard_schedule_errors


def add(parent,tag,text=None):
    node=ET.SubElement(parent,tag)
    if text is not None:node.text=str(text)
    return node


def constraint(parent,kind,values):
    node=add(parent,kind);add(node,'Weight_Percentage',100)
    for key,value in values:add(node,key,value)
    add(node,'Active','true');return node


def _time_slots(parent, prefix, days, cells):
    for day, period in sorted(cells):
        slot = add(parent, prefix + "_Time_Slot")
        add(slot, prefix + "_Day", days[day])
        add(slot, prefix + "_Hour", period + 1)


_LIMIT_FIELDS = {
    "MinDaysPerWeek": "Minimum_Days_Per_Week",
    "MaxDaysPerWeek": "Max_Days_Per_Week",
    "MinHoursDaily": "Minimum_Hours_Daily",
    "MaxHoursDaily": "Maximum_Hours_Daily",
    "MaxHoursContinuously": "Maximum_Hours_Continuously",
    "MaxGapsPerDay": "Max_Gaps",
    "MaxGapsPerWeek": "Max_Gaps",
}


def _write_rules(plan, times, space, byreq, avoid_student_gaps):
    unavailable = {
        "teacher": (times, "ConstraintTeacherNotAvailableTimes", "Teacher"),
        "section": (times, "ConstraintStudentsSetNotAvailableTimes", "Students"),
        "room": (space, "ConstraintRoomNotAvailableTimes", "Room"),
    }
    for (scope, key), blocked in sorted(plan.blocked.items()):
        if not blocked:
            continue
        # FET skips unavailable slots when counting gaps. SSA counts periods
        # on the clock. An activity whitelist keeps these periods on the clock.
        gap_rule = any((key, kind) in plan.limits for kind in ("MaxGapsPerDay", "MaxGapsPerWeek"))
        if scope == "subject" or (scope == "teacher" and gap_rule and blocked != plan.grid):
            allowed = plan.grid - blocked
            if not allowed:
                continue  # no activities for this subject (checked in preflight)
            fields = [("Teacher", key if scope == "teacher" else ""), ("Students", ""),
                      ("Subject", key if scope == "subject" else ""), ("Activity_Tag", ""),
                      ("Duration", ""), ("Number_of_Preferred_Time_Slots", len(allowed))]
            node = constraint(times, "ConstraintActivitiesPreferredTimeSlots", fields)
            _time_slots(node, "Preferred", plan.days, allowed)
            continue
        if scope == "section" and avoid_student_gaps:
            # A gap-free class starts at period 1 and may never resume after a
            # blocked slot, even though FET would otherwise skip that slot.
            blocked = {(d, h) for d, first in blocked for h in range(first, plan.n)}
        parent, tag, field = unavailable[scope]
        node = constraint(parent, tag, [(field, key), ("Number_of_Not_Available_Times", len(blocked))])
        for day, period in sorted(blocked):
            slot = add(node, "Not_Available_Time")
            add(slot, "Day", plan.days[day])
            add(slot, "Hour", period + 1)
    for (teacher, kind), value in sorted(plan.limits.items()):
        fields = [("Teacher", teacher), (_LIMIT_FIELDS[kind], value)]
        if kind == "MinHoursDaily":
            fields.append(("Allow_Empty_Days", "true"))
        constraint(times, "ConstraintTeacher" + kind, fields)
    for (teacher, start, end), limit in sorted(plan.intervals.items()):
        constraint(times, "ConstraintTeacherIntervalMaxDaysPerWeek", [
            ("Teacher", teacher), ("Interval_Start_Hour", start + 1),
            ("Interval_End_Hour", end + 1 if end < plan.n else ""), ("Max_Days_Per_Week", limit)])
    for reqs, cells, limit, mode in plan.selections:
        ids = [aid for rid in reqs for aid in byreq[rid]]
        if mode == "simultaneous":
            tag, field = "ConstraintActivitiesMaxSimultaneousInSelectedTimeSlots", "Max_Number_of_Simultaneous_Activities"
        else:
            tag = f"ConstraintActivitiesOccupy{mode.title()}TimeSlotsFromSelection"
            field = f"{mode.title()}_Number_of_Occupied_Time_Slots"
        fields = [("Number_of_Activities", len(ids)), *(("Activity_Id", aid) for aid in ids),
                  ("Number_of_Selected_Time_Slots", len(cells))]
        node = constraint(times, tag, fields)
        _time_slots(node, "Selected", plan.days, cells)
        add(node, field, limit)
    for first, second, either, day in sorted(plan.pairs):
        a, b = byreq[first[0]][first[1]], byreq[second[0]][second[1]]
        tag = "ConstraintTwoActivitiesGrouped" if either else "ConstraintTwoActivitiesConsecutive"
        constraint(times, tag, [("First_Activity_Id", a), ("Second_Activity_Id", b)])
        if day:
            node = constraint(times, "ConstraintActivityPreferredTimeSlots",
                              [("Activity_Id", a), ("Number_of_Preferred_Time_Slots", plan.n)])
            _time_slots(node, "Preferred", plan.days, [(plan.days.index(day), p) for p in range(plan.n)])
    spread = {}
    for reqs, gap in plan.spread:
        ids = tuple(aid for rid in reqs for aid in byreq[rid])
        if len(ids) > 1:
            spread[ids] = max(gap, spread.get(ids, 1))
    for ids, gap in sorted(spread.items()):
        node = constraint(times, "ConstraintMinDaysBetweenActivities", [
            ("Consecutive_If_Same_Day", "false"), ("Number_of_Activities", len(ids)), ("MinDays", gap)])
        for aid in ids:
            add(node, "Activity_Id", aid)


def export_fet(data,path):
    from src.solvers.fet_capabilities import ExportRules, fet_capabilities
    from src.solvers.fet_source import source_available, write_source
    if source_available(data):
        return write_source(data, path)
    plan = ExportRules(data)
    capabilities = fet_capabilities(data, probe=False, compiled=plan)
    if not capabilities["supported"]:
        raise ValueError("; ".join(capabilities["unsupported"]))
    root=ET.Element('fet',version='7.11.0');add(root,'Mode','Official');add(root,'Institution_Name',data.school_name)
    add(root,'Comments','External personal trial; independently validated before acceptance.')
    days=[day.value for day in data.schedule_frame.days];periods=data.schedule_frame.periods_per_day
    dl=add(root,'Days_List');add(dl,'Number_of_Days',len(days))
    for day in days:add(add(dl,'Day'),'Name',day)
    hl=add(root,'Hours_List');add(hl,'Number_of_Hours',periods)
    for period in range(1,periods+1):add(add(hl,'Hour'),'Name',str(period))
    students=add(root,'Students_List');year=add(students,'Year');add(year,'Name','School');add(year,'Number_of_Students',sum(s.count for s in data.sections if not s.is_teaching_group))
    for section in sorted(data.sections,key=lambda s:s.id):
        group=add(year,'Group');add(group,'Name',section.id);add(group,'Number_of_Students',section.count);add(group,'Comments',section.name)
        for name, count in plan.student_sets.get(section.id, [(section.id+'.atomic', section.count)]):
            atomic=add(group,'Subgroup');add(atomic,'Name',name);add(atomic,'Number_of_Students',count)
    for list_tag,item_tag,items in [('Teachers_List','Teacher',data.teachers),('Subjects_List','Subject',data.subjects),('Rooms_List','Room',data.rooms)]:
        node=add(root,list_tag)
        for item in sorted(items,key=lambda x:x.id):
            child=add(node,item_tag);add(child,'Name',item.id);add(child,'Comments',item.name)
            if item_tag=='Room':add(child,'Building','');add(child,'Capacity',item.capacity if item.capacity is not None else 30000)
    add(root,'Activity_Tags_List');add(root,'Buildings_List')
    acts=add(root,'Activities_List');times=add(root,'Time_Constraints_List');space=add(root,'Space_Constraints_List')
    constraint(times,'ConstraintBasicCompulsoryTime',[]);constraint(space,'ConstraintBasicCompulsorySpace',[])
    mapping={};byreq=defaultdict(list);shadow=assignment_shadow_ids(data)
    for req in sorted(data.teaching_requirements,key=lambda x:x.id):
        if req.id in shadow:continue
        rooms=resolve_room_candidates(data,req)
        if not rooms:raise ValueError('Καμία συμβατή αίθουσα για '+req.id)
        for lesson in range(int(req.hours_per_week)):
            aid=str(len(mapping)+1);byreq[req.id].append(aid);mapping[aid]={'requirement_id':req.id,'lesson_index':lesson}
            activity=add(acts,'Activity')
            for teacher in dict.fromkeys([req.teacher_id,req.co_teacher_id]):
                if teacher:add(activity,'Teacher',teacher)
            for tag,value in [('Subject',req.subject_id),('Students',req.section_id),('Duration',1),('Total_Duration',1),('Id',aid),('Activity_Group_Id',0),('Active','true'),('Comments',req.id+'#'+str(lesson))]:add(activity,tag,value)
            if rooms!=[None]:
                node=constraint(space,'ConstraintActivityPreferredRooms',[('Activity_Id',aid),('Number_of_Preferred_Rooms',len(rooms))])
                for room in rooms:add(node,'Preferred_Room',room)
    _write_rules(plan, times, space, byreq, data.solver_rules.avoid_student_gaps)
    if plan.gym:
        plan.gym.write(data, root, times, byreq)
    if data.solver_rules.avoid_student_gaps:
        for section in data.sections:
            if section.is_teaching_group:
                continue  # Continuity applies to pupils, across all their lessons.
            constraint(times,'ConstraintStudentsSetMaxGapsPerDay',[('Students',section.id),('Max_Gaps',0)])
            constraint(times,'ConstraintStudentsSetEarlyMaxBeginningsAtSecondHour',[('Students',section.id),('Max_Beginnings_At_Second_Hour',0)])
    ET.indent(root)
    # Avoid platform-specific text mode when the companion binds to the XML bytes.
    path.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True).replace(b"\r\n", b"\n"))
    path.with_suffix(".mapping.json").write_bytes(json.dumps(mapping, ensure_ascii=False, indent=2).encode())
    return mapping


def import_fet_schedule(data,path,mapping):
    root=ET.parse(path).getroot();rows=defaultdict(list);seen=set();requirements={r.id:r for r in data.teaching_requirements}
    from src.solvers.fet_source import output_labels
    days, hours, rooms = output_labels(data)
    # FET output order is not the lesson order used by the exporter.
    def lesson_order(activity):
        item = mapping.get(activity.findtext("Id"), {})
        return item.get("requirement_id", ""), int(item.get("lesson_index", 0))

    for activity in sorted(root.findall("Activity"), key=lesson_order):
        aid=activity.findtext('Id')
        if aid in seen or aid not in mapping:raise ValueError('Διπλό ή άγνωστο FET activity ID: '+str(aid))
        seen.add(aid);req=requirements[mapping[aid]['requirement_id']];day=activity.findtext('Day');hour=activity.findtext('Hour');room=activity.findtext('Room') or None
        if day not in days or hour not in hours:
            raise ValueError("Μερική/μη έγκυρη λύση FET: "+aid)
        if room is not None and room not in rooms:
            raise ValueError("Άγνωστη αίθουσα FET: "+room)
        for offset in range(int(mapping[aid].get("duration", 1))):
            rows[req.id].append(ScheduleEntry(assignment_id=req.id, teacher_id=req.teacher_id,
                co_teacher_id=req.co_teacher_id, subject_id=req.subject_id, section_id=req.section_id,
                slot=TimeSlot(day=days[day], period=hours[hour]+offset), room_id=rooms.get(room)))
    if seen!=set(mapping):raise ValueError('Ελλιπής κάλυψη activity IDs στο FET output.')
    schedule=WeeklySchedule(scheduled_assignments=[ScheduledAssignment(requirement_id=rid,entries=entries) for rid,entries in sorted(rows.items())])
    errors=hard_schedule_errors(data,schedule,require_coverage=True)
    if errors:raise ValueError('FET ανεξάρτητος έλεγχος: '+'; '.join(errors))
    return schedule
