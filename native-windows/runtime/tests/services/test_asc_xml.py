import json
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
import pytest
from src.data_models import SchoolScheduleInput
from src.services.asc_xml_schema import parse_file,timeoff_cells
from src.services.asc_xml_import import xml_import_payload
from src.services.asc_xml_export import xml_export_payload,export_xml
from src.services.school_data_store import SchoolDataStore
from test_constraint_weight_recommendations import school


def install(tmp_path,data):
    raw=data.model_dump(mode='json');raw['unmodeled']={'preserve':True}
    store=SchoolDataStore(tmp_path/'school_data.json');store.write(raw,'missing')
    return store

def test_standard_export_preview_import_is_atomic_and_preserves_extra_fields(tmp_path):
    data=school();data.sections[0].responsible_teacher_id='T2';data.sync_legacy_from_core()
    store=install(tmp_path,data);before,_=store.read()
    target=tmp_path/'transfer.xml'
    response=xml_export_payload({'path':str(target)},path=store.path)
    assert response['status']=='ok',response
    root=ET.parse(target).getroot()
    assert root.find('classes/class').get('teacherid')=='T2'
    assert root.find('teachers/teacher').get('timeoff').startswith('.11100')
    assert {r['id'] for r in response['unsupported_constraints']}=={'SOFT1','SOFT2'}
    assert target.with_suffix('.import-report.json').exists()
    result=xml_import_payload({'path':str(target),'import_schedule':True},path=store.path)
    assert result['can_apply'],result
    assert not result['saved'] and store.read()[0]==before
    request=dict(path=str(target),import_schedule=True,apply=True,expected_revision=result['expected_revision'],file_digest=result['file_digest'])
    committed=xml_import_payload(request,path=store.path)
    assert committed['saved'],committed
    restored,_=store.read()
    assert restored['unmodeled']==before['unmodeled']
    assert restored['duty_assignments']==before['duty_assignments']
    assert restored['solver_rules']==before['solver_rules']
    assert restored['wordpress_publish']==before['wordpress_publish']
    assert len(restored['teachers'])==2 and len(restored['teaching_requirements'])==2
    assert restored['sections'][0]['responsible_teacher_id']=='T2'
    parsed=SchoolScheduleInput.model_validate(restored)
    assert parsed.base_schedule==data.base_schedule

def test_one_based_days_and_bitfields_preserve_coteaching(tmp_path):
    data=school();data.teaching_requirements[0].is_co_teaching=True;data.teaching_requirements[0].co_teacher_id='T2'
    # Use a schedule without overlapping its second teacher.
    data.base_schedule.scheduled_assignments[1].entries[0].slot.period=4
    data.constraints=[];data.solver_rules.enforce_max_continuous=False
    for entry in data.base_schedule.scheduled_assignments[0].entries:entry.co_teacher_id='T2'
    data.sync_legacy_from_core();store=install(tmp_path,data)
    raw,_=export_xml(data);root=ET.fromstring(raw)
    root.set('options',root.get('options').replace('daynumbering0','daynumbering1'))
    for day in root.find('days'):day.set('day',str(int(day.get('day'))+1))
    cards=list(root.find('cards'))
    for card in cards:card.set('day','1')
    cards[0].attrib.pop('day');cards[0].set('days','10000')
    target=tmp_path/'co.xml';target.write_bytes(ET.tostring(root))
    response=xml_import_payload({'path':str(target),'import_schedule':True},path=store.path)
    assert response['can_apply'],response
    assert root.find('lessons/lesson').get('teacherids')=='T1,T2'

def test_timeoff_period_zero_is_not_shifted_and_preferences_are_reported():
    frame=school().schedule_frame
    blocked,warnings=timeoff_cells('.10?11',frame)
    assert blocked==[(frame.days[0],2)]
    assert warnings and 'ερωτηματικό' in warnings[0]

def test_declared_double_period_transfers_as_one_card_with_both_occurrences(tmp_path):
    from src.domain.constraints import TeacherConstraint
    data=school()
    data.base_schedule.entries_for_assignment('M')[1].slot.period=2
    data.base_schedule.entries_for_assignment('P')[0].slot.period=3
    data.constraints.append(TeacherConstraint(id='DOUBLE',teacher_id='T1',subject_id='M',section_id='C',constraint_type='teacher_consecutive_subject',min_consecutive_periods=2))
    data.sync_legacy_from_core();store=install(tmp_path,data);target=tmp_path/'double.xml'
    response=xml_export_payload({'path':str(target)},path=store.path);assert response['status']=='ok'
    root=ET.parse(target).getroot()
    assert root.find('lessons/lesson').get('durationperiods')=='2'
    assert len(root.findall('cards/card'))==2
    preview=xml_import_payload({'path':str(target),'import_schedule':True},path=store.path)
    assert preview['can_apply'],preview

def test_group_mapping_preserves_existing_pupil_composition(tmp_path):
    from src.domain.entities import Section
    from src.data_models import WeeklySchedule
    data=school();data.sections.append(Section(id='G',name='Class / French',grade='1',count=10,is_teaching_group=True,member_section_ids=['C'],member_student_counts={'C':10},parallel_group_id='PARALLEL'))
    data.teaching_requirements[0].section_id='G';data.base_schedule=WeeklySchedule();data.sync_legacy_from_core()
    store=install(tmp_path,data);target=tmp_path/'groups.xml'
    response=xml_export_payload({'path':str(target)},path=store.path);assert response['status']=='ok'
    preview=xml_import_payload({'path':str(target)},path=store.path);assert preview['can_apply'],preview
    assert any(r['external_id'].startswith('group:') and r['target_id']=='G' for r in preview['mappings'])
    result=xml_import_payload(dict(path=str(target),apply=True,expected_revision=preview['expected_revision'],file_digest=preview['file_digest']),path=store.path)
    assert result['saved'],result
    restored,_=store.read()
    assert len(restored['sections'])==2
    group=next(s for s in restored['sections'] if s['id']=='G')
    assert group['member_student_counts']=={'C':10} and group['count']==10 and group['parallel_group_id']=='PARALLEL'

@pytest.mark.parametrize('content',[
    '<!DOCTYPE timetable [<!ENTITY x "expanded">]><timetable><teachers><teacher id="T" name="&x;"/></teachers></timetable>',
    '<timetable><teachers>',
    '<timetable><teachers><teacher id="T" name="one"/><teacher id="T" name="two"/></teachers></timetable>',
    '<timetable><periods><period period="0"/></periods></timetable>',
    '<timetable options="groupstype2"/>',
])
def test_malformed_or_unsupported_xml_never_changes_school(tmp_path,content):
    store=install(tmp_path,school());target=tmp_path/'bad.xml';target.write_text(content)
    before=store.path.read_bytes()
    response=xml_import_payload({'path':str(target),'apply':True},path=store.path)
    assert response['status']=='error' and not response['saved']
    assert store.path.read_bytes()==before

def test_mapping_ambiguity_and_stale_file_are_rejected(tmp_path):
    data=school();data.teachers[1].name=data.teachers[0].name;store=install(tmp_path,data)
    target=tmp_path/'names.xml';target.write_text('<timetable><teachers><teacher id="EXTERNAL" name="Teacher one"/></teachers></timetable>')
    result=xml_import_payload({'path':str(target)},path=store.path)
    assert not result['can_apply'] and result['mappings'][0]['action']=='ambiguous'
    request=dict(path=str(target),mapping={'teachers':{'EXTERNAL':'T1'}})
    preview=xml_import_payload(request,path=store.path);assert preview['can_apply'],preview
    before=store.path.read_bytes();target.write_text(target.read_text().replace('Teacher one','Renamed'))
    response=xml_import_payload({**request,'apply':True,'expected_revision':preview['expected_revision'],'file_digest':preview['file_digest']},path=store.path)
    assert response['status']=='error' and store.path.read_bytes()==before

def test_new_commands_reach_real_cli_with_stdin(tmp_path):
    source=Path(__file__).resolve().parents[2];(tmp_path/'scripts').mkdir()
    (tmp_path/'src').symlink_to(source/'src',target_is_directory=True)
    shutil.copy2(source/'scripts/timetable_agent_control.py',tmp_path/'scripts/timetable_agent_control.py')
    store=install(tmp_path,school());before=store.path.read_bytes()
    def command(name,payload):
        response=subprocess.run([sys.executable,str(tmp_path/'scripts/timetable_agent_control.py'),name],input=json.dumps(payload),text=True,encoding="utf-8",capture_output=True,timeout=30)
        result=json.loads(response.stdout);assert response.returncode==0,result
        return result
    assert command('export-asc-xml',{'path':str(tmp_path/'cli.xml')})['path'].endswith('cli.xml')
    assert command('import-asc-xml',{'path':str(tmp_path/'cli.xml')})['can_apply']
    comparison=command('compare-schedules',{'before':{'source':'base'},'after':{'source':'schedule','schedule':school().base_schedule.model_dump(mode='json')}})
    assert comparison['unchanged_count']==3
    assert command('recommend-constraint-weights',{'locked_teacher_ids':[]})['proposals']
    improved=command('improve-unlocked-teachers',{'locked_teacher_ids':['T1']})
    assert improved['candidate']['locked_teacher_ids']==['T1'] and improved['origin_digest']
    assert store.path.read_bytes()==before
