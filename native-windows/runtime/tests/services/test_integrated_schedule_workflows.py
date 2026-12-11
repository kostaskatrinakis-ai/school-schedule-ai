"""Synthetic integration of captured edits, archive restore, reports and exports."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

from openpyxl import load_workbook
from src.data_models import SchoolScheduleInput, WeeklySchedule
from src.services.schedule_archive import archive_base_schedule
from src.services.schedule_archive_restore import ArchiveRestoreStore
from src.services.schedule_editor_workflow import editor_schedule_payload
from src.services.school_data_store import SchoolDataStore
from src.services.solver_continuation import validated_checkpoint, workflow_state
from src.services.timetable_improvement import improve_schedule_candidate
from src.services import timetable_agent_control as control
from tests.services.test_schedule_editor_workflow import sample


def captured(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr('src.services.schedule_archive.ARCHIVE_ROOT', tmp_path / 'schedule_archives')
    raw = sample()
    rev = SchoolDataStore('school_data.json').write(raw, 'missing')
    value = dict(source_data=deepcopy(raw), source_kind='base', expected_revision=rev,
                 schedule=deepcopy(raw['base_schedule']), edit_scope='day', day='Monday')
    moved = editor_schedule_payload(dict(value, action='move', move=dict(
        assignment_id='M', entry_index=0, day='Monday', period=2, scope='section')))
    assert moved['status'] == 'ok', moved
    return raw, value, moved['schedule']


def store_bytes():
    return {name: Path(name).read_bytes() for name in ('school_data.json', 'app_data.sqlite3')}


def test_restore_invalidates_old_improvement_checkpoint_proposal_and_editor_save(tmp_path, monkeypatch):
    raw, value, moved = captured(tmp_path, monkeypatch)
    manager = ArchiveRestoreStore()
    manager.file_path = str(tmp_path / 'school_data.json')
    assert workflow_state(manager.data)['has_valid_schedule']
    monkeypatch.setattr(control, '_run_solver', lambda manager, data, result, **_: (data, result, True))
    monkeypatch.setattr(control, '_archive_base_schedule_safely', lambda *_, **__: None)
    candidate = improve_schedule_candidate({'prompt': ''}, manager)
    assert candidate['schedule_generated'], candidate
    job = tmp_path / 'solver_jobs/weekly.json'
    old_job = job.read_bytes()
    assert validated_checkpoint(job, manager.data) is not None
    selected = archive_base_schedule(manager.data, schedule=WeeklySchedule.model_validate(moved))
    restored = control.restore_schedule_archive_payload(dict(path=str(selected.path), kind='base',
        expected_snapshot_id=selected.snapshot_id, expected_source_revision=manager._data_revision), state_manager=manager)
    assert restored['saved'], restored
    assert manager.data.base_schedule.model_dump(mode='json') == moved
    after = store_bytes()
    assert validated_checkpoint(job, manager.data) is None
    accepted = control.accept_schedule_candidate_payload(dict(candidate_data=candidate['candidate_data']), state_manager=manager)
    assert accepted['status'] == 'error' and not accepted['saved'], accepted
    assert editor_schedule_payload(dict(value, action='save', schedule=moved))['status'] == 'error'
    assert store_bytes() == after and job.read_bytes() == old_job


def test_day_draft_report_excel_and_saved_calendar_keep_their_explicit_sources(tmp_path, monkeypatch):
    raw, value, moved = captured(tmp_path, monkeypatch)
    before = store_bytes()
    monkeypatch.setattr(control, 'StateManager', lambda: (_ for _ in ()).throw(AssertionError('read-only route')))
    report = control.schedule_report_payload({'schedule': moved})
    assert report['status'] == 'ok', report
    teacher = next(t for t in report['report']['teacher_reports'] if t['teacher_id'] == 'T1')
    monday = next(d for d in teacher['days'] if d['day'] == 'Monday')
    assert monday['lesson_periods'] == [2]
    exported = editor_schedule_payload(dict(value, action='export', schedule=moved, output_path='draft-day.xlsx'))
    assert exported['status'] == 'ok', exported
    book = load_workbook('draft-day.xlsx')
    try:
        row = next(row for row in book['Συνολικό Εκπαιδευτικών'] if row[0].value == 'Εκπαιδευτικός 1')
        assert row[1].value is None and 'Μαθηματικά' in row[2].comment.text
        text = '\n'.join(str(c.value or '') for sheet in book for row in sheet for c in row)
        assert 'Τρίτη' not in text and 'SYNTHETIC_PRIVATE_SENTINEL' not in text
    finally:
        book.close()
    path = tmp_path / 'saved.ics'
    path.write_bytes(b'preserve previous destination')
    calendar = dict(path=str(path), scope='teacher', target_id='T1', include_duties=False,
                    date_from='2026-10-05', date_to='2026-10-06', schedule_kind='base')
    rejected = control.export_ics_payload(dict(calendar, expected_schedule=moved))
    assert rejected['status'] == 'error' and path.read_bytes() == b'preserve previous destination'
    saved = control.export_ics_payload(dict(calendar, expected_schedule=raw['base_schedule']))
    assert saved['status'] == 'ok' and saved['lesson_event_count'] == 2, saved
    assert store_bytes() == before


def test_default_calendar_cli_reads_snapshot_without_cleanup_migrations_or_storage_writes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    raw = sample()
    Path('school_data.json').write_text(json.dumps(raw, ensure_ascii=False))
    Path('app_data.sqlite3').write_bytes(b'Unopened synthetic SQLite sentinel')
    before = store_bytes()
    monkeypatch.setattr(control, 'StateManager', lambda: (_ for _ in ()).throw(AssertionError('no cleanup')))
    result = control.run_control_command('export-ics', dict(path=str(tmp_path / 'calendar.ics'),
        scope='all', include_duties=False, date_from='2026-10-05', date_to='2026-10-06',
        expected_schedule=raw['base_schedule']))
    assert result['status'] == 'ok' and not result['saved'], result
    assert store_bytes() == before


def test_create_improve_availability_reads_without_background_storage_writes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    raw = sample()
    Path('school_data.json').write_text(json.dumps(raw, ensure_ascii=False))
    Path('app_data.sqlite3').write_bytes(b'Unopened synthetic SQLite sentinel')
    before = store_bytes()
    monkeypatch.setattr(control, 'StateManager', lambda: (_ for _ in ()).throw(AssertionError('no migration')))
    result = control.run_control_command('schedule-workflow')
    assert result['has_valid_schedule'] and result['can_improve'] and not result['can_create'], result
    assert not result['saved'] and store_bytes() == before
