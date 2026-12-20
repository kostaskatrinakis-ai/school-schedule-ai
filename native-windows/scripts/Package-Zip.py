"""Package all published files, including hidden files and long Windows paths."""
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_windows import distribution_files


def main() -> None:
    root, destination = map(Path, sys.argv[1:])
    # Complete the privacy check before creating or truncating the destination.
    files = list(distribution_files(root))
    with ZipFile(destination, "w", ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
        for path, name in files:
            archive.write(path, name)
    with ZipFile(destination) as archive:
        for required in ("SchoolScheduleAI.exe", "runtime/.python/python.exe", "runtime/scripts/windows_bridge.py"):
            archive.getinfo(required)
    print(f"Package written: {destination}")


if __name__ == "__main__":
    main()
