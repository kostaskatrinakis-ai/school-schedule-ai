"""The emergency engine must not silently switch to CP-SAT or write a failed trial."""
from pathlib import Path
from unittest.mock import patch
import os
import pytest

from src.services.emergency_workflow import generate_emergency, accept_emergency
from src.solvers.fet_periods import _document, _read_result, Unit
from tests.services.test_emergency_day_repair import MemoryManager
from tests.services.test_emergency_gel_parallel import school


def test_periods_output_requires_complete_unique_in_domain_activities(tmp_path):
    units = [Unit((0,), "Monday", {("teacher","PrivateTeacher")}, {1, 2}, 1),
             Unit((1,), "Monday", {("room","PrivateRoom")}, {2}, 2)]
    xml = _document(units, ["Monday"], 3, 2)
    assert b"Private" not in xml
    path = tmp_path / "activities.xml"
    def row(k, d="Monday", h=2):
        return f"<Activity><Id>{k}</Id><Day>{d}</Day><Hour>{h}</Hour></Activity>"
    def parse(rows):
        path.write_text("<Activities>" + rows + "</Activities>")
        return _read_result(path, units)
    assert parse(row(2) + row(1, h=1)) == [1, 2]
    for rows in [row(1), row(1)+row(1), row(2)+row(3), row(1)+row(2,h=1), row(1)+row(2,"Friday")]:
        with pytest.raises(ValueError):
            parse(rows)


def test_unknown_or_missing_fet_cannot_run_cp_sat_or_save():
    data = school()
    manager = MemoryManager(data)
    original = data.model_dump_json()
    with patch("src.services.fet_comparison.detect", return_value={"available": False, "message": "missing"}), \
         patch("src.services.emergency_workflow.optimize_day_model", side_effect=AssertionError("No fallback")):
        for engine in ["fet", "unknown"]:
            answer = generate_emergency(dict(day="Monday", solver_engine=engine), manager, save=True)
            assert not answer["saved"] and "emergency_plan" not in answer and answer["errors"]
    assert data.model_dump_json() == original


@pytest.mark.skipif(not os.getenv("SSA_TEST_FET_CLI"), reason="Requires local FET CLI")
def test_external_fet_retimes_repeated_parallel_lessons_without_cp_sat():
    data = school()
    data.solver_rules.fet_executable = os.environ["SSA_TEST_FET_CLI"]
    original = data.base_schedule.model_dump_json()
    manager = MemoryManager(data)
    with patch("src.services.emergency_workflow.optimize_day_model", side_effect=AssertionError("No fallback")):
        answer = generate_emergency(dict(day="Monday", solver_engine="fet", time_budget_seconds=8,
            absent_teacher_periods={"TLAT": [2, 3], "TECON": [1, 2]}), manager)
    assert answer["status"] == "ok", answer.get("errors")
    assert answer["solver_execution"]["engine"] == "FET" and answer["solver_execution"]["cp_sat_calls"] == 0
    assert answer["solver_status"] == "FEASIBLE" and not answer["saved"]
    assert answer["emergency_plan"]["validation"]["moved_surviving_lessons"] == 6
    assert accept_emergency(answer, manager)["saved"]
    assert manager.data.base_schedule.model_dump_json() == original


def test_gap_free_teacher_requires_an_unbroken_window_and_gets_real_fet_constraint():
    from types import SimpleNamespace
    from xml.etree import ElementTree as ET
    from src.services.emergency_diagnostics import teacher_capacity_diagnostics
    from src.solvers.fet_periods import _gap_limits
    from src.data_models import SchoolScheduleInput
    data = SchoolScheduleInput(schedule_frame=dict(days=["Monday"], periods_per_day=7),
        teachers=[dict(id="t", name="T")],
        constraints=[dict(id="g", scope="teacher", teacher_id="t", is_hard=True,
                          constraint_type="teacher_max_gaps", desired_gaps=0)],
        solver_rules=dict(enforce_max_continuous=False))
    entry = SimpleNamespace(teacher_id="t", co_teacher_id=None)
    valid = [0,2,3,4,5,6]
    built = SimpleNamespace(fixed_count=0, entries=[entry]*6,
        options={i: [(0, pi, None) for pi in valid] for i in range(6)},
        option_entries={(i, pi): entry for i in range(6) for pi in valid})
    messages = teacher_capacity_diagnostics(data, built, "Monday")
    assert any("5 διαδοχικές" in m for m in messages)
    units = [Unit((0,), "Monday", {("teacher","t")}, {1,2}, 1)]
    xml = ET.fromstring(_document(units, ["Monday"], 7, None, _gap_limits(data, "Monday")))
    rule = xml.find(".//ConstraintTeacherMaxGapsPerDay")
    assert rule.findtext("Max_Gaps") == "0"
    assert rule.findtext("Teacher") == xml.findtext("./Activities_List/Activity/Teacher")
    data.constraints = []
    data.solver_rules.enforce_max_continuous = True
    data.solver_rules.max_continuous_hours = 3
    assert any("πολύ 5" in m for m in teacher_capacity_diagnostics(data, built, "Monday"))


@pytest.mark.skipif(not os.getenv("SSA_TEST_FET_CLI"), reason="Requires local FET CLI")
def test_fet_checks_intact_day_without_rearranging_free_period_absence():
    data = school()
    data.solver_rules.fet_executable = os.environ["SSA_TEST_FET_CLI"]
    original = data.base_schedule.model_dump_json()
    manager = MemoryManager(data)
    for options in ({}, {"absent_teacher_periods": {"TLAT": [1]}}):
        answer = generate_emergency(dict(day="Monday", solver_engine="fet",
                                         time_budget_seconds=8, **options), manager)
        assert answer["status"] == "ok", answer.get("errors")
        assert answer["solver_execution"]["engine"] == "FET"
        assert answer["solver_execution"]["trials"] == 1
        assert answer["emergency_plan"]["validation"]["moved_surviving_lessons"] == 0
        assert data.base_schedule.model_dump_json() == original
