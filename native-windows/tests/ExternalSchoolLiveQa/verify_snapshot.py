#!/usr/bin/env python3
"""Read-only assertions for snapshots saved through the Windows external-school UI.

Usage: python verify_snapshot.py SNAPSHOT STAGE [--previous SNAPSHOT]
The input must be the isolated QA fixture, never the user's production data.
Automatic travel is derived independently from the saved school/teaching fields;
this script does not claim that a UI interaction or runtime projection occurred.
"""

import argparse
import json
import sys
from pathlib import Path


STAGES = ("samecampus", "repeat", "remote1", "remote2", "back_same", "edited")
BASE_SLOTS = {("Tuesday", 4), ("Thursday", 1), ("Thursday", 2), ("Friday", 2)}
BASE_IDS = {"QA_E1", "QA_E2", "QA_E3", "QA_E4"}
TRAVEL = {
    0: {},
    1: {"Tuesday": [3, 5], "Thursday": [3], "Friday": [1, 3]},
    2: {"Tuesday": [2, 3, 5, 6], "Thursday": [3, 4], "Friday": [1, 3, 4]},
}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def validate(data, fixture, stage, previous=None, expected_name=None):
    passed = []

    def check(condition, label):
        if not condition:
            raise AssertionError(label)
        passed.append(label)

    check({t["id"] for t in data["teachers"]} == {"QA_T1", "QA_T2"}, "isolated QA teachers")
    for key in ("teachers", "schedule_frame", "teacher_travel", "teacher_workload_targets",
                "constraints", "subjects", "sections", "rooms", "teaching_requirements",
                "base_schedule"):
        check(data.get(key) == fixture.get(key), "unchanged " + key)
    rows = data["external_teaching"]
    check(len(rows) == 5, "exactly five total declarations")
    check(len({row["id"] for row in rows}) == len(rows), "unique declaration IDs")
    others = [row for row in rows if row["teacher_id"] != "QA_T1"]
    check(others == [row for row in fixture["external_teaching"] if row["teacher_id"] != "QA_T1"],
          "other teacher declaration unchanged")
    own = [row for row in rows if row["teacher_id"] == "QA_T1"]
    check(len(own) == 4, "exactly four selected-teacher declarations")
    ids = {row["id"] for row in own}
    if stage == "edited":
        check(ids & BASE_IDS == BASE_IDS - {"QA_E2"} and len(ids - BASE_IDS) == 1,
              "only replaced Thursday declaration receives a new ID")
    else:
        check(ids == BASE_IDS, "all four original declaration IDs preserved")
    school_ids = {row["school_id"] for row in own}
    check(len(school_ids) == 1 and "QA_UNKNOWN" not in school_ids,
          "one confirmed school isolated from shared unknown school")
    school_id = next(iter(school_ids))
    schools = data["external_schools"]
    check(len(schools) == 2 and len({s["id"] for s in schools}) == 2,
          "exactly two distinct school records")
    check(next(s for s in schools if s["id"] == "QA_UNKNOWN") == fixture["external_schools"][0],
          "shared unknown school unchanged")
    school = next(s for s in schools if s["id"] == school_id)
    travel_periods = {"remote1": 1, "remote2": 2}.get(stage, 0)
    check(school["details_known"] is True, "school details confirmed")
    check(school["co_located"] is (travel_periods == 0), "correct co-location flag")
    check(school["travel_periods"] == travel_periods, "correct saved travel duration")
    check(bool(school["name"].strip()) and school["name"] != "Άλλο σχολείο", "school has specific name")
    if expected_name is not None:
        check(school["name"] == expected_name, "exact entered school name")
    slots = []
    for row in own:
        check(row["all_day"] is False and row["teaching_hours_known"] is True
              and row["excluded_periods"] == [], "plain known-hours declaration " + row["id"])
        check(bool(row["periods"]), "nonempty declaration " + row["id"])
        slots.extend((row["day"], period) for period in row["periods"])
    expected_slots = BASE_SLOTS if stage != "edited" else (BASE_SLOTS - {("Thursday", 1)}) | {("Thursday", 3)}
    check(set(slots) == expected_slots, "exact intended teaching slots")
    check(len(slots) == len(set(slots)) == 4, "no duplicate teaching slots")
    auto = {}
    for day, period in slots:
        for offset in range(1, travel_periods + 1):
            for candidate in (period - offset, period + offset):
                if 1 <= candidate <= data["schedule_frame"]["periods_per_day"] and (day, candidate) not in set(slots):
                    auto.setdefault(day, set()).add(candidate)
    auto = {day: sorted(periods) for day, periods in auto.items()}
    check(auto == TRAVEL[travel_periods], "independent automatic-travel projection matches expectation")
    check(data["teacher_travel"] == [{"id": "QA_MANUAL", "teacher_id": "QA_T1", "day": "Monday", "periods": [7]}],
          "manual Monday travel preserved without generated duplicate records")
    if previous is not None:
        previous_own = [row for row in previous["external_teaching"] if row["teacher_id"] == "QA_T1"]
        previous_school_ids = {row["school_id"] for row in previous_own}
        check(previous_school_ids == {school_id}, "confirmed school ID stable across saves")
        if stage != "edited":
            check(sorted(own, key=lambda row: row["id"]) == sorted(previous_own, key=lambda row: row["id"]),
                  "repeated or location-only save leaves declarations identical")
        if stage == "repeat":
            check(data["external_schools"] == previous["external_schools"], "repeat save leaves schools identical")
    return {"status": "pass", "stage": stage, "assertion_count": len(passed),
            "school": school, "declaration_ids": sorted(ids), "teaching_slots": sorted(slots),
            "computed_automatic_travel": auto, "manual_travel": {"Monday": [7]}, "assertions": passed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--fixture", type=Path, default=Path(__file__).with_name("fixture.json"))
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--expected-name")
    args = parser.parse_args()
    try:
        result = validate(read_json(args.snapshot), read_json(args.fixture), args.stage,
                          read_json(args.previous) if args.previous else None, args.expected_name)
    except (AssertionError, KeyError, StopIteration, TypeError, ValueError, OSError) as error:
        print(json.dumps({"status": "fail", "stage": args.stage,
                          "snapshot": str(args.snapshot), "error": str(error) or type(error).__name__}, ensure_ascii=False))
        return 1
    result["snapshot"] = str(args.snapshot)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
