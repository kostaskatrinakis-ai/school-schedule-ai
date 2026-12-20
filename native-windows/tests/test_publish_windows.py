"""Packaging transactions against disposable miniature Windows packages."""
import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import publish_windows as publisher


class PublishWindowsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir="/private/tmp" if os.name != "nt" else None)
        self.root = Path(self.temporary.name)
        self.project = self.root / "project"
        marker = self.project / "src/SchoolScheduleAI/SchoolScheduleAI.csproj"
        marker.parent.mkdir(parents=True)
        marker.write_text("<Project />")
        self.current = self.project / "dist" / publisher.NAME
        self.releases = self.project / "releases"
        self.source = self.root / "source"
        self.make_package(self.source, "new")

    def tearDown(self):
        self.temporary.cleanup()

    @staticmethod
    def cleanup_error(error_number, path):
        # Windows OS calls report the extended-length filename used by cleanup.
        filename = str(path)
        if os.name == "nt":
            filename = "\\\\?\\" + filename
        return OSError(error_number, "Injected cleanup failure", filename)

    def test_cli_loads_its_helpers_with_isolated_python_search_path(self):
        result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPTS / "publish_windows.py"), "--help"],
                                cwd=self.root, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--clean-staging", result.stdout)
        self.assertFalse(self.current.exists())

    def make_package(self, root, version):
        for name in ("SchoolScheduleAI.exe", "SchoolScheduleAI.dll", "SchoolScheduleAI.runtimeconfig.json",
                     "runtime/.python/python.exe", "runtime/scripts/windows_bridge.py", "runtime/src/state_manager.py"):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(version + ":" + name)
        for name in ("SchoolScheduleAI.exe", "SchoolScheduleAI.dll"):
            os.utime(root / name, (1577836800, 1577836800))

    def publish(self, stamp="2026-11-11_10-45"):
        return publisher.publish(self.project, self.source, stamp)

    def assert_clean_dist(self):
        self.assertEqual([p.name for p in self.current.parent.iterdir()], [publisher.NAME])
        self.assertFalse(list((self.project / ".build-release").glob("publish-*")))

    def package_zip(self, destination):
        return subprocess.run([sys.executable, "-I", "-B", str(SCRIPTS / "Package-Zip.py"),
                               str(self.source), str(destination)], cwd=self.root, capture_output=True,
                              text=True, timeout=30)

    def test_private_entries_rejected_by_both_packagers_before_writing(self):
        destination = self.root / "existing.zip"
        destination.write_bytes(b"unaltered")
        for name in ("runtime/.python/Lib/site-packages/BIN/launcher.exe",
                     ".CoDeX/config.toml", "runtime/nested/AUTH.json", "credentials.json",
                     "runtime/.python/Lib/site-packages/module/.env.local", "runtime/.env",
                     "runtime/nested/SCHOOL_DATA.json", "profiles/demo/settings.json",
                     "runtime/app_data.sqlite3-wal", "runtime/.school-backups/test.zip",
                     "auth/session.txt", "runtime/logs/debug.txt", "local/app.log.1",
                     "runtime/example.fet", "demo.ssa.json", "demo.mapping.json"):
            with self.subTest(name=name):
                # Separate fixtures ensure forbidden empty directories cannot mask later cases.
                self.source = self.root / ("fixture-" + str(len(list(self.root.iterdir()))))
                self.make_package(self.source, "fixture")
                private = self.source / name
                private.parent.mkdir(parents=True, exist_ok=True)
                private.write_text("fixture")
                with self.assertRaisesRegex(ValueError, "User data"):
                    self.publish()
                self.assertFalse(self.current.exists())
                result = self.package_zip(destination)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("User data", result.stderr)
                self.assertEqual(destination.read_bytes(), b"unaltered")

    def test_third_party_auth_modules_are_preserved(self):
        names = ["runtime/.python/Lib/site-packages/" + module for module in (
            "auth0/management/logs.py", "auth0/management/secrets/__init__.py",
            "google/auth/__init__.py", "example/bin/tool.py")]
        for name in names:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# example module")
        destination = self.root / "package.zip"
        result = self.package_zip(destination)
        self.assertEqual(result.returncode, 0, result.stderr)
        for archive in (destination, self.publish()["archive"]):
            with ZipFile(archive) as package:
                self.assertTrue(set(names).issubset(package.namelist()))

    def test_archive_rejects_windows_style_private_entry(self):
        destination = self.root / "bad.zip"
        with ZipFile(destination, "w") as archive:
            archive.writestr("SchoolScheduleAI.exe", "fixture")
            archive.writestr(r"runtime\.python\Lib\site-packages\bin\demo.exe", "fixture")
        with self.assertRaisesRegex(ValueError, "User data"):
            publisher.archive_fingerprint(destination)

    def test_first_publish_preserves_source_and_writes_verified_manifest(self):
        before = publisher.package_fingerprint(self.source)
        result = self.publish()
        self.assertEqual(publisher.package_fingerprint(self.source), before)
        self.assertEqual(publisher.package_fingerprint(self.current), before)
        self.assertEqual(publisher.archive_fingerprint(Path(result["archive"])), before)
        manifest = json.loads((self.current / publisher.MANIFEST).read_text())
        self.assertEqual(manifest["archive"], "SchoolScheduleAI-win-x64-2026-11-11_10-45.zip")
        self.assertTrue(Path(result["archive"] + ".sha256").is_file())
        self.assert_clean_dist()

    def test_three_builds_leave_only_latest_two_archives(self):
        for version, stamp in (("one", "2026-11-11_10-45"), ("two", "2026-11-11_10-46"), ("three", "2026-11-11_10-47")):
            self.make_package(self.source, version)
            self.publish(stamp)
        self.assertEqual(sorted(p.name for p in self.releases.glob("*.zip")),
                         ["SchoolScheduleAI-win-x64-2026-11-11_10-46.zip", "SchoolScheduleAI-win-x64-2026-11-11_10-47.zip"])
        self.assertEqual(len(list(self.releases.glob("*.sha256"))), 2)
        self.assertTrue((self.current / "SchoolScheduleAI.dll").read_text().startswith("three:"))
        self.assert_clean_dist()

    def test_publish_prunes_empty_numbered_duplicates_and_preserves_other_content(self):
        dist = self.current.parent
        dist.mkdir(parents=True)
        empty = dist / (publisher.NAME + ' 2')
        empty.mkdir()
        metadata_only = dist / (publisher.NAME + ' 10')
        metadata_only.mkdir()
        (metadata_only / '.DS_Store').write_bytes(b'Finder metadata')
        populated = dist / (publisher.NAME + ' 3')
        populated.mkdir()
        (populated / 'keep.txt').write_text('unowned data')
        regular = dist / (publisher.NAME + ' 4')
        regular.write_text('not a directory')
        unrelated = dist / 'other empty folder'
        unrelated.mkdir()
        self.publish()
        self.assertFalse(empty.exists())
        self.assertFalse(metadata_only.exists())
        self.assertEqual((populated / 'keep.txt').read_text(), 'unowned data')
        self.assertEqual(regular.read_text(), 'not a directory')
        self.assertTrue(unrelated.is_dir())
        self.assertTrue((self.current / 'SchoolScheduleAI.exe').is_file())

    def test_numbered_duplicate_cleanup_preserves_content_created_during_cleanup(self):
        duplicate = self.current.parent / (publisher.NAME + ' 2')
        duplicate.mkdir(parents=True)
        original_rmdir = Path.rmdir
        def populate_before_removal(path):
            if path == duplicate:
                (path / 'arriving-data.txt').write_text('synced data')
            return original_rmdir(path)
        with patch.object(Path, 'rmdir', populate_before_removal):
            self.assertEqual(publisher.prune_empty_numbered_dist_directories(self.current.parent), [])
        self.assertEqual((duplicate / 'arriving-data.txt').read_text(), 'synced data')

    @unittest.skipIf(os.name == 'nt', 'Creating symlinks may require Windows privileges')
    def test_numbered_duplicate_cleanup_preserves_symlinks_and_metadata_symlinks(self):
        dist = self.current.parent
        dist.mkdir(parents=True)
        linked = dist / (publisher.NAME + ' 2')
        linked.symlink_to(self.source, target_is_directory=True)
        metadata_link = dist / (publisher.NAME + ' 3')
        metadata_link.mkdir()
        (metadata_link / '.DS_Store').symlink_to(self.source / 'SchoolScheduleAI.dll')
        self.assertEqual(publisher.prune_empty_numbered_dist_directories(dist), [])
        self.assertTrue(linked.is_symlink())
        self.assertTrue((metadata_link / '.DS_Store').is_symlink())
        self.assertTrue((self.source / 'SchoolScheduleAI.dll').is_file())

    def test_existing_rootless_or_wrapped_archive_is_not_duplicated(self):
        self.make_package(self.current, "old")
        self.releases.mkdir()
        old_archive = self.releases / "SchoolScheduleAI-win-x64-2020-01-01_00-00.zip"
        for prefix in ("", "Previous Windows Build/"):
            with ZipFile(old_archive, "w") as archive:
                for path in self.current.rglob("*"):
                    if path.is_file():
                        archive.write(path, prefix + path.relative_to(self.current).as_posix())
            found = publisher.ensure_previous_archive(self.current, self.releases)
            self.assertEqual(found, old_archive)
            self.assertEqual(len(list(self.releases.glob("*.zip"))), 1)
        self.publish()
        self.assertEqual(len(list(self.releases.glob("*.zip"))), 2)
        self.assert_clean_dist()

    def test_archive_failure_leaves_previous_current_intact(self):
        self.make_package(self.current, "old")
        original = publisher.package_fingerprint(self.current)
        actual_write = publisher.write_archive
        def fail_new(root, *args):
            if root.name == "candidate":
                raise OSError("Injected archive failure")
            return actual_write(root, *args)
        with patch.object(publisher, "write_archive", side_effect=fail_new), self.assertRaises(OSError):
            self.publish()
        self.assertEqual(publisher.package_fingerprint(self.current), original)
        self.assertEqual(len(list(self.releases.glob("*.zip"))), 1)
        self.assert_clean_dist()

    def test_failed_current_replacement_rolls_back_and_removes_new_archive(self):
        self.make_package(self.current, "old")
        original = publisher.package_fingerprint(self.current)
        actual_move = publisher.move
        def fail_install(source, destination):
            if source.name == "candidate" and destination == self.current:
                raise OSError("Injected replacement failure")
            actual_move(source, destination)
        with patch.object(publisher, "move", side_effect=fail_install), self.assertRaises(OSError):
            self.publish()
        self.assertEqual(publisher.package_fingerprint(self.current), original)
        self.assertEqual(len(list(self.releases.glob("*.zip"))), 1)
        self.assert_clean_dist()

    def test_retention_failure_restores_previous_current(self):
        self.make_package(self.current, "old")
        original = publisher.package_fingerprint(self.current)
        actual_retention = publisher.retain_archives
        def fail_retention(directory, prefix, apply=False):
            if apply:
                raise OSError("Injected retention failure")
            return actual_retention(directory, prefix, apply)
        with patch.object(publisher, "retain_archives", side_effect=fail_retention), self.assertRaises(OSError):
            self.publish()
        self.assertEqual(publisher.package_fingerprint(self.current), original)
        self.assert_clean_dist()

    def test_failed_rollback_preserves_recovery_directory(self):
        self.make_package(self.current, "old")
        original = publisher.package_fingerprint(self.current)
        actual_retention, actual_move = publisher.retain_archives, publisher.move
        def fail_retention(directory, prefix, apply=False):
            if apply:
                raise OSError("Injected retention failure")
            return actual_retention(directory, prefix, apply)
        def fail_recovery(source, destination):
            if source == self.current and destination.name == "candidate":
                raise OSError("Injected rollback failure")
            actual_move(source, destination)
        with patch.object(publisher, "retain_archives", side_effect=fail_retention), patch.object(publisher, "move", side_effect=fail_recovery):
            with self.assertRaisesRegex(RuntimeError, "recovery files preserved"):
                self.publish()
        recovery = list((self.project / ".build-release").glob("publish-*/rollback"))
        self.assertEqual(len(recovery), 1)
        self.assertEqual(publisher.package_fingerprint(recovery[0]), original)

    def test_timestamp_collision_uses_seconds_without_overwrite(self):
        self.publish()
        self.make_package(self.source, "changed")
        result = self.publish()
        self.assertEqual(Path(result["archive"]).name, "SchoolScheduleAI-win-x64-2026-11-11_10-45-01.zip")
        self.assertEqual(len(list(self.releases.glob("*.zip"))), 2)

    def test_older_build_timestamp_cannot_replace_current_with_unretained_build(self):
        self.publish("2026-11-11_10-46")
        self.make_package(self.source, "second")
        self.publish("2026-11-11_10-47")
        original = publisher.package_fingerprint(self.current)
        archives = sorted(p.name for p in self.releases.glob("*.zip"))
        self.make_package(self.source, "backdated")
        with self.assertRaisesRegex(ValueError, "older than"):
            self.publish("2026-11-11_10-45")
        self.assertEqual(publisher.package_fingerprint(self.current), original)
        self.assertEqual(sorted(p.name for p in self.releases.glob("*.zip")), archives)
        self.assert_clean_dist()

    def test_user_data_is_rejected_before_current_changes(self):
        (self.source / "runtime/school_data.json").write_text('{"school_name":"private"}')
        with self.assertRaisesRegex(ValueError, "User data"):
            self.publish()
        self.assertFalse(self.current.exists())

    def test_private_improvement_receipt_is_rejected_before_publish(self):
        (self.source / "runtime/accepted_improvement_summary.json").write_text('{"message":"private school result"}')
        with self.assertRaisesRegex(ValueError, "User data"):
            self.publish()
        self.assertFalse(self.current.exists())
        self.assertFalse(self.releases.exists())

    @unittest.skipIf(os.name == "nt", "Creating symlinks may require Windows privileges")
    def test_source_child_and_current_symlinks_are_rejected(self):
        (self.source / "link").symlink_to(self.source / "SchoolScheduleAI.dll")
        with self.assertRaises(ValueError):
            self.publish()
        (self.source / "link").unlink()
        self.current.parent.mkdir(parents=True)
        self.current.symlink_to(self.source, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.publish()
        self.assertTrue(self.current.is_symlink())

    def test_cleanup_only_accepts_owned_staging_outside_dist(self):
        staging = self.project / ".build-release/.publish-example"
        staging.mkdir(parents=True)
        (staging / "temporary").write_text("temporary")
        publisher.cleanup_staging(self.project, staging)
        self.assertFalse(staging.exists())
        with self.assertRaises(ValueError):
            publisher.cleanup_staging(self.project, self.current)

    def test_publish_succeeds_when_finder_recreates_work_root_metadata(self):
        self.make_package(self.current, "old")
        actual_rmdir = os.rmdir
        recreations = 0

        def recreate_metadata(path, *args, **kwargs):
            nonlocal recreations
            directory = Path(path)
            if directory.name.startswith("publish-") and directory.parent.name == ".build-release" and recreations < 2:
                (directory / ".DS_Store").write_text("Finder metadata")
                recreations += 1
            return actual_rmdir(path, *args, **kwargs)

        with patch.object(publisher.os, "rmdir", side_effect=recreate_metadata):
            result = self.publish()
        self.assertEqual(recreations, 2)
        expected = publisher.package_fingerprint(self.source)
        self.assertEqual(publisher.package_fingerprint(self.current), expected)
        self.assertEqual(publisher.archive_fingerprint(Path(result["archive"])), expected)
        self.assertEqual(len(result["retained_archives"]), 2)
        self.assert_clean_dist()

    def test_metadata_cleanup_retry_is_bounded(self):
        work = self.root / "work"
        work.mkdir()
        actual_rmdir = os.rmdir
        attempts = 0

        def recreate_metadata(path, *args, **kwargs):
            nonlocal attempts
            attempts += 1
            (Path(path) / ".DS_Store").write_text("Finder metadata")
            return actual_rmdir(path, *args, **kwargs)

        with patch.object(publisher.os, "rmdir", side_effect=recreate_metadata):
            with self.assertRaises(OSError) as raised:
                publisher.remove_work(work)
        self.assertEqual(raised.exception.errno, errno.ENOTEMPTY)
        self.assertEqual(attempts, 4)  # Initial rmtree plus at most three final-directory retries.
        self.assertEqual([path.name for path in work.iterdir()], [".DS_Store"])

    def test_metadata_retry_rejects_other_files_and_metadata_directories(self):
        for contents in ("other-file", "metadata-directory"):
            with self.subTest(contents=contents):
                work = self.root / contents
                work.mkdir()
                metadata = work / ".DS_Store"
                if contents == "other-file":
                    metadata.write_text("Finder metadata")
                    (work / "keep.txt").write_text("Unexpected remaining file")
                else:
                    metadata.mkdir()
                before = sorted(path.name for path in work.iterdir())
                failure = self.cleanup_error(errno.ENOTEMPTY, work)
                with patch.object(publisher.shutil, "rmtree", side_effect=failure) as remove:
                    with self.assertRaises(OSError) as raised:
                        publisher.remove_work(work)
                self.assertIs(raised.exception, failure)
                remove.assert_called_once()
                self.assertEqual(sorted(path.name for path in work.iterdir()), before)

    @unittest.skipIf(os.name == "nt", "Creating symlinks may require Windows privileges")
    def test_metadata_retry_rejects_symlink(self):
        work = self.root / "work"
        work.mkdir()
        protected = self.root / "protected.txt"
        protected.write_text("Keep this file")
        metadata = work / ".DS_Store"
        metadata.symlink_to(protected)
        failure = self.cleanup_error(errno.ENOTEMPTY, work)
        with patch.object(publisher.shutil, "rmtree", side_effect=failure):
            with self.assertRaises(OSError) as raised:
                publisher.remove_work(work)
        self.assertIs(raised.exception, failure)
        self.assertTrue(metadata.is_symlink())
        self.assertEqual(protected.read_text(), "Keep this file")

    def test_cleanup_preserves_nonmetadata_errors_and_nested_failures(self):
        work = self.root / "work"
        work.mkdir()
        metadata = work / ".DS_Store"
        metadata.write_text("Finder metadata")
        for error_number, failing_path in ((errno.EACCES, work), (errno.ENOTEMPTY, work / "nested")):
            with self.subTest(error_number=error_number, failing_path=failing_path):
                failure = self.cleanup_error(error_number, failing_path)
                with patch.object(publisher.shutil, "rmtree", side_effect=failure):
                    with self.assertRaises(OSError) as raised:
                        publisher.remove_work(work)
                self.assertIs(raised.exception, failure)
                self.assertEqual(metadata.read_text(), "Finder metadata")

    def test_metadata_retry_does_not_delete_a_file_created_during_retry(self):
        work = self.root / "work"
        work.mkdir()
        (work / ".DS_Store").write_text("Finder metadata")
        unexpected = work / "keep.txt"
        actual_rmdir = os.rmdir
        failure = self.cleanup_error(errno.ENOTEMPTY, work)

        def create_unexpected_file(path, *args, **kwargs):
            unexpected.write_text("Keep this file")
            return actual_rmdir(path, *args, **kwargs)

        with patch.object(publisher.shutil, "rmtree", side_effect=failure) as remove:
            with patch.object(publisher.os, "rmdir", side_effect=create_unexpected_file):
                with self.assertRaises(OSError) as raised:
                    publisher.remove_work(work)
        self.assertEqual(raised.exception.errno, errno.ENOTEMPTY)
        remove.assert_called_once()
        self.assertEqual(unexpected.read_text(), "Keep this file")

    def test_metadata_retry_propagates_new_permission_failure(self):
        work = self.root / "work"
        work.mkdir()
        (work / ".DS_Store").write_text("Finder metadata")
        initial = self.cleanup_error(errno.ENOTEMPTY, work)
        denied = self.cleanup_error(errno.EACCES, work)
        with patch.object(publisher.shutil, "rmtree", side_effect=initial):
            with patch.object(publisher.os, "rmdir", side_effect=denied):
                with self.assertRaises(PermissionError) as raised:
                    publisher.remove_work(work)
        self.assertIs(raised.exception, denied)
        self.assertTrue(work.is_dir())

    def test_build_entry_point_stages_outside_dist_and_uses_transaction(self):
        script = (SCRIPTS / "Build-Windows.ps1").read_text()
        self.assertIn("$WorkRoot = Join-Path $ProjectRoot '.build-release'", script)
        self.assertIn("$Staging = Join-Path $WorkRoot", script)
        self.assertIn("publish_windows.py", script)
        self.assertIn("--root $ProjectRoot --source $Staging", script)
        self.assertIn("--root $ProjectRoot --clean-staging $Staging", script)
        self.assertIn("$RunningCurrent.Count -gt 0", script)
        for obsolete in (".previous-", "SchoolScheduleAI-win-x64.pending.zip", "windows-builds --root", "Package-Zip.py"):
            self.assertNotIn(obsolete, script)


if __name__ == "__main__":
    unittest.main()
