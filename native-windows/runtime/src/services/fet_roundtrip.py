"""Project exact FET rules and complete hard placements into the school model.

The original XML remains authoritative for rules with no equivalent. In
particular 99% is a preference, and Permanently_Locked controls unlocking in
the FET editor, not whether a 100% preference is mandatory when solving.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING
from xml.etree import ElementTree as ET

if TYPE_CHECKING:
    from src.services.fet_import import FetImportResult


def _value(node: ET.Element, *names: str) -> str:
    return next((v for name in names if (v := (node.findtext(name) or "").strip())), "")


def _integer(node: ET.Element, name: str) -> int:
    raw = _value(node, name)
    if not raw.isdecimal() or len(raw) > 9:
        raise ValueError(f"μη έγκυρος αριθμός στο {name} «{raw}»")
    return int(raw)


def _items(node: ET.Element, name: str, count: str) -> list[ET.Element]:
    items = node.findall(name)
    if node.find(count) is not None and _integer(node, count) != len(items):
        raise ValueError(f"ασυνεπές πλήθος στο {count}")
    return items


def _resolve(index: dict, key: str, label: str):
    if key not in index:
        raise ValueError(f"άγνωστ{label} «{key}»")
    return index[key]


def _weight(node: ET.Element) -> Decimal:
    raw = _value(node, "Weight_Percentage")
    if not raw and node.find("Weight_Percentage") is None:
        return Decimal(0 if _value(node, "Compulsory").lower() == "no" else 100)
    try:
        value = Decimal(raw)
        if value.is_finite() and 0 <= value <= 100:
            return value
    except InvalidOperation:
        pass
    raise ValueError(f"μη έγκυρη βαρύτητα «{raw}»")


# field, school constraint type, argument, supported range
_TEACHER_LIMITS = {
    "MaxHoursContinuously": ("Maximum_Hours_Continuously", "teacher_break_after_consecutive", "min_consecutive_periods", 2, 12),
    "MaxHoursDaily": ("Maximum_Hours_Daily", "max_daily_hours", "max_hours", 1, 12),
    "MinHoursDaily": ("Minimum_Hours_Daily", "min_daily_hours", "min_hours", 1, 12),
    "MinDaysPerWeek": ("Minimum_Days_Per_Week", "teacher_max_period", "min_days", 1, 5),
    "MaxDaysPerWeek": ("Max_Days_Per_Week", "teacher_time_region_days", "max_days", 0, 5),
    "MaxGapsPerDay": ("Max_Gaps", "teacher_max_gaps", "desired_gaps", 0, 6),
    "MaxGapsPerWeek": ("Max_Gaps", "max_gaps_per_week", "max_weekly_gaps", 0, 60),
}


class _Rules:
    def __init__(self, root: ET.Element, result: FetImportResult, inactive: set[str]):
        self.result = result
        self.inactive = inactive
        self.by_id = {row["id"]: index for index, row in enumerate(result.assignments)}
        self.by_assignment = defaultdict(list)
        for aid, item in result.activity_map.items():
            self.by_assignment[item["requirement_id"]].append(aid)
        self.students = {(n.text or "").strip() for n in root.findall("Students_List//Name")}
        self.starts: dict[str, tuple[str, int]] = {}
        self.rooms: dict[str, set[str]] = {}
        self.unavailable: set[tuple[str, str, str, int]] = set()
        self.has_breaks = root.find("Time_Constraints_List/ConstraintBreakTimes") is not None
        self.has_exclusions = self.has_breaks or root.find("Time_Constraints_List/ConstraintTeacherNotAvailableTimes") is not None

    def add(self, scope: str, kind: str, **fields) -> None:
        self.result.constraints.append(dict(scope=scope, constraint_type=kind, weight=100, is_hard=True, **fields))

    def slot(self, node: ET.Element) -> tuple[str, int]:
        day = _resolve(self.result.days_by_name, _value(node, "Day", "Preferred_Day"), "η ημέρα")
        hour = _resolve(self.result.periods_by_name, _value(node, "Hour", "Preferred_Hour"), "η ώρα")
        return day, hour

    def availability(self, node: ET.Element) -> None:
        r = self.result
        scope, kind, key, index, label = {
            "ConstraintTeacherNotAvailableTimes": ("teacher", "unavailable", "Teacher", r.teacher_ids_by_name, "ος εκπαιδευτικός"),
            "ConstraintStudentsSetNotAvailableTimes": ("section", "section_unavailable", "Students", r.section_ids_by_name, "ο τμήμα"),
            "ConstraintRoomNotAvailableTimes": ("room", "room_unavailable", "Room", r.room_ids_by_name, "η αίθουσα"),
        }[node.tag]
        name = _value(node, key, key + "_Name")
        if scope == "section" and name in self.students and name not in index:
            r.native_only(node.tag)
            return
        rid = _resolve(index, name, label)
        periods = defaultdict(set)
        for time in _items(node, "Not_Available_Time", "Number_of_Not_Available_Times"):
            day, hour = self.slot(time)
            periods[day].add(hour)
            self.unavailable.add((scope, rid, day, hour))
        for day, hours in periods.items():
            self.add(scope, kind, **{scope + "_id": rid}, day=day, periods=sorted(hours))

    def teacher_limit(self, node: ET.Element, suffix: str, plural: bool) -> None:
        r = self.result
        field, kind, param, low, high = _TEACHER_LIMITS[suffix]
        if suffix == "MaxDaysPerWeek" and node.find("Maximum_Days_Per_Week") is not None:
            field = "Maximum_Days_Per_Week"
        limit = _integer(node, field)
        if not low <= limit <= high or ("Gaps" in suffix and self.has_exclusions):
            r.native_only(node.tag)
            return
        if plural:
            ids = list(r.teacher_ids_by_name.values())
        else:
            ids = [_resolve(r.teacher_ids_by_name, _value(node, "Teacher", "Teacher_Name"), "ος εκπαιδευτικός")]
        if suffix == "MaxDaysPerWeek":
            slots = [dict(day=d, period=p) for d in r.days for p in range(1, r.periods_per_day + 1)]
            self.add("global", kind, teacher_ids=ids, time_slots=slots, max_days=limit, use_school_leadership=False)
            return
        fields = {param: limit}
        if suffix == "MinDaysPerWeek":
            fields["max_period"] = r.periods_per_day
        for tid in ids:
            self.add("teacher", kind, teacher_id=tid, **fields)
            if suffix == "MinHoursDaily" and _value(node, "Allow_Empty_Days").lower() in {"false", "0", "no"}:
                self.add("teacher", "teacher_max_period", teacher_id=tid,
                         max_period=r.periods_per_day, min_days=len(r.days))

    def requirement(self, aid: str) -> dict:
        item = _resolve(self.result.activity_map, aid, "η δραστηριότητα")
        return self.result.assignments[self.by_id[item["requirement_id"]]]

    def min_days(self, node: ET.Element) -> None:
        r = self.result
        ids = [(n.text or "").strip() for n in _items(node, "Activity_Id", "Number_of_Activities")]
        rows = [self.requirement(aid) for aid in ids if aid not in self.inactive]
        if len(rows) < 2:
            r.native_only(node.tag)
            return
        limit = _integer(node, "MinDays")
        subject, section = rows[0]["subject_id"], rows[0]["section_id"]
        # The school limit applies to every occurrence in this subject/section.
        # Translating a subset would also restrict unrelated activities.
        covered = {aid for row in r.assignments if row["subject_id"] == subject and row["section_id"] == section
                   for aid in self.by_assignment[row["id"]]}
        if (set(ids) != covered or len(ids) != len(covered) or not 1 <= limit <= 5
                or any(r.activity_map[aid]["duration"] != 1 for aid in ids)):
            r.native_only(node.tag)
            return
        teacher = rows[0]["teacher_id"]
        if limit > 1:
            matches = [row for row in r.assignments if row["subject_id"] == subject
                       and teacher in (row["teacher_id"], row.get("co_teacher_id"))]
            if len(matches) != 1 or matches[0]["id"] != rows[0]["id"] or len(set(row["id"] for row in rows)) != 1:
                r.native_only(node.tag)
                return
            self.add("teacher", "min_days_between_subject", teacher_id=teacher, subject_id=subject, min_days_apart=limit)
        self.add("global", "subject_set_daily_limit", subject_ids=[subject], section_ids=[section], max_count=1)

    def consecutive(self, node: ET.Element) -> None:
        r = self.result
        first, second = _value(node, "First_Activity_Id"), _value(node, "Second_Activity_Id")
        if first in self.inactive or second in self.inactive or self.has_breaks:
            r.native_only(node.tag)
            return
        a, b = self.requirement(first), self.requirement(second)
        if first == second:
            raise ValueError("επαναλαμβανόμενη δραστηριότητα")
        if a["hours_per_week"] == b["hours_per_week"] == 1:
            self.add("global", "lesson_adjacency", anchor_requirement_id=a["id"],
                     adjacency_links=[dict(requirement_id=b["id"], order="before")])
        elif (a is b and a["hours_per_week"] == 2 and
              sum(row["section_id"] == a["section_id"] and row["subject_id"] == a["subject_id"]
                  and a["teacher_id"] in (row["teacher_id"], row.get("co_teacher_id"))
                  for row in r.assignments) == 1):
            self.add("teacher", "teacher_consecutive_subject", teacher_id=a["teacher_id"],
                     subject_id=a["subject_id"], section_id=a["section_id"], min_consecutive_periods=2)
        else:
            r.native_only(node.tag)

    def placement(self, node: ET.Element) -> None:
        aid = _value(node, "Activity_Id")
        r = self.result
        if aid in self.inactive:
            return
        item = _resolve(r.activity_map, aid, "η δραστηριότητα")
        if node.tag == "ConstraintActivityPreferredStartingTime":
            r.native_only(node.tag)
            day, hour = _value(node, "Day", "Preferred_Day"), _value(node, "Hour", "Preferred_Hour")
            if not day or not hour:
                if day:
                    _resolve(r.days_by_name, day, "η ημέρα")
                elif hour:
                    _resolve(r.periods_by_name, hour, "η ώρα")
                else:
                    raise ValueError(f"λείπει το σημείο έναρξης της δραστηριότητας {aid}")
                return
            slot = self.slot(node)
            if slot[1] + item["duration"] - 1 > r.periods_per_day:
                raise ValueError(f"η δραστηριότητα {aid} τελειώνει μετά την τελευταία ώρα")
            if self.starts.setdefault(aid, slot) != slot:
                raise ValueError(f"αντικρουόμενες ώρες για τη δραστηριότητα {aid}")
            return
        if node.tag == "ConstraintActivityPreferredRoom":
            r.native_only(node.tag)
            names = [_value(node, "Room")]
        else:
            names = [(n.text or "").strip() for n in _items(node, "Preferred_Room", "Number_of_Preferred_Rooms")]
        ids = {_resolve(r.room_ids_by_name, name, "η αίθουσα") for name in names}
        options = self.rooms.setdefault(aid, ids)
        options.intersection_update(ids)
        if not options:
            raise ValueError(f"κενές ή αντικρουόμενες επιλογές αίθουσας για τη δραστηριότητα {aid}")
        if 1 < len(ids) < len(r.rooms):
            r.native_only(node.tag)

    def read(self, node: ET.Element) -> None:
        r, tag = self.result, node.tag
        if _weight(node) != 100:
            # FET probability weights are not equivalent to integer objective penalties.
            r.native_only(tag)
        elif tag in {"ConstraintBasicCompulsoryTime", "ConstraintBasicCompulsorySpace"}:
            return
        elif tag in {"ConstraintTeacherNotAvailableTimes", "ConstraintStudentsSetNotAvailableTimes", "ConstraintRoomNotAvailableTimes"}:
            self.availability(node)
        elif tag in {"ConstraintActivityPreferredStartingTime", "ConstraintActivityPreferredRoom", "ConstraintActivityPreferredRooms"}:
            self.placement(node)
        elif tag == "ConstraintMinDaysBetweenActivities":
            self.min_days(node)
        elif tag == "ConstraintTwoActivitiesConsecutive":
            self.consecutive(node)
        elif tag.startswith("ConstraintTeachers") and tag[18:] in _TEACHER_LIMITS:
            self.teacher_limit(node, tag[18:], True)
        elif tag.startswith("ConstraintTeacher") and tag[17:] in _TEACHER_LIMITS:
            self.teacher_limit(node, tag[17:], False)
        else:
            r.native_only(tag)

    def finish(self) -> None:
        r = self.result
        exact = {aid: next(iter(options)) for aid, options in self.rooms.items() if len(options) == 1}
        for rid, aids in self.by_assignment.items():
            choices = {exact.get(aid) for aid in aids}
            if choices == {None}:
                continue
            if len(choices) == 1 and not self.starts:
                r.assignments[self.by_id[rid]]["room_id"] = exact[aids[0]]
            elif len(choices) > 1 and "ConstraintActivityPreferredRoom" not in r.native_only_rules:
                r.native_only("ConstraintActivityPreferredRooms")
        if not self.starts:
            return
        entries = []
        busy = {}
        # Keep each assignment in original activity order, regardless of XML constraint order.
        for aid in r.activity_map:
            if aid not in self.starts:
                continue
            day, start = self.starts[aid]
            item = r.activity_map[aid]
            index = self.by_id[item["requirement_id"]]
            row = r.assignments[index]
            room = exact.get(aid)
            resources = [("teacher", row["teacher_id"]), ("teacher", row.get("co_teacher_id")),
                         ("section", row["section_id"]), ("room", room)]
            for period in range(start, start + item["duration"]):
                for scope, rid in resources:
                    if rid is None:
                        continue
                    key = (scope, rid, day, period)
                    if key in self.unavailable:
                        r.blocking_issues.append(f"Η δραστηριότητα {aid} συμπίπτει με μη διαθεσιμότητα ({rid}, {day}, {period}).")
                    if key in busy:
                        r.blocking_issues.append(f"Σύγκρουση δραστηριοτήτων {busy[key]} και {aid} ({rid}, {day}, {period}).")
                    busy[key] = aid
                entries.append(dict(assignment_index=index, day=day, period=period, room_id=room))
        if len(self.starts) < len(r.activity_map):
            r.warnings.append(f"Μερική λύση: {len(self.starts)} από {len(r.activity_map)} δραστηριότητες έχουν σταθερή ώρα. "
                              "Οι δεσμεύσεις μένουν στο FET χωρίς μερική συμπλήρωση του πλέγματος.")
        elif self.rooms and len(exact) < len(r.activity_map):
            r.warnings.append(f"Μερική λύση: {len(exact)} από {len(r.activity_map)} δραστηριότητες έχουν μοναδική αίθουσα. "
                              "Οι δεσμεύσεις μένουν στο FET χωρίς μερική συμπλήρωση του πλέγματος.")
        elif not r.blocking_issues:
            r.scheduled_entries = entries


def import_fet_rules(root: ET.Element, result: FetImportResult, inactive: set[str]) -> None:
    rules = _Rules(root, result, inactive)
    disabled = 0
    for path in ("Time_Constraints_List/*", "Space_Constraints_List/*"):
        for node in root.findall(path):
            if _value(node, "Active").lower() in {"false", "0", "no"}:
                disabled += 1
                continue
            try:
                rules.read(node)
            except ValueError as exc:
                result.blocking_issues.append(f"{node.tag}: {exc}.")
    if disabled:
        result.warnings.append(f"Οι {disabled} ανενεργοί περιορισμοί παραμένουν μόνο στο αρχικό XML.")
    rules.finish()
