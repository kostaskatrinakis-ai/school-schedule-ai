"""End-to-end checks using anonymous, locally generated GEL data."""
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.data_models import Assignment, SchoolScheduleInput, Section, Teacher, Room
from src.services.assignment_audit import build_assignment_audit
from src.services.gel_groups import control, gel_plans
from src.services.gel_validation import checks, schedule_errors
from src.services.input_validator import validate_school_input
from src.services.schedule_quality import hard_schedule_errors
from src.services.staffing_deficits import staffing_deficits
from src.services.timetable_agent_control import (
    apply_intent_payload, curriculum_coverage_payload, subject_curriculum_payload,
    generate_schedule_candidate, accept_schedule_candidate_payload, run_control_command,
)
from src.state_manager import StateManager

BASES = {"1":["Α1","Α2"], "2":["Β1","Β2"], "3":["Γ1","Γ2","Γ3"]}


def plan(grade, kind, rows):
    return dict(grade=grade, kind=kind, section_ids=BASES[grade], groups=[
        dict(track=track, name=grade+" "+track, shared=shared,
             members={sid: numbers for sid in BASES[grade]})
        for track,numbers,shared in rows])


def orientation():
    return plan("3", "orientation", [
        ("humanities","1-8",""), ("science","9-12","ΘΥ"), ("health","13-16","ΘΥ"),
        ("economics","17-24","")])


def setup(manager):
    assert control("school-type",dict(school_type="gel"),manager)["status"]=="ok"
    data = manager.data
    data.school_name = "Δοκιμαστικό ημερήσιο ΓΕΛ"
    data.sections = [Section(id=b,name=b,grade=g,count=24) for g,names in BASES.items() for b in names]
    manager.save_data(data)


def complete_school(manager):
    setup(manager)
    bands = [plan(g,"language",[("french","1-12",""),("german","13-24","")]) for g in ("1","2")]
    bands += [plan("2","orientation",[("humanities","1-12",""),("science","13-24","")]), orientation()]
    for p in bands:
        result = control("gel-groups",p,manager)
        assert result["status"]=="ok", result
    teachers, assignments = {}, []
    data = manager.data
    rooms = BASES["1"]+BASES["2"]+BASES["3"]+["extra","lab"]
    data.rooms = [Room(id=b,name="Αίθουσα "+b,capacity=28,is_lab=b=="lab") for b in rooms]

    def place(section,room,rows):
        for sid,h,t in rows:
            teachers[t] = Teacher(id=t,name="Δοκιμή "+t,specialty="ΠΕ"+t.split("_")[0])
            assignments.append(Assignment(id=section+"_"+sid,section_id=section,subject_id=sid+"_GEL",
                teacher_id=t,hours_per_week=h,assignment_type="A",room_id="lab" if sid in ("IT","ITB","OP_IT") else room))

    for i,b in enumerate(BASES["1"]+BASES["2"]):
        a=i<2
        lan,mat="02_"+str(i+1),"03_"+str(i%2+1)
        place(b,b,[("ANC",5 if a else 2,lan),("GLOS",4,lan),("ALG",3,mat),("GEOM",2,mat),
                   ("PHYS",2,"04.01"),("CHEM",2,"04.02"),("BIO",2,"04.04"),("REL",2,"01"),
                   ("HIST",2,lan),("ENG",3 if a else 2,"06"),("PE",2,"11"),
                   ("POL",2,"78") if a else ("PHIL",2,lan),("IT" if a else "ITB",2,"86")])
    for i,b in enumerate(BASES["3"]):
        place(b,b,[("GLOS",6,"02_"+str(5+i)),("REL",1,"01"),("ENG",2,"06"),("PE",3,"11")])
    groups = {s.name:s.id for s in data.sections if s.is_teaching_group}
    for g,h in [("1",2),("2",1)]:
        place(groups[g+" french"],BASES[g][0],[("FR",h,"05")])
        place(groups[g+" german"],BASES[g][1],[("DE",h,"07")])
    place(groups["2 humanities"],"Β1",[("OP_ANC",3,"02_1"),("OP_LAT",2,"02_2")])
    place(groups["2 science"],"Β2",[("OP_MATH",3,"03_1"),("OP_PHYS",2,"04.01")])
    place(groups["3 humanities · ΓΠ"],"Γ1",[("MATH",2,"03_2")])
    place(groups["Κοινή Ιστορία ΓΠ · ΘΥ"],"Γ2",[("HIST",2,"02_3")])
    place(groups["3 economics · ΓΠ"],"Γ3",[("HIST",2,"02_4")])
    place(groups["3 humanities · 12ωρο"],"Γ1",[("OP_ANC",6,"02_5"),("OP_LAT",6,"02_6")])
    place(groups["Κοινή Φυσική και Χημεία · ΘΥ"],"Γ2",[("OP_PHYS",6,"04.01"),("OP_CHEM",6,"04.02")])
    place(groups["3 economics · 12ωρο"],"Γ3",[("OP_ECON",6,"80"),("OP_IT",6,"86")])
    place(groups["3 humanities"],"Γ1",[("OP_HIST",6,"02_7")])
    place(groups["3 science"],"Γ2",[("OP_MATH",6,"03_1")])
    place(groups["3 health"],"Γ3",[("OP_BIO",6,"04.04")])
    place(groups["3 economics"],"extra",[("OP_MATH",6,"03_2")])
    data.teachers = list(teachers.values())
    data.assignments = assignments
    data.solver_rules.solver_time_budget_seconds=15
    data.solver_rules.solver_workers=4
    data.sync_core_from_legacy()
    manager.save_data(data)
    return manager.data


class GelSetup(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.manager = StateManager()

    def test_select_and_keep_existing_gymnasium(self):
        self.assertEqual(run_control_command("school-type", '{"school_type":"gymnasium"}')["status"], "ok")
        gym=StateManager()
        original=[s.id for s in gym.data.subjects]
        self.assertIn("MATH_GYM",original)
        self.assertFalse(any(s.endswith("_GEL") for s in original))
        gel=run_control_command("school-type",'{"school_type":"gel"}')
        self.assertEqual(gel["hours"],{"A":35,"B":35,"C":32})
        self.assertTrue(all(s.id.endswith("_GEL") for s in StateManager().data.subjects))
        self.assertEqual(run_control_command("school-type",'{"school_type":"gymnasium"}')["status"],"ok")
        gym=StateManager()
        self.assertEqual(original,[s.id for s in gym.data.subjects])
        gym.data.teachers=[Teacher(id="T",name="T",specialty="ΠΕ03")]
        gym.data.sections=[Section(id="Α1",name="Α1",grade="1",count=24)]
        gym.data.assignments=[Assignment(id="r",section_id="Α1",teacher_id="T",subject_id="MATH_GYM",hours_per_week=4)]
        gym.save_data(gym.data)
        path=Path("school_data.json")
        before=path.read_bytes()
        for cmd, body in [("school-type", {"school_type":"gel"}), ("gel-groups", orientation())]:
            self.assertEqual(run_control_command(cmd,json.dumps(body))["status"],"error")
            self.assertEqual(before,path.read_bytes())

    def test_assistant_and_import(self):
        from src.services.assistant_deterministic import build_deterministic_intent
        from src.services.assignment_import import resolve_subject_for_import
        intent = build_deterministic_intent("άλλαξε τον τύπο σχολείου σε ΓΕΛ", self.manager.data)
        result = apply_intent_payload(intent.model_dump(mode="json", exclude_none=True), state_manager=self.manager)
        self.assertTrue(result["saved"], result)
        subjects = StateManager().data.subjects
        for name, sid in [("Αρχαία ΓΠ","ANC_GEL"), ("Μαθηματικά ΟΠ","OP_MATH_GEL"),
                          ("Φυσική Γενικής Παιδείας","PHYS_GEL"), ("Ιστορία Κατεύθυνσης","OP_HIST_GEL")]:
            self.assertEqual(resolve_subject_for_import(name, subjects).id, sid)

    def test_partial_entries_allow_teacher_rotation_but_reject_overload(self):
        setup(self.manager)
        school = self.manager.data
        school.teachers = [Teacher(id="eco", name="ΠΕ80", specialty="ΠΕ80")]
        self.manager.save_data(school)
        band = plan("3", "orientation", [("economics", "1-8", ""), ("economics", "9-16", ""),
                                           ("economics", "17-20", ""), ("economics", "21-24", "")])
        for i, group in enumerate(band["groups"]):
            group["name"] += str(i)
        result = control("gel-groups", band, self.manager)
        self.assertTrue(result["saved"], result)
        groups = [s for s in self.manager.data.sections if "OP_ECON_GEL" in s.group_subject_ids]
        self.assertEqual(len(groups), 4)
        for i, group in enumerate(groups):
            intent = dict(actions=[dict(action_type="create_assignment", assignment=dict(
                section_id=group.id, subject_id="OP_ECON_GEL", teacher_id="eco",
                hours_per_week=6, assignment_type="A"))])
            response = apply_intent_payload(intent, state_manager=self.manager)
            self.assertEqual(response["saved"], i < 3, response)
        self.assertTrue(any(i.code=="gel_incomplete" for i in validate_school_input(self.manager.data)))

    def test_preview_conflicts_and_reopen(self):
        setup(self.manager)
        group=orientation()
        before=Path("school_data.json").read_bytes()
        result=control("gel-groups",dict(group,preview=True),self.manager)
        self.assertEqual(len(result["group_names"]),10)
        for value in ("8-12","10-12","0-12","1-4,3"):
            group["groups"][1]["members"]["Γ1"]=value
            self.assertEqual(control("gel-groups",group,self.manager)["status"],"error")
        self.assertEqual(Path("school_data.json").read_bytes(),before)
        self.assertTrue(control("gel-groups",orientation(),self.manager)["saved"])
        restored=StateManager()
        self.assertEqual(control("gel-groups",dict(orientation(),expected_revision=result["expected_revision"]),restored)["status"],"error")
        actual=gel_plans(restored.data)
        self.assertEqual(len(actual),1)
        self.assertEqual(actual[0]["groups"][2]["shared"],"ΘΥ")
        self.assertTrue(control("gel-groups",actual[0],restored)["saved"])
        self.assertTrue(control("gel-groups",dict(orientation(),remove=True),restored)["saved"])
        self.assertEqual(len(StateManager().data.sections),7)

    def test_resaving_a_plan_preserves_responsible_teacher(self):
        school = complete_school(self.manager)
        group = next(s for s in school.sections if "OP_BIO_GEL" in s.group_subject_ids)
        group.responsible_teacher_id = "04.04"
        self.manager.save_data(school)
        before = Path("school_data.json").read_bytes()
        for existing in gel_plans(self.manager.data):
            result = control("gel-groups", existing, self.manager)
            self.assertTrue(result["saved"], result)
        self.assertEqual(Path("school_data.json").read_bytes(), before)
        self.assertEqual(next(s for s in StateManager().data.sections if s.id == group.id).responsible_teacher_id, "04.04")

    def test_lists_alternatives_and_teachers(self):
        setup(self.manager)
        for g,total,paths in [("1",35,0),("2",35,2),("3",32,4)]:
            report=subject_curriculum_payload(dict(grade=g),state_manager=self.manager)
            self.assertEqual(report["total_hours"],total)
            self.assertEqual(len(report["gel_tracks"]),paths)
            rows=curriculum_coverage_payload(dict(section_id=BASES[g][0]),state_manager=self.manager)
            self.assertEqual(rows["summary"]["total_target_hours"],total)
            self.assertTrue(rows["rows"])
            self.assertFalse(any(r["subject_id"].startswith("OP_") for r in rows["rows"]))
        religion=plan("1","religion",[("ethics","1-3",""),("religion","4-24","")])
        self.assertTrue(control("gel-groups",religion,self.manager)["saved"])
        self.manager.data.teachers=[Teacher(id="a",name="Φιλόλογος",specialty="ΠΕ02"),Teacher(id="b",name="Θεολόγος",specialty="ΠΕ01")]
        sec=next(s for s in self.manager.data.sections if s.name=="1 ethics")
        row=curriculum_coverage_payload(dict(section_id=sec.id),state_manager=self.manager)["rows"][0]
        self.assertEqual(row["eligible_teacher_ids_by_type"]["A"],["b"])
        self.assertEqual(row["eligible_teacher_ids_by_type"]["B"],["a"])
        self.assertEqual(row["target_hours"],2)
        intent=dict(actions=[dict(action_type="create_assignment",assignment=dict(section_id=sec.id,
            subject_id="ETH_GEL",teacher_id="a",hours_per_week=2,assignment_type="A"))])
        self.assertFalse(apply_intent_payload(intent,state_manager=self.manager)["saved"])
        intent["actions"][0]["assignment"]["assignment_type"]="B"
        success=apply_intent_payload(intent,state_manager=self.manager)
        self.assertTrue(success["saved"],success)

    def test_detect_omissions_and_wrong_specialty(self):
        data=complete_school(self.manager)
        self.assertFalse(checks(data))
        self.assertFalse(staffing_deficits(data))
        self.assertEqual(build_assignment_audit(data)["summary"]["error_count"],0)
        self.assertFalse(control("gel-groups",dict(orientation(),remove=True),self.manager)["saved"])
        data.assignments=[a for a in data.assignments if a.id not in {"Β1_ENG","Γ1_ENG"}]
        data.sync_core_from_legacy()
        missing=staffing_deficits(data)
        self.assertEqual({(i["section_id"],i["missing_hours"]) for i in missing},{("Β1",2),("Γ1",2)})
        self.assertTrue(any(i.code=="gel_incomplete" for i in validate_school_input(data)))
        data.assignments[0].teacher_id="11"
        data.sync_core_from_legacy()
        self.assertIn("gel_assignment",[code for code,_ in checks(data)])
        self.assertNotEqual(generate_schedule_candidate(state_manager=self.manager)["status"],"ok")

    def test_partial_track_counts_only_hours_covered_for_each_pupil(self):
        school = complete_school(self.manager)
        school.assignments = [r for r in school.assignments if r.subject_id != "OP_BIO_GEL"]
        school.sync_core_from_legacy()
        audit = build_assignment_audit(school)
        for base in BASES["3"]:
            row = next(item for item in audit["section_loads"] if item["section_id"] == base)
            self.assertEqual(row["status"], "under_target")
            summary = curriculum_coverage_payload(dict(section_id=base), state_manager=self.manager)["summary"]
            for item in [row, summary]:
                self.assertEqual((item["min_pupil_hours"], item["max_pupil_hours"]), (26, 32))
                self.assertEqual(item["assigned_hours"], 26)
            self.assertEqual(summary["remaining_hours"], 6)
        self.assertEqual(len(audit["staffing_deficits"]), 1)

    def test_native_edit_cannot_bypass_gel_assignment_rules(self):
        from src.services.record_editing import edited_school
        complete_school(self.manager)
        saved = json.loads(Path("school_data.json").read_text(encoding="utf-8"))
        row = next(r for r in saved["teaching_requirements"] if r["subject_id"] == "OP_BIO_GEL")
        for changes in [dict(teacher_id="11"), dict(subject_id="OP_MATH_GEL"), dict(section_id="Γ1")]:
            with self.assertRaisesRegex(ValueError, "ανάθεση|δεν ανήκει"):
                edited_school(saved, dict(kind="teaching_requirements", original=row, changes=changes))
        edited_school(saved, dict(kind="teaching_requirements", original=row, changes=dict(hours_per_week=5)))
        teacher = next(t for t in saved["teachers"] if t["id"] == row["teacher_id"])
        with self.assertRaisesRegex(ValueError, "ανάθεση"):
            edited_school(saved, dict(kind="teachers", original=teacher, changes=dict(specialty="ΠΕ11")))

    def test_solve_accept_reload(self):
        school=complete_school(self.manager)
        # One maths teacher for both Science and Economics. Forcing both
        # subjects into the same six slots would make this school unsolvable.
        school.teachers.append(Teacher(id="shared", name="Κοινός", specialty="ΠΕ03"))
        for assignment in school.assignments:
            if assignment.subject_id == "OP_MATH_GEL" and assignment.hours_per_week == 6:
                assignment.teacher_id = "shared"
        school.sync_core_from_legacy()
        self.manager.save_data(school)
        self.assertFalse([i for i in validate_school_input(school) if i.code == "parallel_group_teacher_overlap"])
        res=generate_schedule_candidate(state_manager=self.manager)
        self.assertEqual(res["status"],"ok",res.get("errors"))
        candidate=SchoolScheduleInput.model_validate(res["candidate_data"])
        schedule=candidate.base_schedule
        self.assertEqual(hard_schedule_errors(school,schedule),[])
        self.assertEqual(len(schedule.entries()),242)
        by_id={s.id:s for s in school.sections}
        pupils=defaultdict(dict)
        teachers,rooms=set(),set()
        for e in schedule.entries():
            s=by_id[e.section_id]
            key=(e.slot.day.value,e.slot.period)
            self.assertNotIn((e.teacher_id,key),teachers)
            self.assertNotIn((e.room_id,key),rooms)
            teachers.add((e.teacher_id,key))
            rooms.add((e.room_id,key))
            for b,nums in (s.member_student_numbers if s.is_teaching_group else {s.id:range(1,25)}).items():
                for n in nums:
                    self.assertNotIn(key,pupils[b,n])
                    pupils[b,n][key]=e.subject_id
        self.assertEqual(sum(tid == "shared" for tid, _ in teachers), 12)
        self.assertEqual(len(pupils),168)
        for (b,n),lessons in pupils.items():
            self.assertEqual(len(lessons),32 if b[0]=="Γ" else 35)
            self.assertEqual(sum(s.startswith("OP_") for s in lessons.values()),{"Α":0,"Β":5,"Γ":18}[b[0]])
            for d in school.days:
                hours=sorted(p for day,p in lessons if day==d.value)
                self.assertEqual(hours,list(range(1,len(hours)+1)))
            if b[0]=="Γ":
                subjects=Counter(lessons.values())
                self.assertEqual(subjects["MATH_GEL" if n<=8 else "HIST_GEL"],2)
                self.assertEqual(subjects["OP_BIO_GEL"],6 if 13<=n<=16 else 0)
        accepted=accept_schedule_candidate_payload(dict(candidate_data=res["candidate_data"],base_schedule=res["base_schedule"]),state_manager=self.manager)
        self.assertTrue(accepted["saved"],accepted.get("errors"))
        self.assertEqual(StateManager().data.base_schedule,schedule)
        next(e for e in schedule.entries() if e.subject_id=="OP_BIO_GEL").slot.period=8
        self.assertTrue(schedule_errors(school,schedule))
