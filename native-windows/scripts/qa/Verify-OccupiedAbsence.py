import sys,json
from pathlib import Path
from types import SimpleNamespace
runtime,school,report=map(Path,sys.argv[1:]);sys.path.insert(0,str(runtime))
from src.data_models import SchoolScheduleInput,EmergencyPlan
from src.services.emergency_workflow import generate_emergency,checked_plan
from collections import Counter
s=SchoolScheduleInput.model_validate_json(school.read_text(encoding='utf-8-sig'));before=s.model_dump(mode='json');teacher='T_3FA36BBA4DAE'
entries=s.base_schedule.entries();days=[d.value for d in s.schedule_frame.days]
day=max(days,key=lambda d:sum(e.teacher_id==teacher and e.slot.day.value==d and e.slot.period in [1,2] for e in entries))
affected=[e for e in entries if e.teacher_id==teacher and e.slot.day.value==day and e.slot.period in [1,2]]
assert len(affected)==2,affected
r=generate_emergency(dict(day=day,absent_teacher_periods={teacher:[1,2]},allow_day_extension=True,solver_workers=4,time_budget_seconds=60),SimpleNamespace(data=s))
report.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8')
assert r['status']=='ok',r.get('errors')
p=checked_plan(s,EmergencyPlan.model_validate(r['emergency_plan']))
assert Counter(e.assignment_id for e in entries if e.slot.day.value==day)==Counter(e.assignment_id for e in p.repaired_schedule.entries())
assert all(e.slot.period not in [1,2] for e in p.repaired_schedule.entries() if teacher in [e.teacher_id,e.co_teacher_id])
assert s.model_dump(mode='json')==before
print(json.dumps(dict(day=day,status=p.solver_status,entries=len(p.repaired_schedule.entries()),original_blocked_occurrences=len(affected),moved_teacher_periods=sorted(e.slot.period for e in p.repaired_schedule.entries() if e.teacher_id==teacher)),ensure_ascii=False))
