"""Mocked explicit optimizer proves draft/locks and cancellation persistence semantics."""
from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.services.action_executor import ActionExecutionResult
from src.services.schedule_editor_optimizer import optimize_editor_payload
from src.services.schedule_editor_workflow import editor_schedule_payload
from src.services.school_data_store import SchoolDataStore
from test_schedule_editor_workflow import sample


class EditorOptimizerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.previous=Path.cwd(); os.chdir(self.temp.name)
        raw=sample(); revision=SchoolDataStore("school_data.json").write(raw,"missing")
        self.value={"source_data":raw,"source_kind":"base","expected_revision":revision,
            "schedule":raw["base_schedule"],"edit_scope":"week","action":"optimize","save":False,
            "moves":[{"assignment_id":"M","entry_index":0,"day":"Monday","period":2,"scope":"section"}]}
        moved=editor_schedule_payload(dict(self.value,action="move",move=self.value["moves"][0]))
        self.assertEqual(moved["status"],"ok",moved); self.value["schedule"]=moved["schedule"]
        self.before={p.name:p.read_bytes() for p in Path().iterdir() if p.is_file()}

    def tearDown(self): os.chdir(self.previous); self.temp.cleanup()

    def test_exact_current_draft_is_solver_incumbent_and_preview_writes_nothing(self):
        def solve(context,data,result,**options):
            self.assertEqual(data.base_schedule.model_dump(mode="json"),self.value["schedule"])
            self.assertEqual(data.solver_rules.enforce_assignment_coverage,
                             self.value["source_data"]["solver_rules"]["enforce_assignment_coverage"])
            locked=options["replanning_request"].locked_entries
            self.assertEqual([(e.assignment_id,e.slot.period) for e in locked],[("M",2)])
            self.assertIsNotNone(context.get_validation_issues(input_data=data))
            return data,result,True
        with patch("src.services.timetable_agent_control._run_solver",side_effect=solve), \
             patch("src.services.timetable_agent_control.StateManager",side_effect=AssertionError("NO STATE MANAGER")):
            result=optimize_editor_payload(self.value)
        self.assertEqual(result["status"],"ok",result)
        self.assertEqual(result["base_schedule"],self.value["schedule"])
        self.assertEqual({p.name:p.read_bytes() for p in Path().iterdir() if p.is_file()},self.before)
        self.assertFalse(Path("schedule_archives").exists())

    def test_rejected_result_and_nonweekly_requests_preserve_draft(self):
        before=deepcopy(self.value)
        def bad(context,data,result,**options):
            data.base_schedule.entries_for_assignment("M")[0].slot.period=3
            return data,ActionExecutionResult(),True
        with patch("src.services.timetable_agent_control._run_solver",side_effect=bad):
            result=optimize_editor_payload(self.value)
        self.assertEqual(result["status"],"error",result); self.assertIn("κλειδωμένη",result["errors"][0])
        with patch("src.services.timetable_agent_control._run_solver",side_effect=AssertionError("NO SOLVER")):
            for addition in [dict(save=True),dict(source_kind="emergency"),dict(moves=[])]:
                self.assertEqual(optimize_editor_payload(dict(self.value,**addition))["status"],"error")
        self.assertEqual(self.value,before)
        self.assertEqual({p.name:p.read_bytes() for p in Path().iterdir() if p.is_file()},self.before)


if __name__=="__main__": unittest.main()
