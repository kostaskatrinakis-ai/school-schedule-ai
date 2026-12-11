"""Run the same varied-school matrix on each platform's actual Python runtime."""
import sys,json,os
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[2] / "runtime"))
from generic_emergency_schools import schools,scenarios
from run_emergency_scenario_audit import audit_one


def main():
    root=Path(sys.argv[1]);platform=sys.argv[2];jobs=[];summaries={};scopes=[]
    for name,data in schools():
        folder=root/name/platform;folder.mkdir(parents=True,exist_ok=True)
        raw=data.model_dump_json().encode();(folder/'school.json').write_bytes(raw)
        matrix=scenarios(data);(folder/'scenarios.json').write_text(json.dumps(matrix,ensure_ascii=False,indent=2))
        summaries[name]=[];jobs.extend((raw,row,folder) for row in matrix)
        scopes.append(dict(school=name,classes=sum(not s.is_teaching_group for s in data.sections),groups=sum(s.is_teaching_group for s in data.sections),teachers=len(data.teachers),periods=data.schedule_frame.periods_per_day,cases=len(matrix)))
    with ProcessPoolExecutor(max_workers=int(os.environ.get('EMERGENCY_AUDIT_WORKERS','2'))) as pool:
        for args,row in zip(jobs,pool.map(audit_one,jobs)):
            folder=args[2];summaries[folder.parent.name].append(row)
            (folder/'summary.json').write_text(json.dumps(summaries[folder.parent.name],ensure_ascii=False,indent=2))
    all_rows=[row for rows in summaries.values() for row in rows]
    errors=[r for r in all_rows if r['status']=='EXCEPTION' or r.get('audit',{}).get('errors') or r.get('solver_status') not in ['OPTIMAL','FEASIBLE','INFEASIBLE']]
    report=dict(platform=platform,schools=scopes,cases=len(all_rows),generated=sum(r['status']=='ok' for r in all_rows),errors=errors)
    (root/(platform+'-summary.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False));assert not errors

if __name__=='__main__':main()
