"""Publish one current Windows app; retain two dated archives outside dist."""
from __future__ import annotations

import argparse
import datetime as dt
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import uuid
from zipfile import ZIP_DEFLATED, ZipFile

# The embedded Windows interpreter's ._pth intentionally omits the script
# directory. Resolve these bundled publishing helpers explicitly in CLI mode.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_retention import checked, lock
from retain_build_archives import retain_archives

NAME = "SchoolScheduleAI-win-x64"
MANIFEST = ".build-manifest.json"
STAMP = r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}(?:-\d{2})?"
ARCHIVE = re.compile(re.escape(NAME) + "-(" + STAMP + r")\.zip")


def safe_path(path):
    path = checked(path)
    for part in (path, *path.parents):
        if getattr(part, "is_junction", lambda: False)():
            raise ValueError(f"Refusing junction path: {part}")
    return path


def digest(stream):
    result = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        result.update(block)
    return result.hexdigest()


def fingerprint(items):
    result = hashlib.sha256()
    for name, value in sorted(items):
        result.update(name.encode("utf-8") + b"\0" + value.encode("ascii") + b"\n")
    return result.hexdigest()


PRIVATE_NAMES = {
    ".codex", ".env", ".school-backups", ".fet-comparisons", "auth.json",
    "credentials.json", "secrets.json", "token.json", "tokens.json", "school_data.json",
    "assistant_history.json", "telegram_conversations.json", "accepted_improvement_summary.json",
    "workspace-drafts.json", "school-schedule-diagnostics.json", "schedule_archives", "fet_trials",
}
APP_PRIVATE_NAMES = {"auth", "credentials", "secrets", "log", "logs", "profiles", "preferences.json", "output"}


def validate_distribution_path(name):
    """Check Windows names even when a ZIP is built on another platform."""
    parts = name.replace("\\", "/").casefold().rstrip("/").split("/")
    third_party = False
    for index, part in enumerate(parts):
        if not part or ":" in part or part != part.rstrip(" ."):
            raise ValueError("Unsafe Windows package path")
        if index and parts[index - 1] == "site-packages" and part == "bin":
            raise ValueError("User data must not be distributed: site-packages/bin launchers")
        # Dependencies can ship Python modules named auth, secrets or logs.
        # Explicit private files and launchers remain forbidden there too.
        if part == "site-packages" and parts[:index] == ["runtime", ".python", "lib"]:
            third_party = True
        if (part in PRIVATE_NAMES or (not third_party and part in APP_PRIVATE_NAMES)
                or part.startswith((".env.", "app_data.sqlite3", "school_data.json."))
                or part.endswith((".log", ".fet", ".ssa.json", ".mapping.json"))
                or ".log." in part):
            raise ValueError("User data must not be distributed: private package entry")


def distribution_files(root):
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError("Package contains a symbolic link or junction")
        name = path.relative_to(root).as_posix()
        validate_distribution_path(name)
        if path.is_file():
            yield path, name


def package_fingerprint(root):
    items = []
    for path, name in distribution_files(root):
        if path.name != ".DS_Store" and name != MANIFEST:
            with path.open("rb") as stream:
                items.append((name, digest(stream)))
    return fingerprint(items)


def archive_fingerprint(path):
    with ZipFile(path) as archive:
        files = [entry for entry in archive.infolist() if not entry.is_dir()]
        names = [entry.filename for entry in files]
        if len(names) != len(set(names)):
            raise ValueError(f"Duplicate archive paths: {path}")
        executables = [name for name in names if name == "SchoolScheduleAI.exe" or name.endswith("/SchoolScheduleAI.exe")]
        if len(executables) != 1:
            return None
        prefix = executables[0][:-len("SchoolScheduleAI.exe")]
        items = []
        for entry in files:
            if not entry.filename.startswith(prefix):
                return None
            name = entry.filename[len(prefix):]
            validate_distribution_path(name)
            if name == MANIFEST or Path(name).name == ".DS_Store":
                continue
            with archive.open(entry) as stream:
                items.append((name, digest(stream)))
        return fingerprint(items)


def validate_package(root):
    for name in ("SchoolScheduleAI.exe", "SchoolScheduleAI.dll", "SchoolScheduleAI.runtimeconfig.json",
                 "runtime/.python/python.exe", "runtime/scripts/windows_bridge.py", "runtime/src/state_manager.py"):
        if not (root / name).is_file():
            raise ValueError(f"Incomplete Windows package: missing {name}")
    for _ in distribution_files(root):
        pass


def dated_name(releases, stamp, content_hash):
    pattern = "%Y-%m-%d_%H-%M-%S" if len(stamp) == 19 else "%Y-%m-%d_%H-%M"
    moment = dt.datetime.strptime(stamp, pattern)
    path = releases / f"{NAME}-{stamp}.zip"
    while path.exists():
        if archive_fingerprint(path) == content_hash:
            return path, False
        # A second build in the same minute must never overwrite its predecessor.
        moment += dt.timedelta(seconds=1)
        path = releases / f"{NAME}-{moment:%Y-%m-%d_%H-%M-%S}.zip"
    return path, True


def write_archive(root, destination, content_hash, stamp):
    pending = destination.with_name(".pending-" + uuid.uuid4().hex + ".zip")
    checksum_pending = pending.with_suffix(".sha256")
    checksum = Path(str(destination) + ".sha256")
    installed = False
    try:
        with ZipFile(pending, "x", ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
            for path, name in distribution_files(root):
                if path.name != ".DS_Store" and name != MANIFEST:
                    archive.write(path, name)
            archive.writestr(MANIFEST, json.dumps({"version": 1, "built_at": stamp,
                              "content_sha256": content_hash}, sort_keys=True) + "\n")
        if archive_fingerprint(pending) != content_hash:
            raise ValueError("Written archive does not match the package")
        with pending.open("rb") as stream:
            checksum_pending.write_text(digest(stream) + "\n", encoding="ascii")
        if destination.exists() or checksum.exists():
            raise FileExistsError(f"Archive destination already exists: {destination}")
        pending.replace(destination)
        installed = True
        checksum_pending.replace(checksum)
    except BaseException:
        if installed:
            destination.unlink(missing_ok=True)
            checksum.unlink(missing_ok=True)
        raise
    finally:
        pending.unlink(missing_ok=True)
        checksum_pending.unlink(missing_ok=True)


def ensure_previous_archive(current, releases):
    content_hash = package_fingerprint(current)
    for path in sorted(releases.glob(f"{NAME}-*.zip")):
        if ARCHIVE.fullmatch(path.name) and archive_fingerprint(path) == content_hash:
            return path
    stamp = dt.datetime.fromtimestamp((current / "SchoolScheduleAI.dll").stat().st_mtime).strftime("%Y-%m-%d_%H-%M-%S")
    if (current / MANIFEST).is_file():
        try:
            recorded = json.loads((current / MANIFEST).read_text(encoding="utf-8")).get("built_at", "")
            if re.fullmatch(STAMP, recorded):
                stamp = recorded
        except (OSError, ValueError, TypeError):
            pass
    path, create = dated_name(releases, stamp, content_hash)
    if create:
        write_archive(current, path, content_hash, stamp)
    return path


def move(source, destination):
    os.replace(source, destination)


def remove_work(path):
    target = str(path)
    if os.name == "nt" and not target.startswith("\\\\?\\"):
        target = "\\\\?\\UNC\\" + target[2:] if target.startswith("\\\\") else "\\\\?\\" + target
    try:
        shutil.rmtree(target)
    except OSError as failure:
        # Finder can recreate .DS_Store after rmtree has visited the work root.
        # Retry only that final directory removal, never another recursive delete.
        if failure.errno != errno.ENOTEMPTY or failure.filename != target:
            raise
        directory = Path(target)
        for _ in range(3):
            if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)():
                raise failure
            remaining = list(directory.iterdir())
            if (len(remaining) != 1 or remaining[0].name != ".DS_Store"
                    or not stat.S_ISREG(remaining[0].lstat().st_mode)):
                raise failure
            remaining[0].unlink()
            try:
                os.rmdir(target)
            except OSError as retry_failure:
                if retry_failure.errno != errno.ENOTEMPTY or retry_failure.filename != target:
                    raise
                failure = retry_failure
            else:
                return
        raise failure


def cleanup_staging(project, staging):
    project, staging = safe_path(project), safe_path(staging)
    if staging.parent != project / ".build-release" or not staging.name.startswith(".publish-"):
        raise ValueError("Cleanup is restricted to this project's publish staging directories")
    if staging.exists():
        remove_work(staging)


def prune_empty_numbered_dist_directories(dist):
    """Remove empty sync-created package duplicates without recursive deletion."""
    removed = []
    for entry in dist.iterdir():
        if not re.fullmatch(re.escape(NAME) + r" (?:[2-9]|[1-9]\d+)", entry.name):
            continue
        try:
            if (entry.is_symlink() or getattr(entry, "is_junction", lambda: False)()
                    or not entry.is_dir()):
                continue
            children = list(entry.iterdir())
            if children:
                if (len(children) != 1 or children[0].name != ".DS_Store"
                        or not stat.S_ISREG(children[0].lstat().st_mode)):
                    continue
                if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
                    continue
                children[0].unlink()
            # rmdir leaves a directory intact if sync adds content after inspection.
            entry.rmdir()
            removed.append(entry)
        except OSError:
            # Locked or concurrently changed duplicates can wait for the next build.
            continue
    return removed


def publish(project, source, stamp=None):
    project, source = safe_path(project), safe_path(source)
    if not (project / "src/SchoolScheduleAI/SchoolScheduleAI.csproj").is_file():
        raise ValueError("Project root is not the Windows application project")
    dist, releases = safe_path(project / "dist"), safe_path(project / "releases")
    work_root = safe_path(project / ".build-release")
    current = safe_path(dist / NAME)
    if source == current or current in source.parents:
        raise ValueError("Publish source must be separate from the current application")
    validate_package(source)
    source_hash = package_fingerprint(source)
    stamp = stamp or dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    if not re.fullmatch(STAMP, stamp):
        raise ValueError("Build timestamp must be YYYY-MM-DD_HH-MM[-SS]")
    dist.mkdir(parents=True, exist_ok=True)
    releases.mkdir(parents=True, exist_ok=True)
    with lock(work_root):
        retain_archives(releases, NAME, apply=False)
        work = Path(tempfile.mkdtemp(prefix="publish-", dir=work_root))
        candidate, previous = work / "candidate", work / "rollback"
        new_archive = None
        created_archive = False
        installed = False
        committed = False
        try:
            shutil.copytree(source, candidate)
            validate_package(candidate)
            content_hash = package_fingerprint(candidate)
            if content_hash != source_hash:
                raise ValueError("Publish source changed while it was being copied")
            if current.exists():
                validate_package(current)
                ensure_previous_archive(current, releases)
            new_archive, needs_archive = dated_name(releases, stamp, content_hash)
            if needs_archive:
                write_archive(candidate, new_archive, content_hash, stamp)
                created_archive = True
            if new_archive not in retain_archives(releases, NAME, apply=False):
                raise ValueError("Build timestamp is older than the two retained archives; current app was not changed")
            (candidate / MANIFEST).write_text(json.dumps({"version": 1, "built_at": stamp,
                "archive": new_archive.name, "content_sha256": content_hash}, sort_keys=True) + "\n", encoding="utf-8")
            if current.exists():
                move(current, previous)
            move(candidate, current)
            installed = True
            retained = retain_archives(releases, NAME, apply=True)
            committed = True
            prune_empty_numbered_dist_directories(dist)
            return {"current": str(current), "archive": str(new_archive), "retained_archives": [str(p) for p in retained]}
        except BaseException as failure:
            try:
                if installed and current.exists():
                    move(current, candidate)
                if previous.exists():
                    move(previous, current)
            except BaseException as recovery:
                raise RuntimeError(f"Publish failed and automatic rollback failed; recovery files preserved at {work}") from recovery
            if created_archive and new_archive is not None:
                new_archive.unlink(missing_ok=True)
                Path(str(new_archive) + ".sha256").unlink(missing_ok=True)
            raise failure
        finally:
            # Never delete the only remaining previous application after failed rollback.
            if work.exists() and not previous.exists():
                remove_work(work)
            elif committed and current.exists() and previous.exists():
                remove_work(work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--source", type=Path)
    action.add_argument("--clean-staging", type=Path)
    parser.add_argument("--stamp")
    args = parser.parse_args()
    if args.clean_staging is not None:
        cleanup_staging(args.root, args.clean_staging)
    else:
        print(json.dumps(publish(args.root, args.source, args.stamp), indent=2))


if __name__ == "__main__":
    main()
