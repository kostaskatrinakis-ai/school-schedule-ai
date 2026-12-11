import pytest
from src.data_models import AssistantIntent, SchoolScheduleInput
from src.domain.external_school import ExternalSchool, ExternalTeaching, TeacherWorkloadTarget
from src.services.action_executor import execute_assistant_intent
from src.services.timetable_improvement_plan import validate_improvement_intent
from src.services.timetable_improvement import improve_schedule_candidate, validate_proposal_origin
from src.services.solver_continuation import input_fingerprint, improvement_quality, improves_quality
from src.services.assistant_deterministic_workload import workload_intent
from src.services.timetable_agent_context import inspect_school, school_context
from src.services.improvement_report import evaluate_requests
from tests.services.test_timetable_improvement import Manager
from tests.solvers.test_quality_upgrade import fixture

def school():
    data = fixture(); data.teachers[0].name = "Κατρινάκης Κωνσταντίνος"; data.teachers[0].max_weekly_hours = 16
    data.external_schools = [ExternalSchool(id="EXT", name="Άλλο Γυμνάσιο")]
    data.external_teaching = [ExternalTeaching(id="E", teacher_id="T1", school_id="EXT", day="Monday", periods=[2])]
    return data

def plan(hours=1, hard=False):
    return {"actions": [{"action_type": "set_teacher_workload_target", "teacher_workload_target": {
        "teacher_id": "T1", "daily_hours": hours, "hard": hard, "weight": 100}}]}

def test_action_keeps_local_hours_and_external_sources():
    data = school(); before = data.model_dump_json()
    changed, result = execute_assistant_intent(data, validate_improvement_intent(plan(), data))
    assert not result.errors and changed.teachers[0].max_weekly_hours == 16
    assert changed.teaching_requirements == data.teaching_requirements
    assert changed.external_teaching == data.external_teaching and changed.external_schools == data.external_schools
    assert changed.teacher_workload_targets[0].daily_hours == 1 and data.model_dump_json() == before

def test_existing_hard_target_cannot_be_weakened():
    data = school(); data.teacher_workload_targets = [TeacherWorkloadTarget(teacher_id="T1", daily_hours=1, hard=True)]
    with pytest.raises(ValueError, match="υποχρεωτικό"): validate_improvement_intent(plan(hard=False), data)

@pytest.mark.parametrize("field,value", [("daily_hours",0),("daily_hours",13),("weight",0),("teacher_id","unknown"),("hard","yes")])
def test_invalid_plan(field, value):
    raw = plan(); raw["actions"][0]["teacher_workload_target"][field] = value
    with pytest.raises(ValueError): validate_improvement_intent(raw, school())

def test_simple_request_and_compound_safety():
    intent = workload_intent("Ο Κατρινάκης να έχει συνολικά 4 ώρες την ημέρα μαζί με το άλλο σχολείο", school())
    assert intent.actions[0].teacher_workload_target.daily_hours == 4 and not intent.actions[0].teacher_workload_target.hard
    assert workload_intent("Ο Κατρινάκης να έχει 16 στο δικό μας και 4 στο άλλο σχολείο, συνολικά 4 ώρες την ημέρα", school()) is None
    assert workload_intent("Ο Κατρινάκης να έχει συνολικά 4 ώρες την ημέρα και η Two να σχολάει 5η", school()) is None

def test_context_excludes_private_settings():
    data = school()
    assert inspect_school(data,{"collection":"external_teaching"})["rows"][0]["id"] == "E"
    assert "external_schools" in school_context(data) and "wordpress_publish" not in school_context(data)

def test_target_progress_and_receipt():
    data=school(); data.teacher_workload_targets=[TeacherWorkloadTarget(teacher_id="T1",daily_hours=1)]
    improved=data.base_schedule.model_copy(deep=True); improved.entries_for_assignment("R1")[0].slot.day=data.schedule_frame.days[1]; improved.entries_for_assignment("R1")[0].slot.period=1; improved.entries_for_assignment("R2")[0].slot.day=data.schedule_frame.days[0]
    before,after=improvement_quality(data,data.base_schedule),improvement_quality(data,improved)
    assert before["workload_target_cost"]==200 and after["workload_target_cost"]==0
    assert before["soft_violation_cost"]>after["soft_violation_cost"] and improves_quality(before,after)
    candidate=data.model_copy(deep=True); candidate.base_schedule=improved; candidate.sync_legacy_from_core()
    report=evaluate_requests(data,candidate,plan())
    assert report[0]["satisfied"] and report[0]["before"]=={"Monday":2,"Tuesday":0}
    assert report[0]["after"]=={"Monday":1,"Tuesday":1} and "Ώρες στο σχολείο μας: 1" in report[0]["message"]

def preview(manager,monkeypatch,**payload):
    import src.services.timetable_improvement as improvement
    import src.services.timetable_agent_control as control
    seen={}
    def planner(_,prompt,**kwargs):
        seen["prompt"]=prompt; return AssistantIntent.model_validate(plan()),{"engine":"test"}
    def solver(_,data,result,**kwargs):
        seen["locks"]=kwargs.get("locked_teacher_ids"); return data,result,True
    monkeypatch.setattr(improvement,"plan_improvement",planner); monkeypatch.setattr(control,"_run_solver",solver)
    monkeypatch.setattr(control,"_archive_base_schedule_safely",lambda *a,**k:None)
    return improve_schedule_candidate({"prompt":"Οδηγίες",**payload},manager),seen

def test_prompt_and_locks_share_preview(tmp_path,monkeypatch):
    manager=Manager(school(),tmp_path); result,seen=preview(manager,monkeypatch,locked_teacher_ids=["T1"])
    assert result["schedule_generated"],result
    assert seen=={"prompt":"Οδηγίες","locks":["T1"]} and result["candidate"]["lock_reference_schedule"]
    assert result["request_evaluation"] and result["solver_plan"]["assistant_text"]
    assert manager.saves==0 and not manager.data.teacher_workload_targets

def test_explicit_stale_lock_rejected(tmp_path,monkeypatch):
    manager=Manager(school(),tmp_path); result,_=preview(manager,monkeypatch,locked_teacher_ids=["T1"],origin_digest="stale")
    assert not result["schedule_generated"] and manager.saves==0

def test_stale_or_forged_external_candidate_rejected(tmp_path,monkeypatch):
    manager=Manager(school(),tmp_path); result,_=preview(manager,monkeypatch)
    raw=result["candidate_data"]; candidate=SchoolScheduleInput.model_validate(raw)
    assert validate_proposal_origin(raw,candidate,manager.data)
    stale=manager.data.model_copy(deep=True); stale.external_schools[0].name="Changed"
    with pytest.raises(ValueError):validate_proposal_origin(raw,candidate,stale)
    candidate.external_schools[0].name="Forged"
    raw["_improvement_proposal"]["proposed_input_fingerprint"]=input_fingerprint(candidate,include_runtime=True)
    with pytest.raises(ValueError,match="ελεγμένο σχέδιο"):validate_proposal_origin(raw,candidate,manager.data)


def test_same_plan_cannot_add_then_weaken_a_hard_workload_target():
    raw = plan(hard=True)
    raw["actions"].extend(plan(hard=False)["actions"])
    with pytest.raises(ValueError, match="υποχρεωτικό"):
        validate_improvement_intent(raw, school())


@pytest.mark.parametrize("hard", [False, True])
def test_accept_improvement_persists_combined_workload_target(tmp_path, monkeypatch, hard):
    import src.services.timetable_improvement as improvement
    from src.services.timetable_agent_control import accept_schedule_candidate_payload

    data = school()
    data.base_schedule.entries_for_assignment("R1")[0].slot.day = data.schedule_frame.days[1]
    data.base_schedule.entries_for_assignment("R2")[0].slot.day = data.schedule_frame.days[0]
    data.sync_legacy_from_core()
    manager = Manager(data, tmp_path)
    result, _ = preview(manager, monkeypatch)
    if hard:
        monkeypatch.setattr(improvement, "plan_improvement", lambda *a, **kw: (
            AssistantIntent.model_validate(plan(hard=True)), {"engine": "test"}))
        result = improve_schedule_candidate({"prompt": "Συνολικά 1 ώρα κάθε μέρα"}, manager)
    accepted = accept_schedule_candidate_payload(result, state_manager=manager)

    assert accepted["saved"], accepted
    assert manager.persisted.teacher_workload_targets == [TeacherWorkloadTarget(
        teacher_id="T1", daily_hours=1, hard=hard, weight=100)]
    assert manager.persisted.teachers == data.teachers
    assert manager.persisted.teaching_requirements == data.teaching_requirements
    assert manager.persisted.external_teaching == data.external_teaching
