"""Run against an immutable input copy; persist every request/result and audit."""
import sys, json, time, hashlib, traceback, os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"runtime"))
from src.data_models import SchoolScheduleInput
from src.services.emergency_workflow import generate_emergency
from emergency_scenario_matrix import scenarios
from emergency_scenario_checks import audit

class Memory:
    def __init__(self, data): self.data=data.model_copy(deep=True)
    def load_data(self): return self.data.model_copy(deep=True)
    def save_data(self,*args): raise AssertionError('A preview must never save')

def audit_one(args):
    raw, row, out = args
    data = SchoolScheduleInput.model_validate_json(raw)
    start=time.monotonic();manager=Memory(data)
    item=dict(id=row['id'],payload=row['payload'])
    try:
        response=generate_emergency(row['payload'],manager)
        item.update(status=response.get('status'),solver_status=response.get('solver_status'),errors=response.get('errors',[]))
        if 'emergency_plan' in response:
            item['audit']=audit(data,row['payload'],response['emergency_plan'])
        assert manager.data.model_dump_json()==data.model_dump_json(), 'Input mutated'
        (out/(row['id']+'.json')).write_text(json.dumps(response,ensure_ascii=False,indent=2))
    except Exception as exc:
        item.update(status='EXCEPTION',errors=[repr(exc)],traceback=traceback.format_exc())
    item['elapsed_seconds']=round(time.monotonic()-start,3)
    return item


def main():
    source,out=map(Path,sys.argv[1:3]);out.mkdir(parents=True,exist_ok=True)
    import importlib.util
    helper = Path(__file__).resolve().parents[1] / 'build_retention.py'
    spec = importlib.util.spec_from_file_location('build_retention', helper)
    retention = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(retention)
    project = Path(__file__).resolve().parents[2]
    retention_root = next((root for root in
        (project / 'output', project.parent / 'native-macos' / 'output')
        if root.resolve() in out.resolve().parents), None)
    if retention_root is not None:
        with retention.lock(retention_root):
            (out / retention.MARKER).unlink(missing_ok=True)
    raw=source.read_bytes();data=SchoolScheduleInput.model_validate_json(raw)
    (out/'school.json').write_bytes(raw)
    matrix=json.loads(Path(sys.argv[3]).read_text()) if len(sys.argv)>3 else scenarios(data)
    assert len({r['id'] for r in matrix}) == len(matrix), 'Duplicate scenario id'
    (out/'scenarios.json').write_text(json.dumps(matrix,ensure_ascii=False,indent=2))
    (out/'scope.json').write_text(json.dumps(dict(source_sha256=hashlib.sha256(raw).hexdigest(),
        read_only=True, checks=['Independent occurrence and actual staffing matching','All hard constraints',
        'Candidate acceptance revalidation','Every Excel export','Teacher, pupil and room collisions']),indent=2))
    results=[]
    workers=int(os.environ.get('EMERGENCY_AUDIT_WORKERS','1'))
    args=((raw,row,out) for row in matrix)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for item in pool.map(audit_one,args):
            results.append(item)
            (out/'summary.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
            print(json.dumps(dict(completed=len(results),id=item['id'],status=item['status'],solver=item.get('solver_status'),audit=item.get('audit')),ensure_ascii=False),flush=True)
    assert source.read_bytes()==raw,'Source was changed'
    (out/'completed.json').write_text(json.dumps(dict(cases=len(results),source_unchanged=True)))
    # Register only a fully completed run in a project's designated output tree.
    # Inputs, summaries and reports remain; only registered response files rotate.
    if retention_root is not None:
        retention.completed_audit(retention_root, out, apply=True,
                                  generated=[row['id']+'.json' for row in matrix])

if __name__=='__main__': main()
