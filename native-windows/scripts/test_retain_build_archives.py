import contextlib
import hashlib
import io
import os
from pathlib import Path
import plistlib
import struct
import tempfile
import unittest
import zipfile

from retain_build_archives import retain_archives


class ArchiveRetentionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="school-archive-retention-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.releases = self.root / "releases"
        self.releases.mkdir()
        self.prefix = "SchoolScheduleAI-macOS"

    def archive(self, stamp, prefix=None, checksum=True):
        prefix = prefix or self.prefix
        path = self.releases / f"{prefix}-{stamp}.zip"
        with zipfile.ZipFile(path, "w") as archive:
            if prefix.endswith("macOS"):
                archive.writestr("School Schedule AI.app/Contents/Info.plist", plistlib.dumps({"CFBundleExecutable": "School"}))
                archive.writestr("School Schedule AI.app/Contents/MacOS/School", b"tiny application")
            else:
                archive.writestr("SchoolScheduleAI.exe", b"tiny executable")
                archive.writestr("SchoolScheduleAI.dll", b"tiny assembly")
        if checksum:
            path.with_name(path.name + ".sha256").write_text(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name + "\n")
        return path

    def retain(self, apply=True):
        with contextlib.redirect_stdout(io.StringIO()):
            return retain_archives(self.releases, self.prefix, apply=apply)

    def symlink(self, link, target, directory=False):
        try:
            link.symlink_to(target, target_is_directory=directory)
        except OSError as error:
            self.skipTest(f"Symlinks unavailable: {error}")

    def test_keeps_two_dates_and_only_removes_scoped_archive_checksum_pairs(self):
        oldest = self.archive("2026-10-17_01-02-03")
        previous = self.archive("2026-10-18_02-26")
        current = self.archive("2026-11-11_10-45-01")
        os.utime(oldest, (2_000_000_000, 2_000_000_000))
        other = self.archive("2026-09-01_01-01", "SchoolScheduleAI-win-x64")
        untouched = [other, self.releases / "school_data.json", self.releases / "report.xlsx",
                     self.releases / f"{self.prefix}.zip", self.releases / f"{self.prefix}-2026-10-01_01-01.pending.zip"]
        for path in untouched[1:]:
            path.write_bytes(b"preserve")
        nested = self.releases / "unrelated-audit"
        nested.mkdir()
        (nested / oldest.name).write_bytes(b"preserve nested data")
        self.assertEqual(self.retain(), [current, previous])
        self.assertFalse(oldest.exists())
        self.assertFalse(oldest.with_name(oldest.name + ".sha256").exists())
        self.assertTrue(all(path.exists() for path in untouched))
        self.assertTrue((nested / oldest.name).exists())

    def test_dry_run_creates_nothing_and_deletes_nothing(self):
        for day in (1, 2, 3):
            self.archive(f"2026-11-{day:02d}_10-00")
        before = {path.name: path.read_bytes() for path in self.releases.iterdir()}
        self.assertEqual(len(self.retain(apply=False)), 2)
        self.assertEqual(before, {path.name: path.read_bytes() for path in self.releases.iterdir()})

    def test_windows_package_retains_two_without_checksum_sidecars(self):
        self.prefix = "SchoolScheduleAI-win-x64"
        old = self.archive("2026-10-01_10-00", checksum=False)
        previous = self.archive("2026-10-02_10-00-01", checksum=False)
        current = self.archive("2026-10-02_10-00-02", checksum=False)
        self.assertEqual(self.retain(), [current, previous])
        self.assertFalse(old.exists())

    def test_bad_newest_archive_never_deletes_older_recovery(self):
        old = self.archive("2026-10-01_10-00")
        previous = self.archive("2026-10-02_10-00")
        broken = self.releases / f"{self.prefix}-2026-11-11_10-00.zip"
        broken.write_bytes(b"incomplete zip")
        with self.assertRaises(ValueError):
            self.retain()
        self.assertTrue(old.exists())
        self.assertTrue(previous.exists())

    def test_wrong_checksum_never_deletes_older_recovery(self):
        paths = [self.archive(f"2026-11-{day:02d}_10-00") for day in (1, 2, 3)]
        paths[-1].with_name(paths[-1].name + ".sha256").write_text("0" * 64)
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            self.retain()
        self.assertTrue(all(path.exists() for path in paths))

    def test_corrupt_payload_with_valid_central_directory_preserves_older_builds(self):
        paths = [self.archive(f"2026-11-{day:02d}_10-00", checksum=False) for day in (1, 2, 3)]
        with zipfile.ZipFile(paths[-1]) as archive:
            entry = archive.getinfo("School Schedule AI.app/Contents/MacOS/School")
        payload = bytearray(paths[-1].read_bytes())
        name_size, extra_size = struct.unpack_from("<HH", payload, entry.header_offset + 26)
        offset = entry.header_offset + 30 + name_size + extra_size
        payload[offset] ^= 1
        paths[-1].write_bytes(payload)
        # The intact central directory still advertises all application entries.
        with zipfile.ZipFile(paths[-1]) as archive:
            self.assertEqual(len(archive.infolist()), 2)
        with self.assertRaisesRegex(ValueError, "integrity check"):
            self.retain()
        self.assertTrue(all(path.exists() for path in paths))

    def test_nested_updater_alone_does_not_count_as_main_mac_application(self):
        path = self.releases / f"{self.prefix}-2026-11-11_10-00.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("School Schedule AI.app/Contents/Frameworks/Updater.app/Contents/Info.plist",
                             plistlib.dumps({"CFBundleExecutable": "Updater"}))
            archive.writestr("School Schedule AI.app/Contents/Frameworks/Updater.app/Contents/MacOS/Updater", b"updater")
        with self.assertRaisesRegex(ValueError, "missing its application"):
            self.retain()

    def test_zip_without_application_is_not_a_completed_build(self):
        paths = [self.archive(f"2026-11-{day:02d}_10-00") for day in (1, 2)]
        wrong = self.releases / f"{self.prefix}-2026-11-03_10-00.zip"
        with zipfile.ZipFile(wrong, "w") as archive:
            archive.writestr("school_data.json", b"{}")
        with self.assertRaisesRegex(ValueError, "missing its application"):
            self.retain()
        self.assertTrue(all(path.exists() for path in paths))

    def test_archive_symlink_is_rejected_without_touching_target(self):
        target = self.archive("2026-10-01_10-00")
        link = self.releases / f"{self.prefix}-2026-11-11_10-00.zip"
        self.symlink(link, target)
        before = target.read_bytes()
        with self.assertRaisesRegex(ValueError, "symbolic-link"):
            self.retain()
        self.assertEqual(before, target.read_bytes())
        self.assertTrue(link.is_symlink())

    def test_checksum_symlink_is_rejected(self):
        archive = self.archive("2026-10-01_10-00", checksum=False)
        target = self.root / "private-data.txt"
        target.write_text("private data")
        self.symlink(archive.with_name(archive.name + ".sha256"), target)
        with self.assertRaisesRegex(ValueError, "symbolic-link"):
            self.retain()
        self.assertEqual(target.read_text(), "private data")

    def test_directory_symlink_and_ancestor_symlink_are_rejected(self):
        self.archive("2026-10-01_10-00")
        link = self.root / "releases-link"
        self.symlink(link, self.releases, directory=True)
        with self.assertRaisesRegex(ValueError, "symbolic-link"):
            retain_archives(link, self.prefix, apply=True)
        parent_link = self.root / "parent-link"
        self.symlink(parent_link, self.root, directory=True)
        with self.assertRaisesRegex(ValueError, "symbolic-link"):
            retain_archives(parent_link / "releases", self.prefix, apply=True)

    def test_lock_symlink_is_rejected_before_writing(self):
        target = self.root / "private-data.txt"
        target.write_bytes(b"untouched")
        self.symlink(self.releases / ".archive-retention.lock", target)
        with self.assertRaisesRegex(ValueError, "symbolic-link"):
            self.retain()
        self.assertEqual(target.read_bytes(), b"untouched")

    def test_invalid_calendar_date_aborts_without_removing_valid_archives(self):
        paths = [self.archive(f"2026-11-{day:02d}_10-00") for day in (1, 2, 3)]
        self.archive("2026-02-30_10-00")
        with self.assertRaises(ValueError):
            self.retain()
        self.assertTrue(all(path.exists() for path in paths))

    def test_unsupported_prefix_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            retain_archives(self.releases, "school_data", apply=True)


if __name__ == "__main__":
    unittest.main()
