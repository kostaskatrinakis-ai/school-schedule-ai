import hashlib
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.data_models import Day, EmergencyPlan, Room
from src.services.schedule_archive import archive_base_schedule, archive_emergency_plan, list_schedule_archives
from src.services.timetable_agent_control import list_schedule_archives_payload, restore_schedule_archive_payload


class TestScheduleArchiveRestore(unittest.TestCase):
    def setUp(self):
        from tests.services.test_schedule_archive import TestScheduleArchive
        self.fixture = TestScheduleArchive()
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "schedule_archives"
        self.root.mkdir()
        self.data = self.fixture._data()
        self.data.rooms = [Room(id="R1", name="Synthetic Room")]
        self.manager = SimpleNamespace(data=self.data, _data_revision="revision-1",
            get_validation_issue_counts=lambda **kwargs: {"error": 0, "warning": 0, "info": 0})
        self.manager.save_data = Mock(side_effect=self.save)
        self.root_patch = patch("src.services.schedule_archive.ARCHIVE_ROOT", self.root)
        self.root_patch.start()

    def tearDown(self):
        self.root_patch.stop()
        self.temp.cleanup()

    def save(self, data):
        self.manager.data = data.model_copy(deep=True)
        self.manager._data_revision = "revision-2"

    def archive(self, **kwargs):
        return archive_base_schedule(self.data, schedule=self.fixture._schedule(period=2), **kwargs)

    def restore(self, record, **kwargs):
        request = {"path": str(record.path), "kind": record.kind, "expected_snapshot_id": record.snapshot_id}
        request.update(kwargs)
        return restore_schedule_archive_payload(request, state_manager=self.manager)

    def assert_preserved(self, before, files):
        self.assertEqual(self.manager.data.model_dump(mode="json"), before)
        self.assertEqual({str(p): p.read_bytes() for p in self.root.rglob("*.xlsx")}, files)
        self.manager.save_data.assert_not_called()

    def state(self):
        return self.manager.data.model_dump(mode="json"), {str(p): p.read_bytes() for p in self.root.rglob("*.xlsx")}

    def test_sort_uses_instants_across_offsets_and_dst(self):
        with patch("src.services.schedule_archive._now_iso", return_value="2026-10-25T02:15:00+02:00"):
            later = self.archive(action="later")
        with patch("src.services.schedule_archive._now_iso", return_value="2026-10-25T03:00:00+03:00"):
            earlier = self.archive(action="earlier")
        self.assertEqual([r.path for r in list_schedule_archives()], [later.path, earlier.path])

    def test_local_display_uses_windows_or_posix_local_timezone(self):
        from datetime import datetime
        from src.services.schedule_archive import _display_datetime
        for timestamp in ("2026-10-25T00:30:17+00:00", "2026-10-25T01:30:29+00:00"):
            expected = datetime.fromisoformat(timestamp).astimezone()
            actual = _display_datetime(timestamp)
            self.assertIn(expected.strftime("%Y-%m-%d %H:%M:%S"), actual)
            self.assertIn(expected.strftime("%z"), actual)

    @unittest.skipUnless(hasattr(time, "tzset"), "POSIX TZ override; Windows local conversion is covered separately")
    def test_local_display_includes_seconds_and_offset_at_dst_boundary(self):
        from src.services.schedule_archive import _display_datetime
        previous = os.environ.get("TZ")
        try:
            os.environ["TZ"] = "Europe/Athens"; time.tzset()
            self.assertIn("2026-10-25 03:30:00", _display_datetime("2026-10-25T00:30:00Z"))
            self.assertIn("(+0300)", _display_datetime("2026-10-25T00:30:00Z"))
            self.assertIn("(+0200)", _display_datetime("2026-10-25T01:30:00Z"))
        finally:
            if previous is None: os.environ.pop("TZ", None)
            else: os.environ["TZ"] = previous
            time.tzset()

    def test_same_second_snapshots_have_distinct_filename_and_identity(self):
        with patch("src.services.schedule_archive._now_iso", return_value="2026-10-06T10:00:00Z"):
            first = self.archive()
            second = archive_base_schedule(self.data, schedule=self.fixture._schedule(period=3))
        self.assertNotEqual(first.filename, second.filename)
        self.assertNotEqual(first.snapshot_id, second.snapshot_id)
        for record in list_schedule_archives():
            self.assertEqual(record.snapshot_id, hashlib.sha256(record.path.read_bytes()).hexdigest())

    def test_list_reports_corrupt_files_without_mutating_any_program(self):
        self.archive()
        (self.root / "corrupt.xlsx").write_bytes(b"synthetic corrupt workbook")
        before, files = self.state()
        response = list_schedule_archives_payload(state_manager=self.manager)
        self.assertEqual(len(response["archives"]), 1)
        self.assertIn("corrupt.xlsx", response["warnings"][0])
        self.assertEqual(response["source_data_revision"], "revision-1")
        self.assert_preserved(before, files)

    def test_cli_list_is_read_only_even_when_state_manager_reads_would_write(self):
        from src.services.timetable_agent_control import run_control_command
        record = self.archive()
        school = Path(self.temp.name) / "school_data.json"
        database = school.with_name("app_data.sqlite3")
        school.write_text(self.data.model_dump_json(), encoding="utf-8")
        database.write_bytes(b"synthetic untouched database")
        before = school.read_bytes(), database.read_bytes(), record.path.read_bytes()
        with patch("src.state_manager.DATA_FILE", str(school)), patch(
                "src.services.timetable_agent_control.StateManager", side_effect=AssertionError("must not initialize")):
            response = run_control_command("list-schedule-archives")
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["source_data_revision"], hashlib.sha256(before[0]).hexdigest())
        self.assertEqual((school.read_bytes(), database.read_bytes(), record.path.read_bytes()), before)

    def test_default_restore_store_does_not_sync_or_clean_data_for_failed_selection(self):
        record = self.archive()
        school = Path(self.temp.name) / "school_data.json"
        database = school.with_name("app_data.sqlite3")
        school.write_text(self.data.model_dump_json(), encoding="utf-8")
        database.write_bytes(b"synthetic untouched database")
        record.path.write_bytes(b"synthetic corrupt replacement")
        before = school.read_bytes(), database.read_bytes()
        with patch("src.state_manager.DATA_FILE", str(school)):
            response = restore_schedule_archive_payload({"path": str(record.path), "expected_snapshot_id": record.snapshot_id})
        self.assertEqual(response["status"], "error")
        self.assertEqual((school.read_bytes(), database.read_bytes()), before)

    def test_missing_selected_snapshot_preserves_current_data(self):
        record = self.archive(); record.path.unlink()
        before, files = self.state()
        self.assertEqual(self.restore(record)["status"], "error")
        self.assert_preserved(before, files)

    def test_changed_or_corrupt_selected_snapshot_preserves_current_data(self):
        record = self.archive(); record.path.write_bytes(b"corrupt replacement")
        before, files = self.state()
        self.assertIn("άλλαξε", self.restore(record)["errors"][0])
        self.assert_preserved(before, files)

    def test_stale_current_revision_and_wrong_kind_preserve_everything(self):
        record = self.archive(); before, files = self.state()
        self.assertEqual(self.restore(record, expected_source_revision="stale")["status"], "error")
        self.assertEqual(self.restore(record, kind="emergency")["status"], "error")
        self.assert_preserved(before, files)

    def test_missing_current_references_are_rejected_before_backup(self):
        record = self.archive(); self.manager.data.teachers = []
        before, files = self.state()
        self.assertEqual(self.restore(record)["status"], "error")
        self.assert_preserved(before, files)

    def test_failed_backup_prevents_commit(self):
        record = self.archive(); before, files = self.state()
        with patch("src.services.schedule_archive_restore.archive_base_schedule", side_effect=OSError("synthetic denied")):
            self.assertEqual(self.restore(record)["status"], "error")
        self.assert_preserved(before, files)

    def test_restore_preserves_prior_program_and_repeat_is_noop(self):
        record = self.archive(); selected_bytes = record.path.read_bytes()
        response = self.restore(record, expected_source_revision="revision-1")
        self.assertEqual(response["status"], "ok")
        self.assertEqual(self.manager.data.base_schedule.entries()[0].slot.period, 2)
        self.assertEqual(record.path.read_bytes(), selected_bytes)
        backups = [r for r in list_schedule_archives() if r.action == "before_restore_base_schedule"]
        self.assertEqual(len(backups), 1)
        from src.services.schedule_archive import read_archive_payload
        self.assertEqual(read_archive_payload(backups[0].path)["schedule"]["scheduled_assignments"][0]["entries"][0]["slot"]["period"], 1)
        second = self.restore(record)
        self.assertFalse(second["saved"])
        self.assertTrue(second["archive_already_active"])
        self.manager.save_data.assert_called_once()
        self.assertEqual(len(list_schedule_archives()), 2)

    def test_real_store_empty_scaffold_rows_do_not_trigger_another_restore(self):
        from src.services.school_data_store import SchoolDataStore
        self.data.teaching_requirements.append(self.data.teaching_requirements[0].model_copy(update={"id": "OTHER"}))
        self.data.sync_legacy_from_core()
        school = Path(self.temp.name) / "school_data.json"
        SchoolDataStore(school).write(self.data.model_dump(mode="json"), "missing")
        record = self.archive()
        request = {"path": str(record.path), "expected_snapshot_id": record.snapshot_id}
        with patch("src.state_manager.DATA_FILE", str(school)):
            first = restore_schedule_archive_payload(request)
            before = school.read_bytes()
            second = restore_schedule_archive_payload(request)
        self.assertTrue(first["saved"])
        self.assertFalse(second["saved"])
        self.assertEqual(school.read_bytes(), before)
        self.assertEqual(len([r for r in list_schedule_archives() if r.action == "before_restore_base_schedule"]), 1)

    def test_emergency_restore_keeps_base_and_other_plans_and_backs_up_replaced_plan(self):
        target = EmergencyPlan(id="SYNTHETIC", day=Day.TUESDAY, repaired_schedule=self.fixture._schedule(Day.TUESDAY, 2))
        prior = target.model_copy(update={"repaired_schedule": self.fixture._schedule(Day.TUESDAY, 1)})
        other = target.model_copy(update={"id": "OTHER"})
        self.manager.data.emergency_plans = [prior, other]
        base = self.manager.data.base_schedule.model_copy(deep=True)
        record = archive_emergency_plan(self.data, target)
        response = self.restore(record)
        self.assertEqual(response["status"], "ok")
        self.assertEqual(self.manager.data.base_schedule, base)
        self.assertEqual(next(p for p in self.manager.data.emergency_plans if p.id == "OTHER"), other)
        self.assertEqual(next(p for p in self.manager.data.emergency_plans if p.id == "SYNTHETIC"), target)
        self.assertEqual(len([r for r in list_schedule_archives() if r.action == "before_restore_emergency_schedule"]), 1)

    def test_outside_symlink_is_rejected_without_touching_target(self):
        record = self.archive(); outside = Path(self.temp.name) / "outside.xlsx"
        outside.write_bytes(record.path.read_bytes())
        link = self.root / "link.xlsx"; link.symlink_to(outside)
        before, files = self.state()
        self.assertEqual(self.restore(record, path=str(link))["status"], "error")
        self.assert_preserved(before, files)
        self.assertEqual(outside.read_bytes(), record.path.read_bytes())
