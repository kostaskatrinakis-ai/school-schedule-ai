"""Authorized Windows UIA helpers; operate only the isolated sequence QA school."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
EXTERNAL = HERE.parent / 'ExternalSchoolLiveQa'
VM = '{fb1dadde-3285-410f-a41c-5d177a6c1db8}'
EVIDENCE = HERE / 'evidence'


def guard():
    script = r"""$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.Encoding]::UTF8
    $qa=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI-QA-Sequence-20261017\runtime\school_data.json'
    $data=Get-Content -Raw -Encoding UTF8 $qa | ConvertFrom-Json
    if($data.school_name -ne 'My School' -or (@($data.teachers.id|Sort-Object)-join ',') -ne 'QA_T1,QA_T2,QA_T3'){throw 'Wrong sequence QA fixture'}
    if(@(Get-Process SchoolScheduleAI).Count -ne 1){throw 'Expected exactly one QA app'}
    @{qa_path=$qa;school=$data.school_name;teacher_ids=@($data.teachers.id);constraint_count=@($data.constraints).Count}|ConvertTo-Json -Compress
    """
    result = json.loads(ps(script))
    (EVIDENCE / 'guard.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    return result


def ps(script):
    command = ['prlctl', 'exec', VM, '--current-user', 'powershell.exe', '-NoProfile',
               '-ExecutionPolicy', 'Bypass', '-EncodedCommand',
               base64.b64encode(script.encode('utf-16le')).decode()]
    result = subprocess.run(command, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stdout.decode('utf-8', 'replace') + result.stderr.decode('utf-8', 'replace'))
    return result.stdout.decode('utf-8', 'replace')


def ui(action='dump', index=None, name='', value=None):
    args = ['python3', str(EXTERNAL / 'uia.py'), '-Action', action]
    if index is not None:
        args += ['-Index', str(index), '-ExpectedName', name]
    if value is not None:
        args += ['-Value', value]
    for attempt in range(3 if action == 'dump' else 1):
        result = subprocess.run(args, capture_output=True, text=True)
        if result.returncode == 0:
            return json.loads(result.stdout)
        if action == 'dump' and attempt < 2:
            time.sleep(.3)
            continue
        raise RuntimeError(result.stdout + result.stderr)


def wait_ready():
    for _ in range(15):
        observed = ui()
        if any(item['Id'] == 'new-lesson-sequence' and item['Enabled'] for item in observed):
            return observed
        time.sleep(.4)
    raise AssertionError('Sequence page did not finish saving')


def control_id(identifier, action, value=None):
    observed = [item for item in ui() if item['Id'] == identifier]
    if len(observed) != 1:
        raise AssertionError((identifier, observed))
    item = observed[0]
    return ui(action, item['Index'], item['Name'], value)


def button(name):
    observed = [item for item in ui() if item['Type'] == 'Button' and item['Name'] == name]
    if len(observed) != 1:
        raise AssertionError((name, observed))
    item = observed[0]
    return ui('invoke', item['Index'], item['Name'])


def dump(label):
    assert label.replace('-', '').isalnum()
    observed = ui()
    (EVIDENCE / (label + '-uia.json')).write_text(json.dumps(observed, ensure_ascii=False, indent=2))
    return observed


def snapshot(label, expected_ids, original_id=''):
    assert label.replace('-', '').isalnum()
    assert all(value in ('R1', 'R2', 'R3') for value in expected_ids)
    args = ' '.join("'" + value.replace("'", "''") + "'" for value in (label, ','.join(expected_ids), original_id))
    script = r"""$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.Encoding]::UTF8
    $installed=Join-Path $env:LOCALAPPDATA 'Programs\SchoolScheduleAI\runtime'
    $script='C:\Mac\Home\Projects\School Programm\native-windows\tests\SectionSequenceLiveQa\verify_live_storage.py'
    & (Join-Path $installed '.python\python.exe') -X utf8 -B $script ARGS
    if($LASTEXITCODE -ne 0){throw 'Sequence live storage check failed'}
    """.replace('ARGS', args)
    return json.loads(ps(script))


if __name__ == '__main__':
    if sys.argv[1] == 'dump':
        print(json.dumps(dump(sys.argv[2]), ensure_ascii=False, indent=2))
    elif sys.argv[1] == 'snapshot':
        print(json.dumps(snapshot(sys.argv[2], sys.argv[3].split(','), sys.argv[4] if len(sys.argv) > 4 else ''), ensure_ascii=False, indent=2))
