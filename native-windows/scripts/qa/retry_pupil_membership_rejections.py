"""Controlled diagnostic retries in copies; never change real school rules."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2] / "runtime"))
from src.data_models import SchoolScheduleInput
from src.services.emergency_relaxation import relaxation_proposal
from run_pupil_membership_audit import one


def main():
    root=Path(sys.argv[1]);platform=sys.argv[2];total=[]
    for source in sorted(root.glob('conditional42-*/'+platform)):
        if source.parent.name.endswith('-retry'):continue
        failed=[r for r in json.loads((source/'summary.json').read_text()) if r['solver_status']=='INFEASIBLE']
        if not failed:continue
        folder=root/(source.parent.name+'-retry')/platform;folder.mkdir(parents=True,exist_ok=True)
        raw=(source/'school.json').read_bytes();data=SchoolScheduleInput.model_validate_json(raw)
        (folder/'school.json').write_bytes(raw);matrix=[];results=[]
        for original in failed:
            for mode in ['within-seven','approved-original','approved-within-seven']:
                payload={**original['payload']}
                if 'seven' in mode:payload['allow_day_extension']=True
                if mode.startswith('approved'):
                    proposal=relaxation_proposal(data,payload)
                    payload['relaxation_approval']=dict(confirmed=True,source_digest=proposal['source_digest'],request_digest=proposal['request_digest'],
                        selected_ids=[c['id'] for c in proposal['choices'] if c['kind']!='availability'])
                row=dict(id=original['id']+'-'+mode,payload=payload);matrix.append(row)
                result=one((raw,row,folder));results.append(result);total.append(dict(school=source.parent.name,mode=mode,**result))
        (folder/'scenarios.json').write_text(json.dumps(matrix,ensure_ascii=False,indent=2))
        (folder/'summary.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
    (root/(platform+'-retry-summary.json')).write_text(json.dumps(total,ensure_ascii=False,indent=2))
    print(json.dumps([dict(school=r['school'],mode=r['mode'],status=r['solver_status'],audit=r.get('audit'),practical_errors=r.get('practical_errors')) for r in total],ensure_ascii=False))
    assert not any(r.get('audit',{}).get('errors') or r.get('practical_errors') or r['solver_status'] not in ['OPTIMAL','FEASIBLE','INFEASIBLE'] for r in total)

if __name__=='__main__':main()
