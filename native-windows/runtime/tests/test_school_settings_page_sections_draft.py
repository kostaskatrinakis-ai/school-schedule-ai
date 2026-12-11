import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.ui import school_settings_page


class _DummyStateManager:
    def __init__(self, section_rows):
        self._section_rows = list(section_rows or [])

    def get_sections_df(self):
        return list(self._section_rows)


class TestSchoolSettingsPageSectionsDraft(unittest.TestCase):
    def test_draft_sections_survive_rerun_until_save(self):
        saved_rows = [
            {"id": "A1", "name": "A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", "grade": "1", "count": 24},
        ]
        draft_rows = saved_rows + [
            {"id": "A2", "name": "A2 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", "grade": "1", "count": 25},
        ]
        fake_st = SimpleNamespace(session_state={})
        state_manager = _DummyStateManager(saved_rows)
        expected_draft_rows = [school_settings_page._general_section_editor_row(row) for row in draft_rows]

        with patch.object(school_settings_page, "st", fake_st):
            school_settings_page._ensure_sections_editor_state(state_manager)
            saved_signature = fake_st.session_state[school_settings_page.SECTIONS_EDITOR_SOURCE_KEY]

            school_settings_page._set_sections_draft_state(expected_draft_rows)

            self.assertEqual(
                fake_st.session_state[school_settings_page.SECTIONS_EDITOR_STATE_KEY],
                expected_draft_rows,
            )
            self.assertEqual(
                fake_st.session_state[school_settings_page.SECTIONS_EDITOR_SOURCE_KEY],
                saved_signature,
            )
            self.assertEqual(
                school_settings_page._ensure_sections_editor_state(state_manager),
                expected_draft_rows,
            )


if __name__ == "__main__":
    unittest.main()
