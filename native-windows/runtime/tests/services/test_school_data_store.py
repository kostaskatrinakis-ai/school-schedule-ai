from contextlib import closing
import json
import sqlite3
from pathlib import Path

import pytest

from src.data_models import SchoolScheduleInput
from src.services.school_data_store import SchoolDataError, SchoolDataStore, revision
from src.state_manager import StateManager


def write_school(tmp_path, name='Existing school'):
    path = tmp_path / 'school_data.json'
    path.write_text(SchoolScheduleInput(school_name=name).model_dump_json())
    return path


@pytest.mark.parametrize('raw', [b'{"school_name":"REVIEW_SENTINEL", "teachers":[', b'{"teachers":42}', b'[]'])
def test_corrupt_load_fails_closed_and_never_overwrites(tmp_path, monkeypatch, raw):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / 'school_data.json'
    path.write_bytes(raw)
    with pytest.raises(SchoolDataError):
        StateManager()
    with pytest.raises(SchoolDataError):
        SchoolDataStore(path).write(SchoolScheduleInput().model_dump(mode='json'), revision(raw))
    assert path.read_bytes() == raw


def test_failed_reload_blocks_existing_manager_save(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = write_school(tmp_path)
    manager = StateManager()
    path.write_bytes(b'broken')
    with pytest.raises(SchoolDataError):
        manager.load_data()
    with pytest.raises(SchoolDataError):
        manager.save_data(manager.data)
    assert path.read_bytes() == b'broken'


def test_stale_writer_is_rejected_across_instances(tmp_path):
    path = write_school(tmp_path)
    first, second = SchoolDataStore(path), SchoolDataStore(path)
    a, rev = first.read()
    b, rev_b = second.read()
    a['school_name'] = 'Winner'
    first.write(a, rev)
    b['school_name'] = 'Lost update'
    with pytest.raises(SchoolDataError, match='άλλαξαν'):
        second.write(b, rev_b)
    assert json.loads(path.read_bytes())['school_name'] == 'Winner'
    with closing(sqlite3.connect(first.database)) as db, db:
        assert json.loads(db.execute("select value_json from app_documents where key='school_data'").fetchone()[0]) == a


def test_sqlite_failure_rolls_back_and_is_reported(tmp_path, monkeypatch):
    path = write_school(tmp_path)
    store = SchoolDataStore(path)
    store.sync()
    before = path.read_bytes()
    school, rev = store.read()
    school['school_name'] = 'Must not survive'
    def broken_sync(*args):
        raise sqlite3.OperationalError('disk full')
    monkeypatch.setattr('src.services.school_data_store.sync_app_database', broken_sync)
    with pytest.raises(SchoolDataError, match='SQLite'):
        store.write(school, rev)
    assert path.read_bytes() == before
    assert list(store.backups.glob('*.json'))


def test_corrupt_file_explicit_recovery_preserves_original(tmp_path):
    path = write_school(tmp_path)
    store = SchoolDataStore(path)
    original = path.read_bytes()
    school, rev = store.read()
    school['school_name'] = 'New name'
    store.write(school, rev)
    path.write_bytes(b'corrupt original')
    status = store.recovery_status()
    store.restore(status['backup'], status['expected_revision'])
    assert path.read_bytes() == original
    assert [p.read_bytes() for p in store.backups.glob('*.preserved')] == [b'corrupt original']
    assert store.sync()['status'] == 'ok'


def test_recovery_refuses_changed_data_and_path_escape(tmp_path):
    path = write_school(tmp_path)
    store = SchoolDataStore(path)
    school, rev = store.read()
    school['school_name'] = 'Second'
    store.write(school, rev)
    status = store.recovery_status()
    school, rev = store.read()
    school['school_name'] = 'Third'
    store.write(school, rev)
    with pytest.raises(SchoolDataError, match='άλλαξαν'):
        store.restore(status['backup'], status['expected_revision'])
    with pytest.raises(SchoolDataError):
        store.restore('../school_data.json', rev)


def test_first_school_creation_and_backup_retention(tmp_path):
    store = SchoolDataStore(tmp_path / 'school_data.json')
    school, rev = store.read()
    assert rev == 'missing'
    for number in range(24):
        school['school_name'] = str(number)
        rev = store.write(school, rev)
    assert len(list(store.backups.glob('*.json'))) == 20


def test_state_manager_conflict_does_not_replace_successful_save(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write_school(tmp_path)
    a, b = StateManager(), StateManager()
    a.data.school_name = 'A'
    a.save_data(a.data)
    b.data.school_name = 'B'
    with pytest.raises(SchoolDataError):
        b.save_data(b.data)
    assert StateManager().data.school_name == 'A'


def test_state_manager_keeps_additional_school_fields_when_saving(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = write_school(tmp_path)
    original = json.loads(path.read_bytes())
    original['additional_school_settings'] = {'nested': ['keep', 7]}
    path.write_text(json.dumps(original))
    manager = StateManager()
    manager.data.school_name = 'Updated school'
    manager.save_data(manager.data)
    saved = json.loads(path.read_bytes())
    assert saved['school_name'] == 'Updated school'
    assert saved['additional_school_settings'] == original['additional_school_settings']


def test_interrupted_mirror_commit_is_repaired_on_next_sync(tmp_path, monkeypatch):
    path = write_school(tmp_path)
    store = SchoolDataStore(path)
    store.sync()
    school, rev = store.read()
    school['school_name'] = 'Durable new revision'
    def interrupted(*args):
        raise KeyboardInterrupt('simulate process termination after atomic JSON write')
    with monkeypatch.context() as patch:
        patch.setattr('src.services.school_data_store.sync_app_database', interrupted)
        with pytest.raises(KeyboardInterrupt):
            store.write(school, rev)
    assert store.pending_sync.exists()
    store.sync()
    assert not store.pending_sync.exists()
    with closing(sqlite3.connect(store.database)) as db, db:
        assert json.loads(db.execute("select value_json from app_documents where key='school_data'").fetchone()[0]) == school


def test_two_processes_cannot_both_commit_same_revision(tmp_path):
    import subprocess
    import sys
    path = write_school(tmp_path)
    source = Path(__file__).resolve().parents[2]
    script = '''
import sys,time
sys.path.insert(0,sys.argv[1])
from src.services.school_data_store import SchoolDataStore, SchoolDataError
store=SchoolDataStore(sys.argv[2]); school,rev=store.read()
from pathlib import Path
Path(sys.argv[3]).touch()
while not Path(sys.argv[4]).exists(): time.sleep(.01)
school['school_name']=sys.argv[3]
try: store.write(school,rev)
except SchoolDataError: sys.exit(3)
'''
    gate = tmp_path/'go'
    processes = [subprocess.Popen([sys.executable, '-c', script, str(source), str(path), str(tmp_path/str(n)), str(gate)]) for n in (1,2)]
    import time
    try:
        deadline=time.monotonic()+5
        while not all((tmp_path/str(n)).exists() for n in (1,2)):
            assert time.monotonic()<deadline
            time.sleep(.01)
        gate.touch()
        assert sorted(p.wait(timeout=5) for p in processes)==[0,3]
    finally:
        for process in processes:
            if process.poll() is None: process.kill(); process.wait()
