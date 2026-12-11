#!/usr/bin/env python3
"""Read a QA snapshot and check the actual packaged/installed project calendar.

Run with the selected runtime's Python, supplying --runtime explicitly. This
does not save data, launch the app, or demonstrate that UI interactions occurred.
"""

import argparse
import hashlib
import importlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

STAGES = ("samecampus", "repeat", "remote1", "remote2", "back_same", "edited")
EXPECTED_AUTOMATIC = {
    "remote1": {"Tuesday": [3, 5], "Thursday": [3], "Friday": [1, 3]},
    "remote2": {"Tuesday": [2, 3, 5, 6], "Thursday": [3, 4], "Friday": [1, 3, 4]},
}


def verify(snapshot, runtime, stage):
    runtime = runtime.resolve(strict=True)
    sys.path.insert(0, str(runtime))
    models = importlib.import_module("src.data_models")
    calendar_module = importlib.import_module("src.services.external_school_calendar")
    assertions = []

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        assertions.append(label)

    for module in (models, calendar_module):
        check(Path(module.__file__).resolve().is_relative_to(runtime),
              "module loaded from requested runtime: " + module.__name__)
    raw = json.loads(snapshot.read_text(encoding="utf-8-sig"))
    check({teacher["id"] for teacher in raw["teachers"]} == {"QA_T1", "QA_T2"},
          "isolated QA fixture")
    data = models.SchoolScheduleInput.model_validate(raw)
    before = data.model_dump(mode="json")
    school_ids = {row.school_id for row in data.external_teaching if row.teacher_id == "QA_T1"}
    check(len(school_ids) == 1 and "QA_UNKNOWN" not in school_ids, "selected teacher uses one confirmed school")
    school = next(row for row in data.external_schools if row.id in school_ids)
    duration = {"remote1": 1, "remote2": 2}.get(stage, 0)
    check(school.details_known and school.co_located == (duration == 0) and school.travel_periods == duration,
          "saved school location and travel duration match stage")
    errors = calendar_module.external_input_errors(data)
    check(not errors, "project validates saved declarations: " + "; ".join(errors))
    calendar = calendar_module.external_calendar(data)
    # The runtime calendar combines automatic reservations with manual entries.
    # A deep in-memory copy without manual entries exposes automatic output
    # through that same implementation, without reimplementing its calculation.
    automatic_data = data.model_copy(deep=True)
    automatic_data.teacher_travel = []
    automatic_calendar = calendar_module.external_calendar(automatic_data)
    overview = calendar_module.external_overview(data)
    expected_teaching = {"Tuesday": [4], "Thursday": [2, 3] if stage == "edited" else [1, 2], "Friday": [2]}
    expected_automatic = EXPECTED_AUTOMATIC.get(stage, {})
    results = {}
    for teacher in data.teachers:
        teacher_days = []
        report = next(row for row in overview["teachers"] if row["teacher_id"] == teacher.id)
        for day in data.schedule_frame.days:
            key = (teacher.id, day.value)
            cell = calendar.get(key, {})
            teaching = sorted(cell.get("teaching", set()))
            blocked = sorted(cell.get("blocked", set()))
            automatic = sorted(automatic_calendar.get(key, {}).get("travel", set()))
            manual = sorted(cell.get("manual_travel", set()))
            reserved = sorted(cell.get("travel", set()))
            want_teaching = (expected_teaching if teacher.id == "QA_T1" else {"Tuesday": [4]}).get(day.value, [])
            want_automatic = expected_automatic.get(day.value, []) if teacher.id == "QA_T1" else []
            want_manual = [7] if teacher.id == "QA_T1" and day.value == "Monday" else []
            label = teacher.id + " " + day.value
            check(teaching == want_teaching and blocked == want_teaching, label + " teaching and blocked periods")
            check(automatic == want_automatic, label + " automatic reservations")
            check(manual == want_manual, label + " manual reservations")
            check(reserved == sorted(set(want_automatic + want_manual)), label + " combined reserved travel")
            summary = next(row for row in report["days"] if row["day"] == day.value)
            check(summary["external_periods"] == teaching and summary["blocked_periods"] == blocked
                  and summary["manual_travel_periods"] == manual and summary["reserved_travel_periods"] == reserved,
                  label + " overview agrees with runtime calendar")
            teacher_days.append({"day": day.value, "teaching": teaching, "blocked": blocked,
                                 "automatic_reserved_travel": automatic, "manual_travel": manual,
                                 "combined_reserved_travel": reserved,
                                 "overview_actual_transit": summary["travel_periods"]})
        check(report["external_hours"] == (4 if teacher.id == "QA_T1" else 1), teacher.id + " exact external-hour total")
        results[teacher.id] = teacher_days
    check(data.model_dump(mode="json") == before, "runtime calls did not mutate input")
    source = Path(calendar_module.__file__).resolve()
    return {"status": "pass", "stage": stage, "assertion_count": len(assertions),
            "snapshot": str(snapshot.resolve()), "runtime": str(runtime),
            "calendar_source": str(source), "calendar_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "calendar": results, "assertions": assertions}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--runtime", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = verify(args.snapshot, args.runtime, args.stage)
    except (AssertionError, KeyError, StopIteration, TypeError, ValueError, OSError, ImportError) as error:
        print(json.dumps({"status": "fail", "stage": args.stage,
                          "snapshot": str(args.snapshot), "error": str(error) or type(error).__name__}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
