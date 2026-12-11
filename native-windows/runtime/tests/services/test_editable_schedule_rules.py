"""Synthetic fixtures only: each CP solve uses one worker and <= 2 seconds."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from src.data_models import SchoolScheduleInput,WeeklySchedule,AssistantIntent
from src.solvers.ortools_adapter import ORToolsSolverAdapter
from src.solvers.greedy_adapter import GreedySolverAdapter
from src.services.schedule_quality import hard_schedule_errors
from src.services.editable_schedule_rules import extended_schedule_errors,rule_input_errors
from src.services.constraint_compliance import evaluate_constraint_compliance
from src.services.action_executor import execute_assistant_intent
from src.services.record_editing import edited_school
from src.services.timetable_agent_skills import selected_skills,skill_instructions


def school(**overrides):
    raw={'school_name':'Συνθετικό σχολείο','teachers':[{'id':'T1','name':'Δείγμα Α','max_weekly_hours':23},{'id':'T2','name':'Δείγμα Β','max_weekly_hours':23}],
         'subjects':[{'id':'S','name':'Δοκιμαστικό μάθημα'}],
         'sections':[{'id':'A','name':'Α1','grade':'1','count':10},{'id':'B','name':'Α2','grade':'1','count':10}],
         'teaching_requirements':[{'id':'R1','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':2}],
         'schedule_frame':{'days':['Monday','Tuesday'],'periods_per_day':3},
         'solver_rules':{'solver_workers':1,'avoid_student_gaps':False,'enforce_teacher_daily_presence':False,
                         'enforce_max_continuous':False,'enforce_different_days_for_short_subjects':False,
                         'optimize_daily_load_balance':False},'constraints':[]}
    raw.update(overrides)
    return SchoolScheduleInput.model_validate(raw)


def schedule(data,placements):
    reqs={r.id:r for r in data.teaching_requirements};rows=[]
    for rid,slots in placements.items():
        r=reqs[rid];entries=[]
        for d,p,room in slots:
            entries.append({'assignment_id':rid,'teacher_id':r.teacher_id,'co_teacher_id':r.co_teacher_id,
                'subject_id':r.subject_id,'section_id':r.section_id,'room_id':room,'slot':{'day':d,'period':p}})
        rows.append({'requirement_id':rid,'entries':entries})
    return WeeklySchedule.model_validate({'scheduled_assignments':rows})


def teacher_rule(kind='teacher_max_period',**values):
    return {'scope':'teacher','teacher_id':'T1','constraint_type':kind,'is_hard':True,**values}


class RuleSolverTests(unittest.TestCase):
    def solve(self,data):return ORToolsSolverAdapter().solve(data,max_time_seconds=2)
    def test_unknown_capacity_fixed_subject_room_and_disabled_calendar(self):
        d=school(subjects=[{'id':'S','name':'Music','required_room_id':'ROOM'}],rooms=[{'id':'ROOM','name':'Hall','capacity':None,
            'unavailable_slots':[{'day':'Monday','period':1},{'day':'Monday','period':2},{'day':'Tuesday','period':1},{'day':'Tuesday','period':2}]}])
        result=self.solve(d);self.assertTrue(result.feasible,result.diagnostics)
        self.assertEqual({(e.slot.day.value,e.slot.period,e.room_id) for e in result.schedule.entries()}, {('Monday',3,'ROOM'),('Tuesday',3,'ROOM')})
        self.assertEqual(extended_schedule_errors(d,result.schedule),[])
        bad=schedule(d,{'R1':[('Monday',1,'ROOM'),('Tuesday',1,'ROOM')]})
        self.assertTrue(extended_schedule_errors(d,bad))
        d.rooms[0].availability_enabled=False;self.assertEqual(extended_schedule_errors(d,bad),[])
        wrong=schedule(d,{'R1':[('Monday',3,None),('Tuesday',3,None)]});self.assertTrue(extended_schedule_errors(d,wrong))
    def test_shared_room_insufficient_slots_diagnosis(self):
        d=school(subjects=[{'id':'S','name':'Music','required_room_id':'ROOM'}],rooms=[{'id':'ROOM','name':'Hall',
            'unavailable_slots':[{'day':day,'period':p} for day in ['Monday','Tuesday'] for p in [2,3]]}],
            teaching_requirements=[{'id':'R1','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':2},
                                   {'id':'R2','teacher_id':'T2','subject_id':'S','section_id':'B','hours_per_week':1}])
        self.assertIn('required_room_slot_shortfall',[e['code'] for e in rule_input_errors(d)])
        self.assertFalse(self.solve(d).feasible)
    def test_soft_avoidance_yields_when_only_slot_exists(self):
        d=school(teaching_requirements=[{'id':'R1','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':1}],
            schedule_frame={'days':['Friday'],'periods_per_day':7},constraints=[teacher_rule('unavailable',day='Friday',periods=list(range(1,7))),
                teacher_rule('unavailable',day='Friday',periods=[7],is_hard=False,weight=50)])
        result=self.solve(d);self.assertTrue(result.feasible,result.diagnostics);self.assertEqual(result.schedule.entries()[0].slot.period,7)
        self.assertEqual(extended_schedule_errors(d,result.schedule),[])
        self.assertLess(evaluate_constraint_compliance(d,result.schedule)[1].percentage,100)
    def test_at_least_one_early_teaching_day_not_blank_day(self):
        d=school(teaching_requirements=[{'id':'R1','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':1}],
            constraints=[teacher_rule(max_period=2,min_days=1),teacher_rule('unavailable',day='Monday'),teacher_rule('unavailable',day='Tuesday',periods=[1,2])])
        self.assertFalse(self.solve(d).feasible)
        d.constraints[0].is_hard=False;result=self.solve(d);self.assertTrue(result.feasible,result.diagnostics)
        rows=evaluate_constraint_compliance(d,result.schedule);self.assertEqual(rows[0].percentage,0)
    def test_all_days_finish_uses_latest_slot_not_load(self):
        d=school(constraints=[teacher_rule(max_period=2)])
        result=self.solve(d);self.assertTrue(result.feasible,result.diagnostics)
        self.assertTrue(all(e.slot.period<=2 for e in result.schedule.entries()))
        bad=schedule(d,{'R1':[('Monday',3,None),('Tuesday',1,None)]});self.assertTrue(extended_schedule_errors(d,bad))
        d.constraints[0].is_enabled=False;self.assertEqual(extended_schedule_errors(d,bad),[])
    def test_start_period_each_working_day_allows_later_period(self):
        d=school(constraints=[teacher_rule('teacher_start_period',period=1)],teaching_requirements=[
            {'id':'R1','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':3}])
        result=self.solve(d);self.assertTrue(result.feasible,result.diagnostics)
        days={}
        for e in result.schedule.entries():days.setdefault(e.slot.day.value,[]).append(e.slot.period)
        self.assertTrue(all(min(ps)==1 for ps in days.values()));self.assertTrue(any(e.slot.period>1 for e in result.schedule.entries()))
        bad=schedule(d,{'R1':[('Monday',2,None),('Monday',3,None),('Tuesday',1,None)]});self.assertTrue(extended_schedule_errors(d,bad))
    def test_school_roles_nonoverlap_counts_co_teacher(self):
        d=school(director_teacher_id='T1',deputy_teacher_id='T2',constraints=[{'scope':'global','constraint_type':'staff_no_overlap'}],
            teaching_requirements=[{'id':'R1','teacher_id':'T1','is_co_teaching':True,'co_teacher_id':'T2','subject_id':'S','section_id':'A','hours_per_week':1}])
        self.assertFalse(self.solve(d).feasible)
        bad=schedule(d,{'R1':[('Monday',1,None)]});self.assertTrue(extended_schedule_errors(d,bad))
        d.constraints[0].is_enabled=False;self.assertTrue(self.solve(d).feasible)
    def test_common_early_day_not_different_days_for_each_class(self):
        d=school(teaching_requirements=[{'id':'R1','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':2},
                                       {'id':'R2','teacher_id':'T2','subject_id':'S','section_id':'B','hours_per_week':2}],
            constraints=[{'scope':'global','constraint_type':'school_early_finish','max_period':2,'min_days':1,'min_daily_periods':1},
                teacher_rule('unavailable',day='Monday',periods=[1,2]),teacher_rule('unavailable',day='Tuesday',periods=[2,3]),
                teacher_rule('unavailable',teacher_id='T2',day='Monday',periods=[2,3]),teacher_rule('unavailable',teacher_id='T2',day='Tuesday',periods=[1,2])])
        self.assertFalse(self.solve(d).feasible)
        bad=schedule(d,{'R1':[('Monday',3,None),('Tuesday',1,None)],'R2':[('Monday',1,None),('Tuesday',3,None)]})
        self.assertTrue(extended_schedule_errors(d,bad))
        d.constraints=d.constraints[:1];result=self.solve(d);self.assertTrue(result.feasible,result.diagnostics)
        self.assertEqual(extended_schedule_errors(d,result.schedule),[])
    def test_distinct_adjacency_occurrences_and_direction(self):
        d=school(teaching_requirements=[{'id':'R1','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':2},
            {'id':'R2','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':1},
            {'id':'R3','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':1}],
            constraints=[{'scope':'global','constraint_type':'lesson_adjacency','anchor_requirement_id':'R1',
                         'adjacency_links':[{'requirement_id':'R2','order':'either'},{'requirement_id':'R3','order':'either'}]}])
        result=self.solve(d);self.assertTrue(result.feasible,result.diagnostics);self.assertEqual(extended_schedule_errors(d,result.schedule),[])
        # One anchor occurrence is sandwiched by both targets; the other is alone.
        bad=schedule(d,{'R1':[('Monday',2,None),('Tuesday',1,None)],'R2':[('Monday',1,None)],'R3':[('Monday',3,None)]})
        self.assertTrue(extended_schedule_errors(d,bad))
        d.constraints[0].adjacency_links[0].order='before';result=self.solve(d);self.assertTrue(result.feasible)
        self.assertEqual(extended_schedule_errors(d,result.schedule),[])
    def test_hard_validator_rejects_greedy_rule_violation(self):
        d=school(constraints=[teacher_rule(max_period=1)],teaching_requirements=[{'id':'R1','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':3}])
        result=GreedySolverAdapter().solve(d);self.assertFalse(result.feasible)
    def test_adjacency_preserves_complete_parallel_slot(self):
        sections=[{'id':'A','name':'Α1','grade':'1','count':20},
            {'id':'GA','name':'Ομάδα Α','grade':'1','count':10,'is_teaching_group':True,'member_section_ids':['A'],'member_student_counts':{'A':10},'parallel_group_id':'PAIR'},
            {'id':'GB','name':'Ομάδα Β','grade':'1','count':10,'is_teaching_group':True,'member_section_ids':['A'],'member_student_counts':{'A':10},'parallel_group_id':'PAIR'}]
        d=school(sections=sections,subjects=[{'id':'S','name':'French'},{'id':'TECH','name':'Technology'},{'id':'IT','name':'IT'}],
            teachers=[{'id':'T1','name':'One'},{'id':'T2','name':'Two'},{'id':'T3','name':'Three'}],
            teaching_requirements=[{'id':'R1','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':1},
                {'id':'R2','teacher_id':'T2','subject_id':'TECH','section_id':'GA','hours_per_week':1},
                {'id':'R3','teacher_id':'T3','subject_id':'IT','section_id':'GB','hours_per_week':1}],
            constraints=[{'scope':'global','constraint_type':'lesson_adjacency','anchor_requirement_id':'R1','adjacency_links':[{'requirement_id':'R2','order':'either'}]}])
        result=self.solve(d);self.assertTrue(result.feasible,result.diagnostics)
        entries=result.schedule.entries_by_assignment();a=entries['R2'][0];b=entries['R3'][0];f=entries['R1'][0]
        self.assertEqual(a.slot,b.slot);self.assertEqual(f.slot.day,a.slot.day);self.assertEqual(abs(f.slot.period-a.slot.period),1)
        self.assertEqual(hard_schedule_errors(d,result.schedule),[])


class RuleActionTests(unittest.TestCase):
    def test_room_deletion_clears_subject_binding_and_calendar_constraint(self):
        d=school(subjects=[{'id':'S','name':'Music','required_room_id':'H'}],rooms=[{'id':'H','name':'Hall','capacity':None}],constraints=[{'id':'ROOM_RULE','scope':'room','room_id':'H','constraint_type':'room_unavailable','day':'Monday','periods':[3]}])
        value,result=execute_assistant_intent(d,AssistantIntent.model_validate({'actions':[{'action_type':'delete_room','room':{'id':'H'}}]}))
        self.assertFalse(result.errors,result.errors);self.assertEqual(value.rooms,[])
        self.assertIsNone(value.subjects[0].required_room_id);self.assertEqual(value.constraints,[])
        self.assertEqual(d.subjects[0].required_room_id,'H')
    def test_teacher_deletion_clears_role_and_dependent_staff_rule(self):
        d=school(director_teacher_id='T1',deputy_teacher_id='T2',constraints=[{'id':'STAFF','scope':'global','constraint_type':'staff_no_overlap'}])
        value,result=execute_assistant_intent(d,AssistantIntent.model_validate({'actions':[{'action_type':'delete_teacher','teacher':{'id':'T1'}}]}))
        self.assertFalse(result.errors,result.errors);self.assertIsNone(value.director_teacher_id)
        self.assertEqual(value.deputy_teacher_id,'T2');self.assertEqual(value.constraints,[])
        self.assertTrue(result.warnings);self.assertEqual(d.director_teacher_id,'T1')
    def test_assignment_deletion_removes_dependent_adjacency_preserving_other_rules(self):
        d=school(teaching_requirements=[{'id':'R1','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':2},{'id':'R2','teacher_id':'T2','subject_id':'S','section_id':'A','hours_per_week':1}],constraints=[teacher_rule('teacher_start_period',id='START',period=1),{'id':'LINK','scope':'global','constraint_type':'lesson_adjacency','anchor_requirement_id':'R1','adjacency_links':[{'requirement_id':'R2'}]}])
        value,result=execute_assistant_intent(d,AssistantIntent.model_validate({'actions':[{'action_type':'delete_assignment','assignment':{'id':'R2'}}]}))
        self.assertFalse(result.errors,result.errors);self.assertEqual([c.id for c in value.constraints],['START'])
        self.assertEqual(len(value.teaching_requirements),1);self.assertEqual(len(d.constraints),2)
    def test_unknown_new_adjacency_reference_is_rejected_without_cleanup_hiding_it(self):
        d=school()
        value,result=execute_assistant_intent(d,AssistantIntent.model_validate({'actions':[{'action_type':'create_constraint','constraint':{'scope':'global','constraint_type':'lesson_adjacency','anchor_requirement_id':'R1','adjacency_links':[{'requirement_id':'UNKNOWN'}]}}]}))
        self.assertTrue(result.errors);self.assertEqual(value,d);self.assertEqual(value.constraints,[])
    def test_update_preserves_identity_unspecified_softness_and_clear_min_days(self):
        d=school(constraints=[teacher_rule(id='C',max_period=2,min_days=1,is_hard=False,weight=70)])
        new,result=execute_assistant_intent(d,AssistantIntent.model_validate({'actions':[{'action_type':'update_constraint','constraint':{'id':'C','min_days':None,'is_enabled':False}}]}))
        self.assertFalse(result.errors,result.errors);c=new.constraints[0]
        self.assertEqual(c.id,'C');self.assertFalse(c.is_hard);self.assertEqual(c.weight,70);self.assertIsNone(c.min_days);self.assertFalse(c.is_enabled)
    def test_ambiguous_name_and_conflicting_rooms_leave_input_unchanged(self):
        d=school(teachers=[{'id':'T1','name':'Δείγμα Α'},{'id':'T2','name':'Δείγμα Α'}]);before=d.model_dump()
        new,res=execute_assistant_intent(d,AssistantIntent.model_validate({'actions':[{'action_type':'create_constraint','constraint':teacher_rule(teacher_id='Δείγμα Α',max_period=2)}]}))
        self.assertTrue(res.needs_clarification or res.errors);self.assertEqual(new.model_dump(),before)
        d=school(rooms=[{'id':'X','name':'X'},{'id':'Y','name':'Y'}],subjects=[{'id':'S','name':'Subject','required_room_id':'X'}],
                 teaching_requirements=[{'id':'R1','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':2,'room_id':'Y'}])
        self.assertIn('conflicting_required_rooms',[e['code'] for e in rule_input_errors(d)])
    def test_native_record_edits_new_fields_and_soft_rule(self):
        raw=school(constraints=[teacher_rule(id='C',max_period=2,min_days=1,is_hard=False)]).model_dump(mode='json')
        c=raw['constraints'][0];edited=edited_school(raw,{'kind':'constraints','original':c,'changes':{'min_days':None,'is_enabled':False}})
        self.assertIsNone(edited['constraints'][0]['min_days']);self.assertFalse(edited['constraints'][0]['is_enabled']);self.assertFalse(edited['constraints'][0]['is_hard'])
    def test_no_duplicate_rule(self):
        d=school();actions=[{'action_type':'create_constraint','constraint':teacher_rule(max_period=2)}]*2
        new,res=execute_assistant_intent(d,AssistantIntent.model_validate({'actions':actions}))
        self.assertFalse(res.errors,res.errors);self.assertEqual(len(new.constraints),1)
    def test_skills_selected_for_natural_language_workflows(self):
        for prompt in ['το αμφιθέατρο για μουσική','να σχολάει μία ημέρα στο 5ωρο','διευθυντής και υποδιευθυντής να μη συμπίπτουν','διαδοχικά Γαλλικά και Φυσική','να ξεκινά πάντα 1η']:
            names=selected_skills(prompt);self.assertIn('school-constraints',names);self.assertIn('school-rule-workflows',names)
            instructions=skill_instructions(names);self.assertIn('update_constraint',instructions);self.assertIn('lesson_adjacency',instructions)


class RulePersistenceRouterTests(unittest.TestCase):
    def test_scripted_natural_language_agent_loop_observes_saves_and_reads_back(self):
        # Scripted planner verifies transport/contracts, not live model comprehension.
        import src.state_manager as sm
        from src.services.timetable_agent_loop import run_agent
        from src.services.timetable_agent_control import apply_intent_payload
        from src.services.codex_action_bridge import execute_plan
        from src.services.timetable_agent_context import inspect_school
        plans=[{'commands':[{'command':'inspect-school','payload':{}}],'continue_task':True},
               {'commands':[{'command':'apply-intent','payload':{'actions':[
                   {'action_type':'create_room','room':{'id':'H','name':'Αμφιθέατρο','capacity':None}},
                   {'action_type':'update_subject','subject':{'id':'S','required_room_id':'H'}},
                   {'action_type':'create_constraint','constraint':teacher_rule(id='NL',max_period=2,min_days=1,is_hard=False)}]}}],'continue_task':True},
               {'commands':[{'command':'inspect-school','payload':{}}]}]
        class ScriptedEngine:
            def run_streamed(self,prompt,**kwargs):
                assert 'school-rule-workflows' in kwargs['instructions']
                assert 'lesson_adjacency' in kwargs['instructions']
                if len(plans)==1:assert 'verification' in kwargs['conversation'][-1]['content']
                yield {'type':'chunk','content':json.dumps(plans.pop(0),ensure_ascii=False)}
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'school_data.json';path.write_text(school().model_dump_json())
            with patch.object(sm,'DATA_FILE',str(path)),patch.object(sm,'MEMORY_FILE',str(Path(temp)/'memory.json')),patch.object(sm,'PROGRAM_MEMORY_FILE',str(Path(temp)/'program.json')):
                manager=sm.StateManager()
                def run(command,payload):
                    value=json.loads(payload)
                    return apply_intent_payload(value,state_manager=manager) if command=='apply-intent' else inspect_school(manager.data,value)
                result=run_agent(engine=ScriptedEngine(),manager=manager,prompt='Μουσική στο αμφιθέατρο και προτίμηση να σχολάει μία ημέρα στο 5ωρο',conversation=[],base_instructions='',attachments={},options={},extract_plan=json.loads,
                    execute_plan=lambda plan,m:execute_plan(plan,state_manager=m,run_command=run))
                self.assertTrue(result['saved'],result);self.assertEqual(len(result['agent_run']['steps']),3)
                restored=manager.load_data();self.assertIsNone(restored.rooms[0].capacity)
                self.assertEqual(restored.subjects[0].required_room_id,'H')
                self.assertFalse(restored.constraints[0].is_hard);self.assertEqual(restored.constraints[0].min_days,1)

    def test_ai_plan_save_reload_rooms_roles_rules_and_delete(self):
        import src.state_manager as sm
        from src.services.timetable_agent_control import apply_intent_payload,set_availability_grid_payload
        from src.services.codex_action_bridge import execute_plan
        from src.services.timetable_agent_context import inspect_school
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'school_data.json';path.write_text(school().model_dump_json())
            with patch.object(sm,'DATA_FILE',str(path)),patch.object(sm,'MEMORY_FILE',str(Path(temp)/'memory.json')),patch.object(sm,'PROGRAM_MEMORY_FILE',str(Path(temp)/'program.json')):
                manager=sm.StateManager()
                def run(command,payload):
                    value=json.loads(payload)
                    if command=='apply-intent':return apply_intent_payload(value,state_manager=manager)
                    if command=='set-availability-grid':return set_availability_grid_payload(value,state_manager=manager)
                    if command=='inspect-school':return inspect_school(manager.data,value)
                    raise AssertionError(command)
                actions=[{'action_type':'create_room','room':{'id':'HALL','name':'Συνθετικό αμφιθέατρο','capacity':None}},
                    {'action_type':'update_subject','subject':{'id':'S','required_room_id':'HALL'}},
                    {'action_type':'update_school_config','school_config':{'director_teacher_id':'T1','deputy_teacher_id':'T2'}},
                    {'action_type':'create_constraint','constraint':teacher_rule('unavailable',id='AVOID',day='Tuesday',periods=[3],is_hard=False)},
                    {'action_type':'create_constraint','constraint':teacher_rule(id='FINISH',max_period=2,min_days=1,is_hard=False)},
                    {'action_type':'create_constraint','constraint':{'id':'STAFF','scope':'global','constraint_type':'staff_no_overlap'}},
                    {'action_type':'create_constraint','constraint':{'id':'SCHOOL','scope':'global','constraint_type':'school_early_finish','max_period':2,'min_days':1,'min_daily_periods':1}}]
                actions += [
                    {'action_type':'create_assignment','assignment':{'id':'R2','teacher_id':'T1','subject_id':'S','section_id':'A','hours_per_week':1}},
                    {'action_type':'create_assignment','assignment':{'id':'R3','teacher_id':'T2','subject_id':'S','section_id':'A','hours_per_week':1}},
                    {'action_type':'create_constraint','constraint':teacher_rule('teacher_start_period',id='START',period=1)},
                    {'action_type':'create_constraint','constraint':teacher_rule(id='EVERY',max_period=3)},
                    {'action_type':'create_constraint','constraint':{'id':'LINKS','scope':'global','constraint_type':'lesson_adjacency','anchor_requirement_id':'R1','adjacency_links':[{'requirement_id':'R2','order':'either'},{'requirement_id':'R3','order':'either'}]}}]
                result=execute_plan({'commands':[{'command':'apply-intent','payload':{'actions':actions}}]},state_manager=manager,run_command=run)
                self.assertTrue(result['saved'],result)
                grid={d:{str(p):'allowed' if p<=2 else 'blocked' for p in range(1,4)} for d in ['Monday','Tuesday']}
                receipt=run('set-availability-grid',json.dumps({'scope':'room','target_id':'HALL','grid':grid}));self.assertTrue(receipt['saved'],receipt)
                manager.data=manager.load_data();self.assertIsNone(manager.data.rooms[0].capacity)
                self.assertEqual(len(manager.data.rooms[0].unavailable_slots),2)
                self.assertFalse(any(c.constraint_type.value=='room_unavailable' for c in manager.data.constraints))
                self.assertEqual(manager.data.subjects[0].required_room_id,'HALL');self.assertEqual(manager.data.director_teacher_id,'T1')
                self.assertEqual(inspect_school(manager.data,{})['deputy_teacher_id'],'T2')
                self.assertEqual(next(c for c in manager.data.constraints if c.id=='START').period,1)
                self.assertEqual(len(next(c for c in manager.data.constraints if c.id=='LINKS').adjacency_links),2)
                receipt=run('apply-intent',json.dumps({'actions':[{'action_type':'update_constraint','constraint':{'id':'FINISH','is_enabled':False,'min_days':None}}]}))
                self.assertTrue(receipt['saved'],receipt);manager.data=manager.load_data()
                finish=next(c for c in manager.data.constraints if c.id=='FINISH');self.assertFalse(finish.is_enabled);self.assertFalse(finish.is_hard);self.assertIsNone(finish.min_days)
                receipt=run('apply-intent',json.dumps({'actions':[{'action_type':'delete_constraint','constraint':{'id':'FINISH'}}]}));self.assertTrue(receipt['saved'],receipt)
                self.assertFalse(any(c.id=='FINISH' for c in manager.load_data().constraints))
                import sqlite3
                db=sqlite3.connect(Path(temp)/'app_data.sqlite3');self.assertEqual(db.execute('pragma integrity_check').fetchone()[0],'ok');db.close()


if __name__=='__main__':unittest.main()
