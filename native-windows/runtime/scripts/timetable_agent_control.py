#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys


PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

from src.services.timetable_agent_control import run_control_command  # noqa: E402


def main() -> int:
    # The desktop bridge and standalone CLI exchange UTF-8, including Greek labels.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Timetable agent app-control bridge")
    parser.add_argument(
        "command",
        choices=[
            "schema",
            "status",
            "schedule-workflow",
            "last-improvement-result",
            "activate-improvement-checkpoint",
            "compare-schedules",
            "import-asc-xml",
            "export-asc-xml",
            "recommend-constraint-weights",
            "apply-constraint-weight-recommendations",
            "improve-unlocked-teachers",
            "fet-capabilities",
            "sync-app-database",
            "commit-school-data",
            "school-recovery-status",
            "restore-school-backup",
            "apply-intent",
            "generate-schedule",
            "generate-schedule-candidate",
            "accept-schedule-candidate",
            "refine-schedule-candidate",
            "optimize-schedule-candidate",
            "bulk-save-duty-posts",
            "generate-duties",
            "set-duty-assignment",
            "clear-duties",
            "set-duty-exclusions",
            "duty-summary",
            "set-teacher-gap-rule",
            "assignment-audit",
            "schedule-report",
            "constraints-coverage-report",
            "set-constraint-weight",
            "update-settings",
            "export-excel",
            "export-constraints-report",
            "export-teacher-report",
            "import-excel",
            "edit-record",
            "pupil-memberships",
            "bulk-save-teachers",
            "bulk-save-subjects",
            "bulk-save-sections",
            "bulk-save-assignments",
            "bulk-save-rooms",
            "bulk-save-constraints",
            "move-schedule-entry",
            "reoptimize-around-moves",
            "editor-schedule",
            "editor-optimize",
            "validation-report",
            "constraint-compliance",
            "preference-memory",
            "clear-schedule",
            "list-schedule-archives",
            "export-schedule-archive",
            "restore-schedule-archive",
            "delete-schedule-archive",
            "generate-emergency-schedule",
            "prepare-emergency-request",
            "generate-emergency-schedule-candidate",
            "accept-emergency-schedule-candidate",
            "refine-emergency-schedule-candidate",
            "delete-emergency-plan",
            "export-public-html",
            "export-ics",
            "export-fet",
            "import-fet",
            "preview-fet",
            "detect-fet",
            "compare-fet",
            "accept-fet-comparison",
            "seed-defaults",
            "record-schedule-review",
            "schedule-preference-fit",
            "assistant-local-status",
            "assistant-local",
            "parse-constraints-rules",
            "build-general-sections",
            "build-teaching-groups",
            "convert-legacy-language-sections",
            "curriculum-coverage",
            "subject-curriculum",
            "set-availability-grid",
            "external-school-overview",
            "save-external-school",
            "save-external-teaching",
            "save-external-teaching-plan",
            "delete-external-teaching",
            "delete-external-school",
            "set-teacher-workload-target",
            "external-import-preview",
            "external-import-apply",
            "save-teacher-travel",
            "delete-teacher-travel",
        ],
    )
    args = parser.parse_args()

    payload = (
        sys.stdin.read()
        if args.command
        in {
            "compare-schedules",
            "import-asc-xml",
            "export-asc-xml",
            "recommend-constraint-weights",
            "apply-constraint-weight-recommendations",
            "improve-unlocked-teachers",
            "last-improvement-result",
            "activate-improvement-checkpoint",
            "commit-school-data",
            "school-recovery-status",
            "restore-school-backup",
            "apply-intent",
            "fet-capabilities",
            "accept-schedule-candidate",
            "refine-schedule-candidate",
            "optimize-schedule-candidate",
            "bulk-save-duty-posts",
            "set-duty-assignment",
            "set-duty-exclusions",
            "set-teacher-gap-rule",
            "schedule-report",
            "constraints-coverage-report",
            "set-constraint-weight",
            "assignment-audit",
            "update-settings",
            "export-excel",
            "export-constraints-report",
            "export-teacher-report",
            "import-excel",
            "edit-record",
            "pupil-memberships",
            "bulk-save-teachers",
            "bulk-save-subjects",
            "bulk-save-sections",
            "bulk-save-assignments",
            "bulk-save-rooms",
            "bulk-save-constraints",
            "move-schedule-entry",
            "reoptimize-around-moves",
            "editor-schedule",
            "editor-optimize",
            "clear-schedule",
            "list-schedule-archives",
            "export-schedule-archive",
            "restore-schedule-archive",
            "delete-schedule-archive",
            "generate-emergency-schedule",
            "prepare-emergency-request",
            "generate-emergency-schedule-candidate",
            "accept-emergency-schedule-candidate",
            "refine-emergency-schedule-candidate",
            "delete-emergency-plan",
            "export-public-html",
            "export-ics",
            "export-fet",
            "import-fet",
            "preview-fet",
            "detect-fet",
            "compare-fet",
            "accept-fet-comparison",
            "seed-defaults",
            "record-schedule-review",
            "schedule-preference-fit",
            "assistant-local-status",
            "assistant-local",
            "parse-constraints-rules",
            "build-general-sections",
            "build-teaching-groups",
            "convert-legacy-language-sections",
            "curriculum-coverage",
            "subject-curriculum",
            "set-availability-grid",
            "external-school-overview",
            "save-external-school",
            "save-external-teaching",
            "save-external-teaching-plan",
            "delete-external-teaching",
            "delete-external-school",
            "set-teacher-workload-target",
            "external-import-preview",
            "external-import-apply",
            "save-teacher-travel",
            "delete-teacher-travel",
        }
        else ""
    )
    try:
        result = run_control_command(args.command, payload)
    except Exception as exc:
        result = {"status": "error", "saved": False, "errors": [str(exc)]}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") in {"ok", None} else 1


if __name__ == "__main__":
    raise SystemExit(main())
