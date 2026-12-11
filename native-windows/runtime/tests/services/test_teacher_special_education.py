import copy
from src.domain.entities import Teacher
from src.services.record_editing import edited_school
from src.services.teacher_identity import prepare_teacher_rows


def test_legacy_default_and_roundtrip():
    teacher = Teacher(id="T1", name="Teacher", specialty="ΠΕ02", max_weekly_hours=16)
    assert teacher.is_special_education is False
    teacher.is_special_education = True
    assert Teacher.model_validate_json(teacher.model_dump_json()) == teacher
    assert prepare_teacher_rows([teacher.model_dump()])[0]["is_special_education"] is True


def test_targeted_flag_preserves_identity_and_unrelated_fields():
    row = {"id": "T1", "name": "Teacher", "specialty": "ΠΕ02", "max_weekly_hours": 16}
    school = {"teachers": [row], "constraints": [{"teacher_id": "T1"}], "base_schedule": {"keep": True}}
    original = {**row, "is_special_education": False}
    result = edited_school(school, {"kind": "teachers", "original": original, "changes": {"is_special_education": True}})
    assert result["teachers"][0] == {**row, "is_special_education": True}
    assert result["constraints"] == school["constraints"]
    assert result["base_schedule"] == school["base_schedule"]
    assert school["teachers"][0] == row
    reset = edited_school(result, {"kind": "teachers", "original": copy.deepcopy(result["teachers"][0]), "changes": {"is_special_education": False}})
    assert reset["teachers"][0]["is_special_education"] is False


def test_action_create_and_partial_update_preserve_flag():
    from src.data_models import SchoolScheduleInput
    from src.domain.actions import TeacherActionPayload
    from src.services.action_executor import ActionExecutionResult, _apply_create_teacher, _apply_update_teacher
    data = SchoolScheduleInput()
    result = ActionExecutionResult()
    _apply_create_teacher(data, TeacherActionPayload(id="T1", name="Teacher", specialty="ΠΕ02", max_weekly_hours=16, is_special_education=True), result)
    assert not result.errors
    assert data.teachers[0].is_special_education is True
    _apply_update_teacher(data, TeacherActionPayload(id="T1", name="Updated Teacher"), result)
    assert data.teachers[0].is_special_education is True
    assert data.teachers[0].max_weekly_hours == 16
    _apply_update_teacher(data, TeacherActionPayload(id="T1", is_special_education=False), result)
    assert data.teachers[0].is_special_education is False
