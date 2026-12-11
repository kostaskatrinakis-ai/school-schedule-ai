#!/usr/bin/env python3
"""Extract the x64 CRT from an already signature-verified Microsoft redist EXE.

The installer and embedded MSIs are never executed. Windows uses expand.exe to
read CABs; macOS uses bsdtar. The caller must verify Microsoft Authenticode first.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET

MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
REQUIRED_DLLS = {
    "concrt140.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
    "msvcp140_atomic_wait.dll", "msvcp140_codecvt_ids.dll",
    "vcruntime140.dll", "vcruntime140_1.dll",
}
ALLOWED_DLLS = REQUIRED_DLLS | {
    "vcamp140.dll", "vccorlib140.dll", "vcomp140.dll", "vcruntime140_threads.dll",
}


def checked(path):
    path = Path(os.path.abspath(path))
    for part in (path, *path.parents):
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise ValueError(f"Refusing symbolic-link or junction path: {part}")
    return path


def cabinet_members(payload):
    if len(payload) < 36 or payload[:4] != b"MSCF" or payload[24:26] != b"\x03\x01":
        raise ValueError("Invalid CAB header")
    size, table = struct.unpack_from("<I4xI", payload, 8)
    count = struct.unpack_from("<H", payload, 28)[0]
    flags = struct.unpack_from("<H", payload, 30)[0]
    if flags & 3:
        raise ValueError("Linked multi-cabinet payloads are not supported")
    # Signed Microsoft cabinets can append an Authenticode trailer beyond
    # cbCabinet. Their full bytes are still checked against the Burn manifest.
    if size > len(payload) or not 36 <= table < size or not 0 < count <= 4096:
        raise ValueError("Invalid CAB size or file table")
    names = []
    position = table
    for _ in range(count):
        if position + 16 >= size:
            raise ValueError("Truncated CAB file table")
        position += 16
        end = payload.find(b"\0", position, size)
        if end < 0:
            raise ValueError("Unterminated CAB member name")
        try:
            name = payload[position:end].decode("ascii")
        except UnicodeDecodeError as error:
            raise ValueError("Unexpected non-ASCII CAB member") from error
        # All relevant Burn containers and CRT cabinets have flat filenames.
        # Reject paths before invoking any external extraction program.
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name) or name in (".", ".."):
            raise ValueError(f"Unsafe CAB member name: {name!r}")
        if name.casefold() in {old.casefold() for old in names}:
            raise ValueError(f"Duplicate CAB member name: {name}")
        names.append(name)
        position = end + 1
    return names


def embedded_cabinets(payload):
    result = []
    start = 0
    while True:
        offset = payload.find(b"MSCF", start)
        if offset < 0:
            break
        start = offset + 4
        if offset + 36 > len(payload) or payload[offset + 24:offset + 26] != b"\x03\x01":
            continue
        size = struct.unpack_from("<I", payload, offset + 8)[0]
        if not 36 < size <= len(payload) - offset:
            continue
        cabinet = payload[offset:offset + size]
        cabinet_members(cabinet)
        result.append((offset, cabinet))
    if not result:
        raise ValueError("No supported CAB containers found in the redistributable")
    return result


def expand_cabinet(cabinet, destination):
    members = cabinet_members(cabinet.read_bytes())
    destination.mkdir()
    if os.name == "nt":
        tool = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/expand.exe"
        command = [str(tool), "-F:*", str(cabinet), str(destination)]
    else:
        tool = shutil.which("bsdtar")
        if not tool:
            raise ValueError("CAB extraction requires Windows expand.exe or bsdtar")
        command = [tool, "-xf", str(cabinet), "-C", str(destination)]
    subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    extracted = list(destination.iterdir())
    if {path.name for path in extracted} != set(members) or any(
            path.is_symlink() or not path.is_file() for path in extracted):
        raise ValueError("Extracted CAB members do not match the validated flat file table")
    return extracted


def pe_details(payload):
    if len(payload) < 64 or payload[:2] != b"MZ":
        raise ValueError("Expected a Windows PE binary")
    pe = struct.unpack_from("<I", payload, 60)[0]
    if pe + 24 > len(payload) or payload[pe:pe + 4] != b"PE\0\0":
        raise ValueError("Invalid Windows PE header")
    machine = struct.unpack_from("<H", payload, pe + 4)[0]
    fixed = payload.find(bytes.fromhex("bd04effe00000100"))
    if fixed < 0 or fixed + 16 > len(payload):
        raise ValueError("PE file version resource is missing")
    most, least = struct.unpack_from("<II", payload, fixed + 8)
    version = (most >> 16, most & 65535, least >> 16, least & 65535)
    return machine, version


def validate_crt_files(paths):
    rows = []
    for path in paths:
        if not path.name.endswith(".dll_amd64"):
            raise ValueError(f"Unexpected x64 CRT member: {path.name}")
        name = path.name.removesuffix("_amd64")
        if name not in ALLOWED_DLLS:
            raise ValueError(f"Unexpected CRT library: {name}")
        payload = path.read_bytes()
        machine, version = pe_details(payload)
        if machine != 0x8664:
            raise ValueError(f"CRT library is not x64: {name}")
        if version < (14, 44, 0, 0):
            raise ValueError(f"CRT library must be version 14.44 or later: {name}")
        rows.append({"filename": name, "source_cabinet_member": path.name,
                     "file_version": ".".join(map(str, version)), "machine": "0x8664",
                     "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()})
    names = [row["filename"] for row in rows]
    if len(names) != len(set(names)) or not REQUIRED_DLLS <= set(names):
        raise ValueError("The x64 CRT cabinet is missing required libraries or contains duplicates")
    if len({row["file_version"] for row in rows}) != 1:
        raise ValueError("CRT libraries must all have the same file version")
    return sorted(rows, key=lambda row: row["filename"])


def extract(archive, output):
    archive, output = checked(archive), checked(output)
    if not archive.is_file() or archive.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Redistributable must be a regular file no larger than 256 MiB")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Output must be a new or empty directory")
    if not output.parent.is_dir():
        raise ValueError("Output parent directory must already exist")
    payload = archive.read_bytes()
    _, source_version = pe_details(payload)
    with tempfile.TemporaryDirectory(prefix=".vcredist-extract-", dir=output.parent) as temporary:
        work = Path(temporary)
        extracted = []
        for index, (_, data) in enumerate(embedded_cabinets(payload)):
            cabinet = work / f"container-{index}.cab"
            cabinet.write_bytes(data)
            extracted.extend(expand_cabinet(cabinet, work / f"container-{index}"))
        matches = []
        for file in extracted:
            if file.name != "0":
                continue
            try:
                manifest = ET.fromstring(file.read_bytes())
            except ET.ParseError:
                continue
            if manifest.tag.rsplit("}", 1)[-1] != "BurnManifest":
                continue
            for node in manifest.iter():
                filename = node.attrib.get("FilePath", "").replace("\\", "/")
                if "/vcruntimeminimum_amd64/" in ("/" + filename.lower()) and filename.lower().endswith(".cab"):
                    matches.append(node.attrib)
        if len(matches) != 1:
            raise ValueError("Expected exactly one x64 minimum-runtime cabinet in the Burn manifest")
        source = matches[0]
        candidates = [file for file in extracted if file.name == source.get("SourcePath")]
        if len(candidates) != 1:
            raise ValueError("Burn manifest runtime payload is missing or ambiguous")
        cabinet = candidates[0]
        data = cabinet.read_bytes()
        if len(data) != int(source.get("FileSize", "0")) or hashlib.sha1(data).hexdigest() != source.get("Hash", "").lower():
            raise ValueError("Runtime cabinet does not match its signed Burn manifest")
        files = expand_cabinet(cabinet, work / "x64-crt")
        rows = validate_crt_files(files)
        prepared = work / "prepared"
        prepared.mkdir()
        for file in files:
            shutil.copyfile(file, prepared / file.name.removesuffix("_amd64"))
        report = {
            "source_file": str(archive), "source_bytes": len(payload),
            "source_sha256": hashlib.sha256(payload).hexdigest(),
            "source_file_version": ".".join(map(str, source_version)),
            "official_download_url": "https://aka.ms/vc14/vc_redist.x64.exe",
            "authenticode": "Caller must verify Microsoft signatures before extraction and staging.",
            "method": "CAB extraction only; installer and MSI files were not executed.",
            "source_cabinet": source["FilePath"], "source_cabinet_sha1": source["Hash"].lower(),
            "files": rows,
        }
        (prepared / "crt-source-manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        checked(output)
        if output.exists():
            output.rmdir()  # Fails safely if anything appeared during extraction.
        prepared.rename(output)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = extract(args.archive, args.output)
    print(f"Extracted {len(report['files'])} x64 CRT libraries, version {report['files'][0]['file_version']}, to {args.output}")


if __name__ == "__main__":
    main()
