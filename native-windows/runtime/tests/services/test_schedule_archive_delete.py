import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.services.test_schedule_archive import TestScheduleArchive as _ArchiveFixture
from src.services.schedule_archive import archive_base_schedule, list_schedule_archives
from src.services.timetable_agent_control import delete_schedule_archive_payload


class TestScheduleArchiveDelete(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "schedule_archives"
        self.root.mkdir()
        self.data = _ArchiveFixture()._data()
        self.original = self.data.model_dump(mode="json")
        self.manager = SimpleNamespace(data=self.data, get_validation_issue_counts=lambda **kw: {"error": 0, "warning": 0, "info": 0})
        self.archive_patch = patch("src.services.schedule_archive.ARCHIVE_ROOT", self.root)
        self.archive_patch.start()

    def tearDown(self):
        self.assertEqual(self.data.model_dump(mode="json"), self.original)
        self.archive_patch.stop()
        self.temp.cleanup()

    def delete(self, path):
        return delete_schedule_archive_payload({"path": str(path)}, state_manager=self.manager)

    def test_second_confirmed_delete_is_already_complete_and_keeps_other_archive(self):
        selected = archive_base_schedule(self.data, action="first")
        other = archive_base_schedule(self.data, action="other")
        other_bytes = other.path.read_bytes()
        first, second = self.delete(selected.path), self.delete(selected.path)
        self.assertEqual(first["status"], "ok")
        self.assertEqual(second["status"], "ok")
        self.assertTrue(second["archive_already_absent"])
        self.assertFalse(first["saved"] or second["saved"])
        self.assertFalse(selected.path.exists())
        self.assertEqual(other.path.read_bytes(), other_bytes)
        self.assertEqual([x.path for x in list_schedule_archives()], [other.path])

    def test_missing_in_root_snapshot_from_stale_list_is_safe(self):
        result = self.delete(self.root / "regular" / "already_removed.xlsx")
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["archive_already_absent"])

    def test_missing_outside_path_and_wrong_suffix_still_fail(self):
        for path in [Path(self.temp.name) / "outside.xlsx", self.root / "wrong.txt"]:
            self.assertEqual(self.delete(path)["status"], "error")

    def test_symlink_outside_archive_root_is_never_deleted(self):
        outside = Path(self.temp.name) / "outside.xlsx"
        outside.write_bytes(b"outside")
        link = self.root / "link.xlsx"
        link.symlink_to(outside)
        self.assertEqual(self.delete(link)["status"], "error")
        self.assertEqual(outside.read_bytes(), b"outside")
        self.assertTrue(link.is_symlink())

    def test_corrupt_or_permission_denied_existing_snapshot_still_fails(self):
        corrupt = self.root / "corrupt.xlsx"
        corrupt.write_bytes(b"invalid workbook")
        self.assertEqual(self.delete(corrupt)["status"], "error")
        self.assertTrue(corrupt.exists())
        record = archive_base_schedule(self.data)
        with patch.object(Path, "unlink", side_effect=PermissionError("denied")):
            self.assertEqual(self.delete(record.path)["status"], "error")
        self.assertTrue(record.path.exists())

    def test_unlink_race_is_already_complete(self):
        record = archive_base_schedule(self.data)
        unlink = Path.unlink
        def removed_by_other(path, *args, **kwargs):
            unlink(path)
            raise FileNotFoundError(str(path))
        with patch.object(Path, "unlink", removed_by_other):
            result = self.delete(record.path)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["archive_already_absent"])
        self.assertFalse(record.path.exists())
