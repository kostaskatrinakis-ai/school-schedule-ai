"""Targeted, identity-preserving edits from the native record forms."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from pydantic import ValidationError

from src.domain.entities import Teacher, Subject, Section, Room
from src.domain.scheduling import TeachingRequirement
from src.data_models import EmergencyPlan
from src.domain.constraints import TeacherConstraint, SubjectConstraint, SectionConstraint, RoomConstraint, GlobalConstraint
from src.domain.duties import DutyPost

MODELS = {"teachers": Teacher, "subjects": Subject, "sections": Section, "rooms": Room,
          "teaching_requirements": TeachingRequirement, "duty_posts": DutyPost, "emergency_plans": EmergencyPlan}
FIELDS = {
    "emergency_plans": {"day", "absent_teacher_ids", "absent_section_ids", "solver_workers", "time_budget_seconds", "unavailable_room_ids", "modified_sections", "feedback_history", "diagnostics", "repaired_schedule", "replanning_metrics"},
    "teachers": {"name", "specialty", "max_weekly_hours", "is_special_education"},
    "subjects": {"name", "is_lab", "category", "default_hours", "required_room_id"},
    "sections": {"name", "grade", "count", "member_section_ids", "member_student_counts", "parallel_group_id", "group_subject_ids", "rotation", "responsible_teacher_id"},
    "rooms": {"name", "capacity", "is_lab", "room_type", "usage_mode", "assigned_section_id", "supported_subject_ids", "unavailable_slots", "availability_enabled"},
    "teaching_requirements": {"teacher_id", "subject_id", "section_id", "hours_per_week", "assignment_type", "is_co_teaching", "co_teacher_id", "room_id"},
    "constraints": {"scope", "constraint_type", "teacher_id", "subject_id", "section_id", "room_id", "day", "period", "periods", "weight", "is_hard", "max_period", "desired_gaps", "max_weekly_gaps", "max_hours", "min_hours", "target_hours", "min_days_apart", "min_consecutive_periods", "is_enabled", "min_days", "min_daily_periods", "teacher_ids", "use_school_leadership", "anchor_requirement_id", "adjacency_links", "sequence_requirement_ids", "subject_ids", "section_ids", "time_slots", "max_count", "max_days"},
    "duty_posts": {"name", "required_teachers", "split_enabled", "split_after_period"},
}
CONSTRAINTS = {"teacher": TeacherConstraint, "subject": SubjectConstraint, "section": SectionConstraint,
               "room": RoomConstraint, "global": GlobalConstraint}


def _comparable(value):
    # Swift omits optional nil fields and displays a blank specialty for legacy null.
    return "" if value is None else value


def _matches_snapshot(actual, expected):
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        if "slot" in expected and "day" in actual and "period" in actual:
            actual = {**actual, "slot": {"day": actual["day"], "period": actual["period"]}}
        return all(_matches_snapshot(actual.get(key, False) if key == "is_special_education" else actual.get(key), value) for key, value in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(_matches_snapshot(a, e) for a, e in zip(actual, expected))
    return _comparable(actual) == _comparable(expected)


def _check_references(school, kind, row):
    indexes = {key: {item["id"] for item in school.get(key, [])} for key in ("teachers", "subjects", "sections", "rooms")}
    for field, key in (("teacher_id", "teachers"), ("co_teacher_id", "teachers"), ("subject_id", "subjects"),
                       ("section_id", "sections"), ("assigned_section_id", "sections"), ("room_id", "rooms"), ("required_room_id", "rooms"), ("responsible_teacher_id", "teachers")):
        if row.get(field) and row[field] not in indexes[key]:
            raise ValueError(f"Η συνδεδεμένη εγγραφή {row[field]} δεν υπάρχει πλέον. Επίλεξε ξανά τα στοιχεία της φόρμας.")
    for field, key in (("member_section_ids", "sections"), ("group_subject_ids", "subjects"), ("supported_subject_ids", "subjects"), ("absent_teacher_ids", "teachers"), ("absent_section_ids", "sections"), ("unavailable_room_ids", "rooms"), ("modified_sections", "sections"), ("teacher_ids", "teachers"), ("subject_ids", "subjects"), ("section_ids", "sections")):
        if any(value not in indexes[key] for value in row.get(field, []) or []):
            raise ValueError("Ένα συνδεδεμένο τμήμα ή μάθημα δεν υπάρχει πλέον.")
    if kind == "sections" and row.get("is_teaching_group"):
        members = row.get("member_section_ids") or []
        if not members or row["id"] in members:
            raise ValueError("Η ομάδα πρέπει να περιλαμβάνει τουλάχιστον ένα βασικό τμήμα.")
        bases = {item["id"]: item for item in school.get("sections", []) if not item.get("is_teaching_group")}
        if any(member not in bases for member in members):
            raise ValueError("Επίλεξε βασικά τμήματα ως μέλη της ομάδας.")
        counts = row.get("member_student_counts") or {}
        if counts and (set(counts) != set(members) or sum(counts.values()) != row.get("count")):
            raise ValueError("Οι μαθητές ανά βασικό τμήμα πρέπει να συμφωνούν με το σύνολο της ομάδας.")
        if any(count < 0 or count > bases[member].get("count", 0) for member, count in counts.items()):
            raise ValueError("Οι μαθητές της ομάδας υπερβαίνουν τους μαθητές του βασικού τμήματος.")
    frame = school.get("schedule_frame", {})
    if kind == "constraints":
        from src.services.teacher_daily_hours_target import target_hours_error
        target_error = target_hours_error(row, school)
        if target_error:
            raise ValueError(target_error)
        from src.services.consecutive_constraint import consecutive_error
        block_error = consecutive_error(row, school)
        if block_error:
            raise ValueError(block_error)
        if row.get("day") and row["day"] not in frame.get("days", []):
            raise ValueError("Η ημέρα δεν περιλαμβάνεται στις ημέρες λειτουργίας του σχολείου.")
        periods = row.get("periods") or ([row["period"]] if row.get("period") else [])
        if any(p < 1 or p > frame.get("periods_per_day", 7) for p in periods):
            raise ValueError("Οι ώρες πρέπει να βρίσκονται μέσα στο ημερήσιο ωράριο του σχολείου.")


def edited_school(school, payload):
    kind = payload.get("kind")
    if kind not in FIELDS:
        raise ValueError("Μη υποστηριζόμενη κατηγορία εγγραφής.")
    original, changes = payload.get("original"), payload.get("changes")
    if not isinstance(original, dict) or not isinstance(changes, dict) or not original:
        raise ValueError("Λείπουν τα αρχικά στοιχεία της εγγραφής.")
    if set(changes) - FIELDS[kind]:
        raise ValueError("Η αλλαγή περιλαμβάνει μη επεξεργάσιμα πεδία.")
    record_id = original.get("id")
    rows = school.get(kind, [])
    matches = [i for i, row in enumerate(rows) if row.get("id") == record_id] if record_id else [
        i for i, row in enumerate(rows) if all(_comparable(row.get(k)) == _comparable(v) for k, v in original.items())]
    if len(matches) != 1:
        raise ValueError("Η εγγραφή δεν υπάρχει πλέον ή δεν αναγνωρίζεται με βεβαιότητα. Επίλεξέ την ξανά.")
    index = matches[0]
    current = rows[index]
    schema = CONSTRAINTS.get(current.get("scope")) if kind == "constraints" else MODELS[kind]
    if schema is None:
        raise ValueError("Ο περιορισμός δεν έχει έγκυρη κατηγορία.")
    comparable_current = {**current, **schema.model_validate(current).model_dump(mode="json")}
    if not _matches_snapshot(comparable_current, original) or any(key not in original and current.get(key) is not None for key in changes):
        raise ValueError("Η εγγραφή άλλαξε μετά την επιλογή σου. Πάτησε Ακύρωση και επίλεξέ την ξανά για να φορτωθούν τα νέα στοιχεία.")
    merged = {**current, **changes}
    if "name" in merged:
        merged["name"] = str(merged["name"]).strip()
        if not merged["name"]:
            raise ValueError("Συμπλήρωσε όνομα.")
    schema = CONSTRAINTS.get(merged.get("scope")) if kind == "constraints" else MODELS[kind]
    if schema is None:
        raise ValueError("Ο περιορισμός δεν έχει έγκυρη κατηγορία.")
    parsed = schema.model_validate(merged)
    if kind == "emergency_plans":
        from src.data_models import SchoolScheduleInput
        from src.services.emergency_workflow import checked_plan
        parsed = checked_plan(SchoolScheduleInput.model_validate(school), parsed)
    if kind == "constraints" and {"scope", "constraint_type"} & changes.keys():
        from src.domain.constraints import is_supported_constraint
        if not is_supported_constraint(parsed):
            raise ValueError("Ο τύπος περιορισμού δεν υποστηρίζεται για αυτή την κατηγορία. Επίλεξε άλλο τύπο.")
    validated = parsed.model_dump(mode="json")
    merged.update(validated)
    if current.get("id"):
        merged["id"] = current["id"]
    _check_references(school, kind, merged)
    result = copy.deepcopy(school)
    result[kind][index] = merged
    if school.get("school_type") == "gel":
        if kind == "sections" and current.get("id", "").startswith("GEL_") and current.get("is_teaching_group"):
            if any(merged.get(key) != current.get(key) for key in changes if key != "responsible_teacher_id"):
                raise ValueError("Για αλλαγές σε ομάδα ΓΕΛ χρησιμοποίησε τη Διαχείριση ομάδων.")
        if kind == "teaching_requirements" or (kind == "teachers" and {"specialty", "is_special_education"} & changes.keys()):
            from src.data_models import SchoolScheduleInput
            from src.services.gel_validation import assignment_errors
            scope = "requirement_id" if kind == "teaching_requirements" else "teacher_id"
            errors = assignment_errors(SchoolScheduleInput.model_validate(result), **{scope: merged["id"]})
            if errors:
                raise ValueError("\n".join(errors))
    if kind == "sections" and "rotation" in changes:
        # The spacing preference belongs to the paired rotation, so save it on
        # both groups atomically. Subject/hour changes need the split form.
        before = current.get("rotation") or {}
        after = merged.get("rotation") or {}
        if any(before.get(key) != after.get(key) for key in ("subject_hours", "primary_subject_id")):
            raise ValueError("Τα μαθήματα και οι ώρες εναλλαγής αλλάζουν από τη φόρμα χωρισμού τμήματος.")
        for peer in result["sections"]:
            if peer["id"] != merged["id"] and peer.get("parallel_group_id") == current.get("parallel_group_id"):
                if peer.get("rotation") != current.get("rotation"):
                    raise ValueError("Οι δύο ομάδες έχουν διαφορετικές ρυθμίσεις. Έλεγξε πρώτα τον χωρισμό.")
                peer["rotation"] = copy.deepcopy(merged.get("rotation"))
    if kind == "teaching_requirements":
        schedules = [result.get("base_schedule", {})] + [plan.get("repaired_schedule", {}) for plan in result.get("emergency_plans", [])]
        for schedule in schedules:
            for assignment in schedule.get("scheduled_assignments", []):
                if assignment.get("requirement_id") != merged["id"]:
                    continue
                for entry in assignment.get("entries", []):
                    for field in ("teacher_id", "subject_id", "section_id", "co_teacher_id", "room_id"):
                        if field in changes or (field == "co_teacher_id" and "is_co_teaching" in changes):
                            entry[field] = merged.get(field)
    if kind == "duty_posts":
        _update_duty_positions(result, current, merged)
    if kind == "sections":
        from src.data_models import SchoolScheduleInput
        from src.services.pupil_membership import explicit_membership_errors
        errors = explicit_membership_errors(SchoolScheduleInput.model_validate(result))
        if errors: raise ValueError('\n'.join(errors))
    if (kind == 'subjects' and 'required_room_id' in changes) or (kind == 'constraints' and merged.get('constraint_type') in ['teacher_max_period','teacher_start_period','staff_no_overlap','school_early_finish','lesson_adjacency','section_subject_sequence','subject_set_daily_limit','teacher_time_region_days']):
        from src.data_models import SchoolScheduleInput
        from src.services.editable_schedule_rules import rule_input_errors
        issues=rule_input_errors(SchoolScheduleInput.model_validate(result))
        if issues:raise ValueError(issues[0]['message'])
    return result


def _update_duty_positions(school, original, updated):
    assignments = school.get("duty_assignments", [])
    remaining = [row for row in assignments if row.get("post_id") != updated["id"]]
    affected = [copy.deepcopy(row) for row in assignments if row.get("post_id") == updated["id"] and row.get("slot_index", 0) < updated["required_teachers"]]
    if original.get("split_enabled", False) != updated["split_enabled"]:
        if updated["split_enabled"]:
            affected = [{**row, "segment": segment} for row in affected for segment in ("first", "second")]
        else:
            grouped = {}
            for row in affected:
                key = (row["day"], row.get("slot_index", 0))
                previous = grouped.get(key)
                if previous and previous.get("teacher_id") and row.get("teacher_id") and previous["teacher_id"] != row["teacher_id"]:
                    raise ValueError("Οι δύο βάρδιες έχουν διαφορετικούς καθηγητές. Όρισε πρώτα τον ίδιο καθηγητή για όλη την ημέρα.")
                if not previous or row.get("teacher_id"):
                    grouped[key] = {**row, "segment": "full"}
            affected = list(grouped.values())
    school["duty_assignments"] = remaining + affected


def edit_record(payload, data_path=None):
    if isinstance(payload, str):
        payload = json.loads(payload)
    if data_path is None:
        from src.state_manager import DATA_FILE
        data_path = DATA_FILE
    path = Path(data_path)
    try:
        from src.services.school_data_store import SchoolDataStore
        store = SchoolDataStore(path)
        school, loaded_revision = store.read()
        candidate = edited_school(school, payload)
        store.write(candidate, loaded_revision)
    except ValidationError as exc:
        labels = {"count": "Μαθητές", "capacity": "Χωρητικότητα", "hours_per_week": "Ώρες ανάθεσης", "max_weekly_hours": "Εβδομαδιαίο ωράριο", "co_teacher_id": "Συνδιδάσκων", "weight": "Βάρος περιορισμού", "period": "Ώρα", "required_teachers": "Καθηγητές ανά βάρδια", "split_after_period": "Ώρα αλλαγής βάρδιας"}
        fields = [labels.get(str(error["loc"][0]), "Στοιχεία φόρμας") if error["loc"] else "Στοιχεία φόρμας" for error in exc.errors()]
        return {"status": "error", "saved": False, "errors": ["Έλεγξε τα πεδία: " + ", ".join(dict.fromkeys(fields)) + ". Απαιτούνται έγκυρες τιμές και πλήρεις συνδέσεις."]}
    except Exception as exc:
        return {"status": "error", "saved": False, "errors": [str(exc)]}
    return {"status": "ok", "saved": True, "applied": ["Οι αλλαγές αποθηκεύτηκαν."]}
