"""Remove only a named staging/backup directory directly inside the build dist."""
import os
from pathlib import Path
import shutil
import sys


def main() -> None:
    dist = Path(sys.argv[1]).resolve()
    target = Path(sys.argv[2])
    if target.is_symlink() or target.resolve().parent != dist:
        raise ValueError("Cleanup target must be directly inside the build dist")
    if not target.name.startswith((".publish-", ".previous-")):
        raise ValueError("Cleanup target must be a build staging or backup directory")
    path = str(target.resolve())
    if os.name == "nt" and not path.startswith("\\\\?\\"):
        path = "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path
    if os.path.isdir(path):
        shutil.rmtree(path)


if __name__ == "__main__":
    main()
