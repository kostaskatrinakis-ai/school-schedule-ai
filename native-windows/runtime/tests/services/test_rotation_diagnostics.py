from src.data_models import Assignment, SchoolScheduleInput, Section, Subject, Teacher
from src.services.input_validator import validate_school_input
from src.services.section_identity import prepare_section_rows
from src.services.teaching_group_builder import build_stem_split_group_rows
from src.services.teaching_rotation import rotation_input_errors


def school(include_home=False):
    base = Section(id="OPAQUE_BASE", name="Α1", grade="1", count=25)
    groups = [Section(**row) for row in prepare_section_rows(build_stem_split_group_rows([base]))]
    hours = groups[0].rotation.subject_hours
    subjects = [Subject(id=sid, name=name) for sid, name in
                [("IT_GYM", "Πληροφορική"), ("TECH_GYM", "Τεχνολογία"), ("HOME_ECON_GYM", "Οικιακή Οικονομία")]]
    teachers = [Teacher(id=sid, name=name, max_weekly_hours=20) for sid, name in
                [("IT_GYM", "Κρινάκη Ειρήνη"), ("TECH_GYM", "Κατρινάκης Κωνσταντίνος"), ("HOME_ECON_GYM", "Εκπαιδευτικός δοκιμής")]]
    assignments = [Assignment(id=f"R_{i}_{sid}", teacher_id=sid, subject_id=sid,
                              section_id=g.id, hours_per_week=h)
                   for i, g in enumerate(groups) for sid, h in hours.items()
                   if include_home or sid != "HOME_ECON_GYM"]
    return SchoolScheduleInput(school_name="Δοκιμή", sections=[base, *groups],
                               subjects=subjects, teachers=teachers, assignments=assignments)


def test_missing_home_is_named_warning_without_secondary_overlap():
    data = school()
    before = data.model_dump_json()
    issues = validate_school_input(data)
    rotation = [i for i in issues if i.code == "staffing_missing" and "Οικιακή" in i.message]
    assert len(rotation) == 2
    assert all(i.severity.value == "warning" for i in rotation)
    assert all("Α1" in i.message and "1ω" in i.message for i in rotation)
    assert not any(i.code in {"teaching_rotation", "parallel_group_teacher_overlap"} for i in issues)
    assert data.model_dump_json() == before


def test_complete_rotation_does_not_report_missing_staff_or_false_overlap():
    data = school(include_home=True)
    assert not rotation_input_errors(data)
    assert not [i for i in validate_school_input(data) if i.code in ["teaching_rotation", "parallel_group_teacher_overlap"]]


def test_nonrotation_resource_conflict_still_uses_teacher_and_class_names():
    data = school()
    for group in data.sections[1:]:
        group.rotation = None
    data.assignments = [row for row in data.assignments if row.subject_id == "IT_GYM"]
    data.sync_core_from_legacy()
    overlap = [i for i in validate_school_input(data) if i.code == "parallel_group_teacher_overlap"]
    assert len(overlap) == 1
    assert "Κρινάκη Ειρήνη" in overlap[0].message
    assert "Α1" in overlap[0].message
    assert "χρειάζεται 4 ώρες" in overlap[0].message
    assert "είναι 2 ώρες" in overlap[0].message


def test_excess_rotation_hours_still_fail_after_missing_subject_is_filled():
    data = school(include_home=True)
    data.assignments[0].hours_per_week += 1
    data.sync_core_from_legacy()
    assert any("επιπλέον ώρες" in message for message in rotation_input_errors(data))
