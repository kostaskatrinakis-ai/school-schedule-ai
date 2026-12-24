"""One-day external FET search. No regular timetable writes or CP-SAT solve.

Each activity encodes a bundle of simultaneous lessons. Only anonymous
resource IDs go to the executable. A solution must also pass the independent
day audit against the original week, including every cross-day rule.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
import subprocess
import time

from src.services.emergency_occurrences import participants, schedule_of
from src.solvers.fet_xml import add, constraint


@dataclass
class Unit:
    indices: tuple
    day: str
    resources: set
    periods: set
    original: int
    preferred_end: int | None = None


def _document(units, days, n, continuous, gap_limits=None, *, prefer_original=False):
    root = ET.Element("fet", version="7.11.0")
    add(root, "Mode", "Official")
    add(root, "Institution_Name", "Local trial")
    for kind, values in (("Day", days), ("Hour", range(1, n + 1))):
        group = add(root, kind + "s_List")
        add(group, "Number_of_" + kind + "s", len(values))
        for value in values:
            add(add(group, kind), "Name", value)
    for name in ("Students", "Activity_Tags", "Buildings", "Rooms"):
        add(root, name + "_List")
    add(add(add(root, "Subjects_List"), "Subject"), "Name", "Session")
    staff = add(root, "Teachers_List")
    acts = add(root, "Activities_List")
    times = add(root, "Time_Constraints_List")
    constraint(times, "ConstraintBasicCompulsoryTime", [])
    constraint(add(root, "Space_Constraints_List"), "ConstraintBasicCompulsorySpace", [])
    resource_ids = {}
    # Each teacher, classroom and pupil cohort is an exclusive resource.
    # A simultaneous bundle is one activity, never split by FET.
    for i, unit in enumerate(units, 1):
        if not unit.periods:
            raise ValueError("Δεν υπάρχει διαθέσιμη ώρα για όλες τις παράλληλες διδασκαλίες.")
        act = add(acts, "Activity")
        for res in sorted(unit.resources):
            if res not in resource_ids:
                label = "R" + str(len(resource_ids) + 1)
                resource_ids[res] = label
                add(add(staff, "Teacher"), "Name", label)
                if res[0] == "teacher" and res[1] in (gap_limits or {}):
                    constraint(times, "ConstraintTeacherMaxGapsPerDay",
                               [("Teacher", label), ("Max_Gaps", gap_limits[res[1]])])
                if res[0] == "teacher" and continuous and continuous < n:
                    constraint(times, "ConstraintTeacherMaxHoursContinuously",
                               [("Teacher", label), ("Maximum_Hours_Continuously", continuous)])
            add(act, "Teacher", resource_ids[res])
        for tag, value in [("Subject", "Session"), ("Duration", 1), ("Total_Duration", 1),
                           ("Id", i), ("Activity_Group_Id", 0), ("Active", "true")]:
            add(act, tag, value)
        node = constraint(times, "ConstraintActivityPreferredStartingTimes",
                          [("Activity_Id", i), ("Number_of_Preferred_Starting_Times", len(unit.periods))])
        for period in sorted(unit.periods):
            item = add(node, "Preferred_Starting_Time")
            add(item, "Preferred_Starting_Day", unit.day)
            add(item, "Preferred_Starting_Hour", period)
        if prefer_original and len(unit.periods) > 1 and unit.original in unit.periods:
            node = constraint(times, "ConstraintActivityPreferredStartingTime",
                              [("Activity_Id", i), ("Preferred_Day", unit.day),
                               ("Preferred_Hour", unit.original), ("Permanently_Locked", "false")])
            node.find("Weight_Percentage").text = "90"
        # Prefer a compact pupil day even when enforcing a strict prefix
        # would make the remaining split groups impossible to place.
        preferred = sorted(h for h in unit.periods if unit.preferred_end and h <= unit.preferred_end)
        if preferred and len(preferred) < len(unit.periods):
            node = constraint(times, "ConstraintActivityPreferredStartingTimes",
                              [("Activity_Id", i), ("Number_of_Preferred_Starting_Times", len(preferred))])
            node.find("Weight_Percentage").text = "92"
            for period in preferred:
                item = add(node, "Preferred_Starting_Time")
                add(item, "Preferred_Starting_Day", unit.day)
                add(item, "Preferred_Starting_Hour", period)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _read_result(path, units):
    hours = {}
    for row in ET.parse(path).getroot().findall("Activity"):
        key, hour = int(row.findtext("Id", "0")), int(row.findtext("Hour") or "0")
        if key in hours or not 1 <= key <= len(units):
            raise ValueError("Άγνωστη ή διπλή δραστηριότητα FET.")
        unit = units[key - 1]
        if row.findtext("Day") != unit.day or hour not in unit.periods:
            raise ValueError("Η δραστηριότητα FET είναι εκτός διαθέσιμων ωρών.")
        hours[key] = hour
    if len(hours) != len(units):
        raise ValueError("Ελλιπής κάλυψη δραστηριοτήτων FET.")
    return [hours[k] for k in range(1, len(units) + 1)]


def _trial(binary, xml, units, deadline, seed):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    with TemporaryDirectory(prefix="ssa-periods-") as tmp:
        path = Path(tmp) / "sessions.fet"
        path.write_bytes(xml)
        out = path.parent / "result"
        args = [binary, f"--inputfile={path}", f"--outputdir={out}", "--language=en_US",
                "--writetimetablesxml=true", f"--timelimitseconds={max(1, min(int(remaining), 3))}"]
        args += [f"--randomseeds{suffix}={1+(seed+i)%4294944442}" for i, suffix in enumerate(("10","11","12","20","21","22"))]
        try:
            proc = subprocess.run(args, cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=remaining, text=True, errors="replace")
        except subprocess.TimeoutExpired:
            return None
        if proc.returncode == 0:
            for result in out.rglob("*activities.xml"):
                try:
                    return _read_result(result, units)
                except (ET.ParseError, ValueError):
                    continue
    return None


def _gap_limits(data, day):
    from src.services.editable_schedule_rules import active_constraints
    external = {item.teacher_id for item in data.external_teaching if item.day.value == day}
    limits = {}
    for rule in active_constraints(data):
        if (rule.is_hard and rule.constraint_type.value == "teacher_max_gaps"
                and (not rule.day or rule.day.value == day) and rule.teacher_id not in external):
            value = rule.desired_gaps or 0
            limits[rule.teacher_id] = min(limits.get(rule.teacher_id, value), value)
    return limits


def _protected(data):
    """Reserve occupied slots of staff with time-sensitive hard rules."""
    from src.services.editable_schedule_rules import active_constraints
    from src.services.editable_schedule_rules import leadership_ids
    staff = {e.teacher_id for e in data.external_teaching}
    locked = set()
    for rule in active_constraints(data):
        if not rule.is_hard:
            continue
        if getattr(rule, "teacher_id", None):
            staff.add(rule.teacher_id)
        staff.update(getattr(rule, "teacher_ids", None) or [])
        if rule.constraint_type.value == "staff_no_overlap":
            staff.update(leadership_ids(data, rule))
        if rule.constraint_type.value == "lesson_adjacency":
            locked.add(rule.anchor_requirement_id)
            locked.update(r.requirement_id for r in rule.adjacency_links)
        if rule.constraint_type.value == "teacher_consecutive_subject":
            locked.update(r.id for r in data.teaching_requirements if r.teacher_id == rule.teacher_id
                          and (not rule.subject_id or r.subject_id == rule.subject_id)
                          and (not rule.section_id or r.section_id == rule.section_id))
    return staff, locked


def _resources(rows):
    return ({("teacher", t) for e in rows for t in participants(e)}
            | {("room", e.room_id) for e in rows if e.room_id}
            | {("section", e.section_id) for e in rows})


def _staff_slots(entries):
    slots = defaultdict(set)
    for e in entries:
        for tid in participants(e):
            slots[tid, e.slot.day.value].add(e.slot.period)
    return slots


def _limit(data):
    return data.solver_rules.max_continuous_hours if data.solver_rules.enforce_max_continuous else None


def _day_units(data, snapshot, built, slack, *, flexible=False):
    protected, locked = _protected(data)
    # Cancellations in the middle of a no-gap shift require a new time
    # outside the original working periods. Use the actual FET gap constraint.
    protected -= _gap_limits(data, snapshot.day).keys()
    latest = {}
    if flexible:
        # The incumbent's staff hours are a search hint, not a requirement.
        # Re-open every feasible period if that hint blocked the repair.
        from src.services.editable_schedule_rules import active_constraints
        protected.clear()
        for rule in active_constraints(data):
            if (rule.is_hard and rule.constraint_type.value == "teacher_max_period"
                    and not rule.min_days and (not rule.day or rule.day.value == snapshot.day)):
                limit = rule.max_period or rule.period
                if limit:
                    latest[rule.teacher_id] = min(limit, latest.get(rule.teacher_id, limit))
    slots = _staff_slots(snapshot.surviving)
    day = snapshot.day
    cohort_load = Counter(key for group in built.coverage.bundle_cohorts for key in group)
    units = []
    for j, indices in enumerate(snapshot.bundles):
        rows = [snapshot.surviving[i] for i in indices]
        resources = _resources(rows)
        resources.update(("pupil", key) for key in built.coverage.bundle_cohorts[j])
        options = set(range(1, data.schedule_frame.periods_per_day + 1))
        for i in indices:
            options &= {pi + 1 for _, pi, _ in built.options[built.fixed_count + i]}
        # Do not remove a person's other obligations when a co-teacher
        # covers them. The external resource graph is deliberately conservative.
        if slack is not None:
            for cohort in built.coverage.bundle_cohorts[j]:
                options &= set(range(1, cohort_load[cohort] + slack + 1))
        for kind, key in resources:
            if kind == "teacher" and key in latest:
                options &= set(range(1, latest[key]+1))
            if (kind == "teacher" and key in protected and key not in snapshot.absent_teacher_periods
                    and data.school_type != "gel"):
                reserved = slots[key, day]
                if options & reserved:
                    options &= reserved
        if any(e.assignment_id in locked for e in rows) and rows[0].slot.period in options:
            options = {rows[0].slot.period}
        preferred = min((cohort_load[key] for key in built.coverage.bundle_cohorts[j]), default=None)
        units.append(Unit(tuple(indices), day, resources, options, rows[0].slot.period, preferred))
    return units


def solve_day_periods(data, snapshot, built, deadline, seed, validate):
    from src.services.fet_comparison import detect
    binary = detect(data)
    if not binary["available"]:
        raise ValueError(binary["message"])
    if not snapshot.surviving:
        raise ValueError("Δεν απομένουν δραστηριότητες για το FET. Χρησιμοποίησε το OR-Tools.")
    best = None
    attempts = 0
    # An absence may affect only supervision or a free period. Ask FET to
    # verify the intact timetable before allowing unrelated lessons to move.
    unchanged = all(change["kind"] == "unchanged" for change in snapshot.changes)
    passes = [(0, False), (1, False), (None, False), (None, True)]
    if unchanged:
        passes.insert(0, (None, False))
    for index, (slack, flexible) in enumerate(passes):
        intact = unchanged and index == 0
        if flexible and best:
            break
        units = _day_units(data, snapshot, built, slack, flexible=flexible)
        if intact:
            for unit in units:
                unit.periods.intersection_update({unit.original})
        if any(not u.periods for u in units):
            continue
        xml = _document(units, [snapshot.day], data.schedule_frame.periods_per_day,
                        _limit(data), _gap_limits(data, snapshot.day))
        # Keep unweighted attempts as well, so a change preference cannot
        # prevent a necessary chain of moves in a tightly constrained day.
        prefer = not intact and not flexible and data.school_type == "gel"
        if prefer:
            weighted = _document(units, [snapshot.day], data.schedule_frame.periods_per_day,
                                 _limit(data), _gap_limits(data, snapshot.day), prefer_original=True)
        for trial in range(1 if intact else 5 if slack == 0 else 8):
            if time.monotonic() >= deadline:
                break
            attempts += 1
            duration = 3.0 if flexible else min(2.0, max(.4, (deadline - time.monotonic()) / 3))
            search_end = min(deadline, time.monotonic() + duration)
            preserve = prefer and trial in (1, 3)
            result = _trial(binary["executable"], weighted if preserve else xml, units, search_end,
                            seed + 1291 * attempts)
            if not result:
                if preserve:
                    continue
                break
            entries = [None] * len(snapshot.surviving)
            for u, hour in zip(units, result, strict=True):
                for i in u.indices:
                    e = built.option_entries[built.fixed_count + i, hour-1].model_copy(deep=True)
                    e.slot.period = hour
                    entries[i] = e
            audit = validate(schedule_of(entries))
            if audit["errors"]:
                continue
            score = tuple(audit[k] for k in ("pupil_gap_periods", "pupil_end_total",
                    "maximum_teacher_gap_periods", "teacher_gap_periods", "moved_surviving_lessons"))
            if best is None or score < best[0]:
                best = score, entries, audit
        if best and (intact or best[0][0] == 0):
            break
    if best is None:
        raise ValueError("Το FET δεν έδωσε έγκυρη λύση για όλες τις διαθέσιμες ώρες. Δοκίμασε OR-Tools.")
    return best[1], best[2], dict(engine="FET", version=binary["version"], trials=attempts,
                                 configured_workers=1, cp_sat_calls=0, phases=[])
