#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)


def _read_payload() -> dict[str, Any]:
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Bridge payload must be a JSON object.")
    return value


def _revision(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "missing"


def _state_manager():
    from src.state_manager import StateManager

    return StateManager()


def _ensure_clean_state() -> dict[str, Any]:
    from src.data_models import SchoolScheduleInput
    from src.services.school_data_store import SchoolDataStore

    path = PROJECT_ROOT / "school_data.json"
    store = SchoolDataStore(path)
    created = False
    if not path.exists():
        empty = SchoolScheduleInput().model_dump(mode="json")
        store.write(empty, "missing")
        created = True
    else:
        store.sync()
    # Apply the same legacy migrations as later control calls before C# reads
    # the first form revision, so a migration cannot invalidate that first edit.
    _state_manager()
    return {
        "status": "ok",
        "saved": created,
        "message": "Το Windows runtime αρχικοποιήθηκε.",
        "revision": _revision(path),
        "database": str(path.with_name("app_data.sqlite3")),
    }


def _read_school_data() -> dict[str, Any]:
    from src.services.school_data_store import SchoolDataStore

    path = PROJECT_ROOT / "school_data.json"
    root, expected = SchoolDataStore(path).read()
    root["_native_expected_revision"] = expected
    return {"status": "ok", "data": root, "expected_revision": expected}


def _save_school_data(payload: dict[str, Any]) -> dict[str, Any]:
    from src.services.school_data_store import SchoolDataStore

    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("save-school-data requires {data:{...}}.")
    expected = str(payload.get("expected_revision") or "")
    if not expected:
        raise ValueError("save-school-data requires expected_revision.")
    revision = SchoolDataStore(PROJECT_ROOT / "school_data.json").write(data, expected)
    return {"status": "ok", "saved": True, "expected_revision": revision}


def _control(command: str, payload: Any) -> dict[str, Any]:
    from src.services.timetable_agent_control import run_control_command

    text = payload if isinstance(payload, str) else json.dumps(payload or {}, ensure_ascii=False)
    return run_control_command(command, text)


def _assistant_local(payload: dict[str, Any]) -> dict[str, Any]:
    prompt = str(payload.get("prompt") or payload.get("message") or "").strip()
    return _control("assistant-local", {"message": prompt, "prompt": prompt})


def _codex_status() -> dict[str, Any]:
    try:
        from src.codex_app_server import resolve_codex_binary

        binary = resolve_codex_binary()
        return {"status": "ok", "message": f"Codex CLI: {binary.version}", "path": binary.path}
    except Exception as exc:
        return {"status": "error", "saved": False, "message": str(exc), "errors": [str(exc)]}


def _export_pdf(payload: dict[str, Any]) -> dict[str, Any]:
    from src.services.windows_pdf_export import export_schedule_pdf

    return export_schedule_pdf(payload)


def dispatch(command: str, payload: dict[str, Any]) -> dict[str, Any]:
    if command == "initialize":
        return _ensure_clean_state()
    if command == "status":
        result = _control("status", {})
        result.setdefault("message", "Το backend είναι διαθέσιμο.")
        return result
    if command == "read-school-data":
        return _read_school_data()
    if command == "save-school-data":
        return _save_school_data(payload)
    if command == "control":
        return _control(str(payload.get("command") or ""), payload.get("payload") or {})
    if command == "assistant-local":
        return _assistant_local(payload)
    if command == "codex-status":
        return _codex_status()
    if command == "export-pdf":
        return _export_pdf(payload)
    return {"status": "error", "saved": False, "errors": [f"Unknown Windows bridge command: {command}"]}


def main() -> int:
    parser = argparse.ArgumentParser(description="School Schedule AI Windows JSON bridge")
    parser.add_argument("command")
    args = parser.parse_args()
    try:
        result = dispatch(args.command, _read_payload())
    except Exception as exc:
        result = {"status": "error", "saved": False, "errors": [str(exc)], "message": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") in {"ok", None} else 1


if __name__ == "__main__":
    raise SystemExit(main())
