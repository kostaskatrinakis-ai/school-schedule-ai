"""Our XML file-format adapter; no FET/AGPL engine code is embedded."""
import json
from collections import defaultdict
from xml.etree import ElementTree as ET
from src.solvers.common import blocked_slots_for_constraint,is_slot_availability_constraint,resolve_room_candidates,assignment_shadow_ids
from src.services.teacher_load_balance import available_teacher_days,assigned_teacher_hours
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


def export_fet(data,path):
    from src.solvers.fet_capabilities import fet_capabilities,consecutive_requirement
    capabilities=fet_capabilities(data,probe=False)
    if not capabilities['supported']:raise ValueError('; '.join(capabilities['unsupported']))
    root=ET.Element('fet',version='7.11.0');add(root,'Mode','Official');add(root,'Institution_Name',data.school_name)
    add(root,'Comments','External personal trial; independently validated before acceptance.')
    days=[day.value for day in data.schedule_frame.days];periods=data.schedule_frame.periods_per_day
    dl=add(root,'Days_List');add(dl,'Number_of_Days',len(days))
    for day in days:add(add(dl,'Day'),'Name',day)
    hl=add(root,'Hours_List');add(hl,'Number_of_Hours',periods)
    for period in range(1,periods+1):add(add(hl,'Hour'),'Name',str(period))
    students=add(root,'Students_List');year=add(students,'Year');add(year,'Name','School');add(year,'Number_of_Students',sum(s.count for s in data.sections))
    for section in sorted(data.sections,key=lambda s:s.id):
        group=add(year,'Group');add(group,'Name',section.id);add(group,'Number_of_Students',section.count);add(group,'Comments',section.name)
        atomic=add(group,'Subgroup');add(atomic,'Name',section.id+'.atomic');add(atomic,'Number_of_Students',section.count)
    for list_tag,item_tag,items in [('Teachers_List','Teacher',data.teachers),('Subjects_List','Subject',data.subjects),('Rooms_List','Room',data.rooms)]:
        node=add(root,list_tag)
        for item in sorted(items,key=lambda x:x.id):
            child=add(node,item_tag);add(child,'Name',item.id);add(child,'Comments',item.name)
            if item_tag=='Room':add(child,'Building','');add(child,'Capacity',getattr(item,'capacity',30000))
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
    for teacher in data.teachers:
        blocked=set()
        for c in data.constraints:
            if not c.is_hard or c.teacher_id!=teacher.id:continue
            kind=c.constraint_type.value
            if is_slot_availability_constraint(c):blocked.update(blocked_slots_for_constraint(data,c))
            elif kind in {'teacher_avoid_first_period','avoid_first_period'}:blocked.update((i,0) for i,d in enumerate(days) if c.day is None or d==c.day.value)
            elif kind=='teacher_day_off':blocked.update((i,p) for i,d in enumerate(days) if c.day and d==c.day.value for p in range(periods))
            elif kind=='teacher_max_period':blocked.update((i,p) for i,d in enumerate(days) if c.day is None or d==c.day.value for p in range(int(c.max_period or periods),periods))
            elif kind in {'max_continuous_hours','max_daily_hours'}:
                tag='ConstraintTeacherMaxHoursContinuously' if kind=='max_continuous_hours' else 'ConstraintTeacherMaxHoursDaily'
                key='Maximum_Hours_Continuously' if kind=='max_continuous_hours' else 'Maximum_Hours_Daily'
                constraint(times,tag,[('Teacher',teacher.id),(key,c.max_hours or periods)])
        if blocked:
            node=constraint(times,'ConstraintTeacherNotAvailableTimes',[('Teacher',teacher.id),('Number_of_Not_Available_Times',len(blocked))])
            for day,period in sorted(blocked):slot=add(node,'Not_Available_Time');add(slot,'Day',days[day]);add(slot,'Hour',period+1)
        if data.solver_rules.enforce_max_continuous:
            constraint(times,'ConstraintTeacherMaxHoursContinuously',[('Teacher',teacher.id),('Maximum_Hours_Continuously',data.solver_rules.max_continuous_hours)])
        available=available_teacher_days(data,teacher.id);hours=assigned_teacher_hours(data,teacher.id)
        if data.solver_rules.enforce_teacher_daily_presence and available and hours>=len(available):
            constraint(times,'ConstraintTeacherMinDaysPerWeek',[('Teacher',teacher.id),('Minimum_Days_Per_Week',len(available))])
    consecutive_ids=set()
    for c in data.constraints:
        if c.is_hard and c.constraint_type.value=='teacher_consecutive_subject':
            req=consecutive_requirement(data,c)
            if req is not None:
                ids=byreq[req.id];consecutive_ids.add(req.id)
                constraint(times,'ConstraintTwoActivitiesConsecutive',[('First_Activity_Id',ids[0]),('Second_Activity_Id',ids[1])])
    from src.services.subject_distribution import distribution_plans
    for plan in distribution_plans(data):
        ids = [aid for rid in plan["requirement_ids"] for aid in byreq[rid]]
        if len(ids) > 1 and all(cap == 1 for cap in plan["daily_caps"].values()):
            node=constraint(times,'ConstraintMinDaysBetweenActivities',[('Consecutive_If_Same_Day','false'),('Number_of_Activities',len(ids)),('MinDays',1)])
            for aid in ids:add(node,'Activity_Id',aid)
    if data.solver_rules.avoid_student_gaps:
        for section in data.sections:
            constraint(times,'ConstraintStudentsSetMaxGapsPerDay',[('Students',section.id),('Max_Gaps',0)])
            constraint(times,'ConstraintStudentsSetEarlyMaxBeginningsAtSecondHour',[('Students',section.id),('Max_Beginnings_At_Second_Hour',0)])
    ET.indent(root);ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)
    path.with_suffix('.mapping.json').write_text(json.dumps(mapping,ensure_ascii=False,indent=2));return mapping


def import_fet_schedule(data,path,mapping):
    root=ET.parse(path).getroot();rows=defaultdict(list);seen=set();requirements={r.id:r for r in data.teaching_requirements}
    rooms={r.id for r in data.rooms};days={d.value:d for d in data.schedule_frame.days}
    for activity in root.findall('Activity'):
        aid=activity.findtext('Id')
        if aid in seen or aid not in mapping:raise ValueError('Διπλό ή άγνωστο FET activity ID: '+str(aid))
        seen.add(aid);req=requirements[mapping[aid]['requirement_id']];day=activity.findtext('Day');hour=activity.findtext('Hour');room=activity.findtext('Room') or None
        if day not in days or not hour or not hour.isdigit():raise ValueError('Μερική/μη έγκυρη λύση FET: '+aid)
        if room is not None and room not in rooms:raise ValueError('Άγνωστη αίθουσα FET: '+room)
        rows[req.id].append(ScheduleEntry(assignment_id=req.id,teacher_id=req.teacher_id,co_teacher_id=req.co_teacher_id,subject_id=req.subject_id,section_id=req.section_id,slot=TimeSlot(day=days[day],period=int(hour)),room_id=room))
    if seen!=set(mapping):raise ValueError('Ελλιπής κάλυψη activity IDs στο FET output.')
    schedule=WeeklySchedule(scheduled_assignments=[ScheduledAssignment(requirement_id=rid,entries=entries) for rid,entries in sorted(rows.items())])
    errors=hard_schedule_errors(data,schedule,require_coverage=True)
    if errors:raise ValueError('FET ανεξάρτητος έλεγχος: '+'; '.join(errors))
    return schedule
