"""Finish a profile import when Parallels cannot expose the Photos library.

The staging folder must contain explicit, hash-verified copies from the Mac.
Only matching history references are rewritten; unavailable references are retained.
Run while the school application is closed.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys

staging, profile, baseline_path, report_path = map(Path, sys.argv[1:])
baseline = json.loads(baseline_path.read_text(encoding='utf-8-sig'))
history_path = profile / 'runtime/assistant_history.json'
history = json.loads(history_path.read_text(encoding='utf-8-sig'))
conversations = history if isinstance(history, list) else history['conversations']
result = []
for conversation in conversations:
    for message in conversation['messages']:
        for index, attachment in enumerate(message.get('attachments', [])):
            original = attachment if isinstance(attachment, str) else attachment.get('path') or attachment['filePath']
            name = Path(original).name
            source = staging / name
            if not source.is_file():
                result.append({'name': name, 'copied': False, 'reason': 'original file missing on macOS'})
                continue
            expected = next(value for key, value in baseline.items() if key.endswith('/' + name))
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            assert digest == expected, 'Staged attachment hash mismatch'
            target = profile / 'runtime/attachments' / digest[:16] / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            assert hashlib.sha256(target.read_bytes()).hexdigest() == expected
            if isinstance(attachment, str):
                message['attachments'][index] = str(target)
            else:
                attachment['path'] = attachment['filePath'] = str(target)
            result.append({'name': name, 'copied': True, 'path': str(target), 'sha256': digest})
backup = history_path.with_name('assistant_history.before-attachment-import-' +
                                datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '.json')
shutil.copy2(history_path, backup)
temporary = history_path.with_suffix('.import.tmp')
temporary.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding='utf-8')
temporary.replace(history_path)
report_path.write_text(json.dumps({'profile': str(profile), 'backup': str(backup), 'attachments': result},
                                 ensure_ascii=False, indent=2), encoding='utf-8')
print(f'Copied {sum(item["copied"] for item in result)} of {len(result)} referenced attachments')
