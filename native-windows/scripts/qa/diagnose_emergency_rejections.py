"""Explain rejected scenarios with finite-domain proofs and audited counterfactuals."""
import sys, json
from pathlib import Path
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"runtime"))
from src.data_models import SchoolScheduleInput
from src.services.emergency_occurrences import snapshot_occurrences, participants
from src.solvers.emergency_day_model import build_day_model
from run_emergency_scenario_audit import audit_one


def matching_size(domains):
    matched = {}
    def assign(i, seen):
        for period in sorted(domains[i]):
            if period in seen: continue
            seen.add(period)
            if period not in matched or assign(matched[period], seen):
                matched[period] = i
                return True
        return False
    return sum(assign(i, set()) for i in range(len(domains)))


def diagnose(args):
    raw, row, out = args
    data = SchoolScheduleInput.model_validate_json(raw)
    p = row['payload']
    snap = snapshot_occurrences(data,p['day'],p.get('absent_teacher_ids',[]),p.get('unavailable_room_ids',[]),
        p.get('absent_section_ids',[]),p.get('absent_teacher_periods',{}),p.get('allow_day_extension',False))
    built = build_day_model(data,snap,p.get('absent_teacher_ids',[]),p.get('unavailable_room_ids',[]))
    names = {t.id:t.name for t in data.teachers}
    proof, domains, lessons = [], defaultdict(list), defaultdict(list)
    for i in range(built.fixed_count,len(built.entries)):
        options = built.options[i]
        if not options:
            entry=built.entries[i]
            proof.append(dict(kind='no_permitted_hour',assignment_id=entry.assignment_id,teacher=names[entry.teacher_id]))
            continue
        mandatory = set.intersection(*(participants(built.option_entries[i,pi]) for _,pi,_ in options))
        for tid in mandatory:
            domains[tid].append({pi+1 for _,pi,_ in options})
            lessons[tid].append(built.entries[i].assignment_id)
    for tid, possible in domains.items():
        capacity=matching_size(possible)
        if capacity < len(possible):proof.append(dict(kind='insufficient_distinct_teacher_hours',teacher=names[tid],
            required_lessons=len(possible),maximum_assignable=capacity,available_periods=sorted(set.union(*possible)),assignments=lessons[tid]))
    extension = None
    if not p.get('allow_day_extension'):
        request=dict(id=row['id']+'-with-extension',payload=dict(p,allow_day_extension=True))
        extension=audit_one((raw,request,out))
    return dict(id=row['id'],proofs=proof,extension=extension)


def main():
    source,out=map(Path,sys.argv[1:3]);out.mkdir(parents=True,exist_ok=True)
    raw=(source/'school.json').read_bytes();(out/'school.json').write_bytes(raw)
    rows=[r for r in json.loads((source/'summary.json').read_text()) if r.get('solver_status')=='INFEASIBLE']
    with ProcessPoolExecutor(max_workers=4) as pool:results=list(pool.map(diagnose,((raw,r,out) for r in rows)))
    summaries=[r['extension'] for r in results if r['extension']]
    (out/'summary.json').write_text(json.dumps(summaries,ensure_ascii=False,indent=2))
    (out/'scenarios.json').write_text(json.dumps([dict(id=r['id'],payload=r['payload']) for r in summaries],ensure_ascii=False,indent=2))
    (out/'rejection-analysis.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
    assert not [r for r in summaries if r.get('audit',{}).get('errors')]
    print(json.dumps(dict(rejected=len(rows),capacity_proofs=sum(bool(r['proofs']) for r in results),
        solved_only_with_extension=sum(r['status']=='ok' for r in summaries)),ensure_ascii=False))

if __name__=='__main__':main()
