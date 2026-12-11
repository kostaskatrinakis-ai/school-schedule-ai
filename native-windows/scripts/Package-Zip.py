"""Package all published files, including hidden files and long Windows paths."""
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main() -> None:
    root, destination = map(Path, sys.argv[1:])
    with ZipFile(destination, "w", ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(root).as_posix())
    with ZipFile(destination) as archive:
        for required in ("SchoolScheduleAI.exe", "runtime/.python/python.exe", "runtime/scripts/windows_bridge.py"):
            archive.getinfo(required)
    print(f"Package written: {destination}")


if __name__ == "__main__":
    main()
