#!/usr/bin/env python3
"""Retain two dated application ZIPs; never traverse data or audit directories."""
import argparse
import contextlib
import datetime as dt
import hashlib
import os
from pathlib import Path, PurePosixPath
import plistlib
import re
import stat
import zipfile
import zlib

PREFIXES = ("SchoolScheduleAI-macOS", "SchoolScheduleAI-win-x64")
ARCHIVES_TO_KEEP = 2


def checked(path):
    path = Path(os.path.abspath(path))
    for part in (path, *path.parents):
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise ValueError(f"Refusing symbolic-link or junction path: {part}")
    return path


@contextlib.contextmanager
def archive_lock(directory):
    path = checked(directory / ".archive-retention.lock")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "r+b") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Archive retention lock must be a regular file")
        if os.name == "nt":
            import msvcrt
            if os.fstat(stream.fileno()).st_size == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def fingerprint(path):
    value = checked(path).stat()
    if not stat.S_ISREG(value.st_mode):
        raise ValueError(f"Archive or checksum must be a regular file: {path}")
    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)


def validate_archive(path, prefix):
    before = fingerprint(path)
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.testzip() is not None:
                raise ValueError(f"Application ZIP failed its integrity check: {path}")
            files = {info.filename: info for info in archive.infolist() if not info.is_dir()}
            if prefix == "SchoolScheduleAI-win-x64":
                valid = False
                for name, info in files.items():
                    member = PurePosixPath(name)
                    if member.name != "SchoolScheduleAI.exe" or info.file_size == 0:
                        continue
                    assembly = files.get(str(member.with_name("SchoolScheduleAI.dll")))
                    if assembly is not None and assembly.file_size > 0:
                        valid = True
                        break
            else:
                valid = False
                for name, info in files.items():
                    if (name.startswith("__MACOSX/")
                            or not (name == "School Schedule AI.app/Contents/Info.plist"
                                    or name.endswith("/School Schedule AI.app/Contents/Info.plist"))
                            or info.file_size > 1024 * 1024):
                        continue
                    metadata = plistlib.loads(archive.read(info))
                    executable = metadata.get("CFBundleExecutable", "")
                    if not isinstance(executable, str) or not executable or Path(executable).name != executable:
                        continue
                    executable_path = name.removesuffix("Info.plist") + "MacOS/" + executable
                    if executable_path in files and files[executable_path].file_size > 0:
                        valid = True
                        break
            if not valid:
                raise ValueError(f"ZIP is missing its application executable: {path}")
    except (zipfile.BadZipFile, plistlib.InvalidFileException, KeyError, RuntimeError, zlib.error) as error:
        raise ValueError(f"Invalid application ZIP: {path}") from error
    checksum = path.with_name(path.name + ".sha256")
    checksum_state = None
    if checksum.exists() or checksum.is_symlink():
        checksum_state = fingerprint(checksum)
        text = checksum.read_text(encoding="utf-8-sig").strip()
        expected = text.split()[0] if text else ""
        if not re.fullmatch(r"[a-fA-F0-9]{64}", expected):
            raise ValueError(f"Invalid archive checksum: {checksum}")
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected.lower():
            raise ValueError(f"Archive checksum mismatch: {path}")
    if fingerprint(path) != before or (checksum_state and fingerprint(checksum) != checksum_state):
        raise ValueError(f"Archive changed during validation: {path}")
    return before, checksum_state


def retain_archives(directory, prefix, apply=False):
    """Return the two newest valid archives; prune only with explicit apply=True.

    All scoped ZIPs are validated before any deletion. Unrelated names, other
    platforms, partial files, reports, and nested directories are never pruned.
    """
    if prefix not in PREFIXES:
        raise ValueError(f"Unsupported application archive prefix: {prefix}")
    directory = checked(directory)
    if not directory.is_dir():
        raise ValueError(f"Archive directory does not exist: {directory}")
    pattern = re.compile(re.escape(prefix) + r"-(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}(?:-\d{2})?)\.zip")
    with archive_lock(directory) if apply else contextlib.nullcontext():
        candidates = []
        for path in directory.iterdir():
            match = pattern.fullmatch(path.name)
            if not match:
                continue
            stamp = match[1]
            date = dt.datetime.strptime(stamp, "%Y-%m-%d_%H-%M-%S" if len(stamp) == 19 else "%Y-%m-%d_%H-%M")
            state = validate_archive(path, prefix)
            candidates.append((date, path, state))
        candidates.sort(key=lambda item: (item[0], item[1].name), reverse=True)
        # Recheck every input before the first removal, including retained files.
        checked(directory)
        for _, path, (archive_state, checksum_state) in candidates:
            if fingerprint(path) != archive_state:
                raise ValueError(f"Archive changed before retention: {path}")
            if checksum_state and fingerprint(path.with_name(path.name + ".sha256")) != checksum_state:
                raise ValueError(f"Checksum changed before retention: {path}")
        for _, path, (_, checksum_state) in candidates[ARCHIVES_TO_KEEP:]:
            print(("REMOVE " if apply else "WOULD REMOVE ") + str(path))
            if apply:
                checked(path).unlink()
                if checksum_state:
                    checked(path.with_name(path.name + ".sha256")).unlink()
        return [path for _, path, _ in candidates[:ARCHIVES_TO_KEEP]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--prefix", choices=PREFIXES, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        for path in retain_archives(args.directory, args.prefix, apply=args.apply):
            print("KEEP " + str(path))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Archive retention stopped without completing: {error}\n")


if __name__ == "__main__":
    main()
