"""Εισαγωγή σχολικών δεδομένων από αρχείο FET (.fet XML).

Διαβάζει το δημόσιο XML format του δωρεάν FET timetabling (teachers,
subjects, years/groups, rooms, activities, teacher not-available
constraints) και το μετατρέπει στα μοντέλα του app. Μόνο δικός μας
κώδικας — καμία χρήση AGPL κώδικα του FET, μόνο το file format.

Σημειώσεις αντιστοίχισης:
- Ομάδες μαθητών: κάθε Group γίνεται τμήμα· αν ένα Year δεν έχει Groups,
  το ίδιο το Year γίνεται τμήμα.
- Activities: ομαδοποιούνται ανά (καθηγητές, μάθημα, τμήμα) και οι
  διάρκειες αθροίζονται σε ώρες/εβδομάδα. Δεύτερος Teacher → συνδιδασκαλία.
- Ώρες: αντιστοιχίζονται με τη σειρά τους στο Hours_List (1η, 2η, ...),
  ανεξάρτητα από το όνομά τους.
- Ημέρες: ελληνικά/αγγλικά ονόματα αναγνωρίζονται· άγνωστα ονόματα
  αντιστοιχίζονται κατά θέση σε Δευτέρα-Παρασκευή.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
from xml.etree import ElementTree as ET

_DAY_NAME_MAP = {
    "δευτερα": "Monday",
    "τριτη": "Tuesday",
    "τεταρτη": "Wednesday",
    "πεμπτη": "Thursday",
    "παρασκευη": "Friday",
    "σαββατο": "Saturday",
    "κυριακη": "Sunday",
    "monday": "Monday",
    "tuesday": "Tuesday",
    "wednesday": "Wednesday",
    "thursday": "Thursday",
    "friday": "Friday",
    "saturday": "Saturday",
    "sunday": "Sunday",
}

_POSITIONAL_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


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


def _normalize_lookup(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    no_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_marks).strip().lower()


def _make_id(prefix: str, name: str, taken: set[str], comment_hint: str = "") -> str:
    hint = str(comment_hint or "").strip()
    if hint and re.fullmatch(r"[0-9A-Za-zΑ-Ωα-ωΆ-Ώά-ώ_\-]+", hint) and hint not in taken:
        taken.add(hint)
        return hint
    base = re.sub(r"[^\wͰ-Ͽ]+", "_", str(name or "").strip(), flags=re.UNICODE).strip("_")
    base = base or "ITEM"
    candidate = f"{prefix}{base}"
    counter = 2
    while candidate in taken:
        candidate = f"{prefix}{base}_{counter}"
        counter += 1
    taken.add(candidate)
    return candidate


def _node_text(node: Optional[ET.Element], tag: str, default: str = "") -> str:
    if node is None:
        return default
    return str(node.findtext(tag) or default).strip()


def _map_day_name(raw_name: str, position: int) -> str:
    mapped = _DAY_NAME_MAP.get(_normalize_lookup(raw_name))
    if mapped:
        return mapped
    if 0 <= position < len(_POSITIONAL_DAYS):
        return _POSITIONAL_DAYS[position]
    return _POSITIONAL_DAYS[0]


def parse_fet_file(path: str | Path) -> FetImportResult:
    resolved = Path(path).expanduser()
    if not resolved.is_file():
        raise ValueError(f"Δεν βρέθηκε αρχείο FET: {resolved}")
    try:
        tree = ET.parse(str(resolved))
    except ET.ParseError as exc:
        raise ValueError(f"Μη έγκυρο FET XML: {exc}") from exc
    root = tree.getroot()
    if root.tag.lower() != "fet":
        raise ValueError("Το αρχείο δεν είναι FET XML (λείπει το ριζικό στοιχείο <fet>).")

    result = FetImportResult()
    result.school_name = str(root.findtext("Institution_Name") or "").strip()

    # Days / Hours
    day_nodes = root.findall("Days_List/Day")
    raw_day_names: list[str] = []
    for position, day_node in enumerate(day_nodes):
        raw_name = _node_text(day_node, "Name", f"Day{position + 1}")
        raw_day_names.append(raw_name)
        result.days.append(_map_day_name(raw_name, position))
    if not result.days:
        result.days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
        result.warnings.append("Το FET αρχείο δεν είχε ημέρες· χρησιμοποιήθηκε Δευτέρα-Παρασκευή.")

    hour_nodes = root.findall("Hours_List/Hour")
    hour_names = [_node_text(hour_node, "Name", str(index + 1)) for index, hour_node in enumerate(hour_nodes)]
    result.periods_per_day = max(1, len(hour_names) or 7)
    hour_index_by_name = {_normalize_lookup(name): index + 1 for index, name in enumerate(hour_names)}
    day_value_by_raw = {
        _normalize_lookup(raw_name): result.days[index]
        for index, raw_name in enumerate(raw_day_names)
    }

    # Teachers
    teacher_ids: set[str] = set()
    teacher_id_by_name: dict[str, str] = {}
    for teacher_node in root.findall("Teachers_List/Teacher"):
        name = _node_text(teacher_node, "Name")
        if not name:
            continue
        teacher_id = _make_id("TCHR_", name, teacher_ids, _node_text(teacher_node, "Comments"))
        teacher_id_by_name[_normalize_lookup(name)] = teacher_id
        target_hours = _node_text(teacher_node, "Target_Number_of_Hours", "0")
        try:
            max_hours = int(float(target_hours))
        except ValueError:
            max_hours = 0
        result.teachers.append(
            {
                "id": teacher_id,
                "name": name,
                "specialty": "",
                "max_weekly_hours": max_hours if max_hours > 0 else 23,
            }
        )

    # Subjects
    subject_ids: set[str] = set()
    subject_id_by_name: dict[str, str] = {}
    for subject_node in root.findall("Subjects_List/Subject"):
        name = _node_text(subject_node, "Name")
        if not name:
            continue
        subject_id = _make_id("SUBJ_", name, subject_ids, _node_text(subject_node, "Comments"))
        subject_id_by_name[_normalize_lookup(name)] = subject_id
        result.subjects.append({"id": subject_id, "name": name, "is_lab": False})

    # Students: Groups ως τμήματα (ή Years χωρίς Groups)
    section_ids: set[str] = set()
    section_id_by_name: dict[str, str] = {}

    def _register_section(name: str, count_text: str, comment: str) -> None:
        if not name or _normalize_lookup(name) in section_id_by_name:
            return
        section_id = _make_id("", name, section_ids, comment)
        section_id_by_name[_normalize_lookup(name)] = section_id
        try:
            student_count = int(float(count_text)) if count_text else 0
        except ValueError:
            student_count = 0
        grade_match = re.match(r"^([Α-ΩA-Z])", name.strip())
        result.sections.append(
            {
                "id": section_id,
                "name": name,
                "grade": grade_match.group(1) if grade_match else "",
                "student_count": max(student_count, 0),
            }
        )

    for year_node in root.findall("Students_List/Year"):
        group_nodes = year_node.findall("Group")
        if group_nodes:
            for group_node in group_nodes:
                _register_section(
                    _node_text(group_node, "Name"),
                    _node_text(group_node, "Number_of_Students", "0"),
                    _node_text(group_node, "Comments"),
                )
        else:
            _register_section(
                _node_text(year_node, "Name"),
                _node_text(year_node, "Number_of_Students", "0"),
                _node_text(year_node, "Comments"),
            )

    # Rooms
    room_ids: set[str] = set()
    for room_node in root.findall("Rooms_List/Room"):
        name = _node_text(room_node, "Name")
        if not name:
            continue
        room_id = _make_id("ROOM_", name, room_ids, _node_text(room_node, "Comments"))
        capacity_text = _node_text(room_node, "Capacity", "30")
        try:
            capacity = int(float(capacity_text))
        except ValueError:
            capacity = 30
        result.rooms.append(
            {
                "id": room_id,
                "name": name,
                "room_type": "classroom",
                "capacity": max(capacity, 1),
            }
        )

    # Activities → αναθέσεις: άθροισμα διαρκειών ανά (καθηγητές, μάθημα, τμήμα)
    hours_by_key: dict[tuple[tuple[str, ...], str, str], int] = defaultdict(int)
    skipped_students: set[str] = set()
    for activity_node in root.findall("Activities_List/Activity"):
        if _node_text(activity_node, "Active", "true").lower() == "false":
            continue
        teacher_names = [str(node.text or "").strip() for node in activity_node.findall("Teacher")]
        teacher_names = [name for name in teacher_names if name]
        subject_name = _node_text(activity_node, "Subject")
        student_names = [str(node.text or "").strip() for node in activity_node.findall("Students")]
        student_names = [name for name in student_names if name]
        duration_text = _node_text(activity_node, "Duration", "1")
        try:
            duration = max(1, int(float(duration_text)))
        except ValueError:
            duration = 1
        if not teacher_names or not subject_name or not student_names:
            continue
        for student_name in student_names:
            if _normalize_lookup(student_name) not in section_id_by_name:
                skipped_students.add(student_name)
                continue
            key = (tuple(teacher_names[:2]), subject_name, student_name)
            hours_by_key[key] += duration

    for (teacher_tuple, subject_name, student_name), hours in sorted(hours_by_key.items()):
        teacher_id = teacher_id_by_name.get(_normalize_lookup(teacher_tuple[0]))
        subject_id = subject_id_by_name.get(_normalize_lookup(subject_name))
        section_id = section_id_by_name.get(_normalize_lookup(student_name))
        if not teacher_id or not subject_id or not section_id:
            result.warnings.append(
                f"Παραλείφθηκε δραστηριότητα: {teacher_tuple[0]} / {subject_name} / {student_name} (άγνωστη αναφορά)."
            )
            continue
        row: dict[str, Any] = {
            "teacher_id": teacher_id,
            "subject_id": subject_id,
            "section_id": section_id,
            "hours_per_week": int(hours),
        }
        if len(teacher_tuple) > 1:
            co_teacher_id = teacher_id_by_name.get(_normalize_lookup(teacher_tuple[1]))
            if co_teacher_id and co_teacher_id != teacher_id:
                row["is_co_teaching"] = True
                row["co_teacher_id"] = co_teacher_id
        result.assignments.append(row)

    for student_name in sorted(skipped_students):
        result.warnings.append(
            f"Δραστηριότητες για '{student_name}' παραλείφθηκαν: δεν αντιστοιχεί σε τμήμα (πιθανόν ολόκληρο Year)."
        )

    # ConstraintTeacherNotAvailableTimes → unavailable constraints
    for constraint_node in root.findall("Time_Constraints_List/ConstraintTeacherNotAvailableTimes"):
        if _node_text(constraint_node, "Active", "true").lower() == "false":
            continue
        teacher_name = _node_text(constraint_node, "Teacher")
        teacher_id = teacher_id_by_name.get(_normalize_lookup(teacher_name))
        if not teacher_id:
            result.warnings.append(f"Παραλείφθηκε περιορισμός μη-διαθεσιμότητας για άγνωστο εκπαιδευτικό '{teacher_name}'.")
            continue
        periods_by_day: dict[str, list[int]] = defaultdict(list)
        for slot_node in constraint_node.findall("Not_Available_Time"):
            raw_day = _node_text(slot_node, "Day")
            day_value = day_value_by_raw.get(_normalize_lookup(raw_day)) or _DAY_NAME_MAP.get(_normalize_lookup(raw_day))
            raw_hour = _node_text(slot_node, "Hour")
            period = hour_index_by_name.get(_normalize_lookup(raw_hour))
            if period is None:
                try:
                    candidate = int(float(raw_hour))
                    period = candidate if 1 <= candidate <= result.periods_per_day else None
                except ValueError:
                    period = None
            if day_value and period:
                periods_by_day[day_value].append(period)
        is_hard = True
        weight_text = _node_text(constraint_node, "Weight_Percentage", "100")
        try:
            is_hard = float(weight_text) >= 100.0
        except ValueError:
            pass
        for day_value, periods in sorted(periods_by_day.items()):
            result.constraints.append(
                {
                    "scope": "teacher",
                    "constraint_type": "unavailable",
                    "teacher_id": teacher_id,
                    "day": day_value,
                    "periods": sorted(set(periods)),
                    "is_hard": is_hard,
                    "weight": 100 if is_hard else 50,
                }
            )

    if not result.teachers:
        raise ValueError("Το FET αρχείο δεν περιέχει εκπαιδευτικούς.")
    if not result.sections:
        raise ValueError("Το FET αρχείο δεν περιέχει τμήματα (Groups/Years).")
    return result
