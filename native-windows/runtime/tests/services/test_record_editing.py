from contextlib import closing
import copy
import json
import sqlite3

import pytest

from src.services.record_editing import edited_school, edit_record


@pytest.fixture
def school():
    return {
        "school_name": "Δοκιμή", "school_type": "gymnasium",
        "schedule_frame": {"days": ["Monday", "Tuesday"], "periods_per_day": 7},
        "teachers": [{"id": "T1", "name": "Μαρία", "specialty": "ΠΕ02", "max_weekly_hours": 23},
                     {"id": "T2", "name": "Ελένη", "specialty": "ΠΕ02", "max_weekly_hours": 20}],
        "subjects": [{"id": "S1", "name": "Γλώσσα", "is_lab": False}],
        "sections": [{"id": "A1", "name": "Α1", "grade": "1", "count": 25}],
        "rooms": [{"id": "R1", "name": "Αίθουσα 1", "capacity": 25, "usage_mode": "section_home", "assigned_section_id": "A1", "unavailable_slots": [{"day": "Monday", "period": 1}]}],
        "teaching_requirements": [{"id": "REQ1", "teacher_id": "T1", "subject_id": "S1", "section_id": "A1", "hours_per_week": 2}],
        "constraints": [{"id": "C1", "scope": "teacher", "teacher_id": "T1", "constraint_type": "unavailable", "day": "Monday", "periods": [1, 2], "weight": 100, "is_hard": True}],
        "duty_posts": [{"id": "D1", "name": "Αυλή", "required_teachers": 1, "split_enabled": False, "split_after_period": 3}],
        "duty_assignments": [{"post_id": "D1", "day": "Monday", "slot_index": 0, "segment": "full", "teacher_id": "T1"}],
        "base_schedule": {"scheduled_assignments": [{"assignment_id": "REQ1", "requirement_id": "REQ1", "entries": [{"assignment_id": "REQ1", "teacher_id": "T1", "subject_id": "S1", "section_id": "A1", "slot": {"day": "Tuesday", "period": 1}, "day": "Tuesday", "period": 1, "room_id": "R1"}]}]},
        "custom_metadata": {"keep": True},
    }


def payload(school, kind, changes):
    return {"kind": kind, "original": copy.deepcopy(school[kind][0]), "changes": changes}


@pytest.mark.parametrize("kind,changes", [
    ("teachers", {"name": "Μαρία Παραδείγματος", "specialty": "ΠΕ02", "max_weekly_hours": 21}),
    ("subjects", {"name": "Νεοελληνική Γλώσσα", "is_lab": True}),
    ("sections", {"name": "Α1 Γενικής Παιδείας", "count": 24}),
    ("rooms", {"name": "Κεντρική αίθουσα", "capacity": 30}),
    ("teaching_requirements", {"hours_per_week": 3, "teacher_id": "T2"}),
    ("constraints", {"day": "Tuesday", "periods": [2, 3]}),
    ("duty_posts", {"name": "Μεγάλη αυλή"}),
])
def test_targeted_updates_preserve_identity_and_unrelated_data(school, kind, changes):
    original = copy.deepcopy(school)
    result = edited_school(school, payload(school, kind, changes))
    assert result[kind][0]["id"] == school[kind][0]["id"]
    for key, value in changes.items():
        assert result[kind][0][key] == value
    assert len(result[kind]) == len(school[kind])
    for key in school:
        if key == "base_schedule" and kind == "teaching_requirements":
            expected_schedule = copy.deepcopy(school[key])
            expected_schedule["scheduled_assignments"][0]["entries"][0]["teacher_id"] = changes["teacher_id"]
            assert result[key] == expected_schedule
        elif key != kind:
            assert result[key] == school[key]
    assert school == original


def test_room_general_mode_clears_old_links_but_preserves_availability(school):
    result = edited_school(school, payload(school, "rooms", {"usage_mode": "general"}))
    assert result["rooms"][0]["assigned_section_id"] is None
    assert result["rooms"][0]["unavailable_slots"] == school["rooms"][0]["unavailable_slots"]


def test_group_update_keeps_assignments_and_member_counts(school):
    group = {"id": "G1", "name": "Ομάδα", "grade": "1", "count": 12, "is_teaching_group": True,
             "member_section_ids": ["A1"], "member_student_counts": {"A1": 12}, "parallel_group_id": "PAIR", "group_subject_ids": ["S1"]}
    school["sections"].append(group)
    school["teaching_requirements"][0]["section_id"] = "G1"
    result = edited_school(school, {"kind": "sections", "original": group, "changes": {"name": "Γαλλικά", "count": 10, "member_student_counts": {"A1": 10}}})
    assert result["sections"][1]["id"] == "G1"
    assert result["sections"][1]["parallel_group_id"] == "PAIR"
    assert result["teaching_requirements"] == school["teaching_requirements"]


@pytest.mark.parametrize("kind,changes", [
    ("teachers", {"name": " "}), ("teachers", {"max_weekly_hours": 0}),
    ("sections", {"count": -1}), ("rooms", {"usage_mode": "subject_specific", "supported_subject_ids": []}),
    ("teaching_requirements", {"teacher_id": "missing"}), ("teaching_requirements", {"hours_per_week": 0}),
    ("teaching_requirements", {"is_co_teaching": True, "co_teacher_id": "T1"}),
    ("constraints", {"periods": [8]}), ("constraints", {"day": "Friday"}),
    ("teachers", {"id": "T3"}),
])
def test_invalid_edits_leave_file_untouched(tmp_path, school, kind, changes):
    path = tmp_path / "school_data.json"
    path.write_text(json.dumps(school))
    before = path.read_bytes()
    result = edit_record(payload(school, kind, changes), path)
    assert result["status"] == "error"
    assert path.read_bytes() == before


def test_stale_record_is_rejected_but_unrelated_new_records_are_kept(school):
    request = payload(school, "teachers", {"name": "Διόρθωση"})
    school["teachers"][0]["name"] = "Νεότερη αλλαγή"
    with pytest.raises(ValueError, match="άλλαξε"):
        edited_school(school, request)
    request = payload(school, "teachers", {"name": "Διόρθωση"})
    school["sections"].append({"id": "A2", "name": "Α2", "grade": "1", "count": 20})
    assert len(edited_school(school, request)["sections"]) == 2


def test_deleted_record_is_not_recreated(school):
    request = payload(school, "teachers", {"name": "Διόρθωση"})
    school["teachers"] = []
    with pytest.raises(ValueError, match="δεν υπάρχει"):
        edited_school(school, request)


def test_edit_persists_json_and_sqlite(tmp_path, school):
    path = tmp_path / "school_data.json"
    path.write_text(json.dumps(school))
    result = edit_record(payload(school, "teachers", {"name": "Διορθωμένο όνομα"}), path)
    assert result["saved"] is True
    assert json.loads(path.read_text())["teachers"][0]["name"] == "Διορθωμένο όνομα"
    db = tmp_path / "app_data.sqlite3"
    assert db.exists()
    with closing(sqlite3.connect(db)) as connection, connection:
        assert connection.execute("select name from teachers where id = 'T1'").fetchone()[0] == "Διορθωμένο όνομα"


def test_native_room_snapshot_with_wrapped_slots_is_accepted(school):
    original = copy.deepcopy(school["rooms"][0])
    original["unavailable_slots"] = [{"slot": {"day": "Monday", "period": 1}}]
    result = edited_school(school, {"kind": "rooms", "original": original, "changes": {"capacity": 30}})
    assert result["rooms"][0]["capacity"] == 30


def test_assignment_change_updates_existing_scheduled_entries(school):
    entry = {"assignment_id": "REQ1", "teacher_id": "T1", "subject_id": "S1", "section_id": "A1", "slot": {"day": "Monday", "period": 2}, "room_id": "R1"}
    school["base_schedule"] = {"scheduled_assignments": [{"requirement_id": "REQ1", "entries": [entry]}]}
    result = edited_school(school, payload(school, "teaching_requirements", {"teacher_id": "T2"}))
    updated = result["base_schedule"]["scheduled_assignments"][0]["entries"][0]
    assert updated["teacher_id"] == "T2"
    assert updated["slot"] == entry["slot"]
    assert updated["assignment_id"] == "REQ1"
    assert updated["room_id"] == "R1"


def test_unchecked_legacy_emergency_identity_change_is_rejected_without_mutation(school):
    original = {"id": "EMG1", "day": "Monday", "absent_teacher_ids": ["T1"], "unavailable_room_ids": [], "modified_sections": [], "diagnostics": [], "feedback_history": [], "repaired_schedule": {"scheduled_assignments": []}}
    school["emergency_plans"] = [original]
    request = {"kind": "emergency_plans", "original": original, "changes": {"absent_teacher_ids": ["T2"]}}
    before=copy.deepcopy(school)
    with pytest.raises(ValueError,match='παλαιότερη πρόταση'):
        edited_school(school, request)
    assert school==before


def test_duty_shift_change_preserves_teacher_and_post_identity(school):
    result = edited_school(school, payload(school, "duty_posts", {"split_enabled": True}))
    assert {row["segment"] for row in result["duty_assignments"]} == {"first", "second"}
    assert all(row["teacher_id"] == "T1" and row["post_id"] == "D1" for row in result["duty_assignments"])


def test_cli_receives_payload_and_updates_only_temporary_school(tmp_path, school):
    import shutil
    import subprocess
    import sys
    from pathlib import Path
    source = Path(__file__).resolve().parents[2]
    (tmp_path / "scripts").mkdir()
    (tmp_path / "src").symlink_to(source / "src", target_is_directory=True)
    shutil.copy2(source / "scripts/timetable_agent_control.py", tmp_path / "scripts/timetable_agent_control.py")
    (tmp_path / "school_data.json").write_text(json.dumps(school))
    completed = subprocess.run([sys.executable, str(tmp_path / "scripts/timetable_agent_control.py"), "edit-record"],
                               input=json.dumps(payload(school, "teachers", {"name": "Διόρθωση μέσω CLI"})), text=True, encoding="utf-8", capture_output=True)
    assert completed.returncode == 0, completed.stderr + completed.stdout
    response = json.loads(completed.stdout)
    assert response["saved"] is True
    assert json.loads((tmp_path / "school_data.json").read_text())["teachers"][0]["name"] == "Διόρθωση μέσω CLI"


def test_newer_optional_field_cannot_be_overwritten_by_an_older_draft(school):
    request = payload(school, "teaching_requirements", {"room_id": None})
    school["teaching_requirements"][0]["room_id"] = "R1"
    with pytest.raises(ValueError, match="άλλαξε"):
        edited_school(school, request)


def test_constraint_type_change_preserves_identity_hardness_weight_and_schedule(school):
    school["constraints"][0].update(is_hard=False, weight=37, is_enabled=False)
    before = copy.deepcopy(school)
    result = edited_school(school, payload(school, "constraints", {
        "constraint_type": "teacher_max_period", "day": None, "periods": None, "max_period": 5,
    }))
    rule = result["constraints"][0]
    assert rule["id"] == "C1" and rule["teacher_id"] == "T1"
    assert rule["constraint_type"] == "teacher_max_period" and rule["max_period"] == 5
    assert rule["is_hard"] is False and rule["weight"] == 37 and rule["is_enabled"] is False
    assert result["base_schedule"] == before["base_schedule"] and school == before


def test_constraint_scope_change_persists_json_sqlite_and_keeps_other_records(tmp_path, school):
    path = tmp_path / "school_data.json"
    path.write_text(json.dumps(school))
    request = payload(school, "constraints", {
        "scope": "subject", "constraint_type": "subject_unavailable", "teacher_id": None,
        "subject_id": "S1", "day": "Tuesday", "periods": [3], "is_hard": False, "weight": 25,
    })
    result = edit_record(request, path)
    assert result["saved"] is True
    saved = json.loads(path.read_text())
    rule = saved["constraints"][0]
    assert rule["id"] == "C1" and rule["scope"] == "subject" and rule["subject_id"] == "S1"
    assert rule["teacher_id"] is None and rule["weight"] == 25 and rule["is_hard"] is False
    assert saved["base_schedule"] == school["base_schedule"]
    with closing(sqlite3.connect(tmp_path / "app_data.sqlite3")) as db, db:
        mirror = json.loads(db.execute("select value_json from app_documents where key='school_data'").fetchone()[0])
    assert mirror == saved


@pytest.mark.parametrize("changes", [
    {"scope": "room", "room_id": "R1", "teacher_id": None, "constraint_type": "teacher_max_period"},
    {"constraint_type": "unknown"}, {"scope": "unknown"},
    {"scope": "subject", "subject_id": "missing", "teacher_id": None, "constraint_type": "subject_unavailable"},
])
def test_invalid_constraint_type_changes_leave_saved_data_untouched(tmp_path, school, changes):
    path = tmp_path / "school_data.json"
    path.write_text(json.dumps(school))
    before = path.read_bytes()
    result = edit_record(payload(school, "constraints", changes), path)
    assert result["status"] == "error" and path.read_bytes() == before
