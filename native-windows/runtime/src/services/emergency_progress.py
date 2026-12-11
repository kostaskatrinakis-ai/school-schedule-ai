"""Private native-command progress; structured output remains a single JSON result."""
import json
import os
from pathlib import Path
import tempfile


def publish_progress(**event):
    name = os.environ.get('SCHOOL_SCHEDULE_EMERGENCY_PROGRESS_PATH')
    if not name:
        return
    path = Path(name)
    temporary = None
    try:
        fd, temporary = tempfile.mkstemp(prefix='.progress-', dir=path.parent)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(event, stream, ensure_ascii=False)
        os.replace(temporary, path)
    except OSError:
        pass  # Progress must never cancel a valid solver or storage operation.
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)
