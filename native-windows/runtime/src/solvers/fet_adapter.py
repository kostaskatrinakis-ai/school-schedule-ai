"""Run a separately installed local FET CLI; no fallback and no auto-save."""
from pathlib import Path
import json,math,subprocess,tempfile,time
from xml.etree.ElementTree import ParseError
from src.data_models import SolveResult
from src.solvers.common import build_solve_result
from src.solvers.fet_capabilities import fet_capabilities
from src.solvers.fet_xml import export_fet,import_fet_schedule
from src.services.schedule_quality import schedule_quality


class FETSolverAdapter:
    name='fet'
    def solve(self,payload,replanning_request=None,preference_profile=None,max_time_seconds=180,random_seed=None,run_root=None):
        started=time.monotonic();cap=fet_capabilities(payload,replanning_request=replanning_request)
        if not cap['supported']:
            return SolveResult(status='UNSUPPORTED',feasible=False,candidate_id='fet',diagnostics=[cap['binary']['message'],*cap['unsupported']])
        parent=Path(run_root) if run_root else Path.cwd()/'fet_trials';parent.mkdir(parents=True,exist_ok=True)
        folder=Path(tempfile.mkdtemp(prefix='trial-',dir=parent));path=folder/'school.fet';mapping=export_fet(payload,path)
        (folder/'capabilities.json').write_text(json.dumps(cap,ensure_ascii=False,indent=2))
        budget=max(1,int(math.floor(max_time_seconds-(time.monotonic()-started))))
        args=[cap['binary']['executable'],f'--inputfile={path}',f'--outputdir={folder / "output"}',f'--timelimitseconds={budget}','--language=en_US','--writetimetablesxml=true',*[f'--randomseeds{suffix}={(int(random_seed or 1)+i)%4294944443}' for i,suffix in enumerate(['10','11','12','20','21','22'])]]
        timed_out=False
        with (folder/'stdout.log').open('w') as stdout,(folder/'stderr.log').open('w') as stderr:
            process=subprocess.Popen(args,cwd=folder,stdout=stdout,stderr=stderr)
            try:process.wait(timeout=budget+3)
            except subprocess.TimeoutExpired:
                timed_out=True;process.terminate()
                try:process.wait(timeout=1)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=1)
        diagnostics=[f'FET trial: {folder}',f'FET external: version={cap["binary"]["version"]}, budget={budget}s, elapsed={time.monotonic()-started:.3f}s, exit={process.returncode}, timed_out={timed_out}.',cap['quality_note']]
        manifest={'command':args,'exit':process.returncode,'timed_out':timed_out,'elapsed':time.monotonic()-started,'validated':False}
        schedule=None;errors=[]
        if not timed_out and process.returncode==0:
            for output in sorted((folder/'output').rglob('*activities.xml')):
                try:schedule=import_fet_schedule(payload,output,mapping);manifest['accepted_output']=str(output);break
                except (ValueError,KeyError,OSError,ParseError) as error:errors.append(f'{output.name}: {error}')
        if schedule is None:
            diagnostics.extend(errors);diagnostics.append('Δεν υπάρχει πλήρης ανεξάρτητα ελεγμένη λύση FET. Το αποθηκευμένο πρόγραμμα διατηρείται.')
            result=SolveResult(status='TIMEOUT' if timed_out else 'NO_VALID_SOLUTION',feasible=False,candidate_id='fet',diagnostics=diagnostics)
        else:
            manifest['validated']=True;manifest['quality']=schedule_quality(payload,schedule)
            result=build_solve_result(payload,schedule,diagnostics,'FEASIBLE',True,'fet',preference_profile)
            (folder/'validated-schedule.json').write_text(schedule.model_dump_json(indent=2))
        (folder/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2));return result
