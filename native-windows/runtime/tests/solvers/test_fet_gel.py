"""Direct weekly FET translation for the same anonymous school as the GEL workflow."""
from collections import Counter, defaultdict
import os
from xml.etree import ElementTree as ET

import pytest

from src.data_models import SchoolScheduleInput, Teacher
from src.services.schedule_quality import hard_schedule_errors
from src.solvers.fet_adapter import FETSolverAdapter
from src.solvers.fet_capabilities import fet_capabilities
from src.solvers.fet_xml import export_fet
from src.state_manager import StateManager
from tests.services.test_gel_workflow import complete_school


@pytest.fixture
def gel(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    data = complete_school(StateManager())
    raw = data.model_dump(mode="json")
    raw["constraints"] = [
        dict(scope="teacher", teacher_id="05", constraint_type="teacher_day_off", day="Tuesday"),
        dict(scope="teacher", teacher_id="04.01", constraint_type="unavailable", day="Monday", periods=[1, 2]),
        dict(scope="teacher", teacher_id="06", constraint_type="teacher_max_period", max_period=6),
        dict(scope="room", room_id="lab", constraint_type="room_unavailable", day="Wednesday", period=1),
    ]
    return SchoolScheduleInput.model_validate(raw)


def test_subgroups_are_shared_and_six_hours_cover_every_day(gel, tmp_path):
    path = tmp_path / "school.fet"
    before = gel.model_dump_json()
    mapping = export_fet(gel, path)
    assert len(mapping) == 242
    tree = ET.parse(path)
    year = tree.find("./Students_List/Year")
    assert int(year.findtext("Number_of_Students")) == 168
    groups = {g.findtext("Name"): {s.findtext("Name"): int(s.findtext("Number_of_Students"))
                                  for s in g.findall("Subgroup")} for g in year.findall("Group")}
    for section in gel.sections:
        assert sum(groups[section.id].values()) == section.count
        for sid, count in section.member_student_counts.items():
            assert sum(n for key, n in groups[section.id].items() if key in groups[sid]) == count
    windows = tree.findall(".//ConstraintActivitiesOccupyMaxTimeSlotsFromSelection")
    assert sorted(int(row.findtext("Max_Number_of_Occupied_Time_Slots")) for row in windows) == [1, 2, 2, 5, 18]
    minimums = tree.findall(".//ConstraintActivitiesOccupyMinTimeSlotsFromSelection")
    by_req = defaultdict(set)
    for node in minimums:
        ids = {mapping[a.text]["requirement_id"] for a in node.findall("Activity_Id")}
        assert len(ids) == 1
        days = {a.text for a in node.findall("Selected_Time_Slot/Selected_Day")}
        assert len(days) == 1 and node.findtext("Min_Number_of_Occupied_Time_Slots") == "1"
        by_req[ids.pop()].update(days)
    assert by_req == {r.id: {d.value for d in gel.days} for r in gel.teaching_requirements if r.hours_per_week == 6}
    assert gel.model_dump_json() == before


@pytest.mark.parametrize("missing", ["pupils", "lesson"])
def test_indeterminate_pupils_or_missing_lesson_refuse_export(gel, tmp_path, missing):
    if missing == "pupils":
        group = next(s for s in gel.sections if s.is_teaching_group)
        group.member_student_numbers.clear()
    else:
        gel.assignments.pop()
        gel.sync_core_from_legacy()
    assert not fet_capabilities(gel, probe=False)["supported"]
    with pytest.raises(ValueError):
        export_fet(gel, tmp_path / "incomplete.fet")
    assert not (tmp_path / "incomplete.fet").exists()


@pytest.mark.skipif(not os.getenv("SSA_TEST_FET_CLI"), reason="Requires local FET 7.x")
@pytest.mark.parametrize("variant", ["strict", "one_maths_teacher", "two_teachers_for_six_hours"])
def test_direct_fet_schedules_all_pupils_from_an_empty_grid(gel, tmp_path, variant):
    if variant == "one_maths_teacher":
        for req in gel.assignments:
            if req.subject_id == "OP_MATH_GEL" and req.section_id.endswith("_economics"):
                req.teacher_id = "03_1"
    if variant == "two_teachers_for_six_hours":
        req = next(a for a in gel.assignments if a.section_id == "Γ1" and a.subject_id == "GLOS_GEL")
        req.hours_per_week = 3
        gel.teachers.append(Teacher(id="EXTRA", name="Πρόσθετος φιλόλογος", specialty="ΠΕ02"))
        gel.assignments.append(req.model_copy(update={"id": "R_EXTRA", "teacher_id": "EXTRA"}))
    gel.sync_core_from_legacy()
    gel.solver_rules.fet_executable = os.environ["SSA_TEST_FET_CLI"]
    gel.solver_rules.solver_engine = "fet"
    assert not gel.base_schedule.entries()
    result = FETSolverAdapter().solve(gel, max_time_seconds=12, run_root=tmp_path)
    assert result.feasible, result.diagnostics
    assert len(result.schedule.entries()) == 242
    assert hard_schedule_errors(gel, result.schedule) == []
    assert not gel.base_schedule.entries()
    sections = {s.id: s for s in gel.sections}
    pupils = defaultdict(set)
    days = Counter()
    for e in result.schedule.entries():
        s = sections[e.section_id]
        if s.id == "Γ1" and e.subject_id == "GLOS_GEL":
            days[e.slot.day] += 1
        for base, nums in (s.member_student_numbers if s.is_teaching_group else {s.id: range(1, s.count+1)}).items():
            for n in nums:
                slot = e.slot.day, e.slot.period
                assert slot not in pupils[base, n]
                pupils[base, n].add(slot)
    assert sorted(days.values()) == [1, 1, 1, 1, 2]
    assert len(pupils) == 168
    for (base, _), slots in pupils.items():
        assert len(slots) == (32 if base.startswith("Γ") else 35)
