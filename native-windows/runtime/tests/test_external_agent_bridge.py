"""Exercise real app-control dispatch without any live Codex account."""
import json
import pytest
from src.data_models import SchoolScheduleInput, Teacher
from src.domain.external_school import ExternalSchool
from src.services.action_catalog import allowed_ai_commands
from src.services.codex_action_bridge import execute_plan
from src.services.timetable_agent_control import run_control_command
from src.services.timetable_agent_context import model_safe_receipt
from src.services.timetable_agent_loop import run_agent
from src.state_manager import StateManager

@pytest.fixture
def manager(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("src.codex_agent_wrapper.CodexAgentWrapper.get_status",lambda *_:{"authenticated":False})
    manager=StateManager()
    data=SchoolScheduleInput(teachers=[Teacher(id="T",name="Κατρινάκης Κωνσταντίνος",max_weekly_hours=16)])
    data.assistant_settings.telegram_bot_token="fixture-telegram-secret-123"
    data.wordpress_publish.application_password="fixture-wordpress-secret-456"
    manager.save_data(data)
    return manager

def dispatch(manager,command,payload=None,**options):
    return execute_plan({"commands":[{"command":command,"payload":payload or {},**options}]},manager,run_control_command)

def receipt(result):
    assert result["status"]=="ok",result
    return result["command_results"][0]["result"]

def test_external_commands_reach_real_dispatch_and_persist_separately(manager):
    for name in ["external-school-overview","save-external-school","save-external-teaching","set-teacher-workload-target","external-import-preview","external-import-apply"]:
        assert name in allowed_ai_commands()
    receipt(dispatch(manager,"save-external-school",{"school":{"id":"S","name":"Άλλο Γυμνάσιο","co_located":True,"travel_periods":0}}))
    saved=receipt(dispatch(manager,"save-external-teaching",{"commitment":{"id":"E","teacher_id":"T","school_id":"S","day":"Monday","periods":[1,2],"all_day":False,"teaching_hours_known":True}}))
    assert saved["data"]["assistant_settings"]["telegram_bot_token"]=="fixture-telegram-secret-123"
    assert saved["data"]["wordpress_publish"]["application_password"]=="fixture-wordpress-secret-456"
    receipt(dispatch(manager,"set-teacher-workload-target",{"target":{"teacher_id":"T","daily_hours":4,"hard":False,"weight":100}}))
    view=receipt(dispatch(manager,"external-school-overview",{"teacher_id":"T"}))
    assert view["overview"]["teachers"][0]["external_hours"]==2
    assert manager.load_data().teachers[0].max_weekly_hours==16 and not manager.load_data().teaching_requirements

def test_external_import_preview_apply_and_delete_have_real_permission_boundary(manager):
    data=manager.data;data.external_schools=[ExternalSchool(id="S",name="Άλλο Γυμνάσιο")];manager.save_data(data)
    source={"school_id":"S","teacher_id":"T","text":"day,periods\nMonday,1\n"}
    manager.data.assistant_settings.codex_admin_write=False; manager.save_data(manager.data)
    preview=receipt(dispatch(manager,"external-import-preview",source))
    assert preview["rows"][0]["certain"] and not manager.load_data().external_teaching
    args={"preview_id":preview["preview_id"],"selected_ids":[preview["rows"][0]["id"]]}
    denied=dispatch(manager,"external-import-apply",args)
    assert denied["status"]=="error" and not manager.load_data().external_teaching
    manager.data.assistant_settings.codex_admin_write=True;manager.save_data(manager.data)
    # Settings change invalidates the prior revision; create a fresh review first.
    preview=receipt(dispatch(manager,"external-import-preview",source));args={"preview_id":preview["preview_id"],"selected_ids":[preview["rows"][0]["id"]]}
    applied=receipt(dispatch(manager,"external-import-apply",args))
    assert applied["saved"] and len(manager.load_data().external_teaching)==1
    identifier=manager.data.external_teaching[0].id
    denied=dispatch(manager,"delete-external-teaching",{"id":identifier})
    assert denied["needs_clarification"] and len(manager.load_data().external_teaching)==1
    receipt(dispatch(manager,"delete-external-teaching",{"id":identifier},confirm_destructive=True))
    assert not manager.load_data().external_teaching

def test_sanitizer_copies_nested_data_and_preserves_workflow_handles(manager):
    original={"data":manager.data.model_dump(mode="json"),"candidate":{"candidate_data":manager.data.model_dump(mode="json")},"token":"photo-preview-handle","preview_id":"import-review-id","message":"Error fixture-telegram-secret-123","headers":{"Authorization":"Bearer fixture-token"}}
    serialized=json.dumps(original)
    safe=model_safe_receipt(original,manager.data)
    assert "fixture-telegram-secret-123" not in json.dumps(safe) and "fixture-wordpress-secret-456" not in json.dumps(safe)
    assert "fixture-token" not in json.dumps(safe)
    assert safe["token"]=="photo-preview-handle" and safe["preview_id"]=="import-review-id"
    assert safe["data"]["assistant_settings"]["codex_admin_write"] is True
    assert json.dumps(original)==serialized

def test_second_model_step_never_receives_raw_external_overview_credentials(manager):
    class Engine:
        def __init__(self):self.calls=[]
        def run_streamed(self,prompt,**kwargs):
            self.calls.append(kwargs)
            yield {"type":"chunk","content":json.dumps({"commands":[{"command":"external-school-overview","payload":{"teacher_id":"T"}}]}) if len(self.calls)==1 else "Ο έλεγχος ολοκληρώθηκε."}
    engine=Engine()
    result=run_agent(engine=engine,manager=manager,prompt="Δείξε τα άλλα σχολεία",conversation=[],base_instructions="",attachments={},options={},extract_plan=lambda text:json.loads(text) if text.startswith('{') else None,execute_plan=lambda plan,current:execute_plan(plan,current,run_control_command))
    assert result["status"]=="ok" and len(engine.calls)==2
    model_input=json.dumps(engine.calls[1],ensure_ascii=False)
    assert "fixture-telegram-secret-123" not in model_input and "fixture-wordpress-secret-456" not in model_input
    assert "external_schools" in model_input
    # UI receipts remain complete and the actual credentials were never erased.
    assert manager.load_data().assistant_settings.telegram_bot_token=="fixture-telegram-secret-123"


def test_manual_travel_agent_dispatch_revision_and_delete(manager):
    from src.services.timetable_agent_context import revision, school_context
    before = revision(manager.data)
    saved = receipt(dispatch(manager, "save-teacher-travel", {"travel": {"id": "TR", "teacher_id": "T", "day": "Monday", "periods": [3]}}))
    assert saved["saved"]
    current = manager.load_data()
    assert revision(current) != before
    assert school_context(current)["teacher_travel"][0]["periods"] == [3]
    assert current.teachers[0].max_weekly_hours == 16
    denied = dispatch(manager, "delete-teacher-travel", {"id": "TR"})
    assert denied["needs_clarification"] and manager.load_data().teacher_travel
    receipt(dispatch(manager, "delete-teacher-travel", {"id": "TR"}, confirm_destructive=True))
    assert not manager.load_data().teacher_travel


def test_delete_teacher_cleans_external_records_without_orphans(manager):
    from src.data_models import AssistantIntent
    from src.domain.external_school import ExternalTeaching, TeacherTravel, TeacherWorkloadTarget
    from src.services.action_executor import execute_assistant_intent
    data = manager.data.model_copy(deep=True)
    data.external_schools = [ExternalSchool(id="S", name="Other")]
    data.external_teaching = [ExternalTeaching(id="E", teacher_id="T", school_id="S", day="Monday", periods=[1])]
    data.teacher_travel = [TeacherTravel(id="TR", teacher_id="T", day="Monday", periods=[2])]
    data.teacher_workload_targets = [TeacherWorkloadTarget(teacher_id="T", daily_hours=4)]
    result, execution = execute_assistant_intent(data, AssistantIntent.model_validate({"actions": [{"action_type": "delete_teacher", "teacher": {"id": "T"}}]}))
    assert not execution.errors
    assert not result.teachers and not result.external_teaching and not result.teacher_travel and not result.teacher_workload_targets
    assert len(result.external_schools) == 1
