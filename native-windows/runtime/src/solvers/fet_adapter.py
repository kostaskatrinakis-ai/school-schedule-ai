"""Run a separately installed local FET CLI; no fallback and no auto-save."""
from pathlib import Path
import json,math,subprocess,tempfile,time
from xml.etree.ElementTree import ParseError
from src.data_models import SolveResult
from src.solvers.common import build_solve_result
from src.solvers.fet_capabilities import fet_capabilities
from src.solvers.fet_xml import export_fet,import_fet_schedule
from src.services.schedule_quality import schedule_quality


def _reduce_group_gaps(payload, schedule, path, mapping, args, deadline, manifest):
    """Keep a verified solution while trying stricter weekly gap ceilings.

    Extra constraints are trial-only. Never alter the export, the school's
    policy or the baseline when the tighter model times out or fails audit.
    """
    from xml.etree import ElementTree as ET
    from src.solvers.fet_xml import constraint
    from src.solvers.fet_source import source_available

    if (not any(s.is_teaching_group for s in payload.sections) or not payload.solver_rules.optimize_teacher_gaps
            or source_available(payload)):
        return schedule
    score = schedule_quality(payload, schedule)["teacher_gap_periods"]
    manifest["initial_teacher_gaps"] = score
    for limit in (4, 3, 2, 1, 0):
        remaining = deadline - time.monotonic()
        if remaining < 1.2 or not score:
            break
        trial = path.parent / f"gaps-{limit}"
        try:
            trial.mkdir()
            tree = ET.parse(path)
            times = tree.find("Time_Constraints_List")
            if times is None or times.find("ConstraintTeachersMaxGapsPerWeek") is not None:
                break
            constraint(times, "ConstraintTeachersMaxGapsPerWeek", [("Max_Gaps", limit)])
            model_file = trial / "trial.fet"
            tree.write(model_file, encoding="utf-8", xml_declaration=True)
            budget = max(1, min(3, int(remaining - .2)))
            cmd = [args[0], f"--inputfile={model_file}", f"--outputdir={trial / 'output'}",
                   f"--timelimitseconds={budget}", *args[4:]]
            result = subprocess.run(cmd, cwd=trial, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=min(remaining, budget + .5))
            if result.returncode:
                break
            for xml in sorted((trial / "output").rglob("*activities.xml")):
                try:
                    attempt = import_fet_schedule(payload, xml, mapping)
                except (ValueError, KeyError, OSError, ParseError):
                    continue
                value = schedule_quality(payload, attempt)["teacher_gap_periods"]
                if value < score:
                    score, schedule = value, attempt
                    manifest.update(accepted_output=str(xml), weekly_gap_trial=limit)
                break
            else:
                break
        except (OSError, ParseError, subprocess.TimeoutExpired):
            break
    return schedule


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
            schedule = _reduce_group_gaps(payload, schedule, path, mapping, args,
                                        started + max_time_seconds, manifest)
            manifest["elapsed"] = time.monotonic() - started
            manifest['validated']=True;manifest['quality']=schedule_quality(payload,schedule)
            if "weekly_gap_trial" in manifest:
                diagnostics.append(f"FET · Τα κενά εκπαιδευτικών μειώθηκαν από {manifest['initial_teacher_gaps']} σε {manifest['quality']['teacher_gap_periods']}.")
            result=build_solve_result(payload,schedule,diagnostics,'FEASIBLE',True,'fet',preference_profile)
            (folder/'validated-schedule.json').write_text(schedule.model_dump_json(indent=2))
        (folder/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2));return result
