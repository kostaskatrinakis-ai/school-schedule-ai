"""Synthetic atomic drop, scoped optimization and unscheduled draft tests."""
from copy import deepcopy
from pathlib import Path
import os,tempfile,unittest
from unittest.mock import patch
from src.data_models import SchoolScheduleInput,ReplanningRequest,Day
from src.services.schedule_editor_optimizer import optimize_editor_payload
from src.services.schedule_editor_workflow import editor_schedule_payload,_outside
from src.services.school_data_store import SchoolDataStore
from test_schedule_editor_workflow import sample

class EditorAdjustmentRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.previous=Path.cwd();os.chdir(self.temp.name)
        self.raw=sample()
        # This fixture tests occurrence locks; its two History periods share a day.
        self.raw['solver_rules']['enforce_different_days_for_short_subjects']=False
        revision=SchoolDataStore("school_data.json").write(self.raw,"missing")
        self.move=dict(assignment_id="M",entry_index=0,day="Monday",period=2,scope="section")
        self.value=dict(source_data=self.raw,source_kind="base",expected_revision=revision,
            schedule=self.raw["base_schedule"],edit_scope="week",save=False,
            move=self.move,moves=[self.move],lock_mode="all")
        self.before=self.bytes()
    def bytes(self):return {p.name:p.read_bytes() for p in Path().iterdir() if p.is_file()}
    def tearDown(self):os.chdir(self.previous);self.temp.cleanup()
    def test_confirmed_move_enters_real_optimizer_path_without_manual_save(self):
        def solve(context,data,result,**kw):
            entries=data.base_schedule.entries_for_assignment("M")
            self.assertEqual(entries[0].slot.period,2)
            self.assertEqual(data.base_schedule.entries_for_assignment("H")[0].slot.period,1)
            self.assertFalse(kw["replanning_request"].affected_day_only)
            return data,result,True
        with patch("src.services.timetable_agent_control._run_solver",side_effect=solve),patch("src.services.timetable_agent_control.StateManager",side_effect=AssertionError("NO PRODUCTION MANAGER")):
            result=optimize_editor_payload(self.value)
        self.assertEqual(result["status"],"ok",result);self.assertFalse(result["saved"])
        self.assertEqual(self.bytes(),self.before);self.assertFalse(Path("schedule_archives").exists())
    def test_day_locks_every_other_occurrence_and_rejects_changed_result(self):
        value=dict(self.value,edit_scope="day",day="Monday")
        def solve(context,data,result,**kw):
            request=kw["replanning_request"];self.assertTrue(request.affected_day_only)
            self.assertEqual(_outside(request.base_schedule,"Monday"),_outside(SchoolScheduleInput.model_validate(self.raw).base_schedule,"Monday"))
            self.assertEqual(len([e for e in request.locked_entries if e.slot.day!=Day.MONDAY]),3)
            return data,result,True
        with patch("src.services.timetable_agent_control._run_solver",side_effect=solve):result=optimize_editor_payload(value)
        self.assertEqual(result["status"],"ok",result);self.assertEqual(result["edit_scope"],"day")
        def bad(context,data,result,**kw):
            data.base_schedule.entries_for_assignment("M")[1].slot.period=3
            return data,result,True
        with patch("src.services.timetable_agent_control._run_solver",side_effect=bad):result=optimize_editor_payload(value)
        self.assertEqual(result["status"],"error",result);self.assertIn("άλλη ημέρα",result["errors"][0])
        self.assertEqual(self.bytes(),self.before)
    def test_real_optimizer_solves_move_with_week_and_day_scope(self):
        from src.solvers.ortools_adapter import ORToolsSolverAdapter
        def solve(context,data,result,**kw):
            solved=ORToolsSolverAdapter().solve(data,replanning_request=kw["replanning_request"],max_time_seconds=2,random_seed=4)
            self.assertTrue(solved.feasible,solved.diagnostics)
            data.base_schedule=solved.schedule
            return data,result,True
        for scope in ["week","day"]:
            with patch("src.services.timetable_agent_control._run_solver",side_effect=solve):
                result=optimize_editor_payload(dict(self.value,edit_scope=scope,day="Monday"))
            self.assertEqual(result["status"],"ok",result)
            entry=next(a for a in result["base_schedule"]["scheduled_assignments"] if a["requirement_id"]=="M")["entries"][0]
            self.assertEqual((entry["slot"]["day"],entry["slot"]["period"]),("Monday",2))
        self.assertEqual(self.bytes(),self.before)

    def test_solver_failure_and_invalid_lock_keep_input_and_files(self):
        before=deepcopy(self.value)
        with patch("src.services.timetable_agent_control._run_solver",side_effect=RuntimeError("Synthetic solver failure")):
            self.assertEqual(optimize_editor_payload(self.value)["status"],"error")
        with patch("src.services.timetable_agent_control._run_solver",side_effect=AssertionError("NO SOLVER")):
            self.assertEqual(optimize_editor_payload(dict(self.value,lock_mode="invalid"))["status"],"error")
        self.assertEqual(self.value,before);self.assertEqual(self.bytes(),self.before)
    def test_offgrid_is_only_a_draft_and_requirement_hours_are_retained(self):
        value=dict(self.value,action="unplace")
        result=editor_schedule_payload(value);self.assertEqual(result["status"],"ok",result)
        self.assertEqual(len(next(a for a in result["schedule"]["scheduled_assignments"] if a["requirement_id"]=="M")["entries"]),1)
        self.assertEqual(self.raw["teaching_requirements"][0]["hours_per_week"],2)
        self.assertEqual(self.bytes(),self.before)
        self.assertEqual(editor_schedule_payload(dict(value,edit_scope="day",day="Monday"))["status"],"error")
    def test_real_synthetic_solvers_preserve_outside_days(self):
        from src.solvers.ortools_adapter import ORToolsSolverAdapter
        from src.solvers.greedy_adapter import GreedySolverAdapter
        data=SchoolScheduleInput.model_validate(self.raw)
        data.solver_rules.solver_workers=1
        outside=[e for e in data.base_schedule.entries() if e.slot.day!=Day.MONDAY]
        request=ReplanningRequest(base_schedule=data.base_schedule,affected_day=Day.MONDAY,
            locked_entries=outside,affected_day_only=True)
        for solver in [ORToolsSolverAdapter(),GreedySolverAdapter()]:
            result=solver.solve(data,replanning_request=request,max_time_seconds=2,random_seed=4)
            self.assertTrue(result.feasible,result.diagnostics)
            self.assertEqual(_outside(result.schedule,"Monday"),_outside(data.base_schedule,"Monday"))
        self.assertEqual(self.bytes(),self.before)
