#!/usr/bin/env python3
"""Local build housekeeping. Never scans source trees or personal-data backups."""
import argparse
import contextlib
import datetime as dt
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import tempfile

KEEP = 2
MARKER = '.build-retention-complete.json'


def checked(path):
    path = Path(os.path.abspath(path))
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError(f'Refusing symbolic-link path: {part}')
    return path


@contextlib.contextmanager
def lock(root):
    root = checked(root)
    root.mkdir(parents=True, exist_ok=True)
    # flock releases automatically after crashes; lockfile has no growing log.
    with (root / '.build-retention.lock').open('a+b') as stream:
        if os.name == 'nt':
            import msvcrt
            if stream.tell() == 0:
                stream.write(b'0')
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == 'nt':
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def app_valid(path):
    try:
        info = plistlib.loads((path / 'Contents/Info.plist').read_bytes())
        executable = info['CFBundleExecutable']
        return Path(executable).name == executable and (path / 'Contents/MacOS' / executable).is_file()
    except (OSError, ValueError, KeyError, TypeError, plistlib.InvalidFileException):
        return False


def date_key(path):
    stamp = re.search(r'(20\d{6}T\d{6}Z)', path.name)
    if stamp:
        return dt.datetime.strptime(stamp[1], '%Y%m%dT%H%M%SZ').replace(tzinfo=dt.timezone.utc).timestamp()
    stat = path.stat()
    # A copied app may preserve its old modification time; prefer creation time.
    return getattr(stat, 'st_birthtime', stat.st_mtime)


def prune_school(root, apply=False):
    root = checked(root)
    current = root / 'dist/School Schedule AI.app'
    if not app_valid(current):
        raise ValueError('Current School app is missing/incomplete; backups were not touched')
    with lock(root / 'dist'):
        candidates = []
        for name in ('.app-backups', 'backups'):
            directory = checked(root / 'dist' / name)
            if not directory.exists():
                continue
            for path in directory.iterdir():
                # A deployment may wrap its app in a dated branding folder.
                # Accept only this verified layout, never arbitrary backup trees.
                if (not path.is_symlink() and path.is_dir() and
                        re.fullmatch(r'branding-20\d{6}-\d{6}', path.name) and
                        {p.name for p in path.iterdir()} <= {'School Schedule AI.app', '.DS_Store'} and
                        not (path / 'School Schedule AI.app').is_symlink() and
                        app_valid(path / 'School Schedule AI.app')):
                    candidates.append(path)
                if (not path.is_symlink() and path.is_dir() and
                        re.fullmatch(r'School Schedule AI(?:-before-| before ).+\.app', path.name)
                        and app_valid(path)):
                    candidates.append(path)
        candidates.sort(key=lambda p: (date_key(p), p.name), reverse=True)
        for path in candidates[KEEP:]:
            print(('REMOVE ' if apply else 'WOULD REMOVE ') + str(path))
            if apply:
                shutil.rmtree(path)
        return candidates[:KEEP]


def backup_school(root):
    root = checked(root)
    source = root / 'dist/School Schedule AI.app'
    if not app_valid(source):
        raise ValueError('Cannot back up an incomplete application')
    with lock(root / 'dist'):
        directory = checked(root / 'dist/.app-backups')
        directory.mkdir(exist_ok=True)
        stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        destination = directory / f'School Schedule AI-before-build-{stamp}.app'
        if destination.exists():
            raise ValueError('Backup already exists for this second; nothing overwritten')
        staging = Path(tempfile.mkdtemp(prefix='.incomplete-', suffix='.app', dir=directory))
        try:
            # ditto preserves app signatures, extended attributes and symlinks.
            subprocess.run(['/usr/bin/ditto', str(source), str(staging)], check=True)
            subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(staging)], check=True)
            staging.rename(destination)
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        print(destination)
    # Retention runs only AFTER the replacement build succeeds.


def completed_audit(output_root, run, apply=False, generated=None):
    output_root, run = checked(output_root), checked(run)
    relative = run.relative_to(output_root)
    if not relative.parts or not run.is_dir() or not (run / 'completed.json').is_file():
        raise ValueError('Only completed audit directories beneath output/ can be registered')
    with lock(output_root):
        generated = generated or [p.name for p in run.glob('exhaustive-*.json')]
        protected = {'school.json', 'school_data.json', 'scenarios.json', 'summary.json',
                     'scope.json', 'completed.json', 'assistant_history.json'}
        if any(Path(n).name != n or not n.endswith('.json') or n in protected for n in generated):
            raise ValueError('Invalid generated response filename')
        receipt = {'version': 1, 'completed_ns': __import__('time').time_ns(),
                   'generated': generated, 'stream': run.name if run.name in ('macos', 'windows') else 'audit'}
        if apply:
            temp = run / (MARKER + '.tmp')
            temp.write_text(json.dumps(receipt), encoding='utf-8')
            temp.replace(run / MARKER)
        # Only explicitly completed runs participate, never arbitrary output folders.
        runs = []
        for base, dirs, files in os.walk(output_root, followlinks=False):
            dirs[:] = [d for d in dirs if not (Path(base) / d).is_symlink()]
            if MARKER in files:
                path = checked(base)
                try:
                    data = json.loads((path / MARKER).read_text())
                    if data.get('version') == 1 and data.get('stream') == receipt['stream']:
                        runs.append((int(data['completed_ns']), path, data))
                except (OSError, ValueError, KeyError, TypeError):
                    continue
        runs.sort(key=lambda row: (row[0], str(row[1])), reverse=True)
        for _, old, old_receipt in runs[KEEP:]:
            # Preserve reports, input JSON, Excel, scripts, and nested newer runs.
            # The large generated exhaustive responses are disposable evidence.
            names = old_receipt.get('generated', [])
            if any(not isinstance(n, str) or Path(n).name != n or '\\' in n or
                   not n.endswith('.json') or n in protected for n in names):
                raise ValueError('Invalid generated response receipt; no deletion for this run')
            files = [old / n for n in names if (old / n).is_file() and not (old / n).is_symlink()]
            if files:
                print(f'{"REMOVE" if apply else "WOULD REMOVE"} {len(files)} generated responses from {old}')
            if apply:
                for path in files:
                    path.unlink()
                (old / MARKER).unlink()


def windows_builds(dist, previous=None, apply=False):
    dist = checked(dist)
    if not (dist / 'SchoolScheduleAI-win-x64/SchoolScheduleAI.exe').is_file():
        raise ValueError('Current Windows package missing; recovery builds retained')
    with lock(dist):
        if previous and Path(previous).exists():
            previous = checked(previous)
            if previous.parent != dist or not previous.name.startswith('.previous-'):
                raise ValueError('Recovery build must be directly inside dist')
            if not (previous / 'SchoolScheduleAI.exe').is_file():
                raise ValueError('Incomplete recovery build')
            if apply:
                (previous / MARKER).write_text(json.dumps({'version': 1, 'completed_ns': __import__('time').time_ns()}))
        candidates = []
        for path in dist.glob('.previous-*'):
            if path.is_symlink() or not path.is_dir() or not (path / MARKER).is_file():
                continue
            receipt = json.loads((path / MARKER).read_text())
            if receipt.get('version') == 1 and (path / 'SchoolScheduleAI.exe').is_file():
                candidates.append((int(receipt['completed_ns']), path))
        candidates.sort(key=lambda row: (row[0], str(row[1])), reverse=True)
        for _, path in candidates[KEEP:]:
            print(('REMOVE ' if apply else 'WOULD REMOVE ') + str(path))
            if apply:
                target = str(checked(path))
                if os.name == 'nt' and not target.startswith('\\\\?\\'):
                    target = '\\\\?\\UNC\\' + target[2:] if target.startswith('\\\\') else '\\\\?\\' + target
                shutil.rmtree(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['school', 'backup-school', 'audit', 'windows-builds'])
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--run', type=Path)
    parser.add_argument('--apply', action='store_true', help='Without this flag, no files are deleted')
    args = parser.parse_args()
    if args.action == 'school':
        prune_school(args.root, args.apply)
    elif args.action == 'windows-builds':
        windows_builds(args.root, args.run, args.apply)
    elif args.action == 'backup-school':
        if not args.apply:
            parser.error('Creating a backup requires --apply')
        backup_school(args.root)
    else:
        if not args.run:
            parser.error('audit requires --run')
        completed_audit(args.root, args.run, args.apply)


if __name__ == '__main__':
    main()
