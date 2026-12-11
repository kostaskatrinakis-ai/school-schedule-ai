"""Synthetic, solver-free checks for the six-table UTF-8 timetable profile."""
from copy import deepcopy
import json
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from src.data_models import SchoolScheduleInput
from src.services import asc_xml_export as exporter
from src.services.action_catalog import ACTION_CATALOG
from src.services.asc_xml_schema import external_id
from src.services.school_data_store import SchoolDataStore


COLUMNS = {
    'teachers': 'id,name,short', 'classes': 'id,name', 'subjects': 'id,name,short',
    'classrooms': 'id,name,short', 'groups': 'id,name,classid,entireclass',
    'cards': 'day,period,classids,groupids,subjectid,teacherids,classroomid',
}


def school():
    def entry(rid, teacher, subject, section, day, period, room=None, co=None):
        return dict(assignment_id=rid, teacher_id=teacher, subject_id=subject, section_id=section,
                    slot=dict(day=day, period=period), room_id=room, co_teacher_id=co)
    return SchoolScheduleInput.model_validate(dict(
        school_name='Συνθετικό σχολείο εξαγωγής',
        schedule_frame=dict(days=['Monday', 'Tuesday'], periods_per_day=4),
        teachers=[dict(id='Τ_άλφα', name='Δοκιμή & "Άλφα" <Βήτα>'),
                  dict(id='T2', name='Δοκιμή Βήτα'), dict(id='T3', name='Δοκιμή Γάμμα')],
        subjects=[dict(id='S1', name='Γλώσσα & Έκφραση'), dict(id='S2', name='Μάθημα "Δοκιμή"')],
        sections=[dict(id='C1', name='Α1', grade='1', count=20), dict(id='C2', name='Α2', grade='1', count=20),
                  dict(id='G1', name='Α1 + Α2 / Ομάδα', grade='1', count=20, is_teaching_group=True,
                       member_section_ids=['C1', 'C2'], member_student_counts={'C1': 10, 'C2': 10}, parallel_group_id='P1')],
        rooms=[dict(id='ROOM1', name='Αίθουσα & "1"'), dict(id='ROOM2', name='Αίθουσα 2')],
        teaching_requirements=[
            dict(id='R1', teacher_id='Τ_άλφα', subject_id='S1', section_id='C1', hours_per_week=2, room_id='ROOM1'),
            dict(id='R2', teacher_id='T2', co_teacher_id='T3', is_co_teaching=True, subject_id='S2', section_id='G1', hours_per_week=1),
            dict(id='R3', teacher_id='T3', subject_id='S2', section_id='C2', hours_per_week=3),
            dict(id='R4', teacher_id='T2', subject_id='S1', section_id='C1', hours_per_week=2, room_id='ROOM1')],
        base_schedule=dict(scheduled_assignments=[
            dict(requirement_id='R1', entries=[entry('R1', 'Τ_άλφα', 'S1', 'C1', 'Monday', p, 'ROOM1') for p in (1, 2)]),
            dict(requirement_id='R2', entries=[entry('R2', 'T2', 'S2', 'G1', 'Tuesday', 1, 'ROOM2', 'T3')]),
            dict(requirement_id='R4', entries=[entry('R4', 'T2', 'S1', 'C1', 'Tuesday', 3)])]),
        constraints=[dict(id='DOUBLE', scope='teacher', teacher_id='Τ_άλφα', subject_id='S1', section_id='C1',
                          constraint_type='teacher_consecutive_subject', min_consecutive_periods=2, is_hard=True),
                     dict(id='DISABLED_SOFT', scope='teacher', teacher_id='T2', constraint_type='unavailable',
                          day='Tuesday', period=4, is_hard=False, is_enabled=False, weight=35)],
        assistant_settings=dict(telegram_bot_token='SYNTHETIC_PRIVATE_SENTINEL'),
        wordpress_publish=dict(application_password='SYNTHETIC_PRIVATE_SENTINEL')))


def test_utf8_bytes_and_exact_six_table_shape_with_greek_and_special_characters():
    data = school()
    before = deepcopy(data)
    content, report = exporter.export_timetable_xml(data)
    assert content.startswith(b"<?xml version='1.0' encoding='UTF-8'?>")
    assert not content.startswith(b'\xef\xbb\xbf')
    assert 'Δοκιμή'.encode('utf-8') in content
    assert b'windows-1253' not in content
    root = ET.fromstring(content)  # Parse raw bytes: the declaration must be truthful.
    assert list(COLUMNS) == [node.tag for node in root]
    assert root.attrib == dict(ascttversion='2023.12.1', importtype='database', options='idprefix:SchoolScheduleAI',
                               displayname='School Schedule AI', displaycountries='gr')
    for node in root:
        assert node.get('columns') == COLUMNS[node.tag]
        assert node.get('options') == 'import:disable,canadd,canremove,canupdate,primarytt,silent'
        assert all(set(row.attrib) == set(COLUMNS[node.tag].split(',')) for row in node)
    assert root.find('teachers/teacher').get('name') == data.teachers[0].name
    assert root.find('classrooms/classroom').get('name') == data.rooms[0].name
    assert b'&amp;' in content and b'&quot;' in content and b'&lt;' in content
    assert root.find('lessons') is None and root.find('days') is None and root.find('periods') is None
    assert report['encoding'] == 'UTF-8' and report['format'] == 'timetable'
    assert data == before


def test_all_direct_card_references_and_multiclass_coteaching_are_preserved():
    root = ET.fromstring(exporter.export_timetable_xml(school())[0])
    tables = {node.tag: {row.get('id'): row for row in node} for node in root if node.tag != 'cards'}
    cards = list(root.find('cards'))
    assert len(cards) == 4
    for card in cards:
        assert 'lessonid' not in card.attrib and 'durationperiods' not in card.attrib
        for field, table in [('teacherids', 'teachers'), ('subjectid', 'subjects'), ('classids', 'classes'),
                             ('groupids', 'groups'), ('classroomid', 'classrooms')]:
            assert all(value in tables[table] for value in card.get(field).split(',') if value)
        assert set(card.get('classids').split(',')) == {tables['groups'][gid].get('classid') for gid in card.get('groupids').split(',')}
    joint = next(card for card in cards if card.get('teacherids') == 'T2,T3')
    assert joint.get('classids') == 'C1,C2'
    assert len(joint.get('groupids').split(',')) == 2
    assert all(tables['groups'][gid].get('entireclass') == '0' for gid in joint.get('groupids').split(','))
    assert joint.get('day') == '1' and joint.get('period') == '1' and joint.get('classroomid') == 'ROOM2'
    teacher_id = external_id('T', 'Τ_άλφα')
    assert [(card.get('day'), card.get('period')) for card in cards if card.get('teacherids') == teacher_id] == [('0', '1'), ('0', '2')]


def test_unplaced_hours_missing_rooms_and_all_omissions_are_reported_without_secrets():
    content, report = exporter.export_timetable_xml(school())
    assert report['unplaced_requirements'] == [
        dict(id='R3', required_periods=3, exported_periods=0, unplaced_periods=3),
        dict(id='R4', required_periods=2, exported_periods=1, unplaced_periods=1)]
    assert report['cards_without_classroom'] == 1
    root = ET.fromstring(content)
    assert len(root.find('classrooms')) == 2  # No placeholder room or fallback to the unsaved requirement room.
    assert next(card for card in root.find('cards') if card.get('period') == '3').get('classroomid') == ''
    assert {rule['id'] for rule in report['unsupported_constraints']} == {'DOUBLE', 'DISABLED_SOFT'}
    assert next(rule for rule in report['unsupported_constraints'] if rule['id'] == 'DISABLED_SOFT')['is_enabled'] is False
    for field in ['constraints', 'solver_rules', 'assistant_settings', 'wordpress_publish', 'teaching_requirements',
                  'emergency_plans', 'teachers.max_weekly_hours', 'sections.member_student_counts', 'sections.parallel_group_id', 'rooms.capacity']:
        assert field in report['non_transferred_fields']
    assert 'SYNTHETIC_PRIVATE_SENTINEL' not in content.decode('utf-8') + json.dumps(report)


def test_empty_tables_still_declare_reference_columns_and_warn_to_save_schedule():
    content, report = exporter.export_timetable_xml(SchoolScheduleInput())
    root = ET.fromstring(content)
    assert [node.tag for node in root] == list(COLUMNS)
    assert all(node.get('columns') == COLUMNS[node.tag] and len(node) == 0 for node in root)
    assert report['counts']['cards'] == 0
    assert any('Αποθήκευσε το πρόγραμμα' in warning for warning in report['warnings'])


def test_payload_routes_timetable_and_keeps_default_and_standard_unchanged(tmp_path):
    data = school(); raw = data.model_dump(mode='json'); raw['unmodeled_preserved_setting'] = {'value': 'kept'}
    store = SchoolDataStore(tmp_path / 'school_data.json'); store.write(raw, 'missing')
    before = {p: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    for index, options in enumerate([{}, {'format': 'standard'}, {'format': 'timetable'}]):
        target = tmp_path / f'out{index}.xml'
        response = exporter.xml_export_payload({'path': str(target), **options}, path=store.path)
        assert response['status'] == 'ok' and not response['saved'], response
        root = ET.fromstring(target.read_bytes())
        assert (root.find('lessons') is None) == (index == 2)
        assert target.with_suffix('.import-report.json').is_file()
    assert (tmp_path / 'out0.xml').read_bytes() == (tmp_path / 'out1.xml').read_bytes()
    assert (tmp_path / 'out0.xml').read_bytes() == exporter.export_xml(data)[0]
    assert {p: p.read_bytes() for p in before} == before


@pytest.mark.parametrize('profile', ['unknown', '', None, True, [], {}])
def test_invalid_profile_rejected_before_source_read_or_output_changes(tmp_path, monkeypatch, profile):
    target = tmp_path / 'out.xml'; target.write_bytes(b'keep previous export')
    report = target.with_suffix('.import-report.json'); report.write_bytes(b'keep previous report')
    monkeypatch.setattr(SchoolDataStore, 'read', lambda *args: pytest.fail('Invalid format must be rejected before reading source'))
    response = exporter.xml_export_payload({'path': str(target), 'format': profile}, path=tmp_path / 'absent.json')
    assert response['status'] == 'error' and not response['saved']
    assert target.read_bytes() == b'keep previous export' and report.read_bytes() == b'keep previous report'
    assert sorted(p.name for p in tmp_path.iterdir()) == ['out.import-report.json', 'out.xml']


def corrupt(data, case):
    req = data.teaching_requirements[0]
    block = data.base_schedule.scheduled_assignments[0]
    first = block.entries[0]
    if case == 'duplicate_teacher': data.teachers.append(deepcopy(data.teachers[0]))
    elif case == 'empty_id': data.teachers[0].id = ' '
    elif case == 'duplicate_requirement': data.teaching_requirements.append(deepcopy(req))
    elif case == 'unknown_teacher': req.teacher_id = 'missing'
    elif case == 'unknown_coteacher': data.teaching_requirements[1].co_teacher_id = 'missing'
    elif case == 'unknown_subject': req.subject_id = 'missing'
    elif case == 'unknown_section': req.section_id = 'missing'
    elif case == 'unknown_requirement_room': req.room_id = 'missing'
    elif case == 'unknown_entry_room': first.room_id = 'missing'
    elif case == 'group_unknown_member': data.sections[2].member_section_ids = ['missing']
    elif case == 'group_nested_member': data.sections[2].member_section_ids = ['G1']
    elif case == 'group_duplicate_member': data.sections[2].member_section_ids = ['C1', 'C1']
    elif case == 'group_empty_members': data.sections[2].member_section_ids = []
    elif case == 'orphan_schedule_block': block.requirement_id = 'missing'
    elif case == 'entry_assignment_mismatch': first.assignment_id = 'R2'
    elif case == 'entry_teacher_mismatch': first.teacher_id = 'T2'
    elif case == 'entry_subject_mismatch': first.subject_id = 'S2'
    elif case == 'entry_section_mismatch': first.section_id = 'C2'
    elif case == 'entry_coteacher_mismatch': first.co_teacher_id = 'T2'
    elif case == 'day_outside_frame': first.slot.day = 'Friday'
    elif case == 'zero_period': first.slot.period = 0
    elif case == 'period_outside_frame': first.slot.period = 5
    elif case == 'duplicate_placement': block.entries.append(deepcopy(first))
    elif case == 'too_many_periods': req.hours_per_week = 1
    elif case == 'invalid_xml_character': data.teachers[0].name = 'Forbidden\x00name'
    else: raise AssertionError(case)


@pytest.mark.parametrize('case', ['duplicate_teacher', 'empty_id', 'duplicate_requirement', 'unknown_teacher',
    'unknown_coteacher', 'unknown_subject', 'unknown_section', 'unknown_requirement_room', 'unknown_entry_room',
    'group_unknown_member', 'group_nested_member', 'group_duplicate_member', 'group_empty_members', 'orphan_schedule_block',
    'entry_assignment_mismatch', 'entry_teacher_mismatch', 'entry_subject_mismatch', 'entry_section_mismatch',
    'entry_coteacher_mismatch', 'day_outside_frame', 'zero_period', 'period_outside_frame', 'duplicate_placement',
    'too_many_periods', 'invalid_xml_character'])
def test_rejects_invalid_ids_references_slots_and_xml_characters_without_mutating_input(case):
    data = school(); corrupt(data, case); before = deepcopy(data)
    with pytest.raises(ValueError): exporter.export_timetable_xml(data)
    assert data == before


def test_rejects_exported_id_collisions(monkeypatch):
    monkeypatch.setattr(exporter, 'external_id', lambda prefix, value: 'same-id')
    with pytest.raises(ValueError, match='Σύγκρουση ID XML'):
        exporter.export_timetable_xml(school())


def test_invalid_schedule_does_not_replace_existing_export_or_source(tmp_path):
    raw = school().model_dump(mode='json')
    raw['base_schedule']['scheduled_assignments'][0]['requirement_id'] = 'missing'
    source = tmp_path / 'school_data.json'; source.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
    before = source.read_bytes()
    target = tmp_path / 'out.xml'; target.write_bytes(b'previous valid export')
    report = target.with_suffix('.import-report.json'); report.write_bytes(b'previous valid report')
    response = exporter.xml_export_payload({'path': str(target), 'format': 'timetable'}, path=source)
    assert response['status'] == 'error' and not response['saved']
    assert source.read_bytes() == before
    assert target.read_bytes() == b'previous valid export' and report.read_bytes() == b'previous valid report'


def test_catalog_recommends_timetable_profile_and_keeps_standard_available():
    action = next(action for action in ACTION_CATALOG if action.command == 'export-asc-xml')
    assert json.loads(action.payload_hint)['format'] == 'timetable'
    assert 'UTF-8' in action.description and 'format=standard' in action.description
