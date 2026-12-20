"""Read FET school data without changing a school or invoking a solver.

The two School Schedule AI exporters used different Name/Comments conventions.
Resolve all references by the original FET names, independently of display names.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from src.domain.enums import Day
from src.services.fet_roundtrip import import_fet_rules


@dataclass
class FetImportResult:
    school_name: str = ""
    days: list[str] = field(default_factory=list)
    periods_per_day: int = 7
    teachers: list[dict[str, Any]] = field(default_factory=list)
    subjects: list[dict[str, Any]] = field(default_factory=list)
    sections: list[dict[str, Any]] = field(default_factory=list)
    rooms: list[dict[str, Any]] = field(default_factory=list)
    assignments: list[dict[str, Any]] = field(default_factory=list)
    constraints: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    blocking_issues: list[str] = field(default_factory=list)
    scheduled_entries: list[dict[str, Any]] = field(default_factory=list)
    native_only_rules: list[str] = field(default_factory=list)
    activity_map: dict[str, dict[str, Any]] = field(default_factory=dict)
    days_by_name: dict[str, str] = field(default_factory=dict)
    periods_by_name: dict[str, int] = field(default_factory=dict)
    teacher_ids_by_name: dict[str, str] = field(default_factory=dict)
    subject_ids_by_name: dict[str, str] = field(default_factory=dict)
    section_ids_by_name: dict[str, str] = field(default_factory=dict)
    room_ids_by_name: dict[str, str] = field(default_factory=dict)

    def native_only(self, tag: str) -> None:
        if tag not in self.native_only_rules:
            self.native_only_rules.append(tag)


def _text(node: ET.Element, name: str, default: str = "") -> str:
    return (node.findtext(name) or "").strip() or default


def _number(result: FetImportResult, node: ET.Element, field_name: str, default: int) -> int:
    raw = _text(node, field_name)
    if not raw:
        return default
    if re.fullmatch(r"[0-9]{1,9}(?:\.0+)?", raw):
        return int(raw.split(".")[0])
    result.blocking_issues.append(f"Μη έγκυρος ακέραιος στο {node.tag}/{field_name}: {raw}.")
    return default


def _day_key(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", value.lower().rstrip("."))
                   if not unicodedata.combining(c))


_DAY_NAMES = {
    label: day
    for day, greek in zip(("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
                          ("δευτερα", "τριτη", "τεταρτη", "πεμπτη", "παρασκευη", "σαββατο", "κυριακη"))
    for label in (day.lower(), day.lower()[:3], greek, greek[:3])
}


def _read_frame(root: ET.Element, result: FetImportResult) -> None:
    if _text(root, "Mode", "Official") != "Official":
        result.blocking_issues.append("Το εβδομαδιαίο πλέγμα υποστηρίζει μόνο τη λειτουργία FET Official.")
    days = [_text(n, "Name") for n in root.findall("Days_List/Day")]
    hours = [_text(n, "Name") for n in root.findall("Hours_List/Hour")]
    for tag, names in (("Days", days), ("Hours", hours)):
        declared = _number(result, root, f"{tag}_List/Number_of_{tag}", len(names))
        if declared != len(names) or len(set(names)) != len(names) or "" in names:
            result.blocking_issues.append(f"Ασυνεπές πλήθος, κενά ή διπλά ονόματα στο {tag}_List.")
    if not days:
        days = Day.list()
        result.warnings.append("Δεν δηλώθηκαν ημέρες. Χρησιμοποιήθηκαν οι εργάσιμες ημέρες.")
    if not hours:
        hours = [str(p) for p in range(1, 8)]
        result.warnings.append("Δεν δηλώθηκαν ώρες. Χρησιμοποιήθηκαν επτά περίοδοι.")
    if len(hours) > 12:
        result.blocking_issues.append("Το πλέγμα υποστηρίζει έως 12 διδακτικές ώρες την ημέρα.")
    result.periods_per_day = len(hours)
    result.periods_by_name = {name: i for i, name in enumerate(hours, 1)}
    if hours != [str(i) for i in range(1, len(hours) + 1)]:
        result.warnings.append("Οι ονομασίες ωρών του FET αντιστοιχίστηκαν κατά σειρά σε διδακτικές περιόδους.")
    for i, name in enumerate(days):
        day = _DAY_NAMES.get(_day_key(name))
        if day is None and i < len(Day.list()):
            day = Day.list()[i]
            result.warnings.append(f"Η ημέρα «{name}» αντιστοιχίστηκε κατά θέση σε {day}.")
        if day not in Day.list() or day in result.days:
            result.blocking_issues.append(f"Μη υποστηριζόμενη ή διπλή ημέρα «{name}» στο εβδομαδιαίο πλέγμα.")
            continue
        result.days.append(day)
        result.days_by_name[name] = day


def _format(root: ET.Element) -> str:
    marker = _text(root, "Comments")
    if marker.startswith("Exported by School Schedule AI"):
        return "legacy"
    if marker.startswith("External personal trial; independently validated before acceptance."):
        return "native"
    # FET can save a new school comment. Only infer our format from both
    # of our independent conventions, never from version numbers alone.
    groups = root.findall("Students_List/Year/Group")
    if groups and all(_text(g, "Subgroup/Name") == _text(g, "Name") + ".atomic" for g in groups):
        if any(re.fullmatch(r".+#[0-9]+", _text(a, "Comments")) for a in root.findall("Activities_List/Activity")):
            return "native"
    return "external"


def _entity(result: FetImportResult, node: ET.Element, origin: str, index: dict[str, str],
            prefix: str) -> dict[str, Any] | None:
    name, comment = _text(node, "Name"), _text(node, "Comments")
    if not name or name in index:
        result.blocking_issues.append(f"Κενό ή διπλό όνομα στο {node.tag}: «{name}».")
        return None
    if origin == "native":
        code, display = name, comment or name
    elif origin == "legacy" and comment:
        code, display = comment, name
    else:
        # A third-party Comments field is free text, never a primary key.
        base = re.sub(r"[^\w-]+", "_", name).strip("_") or "ITEM"
        code, display = prefix + base, name
        counter = 2
        while code in index.values():
            code = f"{prefix}{base}_{counter}"
            counter += 1
    if code in index.values():
        result.blocking_issues.append(f"Διπλός κωδικός {node.tag}: {code}.")
        return None
    index[name] = code
    return {"id": code, "name": display}


def _sections(root: ET.Element, result: FetImportResult):
    """Select one disjoint level per branch. Never count both a group and its children."""
    used = {(n.text or "").strip() for activity in root.findall("Activities_List/Activity")
            if _text(activity, "Active", "true").lower() not in {"false", "0", "no"}
            for n in activity.findall("Students")}
    for year in root.findall("Students_List/Year"):
        groups = year.findall("Group")
        year_name = _text(year, "Name")
        if not groups or (year_name in used and not any(_text(n, "Name") in used
                                                        for g in groups for n in (g, *g.findall("Subgroup")))):
            if groups:
                result.native_only("Year")
            yield year, []
            continue
        for group in groups:
            aliases = []
            count = _number(result, group, "Number_of_Students", 0)
            if len(groups) == 1 and _number(result, year, "Number_of_Students", count) == count:
                aliases.append(year_name)
            children = group.findall("Subgroup")
            if not children:
                yield group, aliases
                continue
            if len(children) == 1 and _number(result, children[0], "Number_of_Students", count) == count:
                aliases.append(_text(children[0], "Name"))
                yield group, aliases
                continue
            result.native_only("Subgroup")
            group_name = _text(group, "Name")
            if not any(_text(child, "Name") in used for child in children):
                yield group, aliases
                continue
            # Mixed parent/child references cannot be represented by independent
            # sections. The absent parent key will also stop those activities.
            if group_name in used or used.intersection(aliases):
                result.blocking_issues.append(f"Η ομάδα «{group_name}» χρησιμοποιείται μαζί με υποομάδες της.")
                yield group, aliases
                continue
            total = sum(_number(result, child, "Number_of_Students", 0) for child in children)
            if count and total != count:
                result.blocking_issues.append(f"Οι υποομάδες της ομάδας «{group_name}» έχουν ασυνεπές πλήθος μαθητών.")
            result.warnings.append(f"Οι υποομάδες της ομάδας «{group_name}» εμφανίζονται ως ξεχωριστά τμήματα.")
            for child in children:
                yield child, []


def _read_school(root: ET.Element, result: FetImportResult, origin: str) -> None:
    for node in root.findall("Teachers_List/Teacher"):
        row = _entity(result, node, origin, result.teacher_ids_by_name, "TCHR_")
        if row:
            hours = _number(result, node, "Target_Number_of_Hours", 0)
            if hours > 40:
                result.blocking_issues.append(f"Ο στόχος του εκπαιδευτικού {row['name']} υπερβαίνει τις 40 ώρες.")
            result.teachers.append(dict(row, specialty="", max_weekly_hours=hours or 23))
    for node in root.findall("Subjects_List/Subject"):
        row = _entity(result, node, origin, result.subject_ids_by_name, "SUBJ_")
        if row:
            result.subjects.append(dict(row, is_lab=False))
    for node in root.findall("Rooms_List/Room"):
        row = _entity(result, node, origin, result.room_ids_by_name, "ROOM_")
        if row:
            capacity = _number(result, node, "Capacity", 0) if _text(node, "Capacity") else None
            result.rooms.append(dict(row, room_type="classroom", capacity=capacity))
            if _text(node, "Virtual").lower() == "true":
                result.native_only("Virtual")
    for node, aliases in _sections(root, result):
        row = _entity(result, node, origin, result.section_ids_by_name, "")
        if not row:
            continue
        count = _number(result, node, "Number_of_Students", 0)
        grade = re.match(r"^[Α-ΩA-Za-z0-9]", row["name"])
        result.sections.append(dict(row, grade=grade.group() if grade else "", count=count))
        for alias in aliases:
            if alias and result.section_ids_by_name.setdefault(alias, row["id"]) != row["id"]:
                result.blocking_issues.append(f"Αμφίσημη ομάδα μαθητών «{alias}».")
    if not result.teachers:
        raise ValueError("Το FET αρχείο δεν περιέχει εκπαιδευτικούς.")
    if not result.sections:
        raise ValueError("Το FET αρχείο δεν περιέχει τμήματα (Groups/Years).")


def _read_activities(root: ET.Element, result: FetImportResult, origin: str) -> set[str]:
    """Group free activities as weekly hours, preserving native requirement IDs."""
    grouped: dict[tuple, dict] = {}
    used_ids: set[str] = set()
    seen: set[str] = set()
    inactive: set[str] = set()
    for i, node in enumerate(root.findall("Activities_List/Activity"), 1):
        aid = _text(node, "Id")
        if not aid or aid in seen:
            result.blocking_issues.append(f"Κενός ή διπλός κωδικός δραστηριότητας στη θέση {i}: «{aid}».")
            continue
        seen.add(aid)
        if _text(node, "Active", "true").lower() in ("false", "0", "no"):
            inactive.add(aid)
            continue
        teachers = [(t.text or "").strip() for t in node.findall("Teacher")]
        students = [(s.text or "").strip() for s in node.findall("Students")]
        subject = _text(node, "Subject")
        duration = _number(result, node, "Duration", 1)
        issue = ""
        if not 1 <= len(teachers) <= 2 or len(set(teachers)) != len(teachers):
            issue = "χρειάζονται ένας ή δύο διαφορετικοί εκπαιδευτικοί"
        elif len(students) != 1:
            issue = "χρειάζεται ακριβώς ένα τμήμα μαθητών"
        elif students[0] not in result.section_ids_by_name:
            issue = f"άγνωστο τμήμα ή μη αυτοτελής υποομάδα «{students[0]}»"
        elif subject not in result.subject_ids_by_name:
            issue = f"άγνωστο μάθημα «{subject}»"
        elif any(t not in result.teacher_ids_by_name for t in teachers):
            issue = "άγνωστος εκπαιδευτικός"
        elif not 1 <= duration <= min(12, result.periods_per_day):
            issue = f"διάρκεια {duration} εκτός των ορίων της ημέρας"
        if issue:
            result.blocking_issues.append(f"Δραστηριότητα {aid}: {issue}.")
            continue
        if duration > 1:
            result.native_only("Duration")
        source_id = ""
        if origin == "native":
            match = re.fullmatch(r"(.+)#[0-9]+", _text(node, "Comments"))
            if match:
                source_id = match.group(1)
            else:
                result.warnings.append(f"Δραστηριότητα {aid} χωρίς τον αρχικό κωδικό ανάθεσης. Χρησιμοποιήθηκε νέα αντιστοίχιση.")
        key = (source_id, tuple(teachers), subject, students[0])
        if key not in grouped:
            rid = source_id or f"ASN_FET_{aid}"
            if rid in used_ids:
                result.blocking_issues.append(f"Ο κωδικός ανάθεσης {rid} αντιστοιχεί σε διαφορετικά μαθήματα, εκπαιδευτικούς ή τμήματα.")
                continue
            used_ids.add(rid)
            row = dict(id=rid, teacher_id=result.teacher_ids_by_name[teachers[0]],
                       subject_id=result.subject_ids_by_name[subject],
                       section_id=result.section_ids_by_name[students[0]], hours_per_week=0)
            if len(teachers) == 2:
                row.update(is_co_teaching=True, co_teacher_id=result.teacher_ids_by_name[teachers[1]])
            grouped[key] = row
            result.assignments.append(row)
        row = grouped[key]
        result.activity_map[aid] = dict(requirement_id=row["id"], lesson_index=row["hours_per_week"], duration=duration)
        row["hours_per_week"] += duration
    if inactive:
        result.warnings.append(f"Οι {len(inactive)} ανενεργές δραστηριότητες παραμένουν μόνο στο αρχικό XML.")
    if seen and not result.assignments:
        result.blocking_issues.append("Το αρχείο δεν έχει ενεργές δραστηριότητες που μπορούν να μεταφερθούν.")
    if not seen:
        result.warnings.append("Το αρχείο δεν περιέχει δραστηριότητες. Δεν θα δημιουργηθούν αναθέσεις.")
    return inactive


def _metadata_warnings(root: ET.Element, result: FetImportResult, origin: str) -> None:
    if origin == "native":
        result.warnings.append("Το αρχείο FET δεν περιέχει ειδικότητες, αρχικά όρια ωραρίου, τύπους αναθέσεων ή τύπους αιθουσών του σχολείου.")
    elif origin == "external":
        result.warnings.append("Στην εφαρμογή οι ομάδες γίνονται τμήματα και οι ενεργές δραστηριότητες με ίδια στοιχεία αθροίζονται σε εβδομαδιαίες ώρες.")
    extra = {
        "κτίρια": "Buildings_List/Building",
        "ετικέτες δραστηριοτήτων": "Activity_Tags_List/Activity_Tag",
        "ειδικότητες ανά μάθημα": "Teachers_List/Teacher/Qualified_Subjects/Qualified_Subject",
        "κατηγορίες μαθητών": "Students_List/Year/Category",
        "σειρά επίλυσης": "Timetable_Generation_Options_List/GroupActivitiesInInitialOrder",
    }
    names = [label for label, path in extra.items() if root.find(path) is not None]
    if origin == "external" and any((node.text or "").strip() for tag in ("Comments", "Long_Name", "Code")
                                    for node in root.iter(tag)):
        names.append("σχόλια, κωδικοί ή εκτενείς ονομασίες")
    if names:
        result.warnings.append("Παραμένουν στο αρχικό XML χωρίς ξεχωριστά πεδία στην εφαρμογή: " + ", ".join(names) + ".")


def parse_fet_file(path: str | Path) -> FetImportResult:
    resolved = Path(path).expanduser()
    if not resolved.is_file():
        raise ValueError(f"Δεν βρέθηκε αρχείο FET: {resolved}")
    try:
        root = ET.parse(resolved).getroot()
    except (ET.ParseError, LookupError, UnicodeError) as exc:
        raise ValueError(f"Μη έγκυρο FET XML: {exc}") from exc
    if root.tag.lower() != "fet":
        raise ValueError("Το αρχείο δεν είναι FET XML (λείπει το ριζικό στοιχείο <fet>).")
    result = FetImportResult(school_name=_text(root, "Institution_Name"))
    origin = _format(root)
    _read_frame(root, result)
    _read_school(root, result, origin)
    inactive = _read_activities(root, result, origin)
    _metadata_warnings(root, result, origin)
    import_fet_rules(root, result, inactive)
    if result.native_only_rules:
        descriptions = {
            "Duration": "διάρκεια πολλών περιόδων",
            "ConstraintStudentsSetMaxGapsPerDay": "μέγιστα ημερήσια κενά μαθητών",
            "ConstraintStudentsSetEarlyMaxBeginningsAtSecondHour": "όριο έναρξης μαθημάτων τη δεύτερη ώρα",
            "ConstraintActivityPreferredStartingTime": "δεσμευμένες ή προτιμώμενες ώρες έναρξης",
            "ConstraintActivityPreferredRoom": "δεσμευμένες ή προτιμώμενες αίθουσες",
            "ConstraintActivityPreferredRooms": "επιλογές αιθουσών ανά δραστηριότητα",
            "ConstraintTeacherMaxHoursDaily": "μέγιστες ημερήσιες ώρες εκπαιδευτικού",
            "ConstraintMinDaysBetweenActivities": "ελάχιστη απόσταση μεταξύ δραστηριοτήτων",
        }
        labels = [descriptions.get(tag, tag) for tag in result.native_only_rules]
        result.warnings.append("Στο αρχικό XML διατηρούνται για εφαρμογή από το FET οι εξής κανόνες — "
                               + ", ".join(labels) + ".")
    return result
