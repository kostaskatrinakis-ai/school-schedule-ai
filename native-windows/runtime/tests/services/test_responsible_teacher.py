from io import BytesIO
from unittest.mock import Mock

import openpyxl

from src.assistant_actions import apply_assistant_intent
from src.data_models import (
    ActionType, AssistantAction, AssistantIntent, SchoolScheduleInput,
    Section, SectionActionPayload, Teacher, TeacherActionPayload,
)
from src.services.excel_export import export_sections
from src.services.section_identity import prepare_section_rows
from src.state_manager import StateManager


def school():
    return SchoolScheduleInput(teachers=[Teacher(id="T1", name="Teacher One"),
                                        Teacher(id="T2", name="Teacher Two")],
                               sections=[Section(id="C1", name="Class One", grade="1")])


def apply(data, action):
    return apply_assistant_intent(data, AssistantIntent(assistant_text="Update", actions=[action]))


def test_agent_resolves_name_and_preserves_on_unrelated_update():
    data = school()
    updated, receipt = apply(data, AssistantAction(action_type=ActionType.UPDATE_SECTION,
        section=SectionActionPayload(id="C1", responsible_teacher_id="Teacher One")))
    assert not receipt.errors
    assert updated.sections[0].responsible_teacher_id == "T1"
    assert data.sections[0].responsible_teacher_id is None
    renamed, receipt = apply(updated, AssistantAction(action_type=ActionType.UPDATE_SECTION,
        section=SectionActionPayload(id="C1", name="Renamed")))
    assert not receipt.errors
    assert renamed.sections[0].responsible_teacher_id == "T1"
    cleared, receipt = apply(renamed, AssistantAction(action_type=ActionType.UPDATE_SECTION,
        section=SectionActionPayload(id="C1", responsible_teacher_id=None)))
    assert not receipt.errors
    assert cleared.sections[0].responsible_teacher_id is None


def test_unknown_teacher_does_not_mutate_or_create_class():
    data = school()
    for action in (ActionType.CREATE_SECTION, ActionType.UPDATE_SECTION):
        updated, receipt = apply(data, AssistantAction(action_type=action,
            section=SectionActionPayload(id="NEW" if action == ActionType.CREATE_SECTION else "C1",
                name="New", grade="1", responsible_teacher_id="MISSING")))
        assert receipt.errors
        assert updated == data


def test_teacher_deletion_clears_responsibility():
    data = school()
    data.sections[0].responsible_teacher_id = "T1"
    updated, receipt = apply(data, AssistantAction(action_type=ActionType.DELETE_TEACHER,
        teacher=TeacherActionPayload(id="T1")))
    assert not receipt.errors
    assert updated.sections[0].responsible_teacher_id is None


def test_normalization_and_json_roundtrip_preserve_metadata():
    rows = prepare_section_rows([dict(id="C1", name="Class", grade="1", responsible_teacher_id="T1")])
    assert rows[0]["responsible_teacher_id"] == "T1"
    data = school()
    data.sections = [Section(**rows[0])]
    restored = SchoolScheduleInput.model_validate_json(data.model_dump_json())
    assert restored.sections[0].responsible_teacher_id == "T1"
    assert prepare_section_rows([dict(id="C1", name="Class", grade="1", responsible_teacher_id="")])[0]["responsible_teacher_id"] is None


def test_bulk_sections_reject_unknown_reference_before_saving():
    manager = StateManager.__new__(StateManager)
    manager.data = school()
    manager.save_data = Mock()
    try:
        manager.update_sections_from_dicts([dict(id="C1", name="Class", grade="1", responsible_teacher_id="MISSING")])
    except ValueError as error:
        assert "MISSING" in str(error)
    else:
        raise AssertionError("Unknown responsible teacher was accepted")
    manager.save_data.assert_not_called()
    assert manager.data.sections[0].responsible_teacher_id is None


def test_export_includes_teacher_name_and_supports_old_files():
    data = school()
    data.sections[0].responsible_teacher_id = "T1"
    rows = list(openpyxl.load_workbook(BytesIO(export_sections(data))).active.values)
    column = rows[0].index("Υπεύθυνος καθηγητής")
    assert rows[1][column] == "Teacher One"
    data.sections[0].responsible_teacher_id = None
    assert export_sections(data)
