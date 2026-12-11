"""Remove only the four explicitly identified, synthetic QA execution roots."""
import json,os,shutil
from pathlib import Path
assert os.name=='nt','Run with the installed Windows Python runtime'
qa=Path(os.environ['LOCALAPPDATA'])/'SchoolScheduleAI-QA-ExternalForm-20261017'
d=json.loads((qa/'runtime/school_data.json').read_text(encoding='utf-8-sig'))
assert {t['id'] for t in d['teachers']}=={'QA_T1','QA_T2'},'QA fixture guard failed'
roots=[Path(os.environ['TEMP'])/('SchoolScheduleAI-FormIntegration-'+s) for s in (
'a2ec7592739c400a9a52931f59a2db36',
'5c43a4bc0436477aa20cf101a5bc5927',
'947895adc0ea4aeb86a6234bfcb96b43')]+[qa]
removed=[]
for p in roots:
 if p.exists():
  assert not p.is_symlink(),'Refusing symlink test root'
  shutil.rmtree('\\\\?\\'+str(p))
  assert not p.exists(),'Test root still exists'
  removed.append(str(p))
print(json.dumps(removed))
