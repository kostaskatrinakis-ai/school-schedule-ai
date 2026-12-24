"""Immutable original-day occurrences, actual participants and separate change ledger."""
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json

from src.domain.scheduling import ScheduledAssignment, WeeklySchedule
from src.services.display_names import name
from src.teaching_group_logic import build_sections_by_id, parallel_group_key_for_requirement
from src.services.emergency_attendance import present_day_data, present_base_ids


def source_digest(data):
    keys = ["base_schedule", "schedule_frame", "teachers", "subjects", "sections", "rooms",
            "teaching_requirements", "constraints", "solver_rules", "director_teacher_id", "deputy_teacher_id"]
    raw = data.model_dump(mode="json")
    keys += [key for key in ("external_schools", "external_teaching", "teacher_workload_targets", "teacher_travel") if raw.get(key)]
    # Adding optional membership support must not invalidate previously saved
    # emergency plans for schools that have not entered any memberships yet.
    if not any(s.get('member_student_numbers') for s in raw.get('sections', [])):
        for section in raw.get('sections', []):
            section.pop('member_student_numbers', None)
    return hashlib.sha256(json.dumps({k: raw.get(k) for k in keys}, sort_keys=True,
        ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def schedule_of(entries):
    by_requirement = defaultdict(list)
    for entry in entries:
        by_requirement[entry.assignment_id].append(entry)
    return WeeklySchedule(scheduled_assignments=[ScheduledAssignment(requirement_id=rid, entries=rows)
        for rid, rows in sorted(by_requirement.items())])


def weekly_overlay(data, day, entries):
    return schedule_of([e for e in data.base_schedule.entries() if e.slot.day.value != day] + list(entries))


def participants(entry):
    return {v for v in [entry.teacher_id, entry.co_teacher_id] if v}


def lesson_name(data, entry):
    return " · ".join(name(data, collection, identity) for collection, identity in (
        ("sections", entry.section_id), ("subjects", entry.subject_id), ("teachers", entry.teacher_id)
    ) if identity)


@dataclass
class EmergencyOccurrences:
    day: str
    originals: list
    surviving: list
    fixed: list
    bundles: list[list[int]]
    changes: list[dict]
    absent_section_ids: frozenset = frozenset()
    absent_teacher_periods: dict | None = None
    allow_day_extension: bool = False


def snapshot_occurrences(data, day, absent, closed, absent_section_ids=(), absent_teacher_periods=None, allow_day_extension=False):
    from src.services.emergency_absence import normalize_period_absences
    partial = normalize_period_absences(data, absent_teacher_periods, absent)
    if day not in [d.value for d in data.schedule_frame.days]:
        raise ValueError("Η επιλεγμένη ημέρα δεν ανήκει στο σχολικό ωράριο.")
    if not data.base_schedule.entries():
        raise ValueError("Χρειάζεται αποθηκευμένο κανονικό πρόγραμμα πριν από το έκτακτο.")
    reqs = {r.id: r for r in data.teaching_requirements}
    sections = build_sections_by_id(data.sections)
    day_sections = build_sections_by_id(present_day_data(data, absent_section_ids).sections)
    originals = [e.model_copy(deep=True) for e in data.base_schedule.entries() if e.slot.day.value == day]
    fixed = [e.model_copy(deep=True) for e in data.base_schedule.entries() if e.slot.day.value != day]
    surviving, changes = [], []
    bundles = defaultdict(list)
    for index, original in enumerate(originals):
        req = reqs.get(original.assignment_id)
        if req is None:
            raise ValueError("Το αποθηκευμένο μάθημα δεν αντιστοιχεί σε υπάρχουσα ανάθεση: " + lesson_name(data, original))
        if (original.teacher_id, original.subject_id, original.section_id) != (req.teacher_id, req.subject_id, req.section_id):
            raise ValueError("Το κανονικό πρόγραμμα έχει ώρα που διαφέρει από την καταχωρημένη ανάθεση: " + lesson_name(data, original))
        if not participants(original) <= {t.id for t in data.teachers}:
            raise ValueError("Το κανονικό πρόγραμμα περιέχει εκπαιδευτικό που δεν υπάρχει πλέον.")
        entry = original.model_copy(deep=True)
        change = {"occurrence_id": f"{day}:{index}", "assignment_id": entry.assignment_id,
            "label": lesson_name(data, entry), "original_period": entry.slot.period,
            "section_id": entry.section_id, "teacher_id": entry.teacher_id,
            "original_co_teacher_id": entry.co_teacher_id, "room_id": entry.room_id}
        original_section = sections[entry.section_id]
        present_section = day_sections[entry.section_id]
        removed_bases = set(original_section.member_section_ids if original_section.is_teaching_group else [original_section.id]) & set(absent_section_ids)
        if removed_bases:
            change['absent_section_ids'] = sorted(removed_bases)
            change['present_student_count'] = present_section.count
            change['present_member_student_counts'] = {k: v for k, v in present_section.member_student_counts.items() if v > 0}
            change['all_pupils_absent'] = not present_base_ids(present_section, absent_section_ids) or present_section.count == 0
            if change['all_pupils_absent']:
                names = ', '.join(sections[k].name for k in sorted(removed_bases))
                change.update(kind='cancelled', reason='Απουσία τμήματος: ' + names, new_period=None)
                changes.append(change)
                continue
        can_replace = bool(entry.co_teacher_id and entry.co_teacher_id not in absent)
        if (entry.teacher_id in absent and not can_replace) or entry.room_id in closed:
            change.update(kind="cancelled", reason="Απουσία κύριου εκπαιδευτικού" if entry.teacher_id in absent else "Κλειστή αίθουσα", new_period=None)
            changes.append(change)
            continue
        if entry.teacher_id in absent:
            replacement = entry.co_teacher_id
            entry.teacher_id = replacement
            entry.co_teacher_id = None
            name = next(t.name for t in data.teachers if t.id == replacement)
            change.update(kind="primary_replaced", replacement_teacher_id=replacement,
                reason=f"Αναπλήρωση από τον συνδιδάσκοντα {name} λόγω απουσίας κύριου εκπαιδευτικού")
        elif entry.co_teacher_id in absent:
            entry.co_teacher_id = None
            change.update(kind="support_lost", reason="Απουσία εκπαιδευτικού συνδιδασκαλίας ΕΑΕ")
        else:
            change.update(kind="unchanged", reason="")
        if removed_bases:
            names = ', '.join(sections[k].name for k in sorted(removed_bases))
            if change['kind'] == 'unchanged':
                change['kind'] = 'attendance_changed'
            change['reason'] = (change['reason'] + '. ' if change['reason'] else '') + f'Αφαιρέθηκε μόνο η συμμετοχή του {names}. Διατηρήθηκε το μάθημα για {present_section.count} παρόντες μαθητές.'
        change["new_period"] = entry.slot.period
        changes.append(change)
        parallel = parallel_group_key_for_requirement(req, sections)
        key = (parallel or f"single:{index}", entry.slot.period)
        bundles[key].append(len(surviving))
        surviving.append(entry)
    return EmergencyOccurrences(day, originals, surviving, fixed, list(bundles.values()), changes, frozenset(absent_section_ids), partial, allow_day_extension)


def change_ledger(snapshot, entries):
    result = [dict(row) for row in snapshot.changes]
    surviving_changes = [row for row in result if row["kind"] != "cancelled"]
    for change, entry in zip(surviving_changes, entries, strict=True):
        change["new_period"] = entry.slot.period
        if entry.teacher_id != change["teacher_id"]:
            change.update(kind="primary_replaced", replacement_teacher_id=entry.teacher_id)
            if not change["reason"]:
                change["reason"] = "Αναπλήρωση από τον συνδιδάσκοντα λόγω δηλωμένης ωριαίας απουσίας του κύριου εκπαιδευτικού"
        elif change.get("original_co_teacher_id") and not entry.co_teacher_id:
            change["kind"] = "support_lost"
            if not change["reason"]:
                change["reason"] = "Απουσία συνδιδάσκοντα τη συγκεκριμένη ώρα· το μάθημα γίνεται με τον κύριο εκπαιδευτικό"
        if change["kind"] == "unchanged" and entry.slot.period != change["original_period"]:
            change["kind"] = "moved"
    return result
