from contextlib import closing
import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from src.data_models import Assignment, Day, SchoolScheduleInput, Section, SolverRules, Subject, Teacher
from src.services.teaching_group_builder import build_stem_split_group_rows, build_second_language_group_rows
from src.services.section_identity import prepare_section_rows
from src.services.teaching_rotation import rotation_input_errors
from src.services.rotation_setup import reconcile_rotation_assignments
from src.services.input_validator import validate_school_input
from src.services.app_database import sync_app_database
from src.solver_engine import SchoolScheduler


def fixture(grade="1"):
    base = Section(id="BASE", name="Τμήμα δοκιμής", grade=grade, count=26)
    groups = [Section(**row) for row in prepare_section_rows(build_stem_split_group_rows([base]))]
    hours = groups[0].rotation.subject_hours
    subjects = [Subject(id=sid, name=sid) for sid in hours]
    teachers = [Teacher(id=sid, name=sid, max_weekly_hours=20) for sid in hours]
    assignments = [Assignment(id=f"R_{index}_{sid}", teacher_id=sid, subject_id=sid,
                              section_id=group.id, hours_per_week=count)
                   for index, group in enumerate(groups) for sid, count in hours.items()]
    return SchoolScheduleInput(sections=[base, *groups], subjects=subjects, teachers=teachers,
                               assignments=assignments, periods_per_day=3,
                               solver_rules=SolverRules(avoid_student_gaps=False))


@pytest.mark.parametrize("grade,slots,teacher_hours", [
    ("1", 4, {"IT_GYM": 4, "TECH_GYM": 2, "HOME_ECON_GYM": 2}),
    ("2", 2, {"IT_GYM": 2, "TECH_GYM": 2}),
    ("3", 2, {"IT_GYM": 2, "TECH_GYM": 2}),
])
def test_rotation_synchronizes_every_slot_and_counts_teacher_hours(grade, slots, teacher_hours):
    data = fixture(grade)
    assert not rotation_input_errors(data)
    assert not [i for i in validate_school_input(data) if i.code == "parallel_group_teacher_overlap"]
    result = SchoolScheduler(data, max_time_seconds=4).solve()
    assert result.feasible, result.diagnostics
    assert result.candidate_id.startswith("ortools")
    entries = result.schedule.entries()
    assert Counter(entry.teacher_id for entry in entries) == teacher_hours
    by_slot = defaultdict(list)
    for entry in entries:
        by_slot[(entry.slot.day, entry.slot.period)].append(entry)
    assert len(by_slot) == slots
    for simultaneous in by_slot.values():
        assert len(simultaneous) == 2
        assert len({entry.section_id for entry in simultaneous}) == 2
        assert sum(entry.subject_id == "IT_GYM" for entry in simultaneous) == 1
    for group in data.sections[1:]:
        assert Counter(e.subject_id for e in entries if e.section_id == group.id) == group.rotation.subject_hours
        info_slots = {(e.slot.day, e.slot.period) for e in entries if e.section_id == group.id and e.subject_id == "IT_GYM"}
        assert not any((day, period + 1) in info_slots for day, period in info_slots)


def test_missing_complementary_hours_schedule_only_staffed_lessons_and_regenerate():
    data = fixture()
    complete = data.model_copy(deep=True)
    data.assignments = [row for row in data.assignments if row.subject_id != "HOME_ECON_GYM"]
    data.sync_core_from_legacy()
    before = data.model_dump_json()
    for school in [data, data, complete]:
        result = SchoolScheduler(school, max_time_seconds=4).solve()
        assert result.feasible, result.diagnostics
        entries = result.schedule.entries()
        assert len(entries) == sum(r.hours_per_week for r in school.teaching_requirements)
        assert Counter(e.teacher_id for e in entries)['IT_GYM'] == 4
        slots = defaultdict(list)
        for entry in entries:
            slots[(entry.slot.day, entry.slot.period)].append(entry)
        assert len(slots) == 4
        assert all(len({e.teacher_id for e in rows}) == len(rows) for rows in slots.values())
        assert all(len({e.section_id for e in rows}) == len(rows) for rows in slots.values())
        if school is data:
            assert len(entries) == 6 and sum(len(rows) == 1 for rows in slots.values()) == 2
            assert not any(e.subject_id == 'HOME_ECON_GYM' for e in entries)
        else:
            assert len(entries) == 8 and all(len(rows) == 2 for rows in slots.values())
    assert data.model_dump_json() == before


def test_shared_teacher_cannot_disable_simultaneous_groups():
    data = fixture("2")
    data.assignments = [row for row in data.assignments if row.subject_id == "IT_GYM"]
    for group in data.sections[1:]:
        group.rotation = None
    result = SchoolScheduler(data, max_time_seconds=2).solve()
    assert not result.feasible
    assert result.status == "INFEASIBLE"
    assert "Skipped" not in " ".join(result.diagnostics)


def test_split_moves_base_assignments_once_without_mutating_original():
    rotated = fixture()
    original = rotated.model_copy(deep=True)
    original.sections = [original.sections[0]]
    original.assignments = [row.model_copy(update={"section_id": "BASE"}) for row in original.assignments[:3]]
    original.sync_core_from_legacy()
    before = original.model_dump_json()
    updated = original.model_copy(deep=True)
    updated.sections = rotated.sections
    reconcile_rotation_assignments(original, updated)
    assert original.model_dump_json() == before
    assert Counter(row.teacher_id for row in updated.teaching_requirements) == {"IT_GYM": 2, "TECH_GYM": 2, "HOME_ECON_GYM": 2}
    assert not any(row.section_id == "BASE" for row in updated.teaching_requirements)
    assert sum(row.hours_per_week for row in updated.teaching_requirements) == 8
    after = updated.model_dump_json()
    reconcile_rotation_assignments(updated, updated.model_copy(deep=True))
    assert updated.model_dump_json() == after
    assert not rotation_input_errors(updated)


def test_unsplit_section_does_not_double_hours():
    data = fixture()
    data.sections = [data.sections[0]]
    data.assignments = [row.model_copy(update={"section_id": "BASE"}) for row in data.assignments[:3]]
    data.sync_core_from_legacy()
    before = data.model_dump_json()
    reconcile_rotation_assignments(data, data)
    assert data.model_dump_json() == before
    assert sum(row.hours_per_week for row in data.teaching_requirements) == 4


def test_rotation_survives_json_normalization_and_sqlite(tmp_path):
    data = fixture()
    rows = prepare_section_rows([row.model_dump() for row in data.sections])
    restored = [Section(**row) for row in rows]
    assert restored[1].rotation == data.sections[1].rotation
    source = tmp_path / "school_data.json"
    source.write_text(data.model_dump_json())
    database = tmp_path / "app_data.sqlite3"
    sync_app_database(source, database)
    with closing(sqlite3.connect(database)) as connection, connection:
        raw = connection.execute("SELECT raw_json FROM sections WHERE id = ?", (restored[1].id,)).fetchone()[0]
    assert json.loads(raw)["rotation"] == restored[1].rotation.model_dump()


def test_combined_languages_are_simultaneous_and_pupils_keep_their_language():
    bases = [Section(id=sid, name=sid, grade="2", count=24) for sid in ["Β1", "Β2"]]
    rows = prepare_section_rows(build_second_language_group_rows(bases, member_count_overrides=[{"Β1": 12, "Β2": 12}, {"Β1": 12, "Β2": 12}]))
    groups = [Section(**row) for row in rows]
    assignments = [Assignment(id=f"LANG_{index}", teacher_id=subject, subject_id=subject,
                              section_id=group.id, hours_per_week=2)
                   for index, (group, subject) in enumerate(zip(groups, ["FR_GYM", "DE_GYM"]))]
    data = SchoolScheduleInput(sections=[*bases, *groups], assignments=assignments,
        teachers=[Teacher(id=sid, name=sid) for sid in ["FR_GYM", "DE_GYM"]],
        subjects=[Subject(id=sid, name=sid) for sid in ["FR_GYM", "DE_GYM"]],
        solver_rules=SolverRules(avoid_student_gaps=False))
    result = SchoolScheduler(data, max_time_seconds=3).solve()
    assert result.feasible, result.diagnostics
    slots = [{(e.slot.day, e.slot.period) for e in result.schedule.entries() if e.section_id == g.id} for g in groups]
    assert slots[0] == slots[1] and len(slots[0]) == 2
    assert groups[0].name == "Β1+Β2 (Γαλλικά)"
    assert groups[1].name == "Β1+Β2 (Γερμανικά)"


def test_membership_validation_detects_missing_pupils_per_base():
    from src.services.teaching_group_membership import teaching_group_membership_errors
    data = fixture()
    data.sections[1].member_student_counts = {"BASE": 12}
    data.sections[2].member_student_counts = {"BASE": 14}
    assert teaching_group_membership_errors(data)  # Totals alone would hide mismatched groups.
    result = SchoolScheduler(data, max_time_seconds=1).solve()
    assert not result.feasible and result.status == "INVALID_INPUT"


def test_spacing_edit_updates_both_groups_atomically():
    from src.services.record_editing import edited_school
    data = fixture().model_dump(mode="json")
    original = data["sections"][1]
    changed = {**original["rotation"], "separate_primary_hours": False}
    result = edited_school(data, {"kind": "sections", "original": original, "changes": {"rotation": changed}})
    assert all(group["rotation"]["separate_primary_hours"] is False for group in result["sections"][1:])
    assert all(group["rotation"]["separate_primary_hours"] is True for group in data["sections"][1:])
    assert result["teaching_requirements"] == data["teaching_requirements"]


def test_web_export_keeps_group_identity_and_actual_subject():
    from src.services.schedule_web_export import _lesson_cell
    label = "Β1+Β2 (Γαλλικά)"
    html = _lesson_cell([{"section": label, "subject": "Γαλλικά", "teacher": "Δοκιμή", "group": label}], mode="section")
    assert label in html
    assert label in _lesson_cell([{"section": label, "subject": "Γαλλικά", "group": label}], mode="teacher")
    rotation = "Α1 (Α ομάδα)"
    assert "Α1 (Α ομάδα) · Πληροφορική" in _lesson_cell([{"section": rotation, "subject": "Πληροφορική", "group": rotation}], mode="section")


@pytest.mark.parametrize("grade,expected", [("Α", 2), ("A", 2), ("Β", 1), ("Γ", 1)])
def test_imported_letter_grades_use_correct_rotation(grade, expected):
    data = fixture(grade)
    assert data.sections[1].rotation.subject_hours["IT_GYM"] == expected
    assert ("HOME_ECON_GYM" in data.sections[1].rotation.subject_hours) == (expected == 2)
    assert not [issue for issue in validate_school_input(data) if "grade" in issue.code]
    assert SchoolScheduler(data, max_time_seconds=2).solve().feasible


def test_language_builder_uses_display_names_for_opaque_storage_ids():
    bases = [Section(id="SEC_X", name="Β1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="Β", count=24),
             Section(id="SEC_Y", name="Β2", grade="Β", count=24)]
    rows = build_second_language_group_rows(bases)
    assert rows[0]["name"] == "Β1+Β2 (Γαλλικά)"
    assert rows[1]["name"] == "Β1+Β2 (Γερμανικά)"
    assert rows[0]["member_section_ids"] == ["SEC_X", "SEC_Y"]


@pytest.mark.parametrize("grade,target", [("Α", 4), ("Β", 2), ("Γ", 2)])
def test_assignment_audit_uses_pupil_hours_per_physical_group(grade, target):
    from src.services.assignment_audit import _target_hours_for_section
    data = fixture(grade)
    assert all(_target_hours_for_section(data, group) == target for group in data.sections[1:])


def test_staffing_notes_are_separate_from_lessons_in_all_exports():
    from io import BytesIO
    from openpyxl import load_workbook
    from src.services.staffing_deficits import staffing_deficits
    from src.services.schedule_web_export import build_public_schedule_html
    from src.services.calendar_export import build_ics_calendar, build_fet_xml
    from src.services.schedule_report import build_schedule_report
    from src.services import excel_export
    data = fixture()
    data.assignments = [r for r in data.assignments if r.subject_id != 'HOME_ECON_GYM']
    data.sync_core_from_legacy()
    result = SchoolScheduler(data, max_time_seconds=4).solve()
    assert result.feasible
    data.base_schedule = result.schedule
    missing = [r for r in staffing_deficits(data) if r['subject_id'] == 'HOME_ECON_GYM']
    assert len(missing) == 2 and all(r['missing_hours'] == 1 for r in missing)
    assert all(r['section_id'] != 'BASE' for r in missing)
    assert not any(r['subject_id'] in {'IT_GYM', 'TECH_GYM'} and r['section_id'] != 'BASE' for r in staffing_deficits(data))
    for name in ['full', 'by_section', 'by_teacher', 'by_day', 'editable']:
        content = getattr(excel_export, 'export_schedule_' + name)(data, result.schedule)
        workbook = load_workbook(BytesIO(content))
        notes = list(workbook['Ελλείψεις στελέχωσης'].values)
        assert any('HOME_ECON_GYM' in str(row) for row in notes)
        if name == 'editable':
            assert workbook['Πρόγραμμα'].max_row == len(result.schedule.entries()) + 1
    html = build_public_schedule_html(data)
    assert 'Ακάλυπτες ώρες' in html and 'HOME_ECON_GYM' in html
    ics, count = build_ics_calendar(data)
    assert count == 6 and 'X-WR-CALDESC:' in ics
    fet, activities = build_fet_xml(data)
    assert 'HOME_ECON_GYM' in fet and activities == 6
    report = build_schedule_report(data)
    assert report['staffing_deficits'] == staffing_deficits(data)
    assert len(data.base_schedule.entries()) == 6


def test_incomplete_rotation_keeps_malformed_data_blocking():
    data = fixture()
    data.assignments = [r for r in data.assignments if r.subject_id != 'HOME_ECON_GYM']
    data.sections[2].rotation = data.sections[2].rotation.model_copy(update={'separate_primary_hours': False})
    data.sync_core_from_legacy()
    assert rotation_input_errors(data)
    result = SchoolScheduler(data, max_time_seconds=2).solve()
    assert not result.feasible and result.status == 'INVALID_INPUT'
