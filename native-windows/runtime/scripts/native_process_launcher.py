"""Give the native app a private process group to cancel, including descendants."""
from __future__ import annotations

import errno
import os
import subprocess
import sys


def main() -> int:
    if os.name == "nt":
        process = subprocess.Popen([sys.executable, *sys.argv[1:]], creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        return process.wait()
    if hasattr(os, "setsid"):
        try:
            os.setsid()
        except OSError as exc:
            # Foundation may already have made this process the group leader.
            if exc.errno != errno.EPERM or os.getpgrp() != os.getpid():
                raise
    os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
