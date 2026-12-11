"""Read-only acceptance of the real imported Windows profile after first launch."""
import hashlib
import json
from pathlib import Path
import sys

profile, source, evidence = map(Path, sys.argv[1:])
runtime = profile / 'runtime'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


school = read(runtime / 'school_data.json')
assert school == read(source / 'school_data.json'), 'Installed school differs from original macOS school'
history = read(runtime / 'assistant_history.json')
conversations = history if isinstance(history, list) else history['conversations']
original = read(source / 'assistant_history.json')
original = original if isinstance(original, list) else original['conversations']
assert len(conversations) == len(original) == 8
attachments = []
for old in original:
    new = next(c for c in conversations if c['id'] == old['id'])
    assert new['title'] == old['title']
    assert len(new['messages']) == len(old['messages'])
    for message in old['messages']:
        actual = next(m for m in new['messages'] if m['id'] == message['id'])
        assert actual.get('content', actual.get('text')) == message.get('content', message.get('text'))
        assert len(actual.get('attachments', [])) == len(message.get('attachments', []))
        for attachment in actual.get('attachments', []):
            path = Path(attachment if isinstance(attachment, str) else
                        attachment.get('path') or attachment['filePath'])
            attachments.append({'name': path.name, 'path': str(path), 'exists': path.is_file(),
                                'sha256': sha(path) if path.is_file() else None})
assert sum(a['exists'] for a in attachments) == 2
baseline = read(evidence / 'macos-user-data-baseline.json')
for item in attachments:
    if item['exists']:
        expected = next(value for key, value in baseline.items() if key.endswith('/' + item['name']))
        assert item['sha256'] == expected
report = {
    'passed': True, 'profile': str(profile), 'school_matches_original': True,
    'school_sha256': sha(runtime / 'school_data.json'),
    'counts': {k: len(school[k]) for k in ['teachers', 'sections', 'subjects', 'rooms',
               'teaching_requirements', 'constraints', 'emergency_plans']},
    'schedule_entries': sum(len(a['entries']) for a in school['base_schedule']['scheduled_assignments']),
    'solver_workers': school['solver_rules']['solver_workers'],
    'solver_time_budget_seconds': school['solver_rules']['solver_time_budget_seconds'],
    'conversations': len(conversations), 'messages': sum(len(c['messages']) for c in conversations),
    'attachments': attachments, 'archive_workbooks': len(list((runtime / 'schedule_archives').rglob('*.xlsx'))),
    'school_backups': len(list((runtime / '.school-backups').glob('*.json'))),
}
(evidence / 'windows-installed-profile-verified.json').write_text(
    json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({k: v for k, v in report.items() if k != 'attachments'}, ensure_ascii=False))
