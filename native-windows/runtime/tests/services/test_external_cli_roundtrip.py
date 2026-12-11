"""Exercise actual CLI parser, stdin dispatch and storage in an isolated runtime."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from tests.services.test_external_school import school


def test_all_external_commands_through_real_cli_in_isolated_runtime(tmp_path):
    source=Path(__file__).resolve().parents[2]
    runtime=tmp_path/'runtime'
    shutil.copytree(source/'src',runtime/'src',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    (runtime/'scripts').mkdir()
    cli=runtime/'scripts'/'timetable_agent_control.py'
    shutil.copy2(source/'scripts'/'timetable_agent_control.py',cli)
    data=school(16,('Monday','Tuesday','Wednesday','Thursday','Friday'))
    (runtime/'school_data.json').write_text(data.model_dump_json(),encoding='utf-8')
    original_assignments=data.model_dump(mode='json')['teaching_requirements']
    commands=[]
    def run(command,payload):
        result=subprocess.run([sys.executable,str(cli),command],input=json.dumps(payload,ensure_ascii=False),
            text=True,capture_output=True,cwd=runtime,timeout=25,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
        assert result.returncode==0,(command,result.returncode,result.stdout,result.stderr)
        response=json.loads(result.stdout)
        assert response['status']=='ok',(command,response)
        commands.append(command)
        return response
    run('save-external-school',{'school':{'id':'X','name':'Άλλο σχολείο','co_located':True,'travel_periods':0}})
    run('save-external-teaching',{'commitment':{'id':'E','school_id':'X','teacher_id':'T','day':'Monday','periods':[1]}})
    run('set-teacher-workload-target',{'target':{'teacher_id':'T','daily_hours':4,'hard':False,'weight':80}})
    run('save-teacher-travel',{'travel':{'id':'TR','teacher_id':'T','day':'Monday','periods':[2]}})
    overview=run('external-school-overview',{'teacher_id':'T'})['overview']
    assert overview['commitments'][0]['id']=='E'
    assert overview['teacher_travel'][0]['id']=='TR'
    assert overview['targets'][0]['daily_hours']==4
    assert overview['teachers'][0]['days'][0]['manual_travel_periods']==[2]
    preview=run('external-import-preview',{'school_id':'X','text':'Καθηγητής;Ημέρα;Ώρες\nT;Τρίτη;3\n'})
    assert preview['rows'][0]['day']=='Tuesday' and preview['rows'][0]['periods']==[3]
    imported=preview['rows'][0]['id']
    run('external-import-apply',{'preview_id':preview['preview_id'],'selected_ids':[imported]})
    stored=json.loads((runtime/'school_data.json').read_text())
    assert stored['teachers'][0]['max_weekly_hours']==16
    assert stored['teaching_requirements']==original_assignments
    assert len(stored['external_teaching'])==2 and len(stored['teacher_travel'])==1
    # The school/week editor replaces the opened group through the real CLI.
    run('save-external-teaching-plan', {'school': stored['external_schools'][0],
        'commitments': stored['external_teaching'], 'original_commitments': stored['external_teaching'],
        'original_school': stored['external_schools'][0]})
    assert len(json.loads((runtime/'school_data.json').read_text())['external_teaching'])==2
    run('delete-teacher-travel',{'id':'TR'})
    run('delete-external-teaching',{'id':'E'})
    run('delete-external-teaching',{'id':imported})
    run('delete-external-school',{'id':'X'})
    run('set-teacher-workload-target',{'target':{'teacher_id':'T','daily_hours':None}})
    stored=json.loads((runtime/'school_data.json').read_text())
    assert not any(stored[key] for key in ['external_schools','external_teaching','teacher_travel','teacher_workload_targets'])
    states={'1':'allowed','2':'blocked','3':'conditional','4':'external','5':'travel'}
    run('set-availability-grid',{'scope':'teacher','target_id':'T','grid':{'Monday':states},
        'external_changes':[{'day':'Monday','period':int(p),'status':status} for p,status in states.items()]})
    stored=json.loads((runtime/'school_data.json').read_text())
    generic=next(s for s in stored['external_schools'] if not s['details_known'])
    assert generic['name']=='Άλλο σχολείο' and generic['co_located'] is False and generic['travel_periods']==0
    assert stored['external_teaching'][0]['periods']==[4]
    assert stored['teacher_travel'][0]['periods']==[5]
    assert stored['teachers'][0]['max_weekly_hours']==16 and stored['teaching_requirements']==original_assignments
    for status in ['travel','allowed']:
        states['4']=status
        run('set-availability-grid',{'scope':'teacher','target_id':'T','grid':{'Monday':states},
            'external_changes':[{'day':'Monday','period':4,'status':status}]})
    stored=json.loads((runtime/'school_data.json').read_text())
    assert not stored['external_teaching'] and stored['teacher_travel'][0]['periods']==[5]
    run('set-availability-grid',{'scope':'teacher','target_id':'T','grid':{'Monday':{'5':'allowed'}},
        'external_changes':[{'day':'Monday','period':5,'status':'allowed'}]})
    stored=json.loads((runtime/'school_data.json').read_text())
    assert not stored['teacher_travel'] and not stored['constraints']
    from src.services.external_school_service import COMMANDS
    assert COMMANDS|{'external-import-preview','external-import-apply','set-availability-grid'}==set(commands)
