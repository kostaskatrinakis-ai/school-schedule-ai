from contextlib import closing
"""Synthetic scoped editor regression; no solver or production input."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import load_workbook
from src.data_models import SchoolScheduleInput
from src.services.schedule_editor_workflow import editor_schedule_payload
from src.services.school_data_store import SchoolDataStore, revision


def sample():
    requirements = [dict(id="M", teacher_id="T1", subject_id="MATH", section_id="OPAQUE_A", hours_per_week=2),
                    dict(id="H", teacher_id="T2", subject_id="HISTORY", section_id="OPAQUE_A", hours_per_week=2),
                    dict(id="FR", teacher_id="T3", subject_id="FRENCH", section_id="OPAQUE_GROUP", hours_per_week=1)]
    def row(r, slots):
        return {"requirement_id": r["id"], "entries": [dict(assignment_id=r["id"], teacher_id=r["teacher_id"],
            subject_id=r["subject_id"], section_id=r["section_id"], slot=dict(day=d, period=p)) for d,p in slots]}
    data = SchoolScheduleInput.model_validate({
        "school_name": "Συνθετικός έλεγχος editor", "schedule_frame": {"days": ["Monday", "Tuesday"], "periods_per_day": 3},
        "teachers": [dict(id=f"T{i}", name=f"Εκπαιδευτικός {i}") for i in range(1,4)],
        "subjects": [dict(id=i, name=n) for i,n in [("MATH","Μαθηματικά"),("HISTORY","Ιστορία"),("FRENCH","Γαλλικά")]],
        "sections": [dict(id="OPAQUE_A", name="Α1", grade="1", count=25), dict(id="OPAQUE_B", name="Α2", grade="1", count=25),
            dict(id="OPAQUE_GROUP", name="Α1+Α2 (Γαλλικά)", grade="1", count=25, is_teaching_group=True,
                member_section_ids=["OPAQUE_A","OPAQUE_B"], member_student_counts={"OPAQUE_A":13,"OPAQUE_B":12}, group_subject_ids=["FRENCH"])],
        "teaching_requirements": requirements,
        "base_schedule": {"scheduled_assignments": [row(requirements[0],[("Monday",1),("Tuesday",2)]),
            row(requirements[1],[("Monday",2),("Tuesday",1)]), row(requirements[2],[("Tuesday",3)])]},
        "constraints": [], "solver_rules": {"enforce_min_daily_periods": False, "min_daily_periods": 0,
            "enforce_teacher_daily_presence": False, "avoid_student_gaps": False},
        "wordpress_publish": {"application_password": "SYNTHETIC_PRIVATE_SENTINEL"}})
    data.sync_legacy_from_core()
    raw = data.model_dump(mode="json")
    raw["assignments"] = [a.model_dump(mode="json") for a in data.assignments]
    return raw


class ScheduleEditorWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.previous = Path.cwd(); os.chdir(self.temp.name)
        self.data = sample(); self.store = SchoolDataStore("school_data.json")
        self.revision = self.store.write(self.data, "missing")
        self.before = self.bytes()
        self.payload = {"source_data": deepcopy(self.data), "source_kind": "base", "expected_revision": self.revision,
                        "schedule": deepcopy(self.data["base_schedule"]), "edit_scope": "day", "day": "Monday"}
        self.solver = patch("src.services.timetable_agent_control._run_solver", side_effect=AssertionError("NO SOLVER"))
        self.solver.start(); self.addCleanup(self.solver.stop)

    def tearDown(self): os.chdir(self.previous); self.temp.cleanup()
    def bytes(self): return {name: Path(name).read_bytes() for name in ["school_data.json", "app_data.sqlite3"]}
    def move(self, **overrides):
        value = dict(self.payload, action="move", move={"assignment_id":"M", "entry_index":0,"day":"Monday","period":2,"scope":"section"})
        value.update(overrides); result = editor_schedule_payload(value)
        self.assertEqual(result["status"], "ok", result); return result
    def period(self, schedule, rid, day):
        return next(e["slot"]["period"] for a in schedule["scheduled_assignments"] if a["requirement_id"] == rid
                    for e in a["entries"] if e["slot"]["day"] == day)

    def test_day_swap_is_pure_and_preserves_other_day_and_groups(self):
        result = self.move(); s = result["schedule"]
        self.assertEqual(self.period(s,"M","Monday"),2); self.assertEqual(self.period(s,"H","Monday"),1)
        for rid,period in [("M",2),("H",1),("FR",3)]: self.assertEqual(self.period(s,rid,"Tuesday"),period)
        self.assertEqual(self.bytes(),self.before)
        self.assertEqual(self.payload["schedule"],self.data["base_schedule"])

    def test_cross_day_and_tampered_other_day_reject_without_writes_or_output(self):
        value=dict(self.payload,action="move",move={"assignment_id":"M","entry_index":0,"day":"Tuesday","period":2})
        self.assertEqual(editor_schedule_payload(value)["status"],"error")
        changed=deepcopy(self.payload["schedule"]); changed["scheduled_assignments"][0]["entries"][1]["slot"]["period"]=3
        for action in ["save","export"]:
            result=editor_schedule_payload(dict(self.payload,action=action,schedule=changed,output_path="bad.xlsx"))
            self.assertEqual(result["status"],"error",result)
        self.assertFalse(Path("bad.xlsx").exists()); self.assertEqual(self.bytes(),self.before)

    def test_export_uses_draft_day_and_frozen_labels_repeat_without_state_write(self):
        schedule=self.move()["schedule"]
        for index in range(2):
            result=editor_schedule_payload(dict(self.payload,action="export",schedule=schedule,is_draft=True,output_path=f"draft{index}.xlsx"))
            self.assertEqual(result["status"],"ok",result)
            book=load_workbook(result["output_path"]); self.addCleanup(book.close)
            text="\n".join(str(c.value or "") for s in book for row in s for c in row)
            self.assertIn("Μη αποθηκευμένο draft",text); self.assertIn("Δευτέρα",text)
            self.assertNotIn("Τρίτη",text); self.assertNotIn("SYNTHETIC_PRIVATE_SENTINEL",text)
            report=book["Συνολικό Εκπαιδευτικών"]
            row=next(row for row in report if row[0].value=="Εκπαιδευτικός 1")
            self.assertIsNone(row[1].value); self.assertIn("Μαθηματικά",row[2].comment.text)
        self.assertEqual(self.bytes(),self.before)

    def test_save_reload_preserves_records_week_and_sqlite_mirror(self):
        schedule=self.move()["schedule"]
        saved=editor_schedule_payload(dict(self.payload,action="save",schedule=schedule))
        self.assertEqual(saved["status"],"ok",saved); self.assertTrue(saved["saved"])
        restored=json.loads(Path("school_data.json").read_text())
        self.assertEqual(restored["base_schedule"],schedule)
        for key in self.data.keys()-{"base_schedule","assignments"}: self.assertEqual(restored[key],self.data[key],key)
        for left,right in zip(restored["assignments"],self.data["assignments"]):
            self.assertEqual({k:v for k,v in left.items() if k!="schedule_entries"}, {k:v for k,v in right.items() if k!="schedule_entries"})
        with closing(sqlite3.connect("app_data.sqlite3")) as db, db:
            mirror=json.loads(db.execute("select value_json from app_documents where key='school_data'").fetchone()[0])
        self.assertEqual(mirror,restored)
        before=self.bytes()
        self.payload.update(source_data=restored,expected_revision=saved["expected_revision"],schedule=restored["base_schedule"])
        result=editor_schedule_payload(dict(self.payload,action="export",is_draft=False,output_path="saved.xlsx"))
        self.assertEqual(result["status"],"ok",result); self.assertEqual(self.bytes(),before)

    def test_stale_revision_rejects_save_but_draft_still_exports(self):
        schedule=self.move()["schedule"]
        changed=deepcopy(self.data); changed["teachers"][0]["name"]="Νέο όνομα"
        self.store.write(changed,self.revision); before=self.bytes()
        self.assertEqual(editor_schedule_payload(dict(self.payload,action="save",schedule=schedule))["status"],"error")
        result=editor_schedule_payload(dict(self.payload,action="export",schedule=schedule,is_draft=True,output_path="old-source.xlsx"))
        self.assertEqual(result["status"],"ok",result)
        book=load_workbook(result["output_path"]); self.addCleanup(book.close)
        text="\n".join(str(c.value or "") for s in book for row in s for c in row)
        self.assertNotIn("Νέο όνομα",text); self.assertIn("Εκπαιδευτικός 1",text); self.assertEqual(self.bytes(),before)

    def test_conflicting_save_preserves_draft_and_both_stores(self):
        changed=deepcopy(self.payload["schedule"]); changed["scheduled_assignments"][0]["entries"][0]["slot"]["period"]=2
        result=editor_schedule_payload(dict(self.payload,action="save",schedule=changed))
        self.assertEqual(result["status"],"error",result); self.assertEqual(self.bytes(),self.before)
        self.assertEqual(changed["scheduled_assignments"][0]["entries"][0]["slot"]["period"],2)

    def test_noop_and_invalid_entry_do_not_change_source(self):
        result=self.move(move={"assignment_id":"M","entry_index":0,"day":"Monday","period":1})
        self.assertEqual(result["schedule"],self.payload["schedule"])
        result=editor_schedule_payload(dict(self.payload,action="move",move={"assignment_id":"M","entry_index":99,"day":"Monday","period":2}))
        self.assertEqual(result["status"],"error"); self.assertEqual(self.bytes(),self.before)

    def test_teacher_axis_swaps_across_classes_without_implicit_section_swap(self):
        raw=deepcopy(self.data); raw.pop("assignments",None)
        raw["teaching_requirements"][1].update(teacher_id="T1",section_id="OPAQUE_B")
        for entry in raw["base_schedule"]["scheduled_assignments"][1]["entries"]:
            entry.update(teacher_id="T1",section_id="OPAQUE_B")
        value=dict(self.payload,source_data=raw,schedule=raw["base_schedule"],action="move")
        move={"assignment_id":"M","entry_index":0,"day":"Monday","period":2}
        swapped=editor_schedule_payload(dict(value,move=dict(move,scope="teacher")))
        self.assertEqual(swapped["status"],"ok",swapped); self.assertEqual(swapped["validation"],[])
        self.assertEqual(self.period(swapped["schedule"],"H","Monday"),1)
        section=editor_schedule_payload(dict(value,move=dict(move,scope="section")))
        self.assertEqual(self.period(section["schedule"],"H","Monday"),2)
        self.assertTrue(section["validation"]); self.assertEqual(self.bytes(),self.before)

    def test_weekly_unplaced_hour_keeps_every_other_lesson_and_day_scope_rejects_it(self):
        draft=deepcopy(self.data["base_schedule"])
        draft["scheduled_assignments"][0]["entries"].pop(0)
        value=dict(self.payload,action="move",schedule=draft,edit_scope="week",
            move={"assignment_id":"M","entry_index":1,"day":"Monday","period":2})
        result=editor_schedule_payload(value)
        self.assertEqual(result["status"],"ok",result)
        self.assertEqual(result["schedule"]["scheduled_assignments"][1],draft["scheduled_assignments"][1])
        self.assertTrue(result["validation"])
        self.assertEqual(editor_schedule_payload(dict(value,edit_scope="day"))["status"],"error")
        self.assertEqual(editor_schedule_payload(dict(value,move=dict(value["move"],entry_index=2)))["status"],"error")
        self.assertEqual(self.bytes(),self.before)

    def test_selected_emergency_day_move_save_and_export_preserve_regular_week(self):
        from src.data_models import EmergencyPlan
        from src.services.emergency_occurrences import schedule_of, source_digest
        data=SchoolScheduleInput.model_validate(self.data)
        schedule=schedule_of([e for e in data.base_schedule.entries() if e.slot.day.value=="Monday"])
        plan=EmergencyPlan(id="SELECTED",day="Monday",format_version=3,source_digest=source_digest(data),
            solver_status="FEASIBLE",repaired_schedule=schedule)
        raw=deepcopy(self.data); raw["emergency_plans"]=[plan.model_dump(mode="json")]
        new_revision=self.store.write(raw,self.revision); before=self.bytes()
        value=dict(self.payload,source_data=raw,source_kind="emergency",plan_id="SELECTED",
            expected_revision=new_revision,schedule=plan.repaired_schedule.model_dump(mode="json"))
        moved=editor_schedule_payload(dict(value,action="move",move={"assignment_id":"M","entry_index":0,"day":"Monday","period":2}))
        self.assertEqual(moved["status"],"ok",moved); self.assertEqual(self.bytes(),before)
        saved=editor_schedule_payload(dict(value,action="save",schedule=moved["schedule"]))
        self.assertEqual(saved["status"],"ok",saved)
        restored=json.loads(Path("school_data.json").read_text())
        self.assertEqual(restored["base_schedule"],self.data["base_schedule"])
        self.assertEqual(restored["teaching_requirements"],self.data["teaching_requirements"])
        self.assertEqual(restored["emergency_plans"][0]["repaired_schedule"],moved["schedule"])
        self.assertTrue(restored["emergency_plans"][0]["validation"]["manual_edit"])
        before=self.bytes()
        exported=editor_schedule_payload(dict(value,action="export",schedule=moved["schedule"],output_path="emergency.xlsx",is_draft=True))
        self.assertEqual(exported["status"],"ok",exported); self.assertEqual(self.bytes(),before)

    def support_absence_payload(self, closed_room=False):
        from src.data_models import EmergencyPlan
        from src.services.emergency_occurrences import schedule_of, source_digest
        raw=deepcopy(self.data)
        raw["teachers"].append({"id":"EAE","name":"ΕΑΕ","is_special_education":True})
        raw["teaching_requirements"][0].update(co_teacher_id="EAE",is_co_teaching=True)
        if closed_room:
            raw["rooms"]=[{"id":"CLOSED","name":"Κλειστή αίθουσα","capacity":25,"usage_mode":"general"}]
            raw["teaching_requirements"][0]["room_id"]="CLOSED"
        for entry in raw["base_schedule"]["scheduled_assignments"][0]["entries"]:
            entry.update(co_teacher_id="EAE")
            if closed_room: entry["room_id"]="CLOSED"
        # Avoid legacy copies describing a different support identity.
        raw.pop("assignments",None)
        data=SchoolScheduleInput.model_validate(raw)
        schedule=schedule_of([e.model_copy(update={"co_teacher_id":None,"room_id":None}) if e.co_teacher_id=="EAE" else e
                              for e in data.base_schedule.entries() if e.slot.day.value=="Monday"])
        plan=EmergencyPlan(id="SUPPORT_ABSENT",day="Monday",format_version=3,source_digest=source_digest(data),
            solver_status="FEASIBLE",absent_teacher_ids=["EAE"],unavailable_room_ids=["CLOSED"] if closed_room else [],repaired_schedule=schedule)
        raw["emergency_plans"]=[plan.model_dump(mode="json")]
        native=deepcopy(plan.repaired_schedule.model_dump(mode="json"))
        for row in native["scheduled_assignments"]:
            for entry in row["entries"]:
                for key in ["assignment_id","teacher_id","subject_id","section_id","co_teacher_id","room_id"]: entry.pop(key,None)
        current_revision=self.store.write(raw,self.revision)
        return dict(self.payload,action="move",source_data=raw,source_kind="emergency",plan_id=plan.id,schedule=native,
                   expected_revision=current_revision,
                   move={"assignment_id":"M","entry_index":0,"day":"Monday","period":2})

    def test_actual_emergency_support_is_not_reintroduced_from_requirement(self):
        value=self.support_absence_payload()
        result=editor_schedule_payload(value)
        self.assertEqual(result["status"],"ok",result)
        self.assertTrue(all(e.get("co_teacher_id") is None for row in result["schedule"]["scheduled_assignments"] for e in row["entries"]))
        self.assertTrue(all(e.get("room_id") is None for row in result["schedule"]["scheduled_assignments"] for e in row["entries"]))
        self.assertEqual(result["validation"],[])

    def test_missing_actual_emergency_room_stays_missing_and_invalid_identity_cannot_save(self):
        value=self.support_absence_payload(closed_room=True); before=self.bytes()
        moved=editor_schedule_payload(value)
        self.assertEqual(moved["status"],"ok",moved)
        self.assertTrue(all(e.get("room_id") is None for row in moved["schedule"]["scheduled_assignments"] for e in row["entries"]))
        self.assertTrue(moved["validation"])
        saved=editor_schedule_payload(dict(value,action="save",schedule=moved["schedule"]))
        self.assertEqual(saved["status"],"error",saved); self.assertEqual(self.bytes(),before)

    def test_native_regular_nil_fields_preserve_other_day_before_requirement_fallback(self):
        raw=deepcopy(self.data); raw.pop("assignments",None)
        raw["teachers"].append({"id":"EAE","name":"ΕΑΕ","is_special_education":True})
        raw["teaching_requirements"][0].update(co_teacher_id="EAE",is_co_teaching=True)
        native=deepcopy(raw["base_schedule"])
        for row in native["scheduled_assignments"]:
            for entry in row["entries"]:
                for key in ["assignment_id","teacher_id","subject_id","section_id","co_teacher_id","room_id"]: entry.pop(key,None)
        value=dict(self.payload,action="move",source_data=raw,schedule=native,
            move={"assignment_id":"M","entry_index":0,"day":"Monday","period":2})
        result=editor_schedule_payload(value)
        self.assertEqual(result["status"],"ok",result)
        tuesday=[e for row in result["schedule"]["scheduled_assignments"] for e in row["entries"] if e["slot"]["day"]=="Tuesday"]
        original=[e for row in raw["base_schedule"]["scheduled_assignments"] for e in row["entries"] if e["slot"]["day"]=="Tuesday"]
        self.assertEqual(tuesday,original); self.assertEqual(self.bytes(),self.before)

    def test_legacy_emergency_teacher_axis_keeps_support_and_horizon_validation(self):
        from src.data_models import EmergencyPlan
        from src.services.emergency_occurrences import schedule_of, source_digest
        raw=deepcopy(self.data); raw.pop("assignments",None)
        raw["teachers"].append({"id":"EAE","name":"ΕΑΕ","is_special_education":True})
        raw["teaching_requirements"][0].update(co_teacher_id="EAE",is_co_teaching=True)
        raw["teaching_requirements"][1].update(teacher_id="EAE",section_id="OPAQUE_B")
        for row in raw["base_schedule"]["scheduled_assignments"]:
            for entry in row["entries"]:
                if row["requirement_id"]=="M": entry["co_teacher_id"]="EAE"
                if row["requirement_id"]=="H": entry.update(teacher_id="EAE",section_id="OPAQUE_B")
        data=SchoolScheduleInput.model_validate(raw)
        legacy=schedule_of([e.model_copy(update={"co_teacher_id":None}) for e in data.base_schedule.entries() if e.slot.day.value=="Monday"])
        plan=EmergencyPlan(id="LEGACY",day="Monday",format_version=1,source_digest=source_digest(data),
            solver_status="FEASIBLE",repaired_schedule=legacy)
        raw["emergency_plans"]=[plan.model_dump(mode="json")]
        native=deepcopy(legacy.model_dump(mode="json"))
        for row in native["scheduled_assignments"]:
            for entry in row["entries"]: entry.pop("co_teacher_id",None)
        value=dict(self.payload,action="move",source_data=raw,source_kind="emergency",plan_id=plan.id,schedule=native,
            move={"assignment_id":"M","entry_index":0,"day":"Monday","period":2,"scope":"teacher"})
        moved=editor_schedule_payload(value)
        self.assertEqual(moved["status"],"ok",moved)
        self.assertTrue(any("όριο" in error for error in moved["validation"]))
        self.assertEqual(self.period(moved["schedule"],"H","Monday"),1)
        self.assertEqual(moved["schedule"]["scheduled_assignments"][0]["entries"][0]["co_teacher_id"],"EAE")
        self.assertEqual(self.bytes(),self.before)


if __name__ == "__main__": unittest.main()
