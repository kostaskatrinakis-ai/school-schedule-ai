import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from src.services.app_database import sync_app_database


class TestAppDatabase(unittest.TestCase):
    def test_windows_history_envelope_and_utf8_bom_are_preserved(self):
        history = {"active_conversation_id": "chat1", "panel_width": 700, "conversations": [
            {"id": "chat1", "title": "Περιορισμός", "messages": [
                {"id": "msg1", "role": "user", "content": "Ο καθηγητής απουσιάζει τη Δευτέρα", "created_at": "2026-10-13T10:00:00Z"}
            ]}
        ]}
        self._assert_history_mirror(history, "Ο καθηγητής απουσιάζει τη Δευτέρα", "utf-8-sig")

    def test_macos_history_list_remains_compatible(self):
        history = [{"id": "chat1", "title": "Περιορισμός", "messages": [
            {"id": "msg1", "role": "assistant", "text": "Αποθηκεύτηκε ο κανόνας", "createdAt": "2026-10-13T10:00:00Z"}
        ]}]
        self._assert_history_mirror(history, "Αποθηκεύτηκε ο κανόνας", "utf-8")

    def _assert_history_mirror(self, history, expected_text, encoding):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "school_data.json"
            data.write_text(json.dumps({"school_name": "Ελληνικό σχολείο"}, ensure_ascii=False), encoding=encoding)
            data.with_name("assistant_history.json").write_text(json.dumps(history, ensure_ascii=False), encoding=encoding)
            database = data.with_suffix(".sqlite3")
            result = sync_app_database(data, database)
            self.assertEqual(result["status"], "ok")
            with closing(sqlite3.connect(database)) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM assistant_conversations").fetchone()[0], 1)
                self.assertEqual(connection.execute("SELECT text FROM assistant_messages WHERE id='msg1'").fetchone()[0], expected_text)
                stored = connection.execute("SELECT value_json FROM app_documents WHERE key='assistant_history'").fetchone()[0]
                self.assertEqual(json.loads(stored), history)

    def test_sync_app_database_stores_teaching_group_columns(self):
        root = {
            "school_name": "Test School",
            "sections": [
                {
                    "id": "Γ1",
                    "name": "Γ1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ",
                    "grade": "3",
                    "count": 25,
                },
                {
                    "id": "GRP_Γ1_FR",
                    "name": "Γ1 Γαλλικά",
                    "grade": "3",
                    "count": 12,
                    "is_teaching_group": True,
                    "member_section_ids": ["Γ1"],
                    "member_student_counts": {"Γ1": 12},
                    "parallel_group_id": "LANG_Γ1",
                    "group_subject_ids": ["FR_GYM"],
                },
            ],
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            data_path = Path(temp_dir) / "school_data.json"
            db_path = Path(temp_dir) / "app_data.sqlite3"
            data_path.write_text(json.dumps(root, ensure_ascii=False), encoding="utf-8")

            result = sync_app_database(data_path=data_path, db_path=db_path)

            self.assertEqual(result["status"], "ok")
            with closing(sqlite3.connect(db_path)) as connection:
                row = connection.execute(
                    """
                    SELECT is_teaching_group, member_section_ids, member_student_counts, parallel_group_id, group_subject_ids
                    FROM sections
                    WHERE id = ?
                    """,
                    ("GRP_Γ1_FR",),
                ).fetchone()

        self.assertEqual(row[0], 1)
        self.assertEqual(json.loads(row[1]), ["Γ1"])
        self.assertEqual(json.loads(row[2]), {"Γ1": 12})
        self.assertEqual(row[3], "LANG_Γ1")
        self.assertEqual(json.loads(row[4]), ["FR_GYM"])


if __name__ == "__main__":
    unittest.main()
