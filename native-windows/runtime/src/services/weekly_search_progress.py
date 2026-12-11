"""Optional desktop feedback, isolated from durable solver checkpoints."""
import json
import os


def publish_weekly_search_progress(job, *, has_new_solution=False):
    path = os.environ.get('SCHOOL_SCHEDULE_WEEKLY_PROGRESS_PATH')
    if not path:
        return
    schedule = job.get('best_schedule') or {}
    entries = sum(len(row.get('entries', [])) for row in schedule.get('scheduled_assignments', []))
    progress = {'stage': 'weekly_search', 'budget_seconds': job.get('configured_budget_seconds', 180),
                'has_incumbent': entries > 0, 'has_new_solution': bool(has_new_solution and entries),
                'entries': entries}
    try:
        # This file is only a notification. A partial read is ignored by the UI;
        # failure must never escape into a solver callback or its checkpoint save.
        with open(path, 'w', encoding='utf-8') as stream:
            json.dump(progress, stream, ensure_ascii=False)
    except OSError:
        pass
