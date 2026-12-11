"""Copy an explicitly selected macOS school profile into a backed-up Windows profile.

Only school documents are imported. Platform runtimes and credentials stay separate.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--preferences', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    source, destination = args.source, args.destination
    if not (source / 'school_data.json').is_file():
        raise SystemExit('Source school_data.json is missing')
    runtime = destination / 'runtime'
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = destination.parent / (destination.name + '-before-mac-import-' + timestamp)
    names = ['school_data.json', 'assistant_history.json', 'telegram_conversations.json', 'program_memory.json',
             'app_data.sqlite3', 'schedule_archives', '.school-backups', '.photo-import', 'solver_jobs', 'attachments']
    if destination.exists():
        backup.mkdir()
        for name in names:
            path = runtime / name
            if path.is_dir(): shutil.copytree(path, backup / 'runtime' / name)
            elif path.is_file():
                (backup / 'runtime').mkdir(exist_ok=True)
                shutil.copy2(path, backup / 'runtime' / name)
        for path in destination.iterdir():
            if path.is_file(): shutil.copy2(path, backup / path.name)
    runtime.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in names:
        if name in ['app_data.sqlite3', 'attachments']: continue
        origin = source / name
        if not origin.exists(): continue
        files = [origin] if origin.is_file() else [p for p in origin.rglob('*') if p.is_file()]
        for original in files:
            relative = original.relative_to(source)
            target = runtime / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, target)
            assert digest(original) == digest(target), str(relative)
            copied.append({'file': str(relative), 'sha256': digest(original)})
    attachment_results = []
    history_path = runtime / 'assistant_history.json'
    if history_path.exists():
        history = json.loads(history_path.read_text(encoding='utf-8-sig'))
        conversations = history if isinstance(history, list) else history.get('conversations', [])
        for conversation in conversations:
            for message in conversation.get('messages', []):
                for attachment in message.get('attachments', []):
                    if not isinstance(attachment, dict): continue
                    original_path = attachment.get('filePath') or attachment.get('path')
                    if not original_path: continue
                    parts = original_path.split('/')
                    shared = Path(r'\\Mac\Home').joinpath(*parts[3:]) if original_path.startswith('/Users/') else Path(original_path)
                    if shared.is_file():
                        target = runtime / 'attachments' / (attachment.get('id') or digest(shared)[:16]) / shared.name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(shared, target)
                        assert digest(shared) == digest(target)
                        attachment['filePath'] = attachment['path'] = str(target)
                        attachment_results.append({'name': shared.name, 'copied': True, 'sha256': digest(target)})
                    else:
                        # Keep the reference and label; never silently discard an unavailable original.
                        attachment['filePath'] = attachment['path'] = str(shared)
                        attachment_results.append({'name': shared.name, 'copied': False, 'reason': 'original file missing on macOS'})
        history_path.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding='utf-8')
    else: conversations = []
    if args.preferences and args.preferences.exists():
        mac = json.loads(args.preferences.read_text(encoding='utf-8-sig'))
        target = destination / 'preferences.json'
        prefs = json.loads(target.read_text(encoding='utf-8-sig')) if target.exists() else {}
        mapping = {'themeMode': 'theme', 'navigationRailVisible': 'navigation_visible', 'assistant.codex.model': 'assistant.model',
                   'assistant.codex.effort': 'assistant.reasoning_effort', 'assistant.codex.speed': 'assistant.service_tier'}
        for key, value in mac.items():
            if key in mapping: prefs[mapping[key]] = value
        prefs['selected_page'] = 'sections'
        target.write_text(json.dumps(prefs, ensure_ascii=False, indent=2), encoding='utf-8')
    school = json.loads((runtime / 'school_data.json').read_text(encoding='utf-8-sig'))
    report = {'destination': str(destination), 'backup': str(backup) if backup.exists() else None,
              'school_sha256': digest(runtime / 'school_data.json'), 'copied_files': copied,
              'counts': {key: len(school.get(key, [])) for key in ['teachers', 'sections', 'rooms', 'subjects', 'teaching_requirements', 'constraints', 'emergency_plans', 'duty_posts', 'duty_assignments']},
              'conversations': len(conversations), 'messages': sum(len(c.get('messages', [])) for c in conversations),
              'attachments': attachment_results, 'source_modified': False}
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: report[key] for key in ['destination', 'backup', 'counts', 'conversations', 'messages']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
