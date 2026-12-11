import json
from pathlib import Path
from xml.etree import ElementTree as ET
import pytest
from src.data_models import SchoolScheduleInput,Teacher,Subject,Section,Assignment,TeacherConstraint
from src.solvers.fet_capabilities import fet_capabilities,probe_fet
from src.solvers.fet_xml import export_fet,import_fet_schedule
from src.solver_engine import SchoolScheduler


def fixture():
 return SchoolScheduleInput(teachers=[Teacher(id='T',name='One')],subjects=[Subject(id='S',name='Subject')],sections=[Section(id='C',name='Class',grade='1')],assignments=[Assignment(id='R',teacher_id='T',subject_id='S',section_id='C',hours_per_week=2)],days=['Monday','Tuesday'],periods_per_day=3)


def output(path,rows):
 root=ET.Element('Activities_Timetable')
 for aid,day,hour in rows:
  node=ET.SubElement(root,'Activity')
  for key,value in [('Id',aid),('Day',day),('Hour',hour),('Room','')]:ET.SubElement(node,key).text=value
 ET.ElementTree(root).write(path)


def test_stable_mapping_and_faithful_presence(tmp_path):
 d=fixture();path=tmp_path/'test.fet';mapping=export_fet(d,path)
 assert mapping=={'1':{'requirement_id':'R','lesson_index':0},'2':{'requirement_id':'R','lesson_index':1}}
 root=ET.parse(path).getroot();assert root.findtext('.//ConstraintTeacherMinDaysPerWeek/Minimum_Days_Per_Week')=='2'
 assert root.find('.//ConstraintTeacherMinHoursDaily') is None
 assert root.findtext('.//ConstraintTeacherMaxHoursContinuously/Teacher')=='T'
 assert root.findtext('.//ConstraintStudentsSetEarlyMaxBeginningsAtSecondHour/Max_Beginnings_At_Second_Hour')=='0'
 d.teachers.reverse();assert export_fet(d,tmp_path/'same.fet')==mapping


@pytest.mark.parametrize('rows',[ [('1','Monday','1')], [('1','Monday','1'),('2','','')], [('1','Monday','1'),('1','Tuesday','1')], [('1','Monday','1'),('unknown','Tuesday','1')], [('1','Monday','1'),('2','Monday','1')], [('1','Monday','2'),('2','Tuesday','1')] ])
def test_partial_duplicate_unknown_colliding_or_gapped_outputs_rejected(tmp_path,rows):
 d=fixture();mapping=export_fet(d,tmp_path/'input.fet');p=tmp_path/'output.xml';output(p,rows)
 with pytest.raises(ValueError):import_fet_schedule(d,p,mapping)


def test_fully_valid_output_independently_checked(tmp_path):
 d=fixture();mapping=export_fet(d,tmp_path/'input.fet');p=tmp_path/'output.xml';output(p,[('1','Monday','1'),('2','Tuesday','1')]);schedule=import_fet_schedule(d,p,mapping);assert len(schedule.entries())==2
 d.constraints=[TeacherConstraint(id='OFF',teacher_id='T',constraint_type='teacher_day_off',day='Monday',is_hard=True)]
 with pytest.raises(ValueError):import_fet_schedule(d,p,mapping)


def test_unsupported_constraints_block_before_export_or_external_run(tmp_path):
 d=fixture();d.constraints=[TeacherConstraint(id='B',teacher_id='T',constraint_type='teacher_consecutive_subject',subject_id='S',section_id='C',min_consecutive_periods=3,is_hard=True)]
 cap=fet_capabilities(d,probe=False);assert not cap['supported'] and 'B:' in ';'.join(cap['unsupported'])
 with pytest.raises(ValueError):export_fet(d,tmp_path/'input.fet')
 assert not (tmp_path/'input.fet').exists()


def test_fet_selection_never_falls_back_to_ortools_or_greedy():
 d=fixture();d.solver_rules.solver_engine='fet';d.solver_rules.fet_executable='/missing/fet-cl'
 scheduler=SchoolScheduler(d,max_time_seconds=1);assert [x.name for x in scheduler._candidate_adapters()]==['fet']
 result=scheduler.solve();assert not result.feasible and result.status=='UNSUPPORTED'


def test_binary_capability_rejects_missing_or_other_executable():
 assert not probe_fet('/missing/fet-cl')['available']
 assert not probe_fet('/usr/bin/true')['available']


def test_native_export_uses_stable_mapping(tmp_path):
 from types import SimpleNamespace
 from src.services.timetable_agent_control import export_fet_payload
 data=fixture();path=tmp_path/'native.fet'
 result=export_fet_payload({'path':str(path)},state_manager=SimpleNamespace(data=data))
 assert result['status']=='ok' and result['activity_count']==2
 assert path.exists() and path.with_suffix('.mapping.json').exists()


def test_native_export_rejects_untranslated_hard_rules_before_writing(tmp_path):
 from types import SimpleNamespace
 from src.services.timetable_agent_control import export_fet_payload
 data=fixture();data.constraints=[TeacherConstraint(id='BLOCK',teacher_id='T',constraint_type='teacher_consecutive_subject',subject_id='S',section_id='C',min_consecutive_periods=3,is_hard=True)]
 path=tmp_path/'native.fet';result=export_fet_payload({'path':str(path)},state_manager=SimpleNamespace(data=data))
 assert result['status']=='error' and not path.exists() and not path.with_suffix('.mapping.json').exists()


def test_current_two_hour_consecutive_rule_translates_without_conflicting_short_subject_rule(tmp_path):
 d=fixture();d.solver_rules.enforce_teacher_daily_presence=False;d.constraints=[TeacherConstraint(id='PAIR',teacher_id='T',constraint_type='teacher_consecutive_subject',subject_id='S',section_id='C',min_consecutive_periods=2,is_hard=True)]
 assert fet_capabilities(d,probe=False)['supported']
 mapping=export_fet(d,tmp_path/'pair.fet');root=ET.parse(tmp_path/'pair.fet').getroot()
 assert root.findtext('.//ConstraintTwoActivitiesConsecutive/First_Activity_Id')=='1'
 assert root.findtext('.//ConstraintTwoActivitiesConsecutive/Second_Activity_Id')=='2'
 assert root.find('.//ConstraintMinDaysBetweenActivities') is None
 path=tmp_path/'pair.xml';output(path,[('1','Monday','1'),('2','Monday','2')]);assert len(import_fet_schedule(d,path,mapping).entries())==2
 output(path,[('1','Monday','1'),('2','Tuesday','1')])
 with pytest.raises(ValueError):import_fet_schedule(d,path,mapping)


def test_first_period_ban_is_hard_and_day_specific(tmp_path):
 d=fixture();d.constraints=[TeacherConstraint(id='FIRST',teacher_id='T',constraint_type='teacher_avoid_first_period',day='Tuesday',is_hard=True)]
 assert fet_capabilities(d,probe=False)['supported']
 mapping=export_fet(d,tmp_path/'first.fet');root=ET.parse(tmp_path/'first.fet').getroot()
 assert root.findtext('.//ConstraintTeacherNotAvailableTimes/Not_Available_Time/Day')=='Tuesday'
 assert root.findtext('.//ConstraintTeacherNotAvailableTimes/Not_Available_Time/Hour')=='1'
 path=tmp_path/'first.xml';output(path,[('1','Monday','1'),('2','Tuesday','1')])
 with pytest.raises(ValueError):import_fet_schedule(d,path,mapping)
