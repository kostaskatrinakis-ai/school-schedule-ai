from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import extract_vcredist as extractor


def cabinet(names, trailer=b""):
    table = b"".join(struct.pack("<IIHHHH", 1, 0, 0, 0, 0, 32) + name.encode() + b"\0" for name in names)
    size = 44 + len(table)
    header = struct.pack("<4sIIIIIBBHHHHH", b"MSCF", 0, size, 0, 44, 0, 3, 1, 1, len(names), 0, 0, 0)
    return header + b"\0" * 8 + table + trailer


def pe(machine=0x8664, version=(14, 52, 37029, 0)):
    payload = bytearray(1024)
    payload[:2] = b"MZ"
    struct.pack_into("<I", payload, 60, 128)
    payload[128:132] = b"PE\0\0"
    struct.pack_into("<H", payload, 132, machine)
    payload[512:520] = bytes.fromhex("bd04effe00000100")
    struct.pack_into("<II", payload, 520, version[0] << 16 | version[1], version[2] << 16 | version[3])
    return payload


class ExtractVCRedistTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="school-crt-extraction-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def crt_files(self):
        paths = []
        for name in sorted(extractor.REQUIRED_DLLS):
            path = self.root / (name + "_amd64")
            path.write_bytes(pe())
            paths.append(path)
        return paths

    def test_carves_cabinets_without_executing_installer_or_false_magic(self):
        first, second = cabinet(["0", "u0"]), cabinet(["a0", "a1"])
        payload = b"MZfakeMSCF" + bytes(50) + first + b"padding" + second
        found = extractor.embedded_cabinets(payload)
        self.assertEqual([data for _, data in found], [first, second])

    def test_signed_cabinet_trailer_is_accepted(self):
        payload = cabinet(["msvcp140.dll_amd64"], trailer=b"signature trailer")
        self.assertEqual(extractor.cabinet_members(payload), ["msvcp140.dll_amd64"])

    def test_traversal_drive_paths_and_duplicates_are_rejected(self):
        for names in (["../school_data.json"], [r"..\school_data.json"], [r"C:\private"],
                      ["/private"], ["a0", "A0"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                extractor.cabinet_members(cabinet(names))

    def test_unsafe_member_rejected_before_external_tool_or_directory_creation(self):
        source = self.root / "unsafe.cab"
        source.write_bytes(cabinet(["../private"]))
        with patch.object(extractor.subprocess, "run") as run, self.assertRaises(ValueError):
            extractor.expand_cabinet(source, self.root / "destination")
        run.assert_not_called()
        self.assertFalse((self.root / "destination").exists())

    def test_truncated_cabinet_is_rejected(self):
        with self.assertRaises(ValueError):
            extractor.cabinet_members(cabinet(["a0"])[:-1])

    def test_linked_cabinet_paths_are_rejected(self):
        payload = bytearray(cabinet(["a0"]))
        struct.pack_into("<H", payload, 30, 1)
        with self.assertRaisesRegex(ValueError, "multi-cabinet"):
            extractor.cabinet_members(payload)

    def test_coherent_x64_set_reports_versions_and_hashes(self):
        rows = extractor.validate_crt_files(self.crt_files())
        self.assertEqual({row["filename"] for row in rows}, extractor.REQUIRED_DLLS)
        self.assertEqual({row["file_version"] for row in rows}, {"14.52.37029.0"})
        self.assertTrue(all(len(row["sha256"]) == 64 for row in rows))

    def test_wrong_architecture_old_version_and_mixed_versions_rejected(self):
        for machine, version in [(0xAA64, (14, 52, 37029, 0)),
                                 (0x8664, (14, 42, 34438, 0)),
                                 (0x8664, (14, 44, 35223, 0))]:
            with self.subTest(machine=machine, version=version):
                paths = self.crt_files()
                paths[0].write_bytes(pe(machine, version))
                with self.assertRaises(ValueError):
                    extractor.validate_crt_files(paths)

    def test_incomplete_set_rejected(self):
        with self.assertRaisesRegex(ValueError, "missing required"):
            extractor.validate_crt_files(self.crt_files()[:-1])

    def test_existing_output_data_is_never_overwritten(self):
        source = self.root / "redist.exe"
        source.write_bytes(pe())
        destination = self.root / "output"
        destination.mkdir()
        private = destination / "school_data.json"
        private.write_bytes(b"preserve")
        with self.assertRaisesRegex(ValueError, "new or empty"):
            extractor.extract(source, destination)
        self.assertEqual(private.read_bytes(), b"preserve")

    def test_output_symlink_is_rejected(self):
        source = self.root / "redist.exe"
        source.write_bytes(pe())
        target = self.root / "target"
        target.mkdir()
        link = self.root / "link"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Symlinks unavailable: {error}")
        with self.assertRaisesRegex(ValueError, "symbolic-link"):
            extractor.extract(source, link)
        self.assertEqual(list(target.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
