import json, os, subprocess, sys
from pathlib import Path
runtime, evidence = map(Path, sys.argv[1:])
os.environ['SCHOOL_SCHEDULE_DESKTOP_BRIDGE_DIR'] = str(runtime.parent)
python = runtime / '.python/python.exe'
for script, command in [('timetable_agent_control.py', 'schedule-workflow'), ('timetable_agent_control.py', 'validation-report'), ('timetable_agent_control.py', 'schedule-report'), ('timetable_codex_cli.py', 'status')]:
    result = subprocess.run([str(python), '-X', 'utf8', str(runtime / 'scripts' / script), command], input='{}', text=True, encoding='utf-8', capture_output=True, cwd=runtime, timeout=90)
    output = json.loads(result.stdout)
    (evidence / ('real-school-' + command + '.json')).write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding='utf-8')
    print(command, result.returncode, output.get('status'), sorted(output), flush=True)
