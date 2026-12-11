"""Explicit test compositions only: independent schools and conditional historical replay."""
import sys,json,random,os
from pathlib import Path
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[2] / "runtime"))
from src.data_models import SchoolScheduleInput
from src.domain.entities import Section,Teacher,Room
from src.domain.scheduling import ScheduleEntry,TeachingRequirement
from src.services.emergency_occurrences import schedule_of
from src.services.emergency_workflow import generate_emergency
from src.services.emergency_relaxation import relaxation_proposal
from run_emergency_scenario_audit import Memory
from emergency_scenario_checks import audit
from pupil_practical_review import review
from generic_emergency_schools import mixed,scenarios,DAYS
from tests.services.test_emergency_cross_partition_input import two_partitions
from tests.services.test_pupil_membership import with_memberships


def declare(data,variant):
    for base in [s for s in data.sections if not s.is_teaching_group]:
        families=defaultdict(list)
        for group in data.sections:
            if group.is_teaching_group and base.id in group.member_section_ids:families[group.parallel_group_id or group.id].append(group)
        for i,(_,groups) in enumerate(sorted(families.items())):
            order=list(range(1,base.count+1))
            if variant=='reversed' and i%2:order.reverse()
            if variant=='shuffled':random.Random(7919+i*97+base.count).shuffle(order)
            offset=0
            for group in sorted(groups,key=lambda g:g.id):
                count=group.member_student_counts.get(base.id,group.count if len(group.member_section_ids)==1 else -1)
                assert count>=0 and offset+count<=base.count
                group.member_student_numbers[base.id]=sorted(order[offset:offset+count]);offset+=count
    data.sync_legacy_from_core();return data


def multi_base(periods,count,variant):
    data=mixed('Independent mixed cross-partitions',periods,count);entries=data.base_schedule.entries()
    bases=[s.id for s in data.sections if not s.is_teaching_group]
    for i in range(2):
        size=count//3 if i==0 else count-count//3;key=f'EXPLICIT_{i}'
        data.sections.append(Section(id=key,name=f'Δεύτερη κατανομή {i+1}',grade='A',count=size*len(bases),is_teaching_group=True,member_section_ids=bases,member_student_counts={b:size for b in bases},parallel_group_id='EXPLICIT'))
        data.teachers.append(Teacher(id=key,name=f'Εκπαιδευτικός δεύτερης κατανομής {i+1}'))
        data.rooms.append(Room(id=key,name=f'Αίθουσα δεύτερης κατανομής {i+1}',capacity=count*len(bases)))
        data.teaching_requirements.append(TeachingRequirement(id=key,teacher_id=key,subject_id=data.subjects[0].id,section_id=key,room_id=key,hours_per_week=5))
        entries.extend(ScheduleEntry(assignment_id=key,teacher_id=key,subject_id=data.subjects[0].id,section_id=key,room_id=key,slot=dict(day=d,period=2)) for d in DAYS)
    data.base_schedule=schedule_of(entries);return declare(data,variant)


def one(args):
    raw,row,folder=args;data=SchoolScheduleInput.model_validate_json(raw);payload=row['payload'];before=data.model_dump_json()
    result=generate_emergency(payload,Memory(data))
    item=dict(id=row['id'],payload=payload,status=result['status'],solver_status=result.get('solver_status'),errors=result.get('errors',[]))
    if 'emergency_plan' in result:
        item['audit']=audit(data,payload,result['emergency_plan'])
        practical=review(data,payload,result['emergency_plan'])
        item['practical_errors']=practical['errors'];item['pupils_checked']=practical['pupils_checked']
        (folder/(row['id']+'-practical.json')).write_text(json.dumps(practical,ensure_ascii=False,indent=2))
    (folder/(row['id']+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2))
    assert before==data.model_dump_json()
    return item


def main():
    source,root=map(Path,sys.argv[1:3]);platform=sys.argv[3];jobs=[];summaries={}
    def add(name,data,matrix,conditional=False):
        folder=root/name/platform;folder.mkdir(parents=True,exist_ok=True)
        raw=data.model_dump_json().encode();(folder/'school.json').write_bytes(raw)
        (folder/'scenarios.json').write_text(json.dumps(matrix,ensure_ascii=False,indent=2))
        (folder/'scope.json').write_text(json.dumps(dict(conditional_generated_memberships=conditional,real_school_memberships_confirmed=False if conditional else None)))
        summaries[name]=[];jobs.extend((raw,row,folder) for row in matrix)
    previous=json.loads((source/'summary.json').read_text());historical=[dict(id=r['id'],payload=r['payload']) for r in previous if r.get('solver_status')=='INVALID_INPUT']
    for variant in ['aligned','reversed','shuffled']:
        add('conditional42-'+variant,declare(SchoolScheduleInput.model_validate_json((source/'school.json').read_bytes()),variant),historical,True)
    for variant in ['aligned','reversed','interleaved']:
        for count in [18,23,31]:
            for periods in [5,6,7]:
                data=with_memberships(two_partitions(count,periods),variant)
                matrix=[dict(id=d,payload=dict(day=d,absent_teacher_ids=['TLANG1','TLAB1'],allow_day_extension=True,time_budget_seconds=5,solver_workers=1)) for d in DAYS]
                add(f'independent-{variant}-{count}-{periods}',data,matrix)
    for periods,count,variant in [(5,18,'aligned'),(6,23,'reversed'),(7,31,'shuffled')]:
        data=multi_base(periods,count,variant);add(f'mixed-cross-{periods}',data,scenarios(data))
    with ProcessPoolExecutor(max_workers=int(os.environ.get('EMERGENCY_AUDIT_WORKERS','2'))) as pool:
        for args,item in zip(jobs,pool.map(one,jobs)):
            folder=args[2];summaries[folder.parent.name].append(item)
            (folder/'summary.json').write_text(json.dumps(summaries[folder.parent.name],ensure_ascii=False,indent=2))
    all_rows=[r for rows in summaries.values() for r in rows]
    errors=[r for r in all_rows if r.get('audit',{}).get('errors') or r.get('practical_errors') or r['solver_status'] not in ['OPTIMAL','FEASIBLE','INFEASIBLE']]
    report=dict(platform=platform,cases=len(all_rows),schools={name:dict(cases=len(rows),generated=sum(r['status']=='ok' for r in rows),statuses=dict(__import__('collections').Counter(r['solver_status'] for r in rows))) for name,rows in summaries.items()},errors=errors)
    (root/(platform+'-summary.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False));assert not errors

if __name__=='__main__':main()
