from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DATA_FILE = "school_data.json"
DATABASE_FILE = "app_data.sqlite3"


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _slot_parts(entry: dict[str, Any]) -> tuple[str, int | None]:
    slot = _dict(entry.get("slot"))
    day = _text(slot.get("day") or entry.get("day"))
    raw_period = slot.get("period", entry.get("period"))
    try:
        period = int(raw_period)
    except (TypeError, ValueError):
        period = None
    return day, period


def _ensure_table_columns(
    connection: sqlite3.Connection,
    table_name: str,
    columns: dict[str, str],
) -> None:
    existing_columns = {
        str(row[1])
        for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    }
    for column_name, declaration in columns.items():
        if column_name in existing_columns:
            continue
        connection.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {declaration}")


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS app_documents (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS teachers (
            id TEXT PRIMARY KEY,
            name TEXT,
            specialty TEXT,
            max_weekly_hours INTEGER,
            raw_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS subjects (
            id TEXT PRIMARY KEY,
            name TEXT,
            category TEXT,
            default_hours INTEGER,
            is_lab INTEGER,
            raw_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sections (
            id TEXT PRIMARY KEY,
            name TEXT,
            grade TEXT,
            student_count INTEGER,
            section_type TEXT,
            is_teaching_group INTEGER,
            member_section_ids TEXT,
            member_student_counts TEXT,
            member_student_numbers TEXT,
            parallel_group_id TEXT,
            group_subject_ids TEXT,
            raw_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS rooms (
            id TEXT PRIMARY KEY,
            name TEXT,
            room_type TEXT,
            usage_mode TEXT,
            capacity INTEGER,
            is_lab INTEGER,
            assigned_section_id TEXT,
            raw_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS teaching_requirements (
            id TEXT PRIMARY KEY,
            teacher_id TEXT,
            subject_id TEXT,
            section_id TEXT,
            hours_per_week INTEGER,
            assignment_type TEXT,
            is_co_teaching INTEGER,
            co_teacher_id TEXT,
            room_id TEXT,
            raw_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS constraints (
            id TEXT PRIMARY KEY,
            scope TEXT,
            constraint_type TEXT,
            teacher_id TEXT,
            section_id TEXT,
            room_id TEXT,
            subject_id TEXT,
            day TEXT,
            period INTEGER,
            weight INTEGER,
            is_hard INTEGER,
            raw_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS schedule_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            schedule_kind TEXT NOT NULL,
            emergency_plan_id TEXT,
            requirement_id TEXT,
            assignment_id TEXT,
            teacher_id TEXT,
            co_teacher_id TEXT,
            subject_id TEXT,
            section_id TEXT,
            room_id TEXT,
            day TEXT,
            period INTEGER,
            raw_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS assistant_conversations (
            id TEXT PRIMARY KEY,
            title TEXT,
            created_at TEXT,
            updated_at TEXT,
            message_count INTEGER,
            raw_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS assistant_messages (
            id TEXT PRIMARY KEY,
            conversation_id TEXT,
            role TEXT,
            text TEXT,
            created_at TEXT,
            raw_json TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_schedule_entries_slot
            ON schedule_entries(schedule_kind, day, period);
        CREATE INDEX IF NOT EXISTS idx_schedule_entries_teacher
            ON schedule_entries(teacher_id, day, period);
        CREATE INDEX IF NOT EXISTS idx_schedule_entries_section
            ON schedule_entries(section_id, day, period);
        """
    )
    _ensure_table_columns(
        connection,
        "sections",
        {
            "name": "TEXT",
            "grade": "TEXT",
            "student_count": "INTEGER",
            "section_type": "TEXT",
            "is_teaching_group": "INTEGER",
            "member_section_ids": "TEXT",
            "member_student_counts": "TEXT",
            "member_student_numbers": "TEXT",
            "parallel_group_id": "TEXT",
            "group_subject_ids": "TEXT",
            "raw_json": "TEXT NOT NULL DEFAULT '{}'",
        },
    )


def _clear_rows(connection: sqlite3.Connection) -> None:
    for table in (
        "app_documents",
        "teachers",
        "subjects",
        "sections",
        "rooms",
        "teaching_requirements",
        "constraints",
        "schedule_entries",
        "assistant_conversations",
        "assistant_messages",
    ):
        connection.execute(f"DELETE FROM {table}")


def _insert_lookup_rows(connection: sqlite3.Connection, root: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    teachers = _list(root.get("teachers"))
    subjects = _list(root.get("subjects"))
    sections = _list(root.get("sections"))
    rooms = _list(root.get("rooms"))
    requirements = _list(root.get("teaching_requirements"))
    constraints = _list(root.get("constraints"))

    for row in teachers:
        item = _dict(row)
        connection.execute(
            """
            INSERT OR REPLACE INTO teachers
            (id, name, specialty, max_weekly_hours, raw_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                _text(item.get("id")),
                _text(item.get("name")),
                _text(item.get("specialty")),
                item.get("max_weekly_hours"),
                _json_text(item),
            ),
        )

    for row in subjects:
        item = _dict(row)
        connection.execute(
            """
            INSERT OR REPLACE INTO subjects
            (id, name, category, default_hours, is_lab, raw_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                _text(item.get("id")),
                _text(item.get("name")),
                _text(item.get("category")),
                item.get("default_hours"),
                int(bool(item.get("is_lab"))) if item.get("is_lab") is not None else None,
                _json_text(item),
            ),
        )

    for row in sections:
        item = _dict(row)
        connection.execute(
            """
            INSERT OR REPLACE INTO sections
            (id, name, grade, student_count, section_type, is_teaching_group,
             member_section_ids, member_student_counts, member_student_numbers, parallel_group_id, group_subject_ids, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _text(item.get("id")),
                _text(item.get("name")),
                _text(item.get("grade")),
                item.get("student_count", item.get("count")),
                _text(item.get("section_type")),
                int(bool(item.get("is_teaching_group"))) if item.get("is_teaching_group") is not None else None,
                _json_text(_list(item.get("member_section_ids"))),
                _json_text(_dict(item.get("member_student_counts"))),
                _json_text(_dict(item.get("member_student_numbers"))),
                _text(item.get("parallel_group_id")),
                _json_text(_list(item.get("group_subject_ids"))),
                _json_text(item),
            ),
        )

    for row in rooms:
        item = _dict(row)
        connection.execute(
            """
            INSERT OR REPLACE INTO rooms
            (id, name, room_type, usage_mode, capacity, is_lab, assigned_section_id, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _text(item.get("id")),
                _text(item.get("name")),
                _text(item.get("room_type")),
                _text(item.get("usage_mode")),
                item.get("capacity"),
                int(bool(item.get("is_lab"))) if item.get("is_lab") is not None else None,
                _text(item.get("assigned_section_id")),
                _json_text(item),
            ),
        )

    for row in requirements:
        item = _dict(row)
        connection.execute(
            """
            INSERT OR REPLACE INTO teaching_requirements
            (id, teacher_id, subject_id, section_id, hours_per_week,
             assignment_type, is_co_teaching, co_teacher_id, room_id, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _text(item.get("id")),
                _text(item.get("teacher_id")),
                _text(item.get("subject_id")),
                _text(item.get("section_id")),
                item.get("hours_per_week"),
                _text(item.get("assignment_type")),
                int(bool(item.get("is_co_teaching"))) if item.get("is_co_teaching") is not None else None,
                _text(item.get("co_teacher_id")),
                _text(item.get("room_id")),
                _json_text(item),
            ),
        )

    for index, row in enumerate(constraints):
        item = _dict(row)
        constraint_id = _text(item.get("id")) or f"constraint_{index + 1}"
        connection.execute(
            """
            INSERT OR REPLACE INTO constraints
            (id, scope, constraint_type, teacher_id, section_id, room_id,
             subject_id, day, period, weight, is_hard, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                constraint_id,
                _text(item.get("scope")),
                _text(item.get("constraint_type")),
                _text(item.get("teacher_id")),
                _text(item.get("section_id")),
                _text(item.get("room_id")),
                _text(item.get("subject_id")),
                _text(item.get("day")),
                item.get("period"),
                item.get("weight"),
                int(bool(item.get("is_hard"))) if item.get("is_hard") is not None else None,
                _json_text(item),
            ),
        )

    counts.update(
        {
            "teachers": len(teachers),
            "subjects": len(subjects),
            "sections": len(sections),
            "rooms": len(rooms),
            "teaching_requirements": len(requirements),
            "constraints": len(constraints),
        }
    )
    return counts


def _insert_schedule(
    connection: sqlite3.Connection,
    schedule: dict[str, Any],
    *,
    schedule_kind: str,
    emergency_plan_id: str | None = None,
) -> int:
    count = 0
    for scheduled in _list(schedule.get("scheduled_assignments")):
        scheduled_item = _dict(scheduled)
        requirement_id = _text(scheduled_item.get("requirement_id"))
        for entry in _list(scheduled_item.get("entries")):
            entry_item = _dict(entry)
            day, period = _slot_parts(entry_item)
            connection.execute(
                """
                INSERT INTO schedule_entries
                (schedule_kind, emergency_plan_id, requirement_id, assignment_id,
                 teacher_id, co_teacher_id, subject_id, section_id, room_id, day, period, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    schedule_kind,
                    emergency_plan_id,
                    requirement_id,
                    _text(entry_item.get("assignment_id")) or requirement_id,
                    _text(entry_item.get("teacher_id")),
                    _text(entry_item.get("co_teacher_id")),
                    _text(entry_item.get("subject_id")),
                    _text(entry_item.get("section_id")),
                    _text(entry_item.get("room_id")),
                    day,
                    period,
                    _json_text(entry_item),
                ),
            )
            count += 1
    return count


def _insert_schedule_rows(connection: sqlite3.Connection, root: dict[str, Any]) -> dict[str, int]:
    base_count = _insert_schedule(
        connection,
        _dict(root.get("base_schedule")),
        schedule_kind="base",
    )
    emergency_count = 0
    for plan in _list(root.get("emergency_plans")):
        item = _dict(plan)
        emergency_count += _insert_schedule(
            connection,
            _dict(item.get("repaired_schedule")),
            schedule_kind="emergency",
            emergency_plan_id=_text(item.get("id")),
        )
    return {
        "base_schedule_entries": base_count,
        "emergency_schedule_entries": emergency_count,
    }


def _insert_assistant_history(connection: sqlite3.Connection, history_path: Path) -> dict[str, int]:
    if not history_path.exists():
        return {"assistant_conversations": 0, "assistant_messages": 0}
    history = json.loads(history_path.read_text(encoding="utf-8-sig"))
    # macOS stores a list; Windows also persists the active chat and panel state.
    conversations = _list(history.get("conversations") if isinstance(history, dict) else history)
    message_count = 0
    connection.execute(
        "INSERT OR REPLACE INTO app_documents (key, value_json) VALUES (?, ?)",
        ("assistant_history", _json_text(history)),
    )
    for index, conversation in enumerate(conversations):
        item = _dict(conversation)
        conversation_id = _text(item.get("id")) or f"conversation_{index + 1}"
        messages = _list(item.get("messages"))
        connection.execute(
            """
            INSERT OR REPLACE INTO assistant_conversations
            (id, title, created_at, updated_at, message_count, raw_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                conversation_id,
                _text(item.get("title")),
                _text(item.get("createdAt") or item.get("created_at")),
                _text(item.get("updatedAt") or item.get("updated_at")),
                len(messages),
                _json_text(item),
            ),
        )
        for message_index, message in enumerate(messages):
            message_item = _dict(message)
            message_id = _text(message_item.get("id")) or f"{conversation_id}_message_{message_index + 1}"
            connection.execute(
                """
                INSERT OR REPLACE INTO assistant_messages
                (id, conversation_id, role, text, created_at, raw_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    message_id,
                    conversation_id,
                    _text(message_item.get("role")),
                    _text(message_item.get("text") or message_item.get("content")),
                    _text(message_item.get("createdAt") or message_item.get("created_at")),
                    _json_text(message_item),
                ),
            )
            message_count += 1
    return {
        "assistant_conversations": len(conversations),
        "assistant_messages": message_count,
    }


def sync_app_database(
    data_path: str | Path = DATA_FILE,
    db_path: str | Path = DATABASE_FILE,
) -> dict[str, Any]:
    data_file = Path(data_path)
    database_file = Path(db_path)
    history_file = data_file.with_name("assistant_history.json")
    root = json.loads(data_file.read_text(encoding="utf-8-sig"))
    if not isinstance(root, dict):
        raise ValueError("school_data.json must contain a JSON object")

    database_file.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database_file)) as connection, connection:
        _ensure_schema(connection)
        _clear_rows(connection)
        connection.execute(
            "INSERT OR REPLACE INTO app_documents (key, value_json) VALUES (?, ?)",
            ("school_data", _json_text(root)),
        )
        counts = _insert_lookup_rows(connection, root)
        counts.update(_insert_schedule_rows(connection, root))
        counts.update(_insert_assistant_history(connection, history_file))
        connection.execute(
            "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
            ("source_file", str(data_file)),
        )
        connection.execute(
            "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
            ("assistant_history_file", str(history_file)),
        )
        connection.execute(
            "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
            ("synced_at", datetime.now(timezone.utc).isoformat()),
        )
        connection.execute(
            "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
            ("counts_json", _json_text(counts)),
        )
        connection.commit()

    return {
        "status": "ok",
        "database_path": str(database_file),
        "source_path": str(data_file),
        "counts": counts,
    }
