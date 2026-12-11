#!/usr/bin/env python3
"""Read-only verification of manual travel saved through the Windows QA form."""

import argparse
import hashlib
import importlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True


def verify(snapshot, runtime, expected_periods, baseline):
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
    source_bytes = snapshot.read_bytes()
    raw = json.loads(source_bytes.decode("utf-8-sig"))
    baseline_raw = json.loads(baseline.read_text(encoding="utf-8-sig"))
    check({row["id"] for row in raw["teachers"]} == {"QA_T1", "QA_T2"}, "isolated QA teachers")
    check(expected_periods in ([7], [6, 7]), "requested manual-travel scenario")
    manual = raw["teacher_travel"]
    check(len({row["id"] for row in manual}) == len(manual), "unique manual declaration IDs")
    manual_slots = [(row["teacher_id"], row["day"], period) for row in manual for period in row["periods"]]
    check(len(set(manual_slots)) == len(manual_slots), "no repeated or overlapping manual-travel slots")
    check(set(manual_slots) == {("QA_T1", "Monday", period) for period in expected_periods},
          "exact selected manual periods without extra days or teachers")
    check(all(row["periods"] for row in manual), "no empty manual declarations")
    check([row for row in manual if row["teacher_id"] != "QA_T1"]
          == [row for row in baseline_raw["teacher_travel"] if row["teacher_id"] != "QA_T1"],
          "other teachers' manual declarations unchanged")
    check(raw["external_teaching"] == baseline_raw["external_teaching"],
          "all teaching declarations and IDs unchanged from edited baseline")
    data = models.SchoolScheduleInput.model_validate(raw)
    original = models.SchoolScheduleInput.model_validate(baseline_raw)
    before = data.model_dump(mode="json")
    check(data.model_dump(mode="json", exclude={"teacher_travel"})
          == original.model_dump(mode="json", exclude={"teacher_travel"}),
          "all non-manual-travel data unchanged")
    errors = calendar_module.external_input_errors(data)
    check(not errors, "project validation has no errors: " + "; ".join(errors))
    calendar = calendar_module.external_calendar(data)
    original_calendar = calendar_module.external_calendar(original)
    overview = calendar_module.external_overview(data)
    original_overview = calendar_module.external_overview(original)
    check({key: value for key, value in calendar.items() if key != ("QA_T1", "Monday")}
          == {key: value for key, value in original_calendar.items() if key != ("QA_T1", "Monday")},
          "runtime calendar unchanged outside selected Monday")
    monday = calendar[("QA_T1", "Monday")]
    check(not monday["teaching"] and not monday["blocked"], "Monday has no teaching or blocked periods")
    check(sorted(monday["manual_travel"]) == expected_periods, "runtime Monday manual periods exact")
    check(sorted(monday["travel"]) == expected_periods, "runtime Monday reserved periods exact")
    auto_only = data.model_copy(deep=True)
    auto_only.teacher_travel = []
    check(all(not row["travel"] for row in calendar_module.external_calendar(auto_only).values()),
          "same-campus schools create no automatic travel")
    selected = next(row for row in overview["teachers"] if row["teacher_id"] == "QA_T1")
    selected_before = next(row for row in original_overview["teachers"] if row["teacher_id"] == "QA_T1")
    check(selected["external_hours"] == selected["total_hours"] == 4, "teaching-hour total stays four")
    for row in selected["days"]:
        earlier = next(item for item in selected_before["days"] if item["day"] == row["day"])
        if row["day"] == "Monday":
            check(row["manual_travel_periods"] == expected_periods, "overview Monday manual periods exact")
            check(row["reserved_travel_periods"] == expected_periods, "overview Monday reserved periods exact")
            check(row["external_periods"] == [] and row["blocked_periods"] == [] and row["teaching_hours"] == 0,
                  "overview does not count manual travel as teaching")
        else:
            check(row == earlier, "overview unchanged for " + row["day"])
    check([row for row in overview["teachers"] if row["teacher_id"] != "QA_T1"]
          == [row for row in original_overview["teachers"] if row["teacher_id"] != "QA_T1"],
          "other teacher's full overview unchanged")
    check(data.model_dump(mode="json") == before, "runtime calls did not mutate input")
    check(snapshot.read_bytes() == source_bytes, "snapshot file unchanged")
    source = Path(calendar_module.__file__).resolve()
    return {"status": "pass", "assertion_count": len(assertions), "snapshot": str(snapshot.resolve()),
            "baseline": str(baseline.resolve()), "snapshot_sha256": hashlib.sha256(source_bytes).hexdigest(),
            "runtime": str(runtime), "calendar_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "manual_declaration_ids": sorted(row["id"] for row in manual),
            "monday_manual": sorted(monday["manual_travel"]), "monday_reserved": sorted(monday["travel"]),
            "assertions": assertions}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--expected-periods", required=True, choices=("6,7", "7"))
    parser.add_argument("--baseline", type=Path, default=Path(__file__).resolve().parent / "evidence" / "edited.json")
    args = parser.parse_args()
    try:
        result = verify(args.snapshot, args.runtime, [int(value) for value in args.expected_periods.split(",")], args.baseline)
    except (AssertionError, KeyError, StopIteration, TypeError, ValueError, OSError, ImportError) as error:
        print(json.dumps({"status": "fail", "snapshot": str(args.snapshot),
                          "error": str(error) or type(error).__name__}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
