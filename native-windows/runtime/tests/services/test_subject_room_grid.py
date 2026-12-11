"""Subject room and time restrictions share one atomic availability save."""
import pytest
from src.data_models import Room
from src.services.timetable_agent_control import set_availability_grid_payload
from tests.services.test_external_school import school
from tests.services.test_emergency_day_repair import MemoryManager


def manager():
    data = school()
    data.rooms = [Room(id="ROOM", name="Εργαστήριο")]
    return MemoryManager(data)


def test_subject_room_and_hours_save_together_and_reload():
    state = manager()
    original_requirements = state.data.teaching_requirements.copy()
    result = set_availability_grid_payload({"scope":"subject", "target_id":"S",
        "required_room_id":"ROOM", "grid":{"Monday":{"1":"blocked", "2":"conditional"}}}, state_manager=state)
    assert result["status"] == "ok" and result["saved"]
    assert state.data.subjects[0].required_room_id == "ROOM"
    assert [(r.periods,r.is_hard) for r in state.data.constraints] == [([1],True),([2],False)]
    assert state.data.teaching_requirements == original_requirements
    roundtrip = type(state.data).model_validate_json(state.data.model_dump_json())
    assert roundtrip.subjects[0].required_room_id == "ROOM"
    result = set_availability_grid_payload({"scope":"subject", "target_id":"S",
        "required_room_id":None, "grid":{"Monday":{"2":"blocked"}}}, state_manager=state)
    assert result["status"] == "ok"
    assert state.data.subjects[0].required_room_id is None
    assert len(state.data.constraints) == 1 and state.data.constraints[0].periods == [2]


@pytest.mark.parametrize("scope,target,room", [("subject","S","MISSING"),("subject","MISSING","ROOM"),("teacher","T","ROOM"),("room","ROOM","ROOM")])
def test_invalid_room_or_scope_saves_nothing(scope,target,room):
    state = manager()
    original = state.data.model_dump_json()
    result = set_availability_grid_payload({"scope":scope,"target_id":target,
        "required_room_id":room,"grid":{"Monday":{"1":"blocked"}}},state_manager=state)
    assert result["status"] == "error"
    assert state.data.model_dump_json() == original


def test_legacy_grid_and_clear_preserve_existing_room():
    state = manager()
    state.data.subjects[0].required_room_id = "ROOM"
    for clear in (False, True):
        result = set_availability_grid_payload({"scope":"subject","target_id":"S","clear":clear,
            "grid":{"Monday":{"1":"blocked"}}},state_manager=state)
        assert result["status"] == "ok"
        assert state.data.subjects[0].required_room_id == "ROOM"
