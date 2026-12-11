"""RFC 5545 serialization shared by lesson and duty exports; no file I/O."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

ATHENS = ZoneInfo("Europe/Athens")
DAY_CODES = {
    "Monday": ("MO", 0), "Tuesday": ("TU", 1), "Wednesday": ("WE", 2),
    "Thursday": ("TH", 3), "Friday": ("FR", 4), "Saturday": ("SA", 5),
    "Sunday": ("SU", 6),
}


def day_value(day: Any) -> str:
    return day.value if hasattr(day, "value") else str(day)


def escape_text(value: Any) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold_line(line: str) -> str:
    # Count UTF-8 octets (including the continuation space), never split a scalar.
    parts, current, size = [], "", 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 75:
            parts.append(current)
            current, size = " ", 1
        current += char
        size += width
    parts.append(current)
    return "\r\n".join(parts)


def serialize(lines: list[str]) -> str:
    return "\r\n".join(fold_line(line) for line in lines) + "\r\n"


def stable_uid(kind: str, school: str, identity: tuple[Any, ...], occurrence: date | None) -> str:
    seed = json.dumps([school, *identity, occurrence.isoformat() if occurrence else "weekly"],
                      ensure_ascii=False, separators=(",", ":"))
    return f"{kind}-{hashlib.sha256(seed.encode('utf-8')).hexdigest()}@school-schedule-ai"


def utc_text(moment: datetime) -> str:
    if moment.tzinfo is None:
        raise ValueError("Calendar timestamp must include a timezone")
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def athens_timezone_lines() -> list[str]:
    # EU last-Sunday rules in force since 1997; weekly DTSTART uses Athens clocks.
    return [
        "BEGIN:VTIMEZONE", "TZID:Europe/Athens",
        "BEGIN:DAYLIGHT", "TZOFFSETFROM:+0200", "TZOFFSETTO:+0300", "TZNAME:EEST",
        "DTSTART:19970330T030000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU", "END:DAYLIGHT",
        "BEGIN:STANDARD", "TZOFFSETFROM:+0300", "TZOFFSETTO:+0200", "TZNAME:EET",
        "DTSTART:19971026T040000", "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU", "END:STANDARD",
        "END:VTIMEZONE",
    ]
