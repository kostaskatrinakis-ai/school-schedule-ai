"""Confirm input-ambiguity failures independently of rule relaxation or CP-SAT."""
import sys,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2] / "runtime"))
from src.data_models import SchoolScheduleInput
from src.services.emergency_workflow import generate_emergency
from src.services.emergency_relaxation import relaxation_proposal
from run_emergency_scenario_audit import Memory


def main():
    source,out=map(Path,sys.argv[1:3]);out.mkdir(parents=True,exist_ok=True)
    data=SchoolScheduleInput.model_validate_json((source/'school.json').read_bytes())
    rows=[r for r in json.loads((source/'summary.json').read_text()) if r.get('solver_status')=='INVALID_INPUT']
    results=[];before=data.model_dump_json()
    for row in rows:
        for mode in ['strict','approved-exceptions']:
            payload=dict(row['payload'])
            if mode=='approved-exceptions':
                proposal=relaxation_proposal(data,payload)
                payload['relaxation_approval']=dict(confirmed=True,source_digest=proposal['source_digest'],request_digest=proposal['request_digest'],selected_ids=[r['id'] for r in proposal['choices']])
            with patch('src.services.emergency_workflow.optimize_day_model',side_effect=AssertionError('Ambiguous input must not reach the solver')):
                result=generate_emergency(payload,Memory(data))
            assert result['solver_status']=='INVALID_INPUT' and not result.get('relaxation_proposal'),result
            assert any('αντιστοίχιση μαθητών' in s for s in result['errors']),result
            results.append(dict(id=row['id'],mode=mode,solver_called=False,errors=result['errors']))
    assert data.model_dump_json()==before
    (out/'summary.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
    print(json.dumps(dict(original_cases=len(rows),checks=len(results),all_reject_before_solver=True),ensure_ascii=False))

if __name__=='__main__':main()
