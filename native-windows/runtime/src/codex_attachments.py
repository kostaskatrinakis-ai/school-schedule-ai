"""Bounded document extraction for the tool-free Codex chat transport."""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree

import requests

MAX_BYTES = 20 * 1024 * 1024
MAX_CHARS = 120_000


def _clip(text: str) -> str:
    if len(text) > MAX_CHARS:
        return text[:MAX_CHARS] + "\n[Document truncated at the attachment limit.]"
    return text


def _rtf_to_text(raw: bytes) -> str:
    try:
        from striprtf.striprtf import rtf_to_text

        return _clip(rtf_to_text(raw.decode("utf-8", errors="replace")))
    except Exception:
        pass

    text = raw.decode("latin-1", errors="ignore")
    output: list[str] = []
    stack: list[bool] = []
    ignorable = False
    index = 0
    while index < len(text):
        char = text[index]
        if char == "{":
            stack.append(ignorable)
            index += 1
            continue
        if char == "}":
            ignorable = stack.pop() if stack else False
            index += 1
            continue
        if char == "\\":
            if index + 1 < len(text) and text[index + 1] in "{}\\":
                if not ignorable:
                    output.append(text[index + 1])
                index += 2
                continue
            if index + 3 < len(text) and text[index + 1] == "'":
                if not ignorable:
                    try:
                        output.append(bytes([int(text[index + 2:index + 4], 16)]).decode("cp1253", errors="replace"))
                    except ValueError:
                        pass
                index += 4
                continue
            match = re.match(r"\\([a-zA-Z*]+)(-?\d+)? ?", text[index:])
            if match:
                word, argument = match.group(1), match.group(2)
                if word == "*":
                    ignorable = True
                elif not ignorable and word in {"par", "line"}:
                    output.append("\n")
                elif not ignorable and word == "tab":
                    output.append("\t")
                elif not ignorable and word == "u" and argument is not None:
                    value = int(argument)
                    if value < 0:
                        value += 65536
                    output.append(chr(value))
                index += len(match.group(0))
                continue
            index += 1
            continue
        if not ignorable and char not in "\r\n":
            output.append(char)
        index += 1
    return _clip(re.sub(r"\n{3,}", "\n\n", "".join(output)).strip())


def _external_text_command(command: str, file: Path) -> str | None:
    executable = shutil.which(command)
    if not executable:
        return None
    result = subprocess.run([executable, str(file)], capture_output=True, text=True, timeout=30, check=False)
    if result.returncode == 0 and result.stdout.strip():
        return _clip(result.stdout)
    return None


def _pdf_to_text(file: Path) -> str:
    try:
        from pypdf import PdfReader
    except Exception as error:
        raise ValueError("Η ανάγνωση PDF στα Windows χρειάζεται το πακέτο pypdf.") from error
    reader = PdfReader(str(file), strict=False)
    if reader.is_encrypted:
        try:
            if not reader.decrypt(""):
                raise ValueError
        except Exception as error:
            raise ValueError("Το κρυπτογραφημένο PDF δεν υποστηρίζεται.") from error
    parts: list[str] = []
    for index, page in enumerate(reader.pages):
        if index >= 80:
            parts.append("[PDF truncated after 80 pages.]")
            break
        text = page.extract_text() or ""
        if text.strip():
            parts.append(text)
        if sum(len(part) for part in parts) > MAX_CHARS:
            break
    return _clip("\n\n".join(parts))


def _read_u16(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 2 > len(data):
        raise ValueError("Το .doc έχει κατεστραμμένο FIB header.")
    return int.from_bytes(data[offset : offset + 2], "little")


def _read_u32(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise ValueError("Το .doc έχει κατεστραμμένο FIB header.")
    return int.from_bytes(data[offset : offset + 4], "little")


def _doc_fib_info(word_document: bytes) -> dict[str, int | str]:
    if len(word_document) < 0x44:
        raise ValueError("Το .doc δεν έχει έγκυρο WordDocument stream.")
    if _read_u16(word_document, 0) != 0xA5EC:
        raise ValueError("Το αρχείο δεν είναι αναγνώσιμο Word Binary .doc.")
    flags = _read_u16(word_document, 0x0A)
    if flags & (0x0100 | 0x8000):
        raise ValueError("Το κρυπτογραφημένο .doc δεν υποστηρίζεται.")
    table_stream = "1Table" if flags & 0x0200 else "0Table"
    offset = 0x20
    csw = _read_u16(word_document, offset)
    offset += 2 + csw * 2
    cslw = _read_u16(word_document, offset)
    offset += 2 + cslw * 4
    cb_rg_fc_lcb = _read_u16(word_document, offset)
    offset += 2
    clx_index = 33
    if cb_rg_fc_lcb <= clx_index:
        raise ValueError("Το .doc δεν περιέχει CLX piece table.")
    clx_offset = offset + clx_index * 8
    fc_clx = _read_u32(word_document, clx_offset)
    lcb_clx = _read_u32(word_document, clx_offset + 4)
    if not lcb_clx:
        raise ValueError("Το .doc δεν περιέχει κείμενο piece table.")
    return {
        "table_stream": table_stream,
        "fc_clx": fc_clx,
        "lcb_clx": lcb_clx,
        "lid": _read_u16(word_document, 0x06),
    }


def _doc_piece_table(clx: bytes) -> tuple[list[int], bytes]:
    offset = 0
    while offset < len(clx):
        marker = clx[offset]
        offset += 1
        if marker == 0x01:
            if offset + 2 > len(clx):
                raise ValueError("Το .doc έχει κατεστραμμένο CLX group.")
            grpprl_size = _read_u16(clx, offset)
            offset += 2 + grpprl_size
            continue
        if marker == 0x02:
            if offset + 4 > len(clx):
                raise ValueError("Το .doc έχει κατεστραμμένο piece table.")
            plc_size = _read_u32(clx, offset)
            offset += 4
            end = offset + plc_size
            if plc_size < 4 or end > len(clx) or (plc_size - 4) % 12:
                raise ValueError("Το .doc έχει μη έγκυρο PlcPcd table.")
            piece_count = (plc_size - 4) // 12
            cps = [_read_u32(clx, offset + i * 4) for i in range(piece_count + 1)]
            pcds_offset = offset + (piece_count + 1) * 4
            pcds = clx[pcds_offset : pcds_offset + piece_count * 8]
            return cps, pcds
        raise ValueError("Το .doc έχει άγνωστο CLX block.")
    raise ValueError("Το .doc δεν περιέχει piece table.")


def _doc_compressed_encoding(raw: bytes, lid: int) -> str:
    # Accent byte ranges overlap across ANSI codepages. Use the document's
    # language identifier instead of misclassifying French/German as Greek.
    primary_language = lid & 0x03FF
    codepages = {0x0008: "cp1253", 0x0019: "cp1251", 0x0022: "cp1251",
                 0x0005: "cp1250", 0x000E: "cp1250", 0x0015: "cp1250",
                 0x0018: "cp1250", 0x001B: "cp1250", 0x001F: "cp1254"}
    return codepages.get(primary_language, "cp1252")


def _clean_doc_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\x07", "\t").replace("\x0b", "\n").replace("\x0c", "\n")
    text = "".join(char for char in text if char in "\n\t" or ord(char) >= 0x20)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _doc_with_olefile(file: Path) -> str | None:
    try:
        import olefile
    except Exception:
        return None
    with olefile.OleFileIO(str(file)) as ole:
        if not ole.exists("WordDocument"):
            return None
        word_document = ole.openstream("WordDocument").read()
        info = _doc_fib_info(word_document)
        table_stream = str(info["table_stream"])
        if not ole.exists(table_stream):
            raise ValueError("Το .doc δεν περιέχει το απαιτούμενο table stream.")
        table = ole.openstream(table_stream).read()
    fc_clx = int(info["fc_clx"])
    lcb_clx = int(info["lcb_clx"])
    if fc_clx + lcb_clx > len(table):
        raise ValueError("Το .doc έχει CLX offset εκτός table stream.")
    cps, pcds = _doc_piece_table(table[fc_clx : fc_clx + lcb_clx])
    lid = int(info["lid"])
    parts: list[str] = []
    total_chars = 0
    for index in range(len(cps) - 1):
        cp_start, cp_end = cps[index], cps[index + 1]
        if cp_end <= cp_start:
            continue
        pcd = pcds[index * 8 : index * 8 + 8]
        if len(pcd) < 8:
            raise ValueError("Το .doc έχει κατεστραμμένο PCD entry.")
        fc_compressed = struct.unpack_from("<I", pcd, 2)[0]
        char_count = cp_end - cp_start
        if fc_compressed & 0x40000000:
            stream_offset = (fc_compressed & 0x3FFFFFFF) // 2
            raw = word_document[stream_offset : stream_offset + char_count]
            if len(raw) < char_count:
                continue
            part = raw.decode(_doc_compressed_encoding(raw, lid), errors="replace")
        else:
            stream_offset = fc_compressed & 0x3FFFFFFF
            byte_count = char_count * 2
            raw = word_document[stream_offset : stream_offset + byte_count]
            if len(raw) < byte_count:
                continue
            part = raw.decode("utf-16le", errors="replace")
        parts.append(part)
        total_chars += len(part)
        if total_chars > MAX_CHARS:
            break
    text = _clean_doc_text("".join(parts))
    return _clip(text) if text else None


def _doc_is_encrypted(file: Path) -> bool:
    try:
        import olefile
    except Exception:
        return False
    try:
        with olefile.OleFileIO(str(file)) as ole:
            if not ole.exists("WordDocument"):
                return False
            word_document = ole.openstream("WordDocument").read(0x20)
    except Exception:
        return False
    return len(word_document) >= 0x0C and bool(_read_u16(word_document, 0x0A) & 0x0100)


def _doc_with_word_com(file: Path) -> str | None:
    if os.name != "nt":
        return None
    powershell = shutil.which("powershell") or shutil.which("powershell.exe") or shutil.which("pwsh")
    if not powershell:
        return None
    with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as output:
        output_path = Path(output.name)
    script = r'''
$ErrorActionPreference = 'Stop'
$inputPath = $args[0]
$outputPath = $args[1]
$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try { $word.AutomationSecurity = 3 } catch { }
try {
  $doc = $word.Documents.Open([ref]$inputPath, [ref]$false, [ref]$true, [ref]$false, [ref]'', [ref]'', [ref]$false, [ref]'', [ref]'', [ref]0, [ref]$false, [ref]$false, [ref]$false, [ref]$false, [ref]$false, [ref]$false)
  try { $doc.SaveAs([ref]$outputPath, [ref]2) } finally { $doc.Close([ref]$false) }
} finally {
  $word.Quit()
}
'''
    try:
        result = subprocess.run(
            [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script, str(file), str(output_path)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if result.returncode == 0 and output_path.exists():
            return _clip(output_path.read_text(encoding="utf-8", errors="replace"))
    finally:
        output_path.unlink(missing_ok=True)
    return None


def _doc_to_text(file: Path) -> str:
    if _doc_is_encrypted(file):
        raise ValueError("Το κρυπτογραφημένο .doc δεν υποστηρίζεται.")
    parser_error: Exception | None = None
    for extractor in (
        _doc_with_olefile,
        _doc_with_word_com,
        lambda path: _external_text_command("antiword", path),
        lambda path: _external_text_command("catdoc", path),
    ):
        try:
            text = extractor(file)
        except ValueError as error:
            if "κρυπτογραφημένο" in str(error):
                raise
            parser_error = error
            continue
        if text:
            return text
    if sys.platform == "darwin":
        result = subprocess.run(["/usr/bin/textutil", "-convert", "txt", "-stdout", str(file)], capture_output=True, text=True, timeout=30, check=True)
        return _clip(result.stdout)
    if parser_error is not None:
        raise ValueError("Δεν ήταν δυνατή η ανάγνωση του .doc piece table.") from parser_error
    raise ValueError("Δεν ήταν δυνατή η ανάγνωση του .doc με τα διαθέσιμα Windows εργαλεία.")


def document_text(path: str) -> str:
    file = Path(path).expanduser().resolve(strict=True)
    if not file.is_file() or file.stat().st_size > MAX_BYTES:
        raise ValueError("Το συνημμένο πρέπει να είναι αρχείο έως 20 MB.")
    extension = file.suffix.lower()
    if extension == ".pdf":
        return _pdf_to_text(file)
    if extension in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook

        workbook = load_workbook(file, read_only=True, data_only=True)
        parts: list[str] = []
        size = 0
        try:
            for sheet in workbook:
                parts.append(f"Sheet: {sheet.title}")
                for row in sheet.iter_rows(max_col=100, values_only=True):
                    line = "\t".join("" if value is None else str(value) for value in row)
                    parts.append(line)
                    size += len(line) + 1
                    if size > MAX_CHARS:
                        return _clip("\n".join(parts))
            return _clip("\n".join(parts))
        finally:
            workbook.close()
    if extension in {".docx", ".pptx", ".odt"}:
        with zipfile.ZipFile(file) as archive:
            names = [name for name in archive.namelist() if name in {"word/document.xml", "content.xml"} or (name.startswith("ppt/slides/slide") and name.endswith(".xml"))]
            parts = []
            size = 0
            for name in sorted(names):
                if archive.getinfo(name).file_size > MAX_BYTES:
                    raise ValueError("Το αποσυμπιεσμένο έγγραφο είναι υπερβολικά μεγάλο.")
                root = ElementTree.fromstring(archive.read(name))
                text = " ".join(root.itertext())
                parts.append(text)
                size += len(text)
                if size > MAX_CHARS:
                    break
            return _clip("\n".join(parts))
    if extension == ".rtf":
        return _rtf_to_text(file.read_bytes())
    if extension == ".doc":
        return _doc_to_text(file)
    if extension == ".xls":
        import pandas as pd

        sheets = pd.read_excel(file, sheet_name=None, nrows=5000)
        return _clip("\n".join(f"Sheet: {name}\n{sheet.to_csv(index=False)}" for name, sheet in sheets.items()))
    raw = file.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = raw.decode("utf-16")
        else:
            raise ValueError("Το συνημμένο δεν είναι αναγνώσιμο κείμενο UTF-8. Εξήγαγέ το σε PDF, DOCX ή XLSX.")
    if "\x00" in text:
        raise ValueError("Ο τύπος του συνημμένου δεν υποστηρίζεται για ανάγνωση κειμένου.")
    return _clip(text)


def remote_document_text(url: str, *, network_access: bool) -> str:
    if not network_access:
        raise ValueError("Η πρόσβαση στο δίκτυο είναι απενεργοποιημένη. Επισύναψε το αρχείο από τον υπολογιστή.")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Το URL του αρχείου πρέπει να χρησιμοποιεί HTTPS ή HTTP.")
    with requests.get(url, stream=True, timeout=(8, 20)) as response:
        response.raise_for_status()
        with tempfile.TemporaryDirectory(prefix="SchoolRemoteAttachment-") as directory:
            path = Path(directory) / ("attachment" + Path(parsed.path).suffix)
            with path.open("wb") as file:
                size = 0
                for chunk in response.iter_content(65536):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ValueError("Το απομακρυσμένο αρχείο υπερβαίνει τα 20 MB.")
                    file.write(chunk)
            # Close the writer before reopening: Windows does not allow the
            # default NamedTemporaryFile sharing mode to be reopened by readers.
            return document_text(str(path))
