"""Synthetic subject identity, contrast and native/export parity; no solving."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import unittest

from openpyxl import load_workbook
from src.services.subject_colors import contrast, hex_color, stable_hash, subject_style
from src.services.schedule_excel_views import export_schedule_views
from src.services.schedule_web_export import _lesson_cell
from tests.services.test_schedule_excel_views import sample


class SubjectColorTests(unittest.TestCase):
    def test_standard_catalog_and_512_custom_subjects_avoid_old_color_collisions(self):
        path = Path(__file__).parents[2] / "src/services/subject_colors_v1.json"
        catalog = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(catalog["slots"]), 64)
        self.assertEqual(len(set(catalog["slots"])), 64)
        fixed = [subject_style(identifier) for identifier in catalog["subjects"]]
        self.assertEqual(len({style.base for style in fixed}), 26)
        self.assertEqual(len({style.cue for style in fixed}), 26)
        custom = [subject_style(f"CUSTOM_{index:04d}", "Μαθηματικά") for index in range(512)]
        self.assertEqual(len({style.base for style in custom}), 512)
        self.assertEqual(len({style.cue for style in custom}), 512)
        for dark in [False, True]:
            self.assertEqual(len({(style.colors(dark=dark).accent, style.colors(dark=dark).surface) for style in custom}), 512)
            self.assertGreaterEqual(len({style.colors(dark=dark).surface for style in custom}), 500)

    def test_renames_order_filters_extensions_and_unicode_do_not_change_identity(self):
        original = {f"CUSTOM_{i:04d}": subject_style(f"CUSTOM_{i:04d}", "Πριν") for i in range(80)}
        for identifier in reversed(original):
            self.assertEqual(subject_style(identifier, "Μετά"), original[identifier])
        subject_style("ADDED_SUBJECT")
        for identifier in list(original)[::3]:
            self.assertEqual(subject_style(identifier), original[identifier])
        self.assertNotEqual(subject_style("math-a", "Μαθηματικά"), subject_style("math-b", "Μαθηματικά"))
        self.assertEqual(stable_hash("hello"), 0xA430D84680AABD0B)
        self.assertEqual(subject_style("Δοκιμή"), subject_style("Δοκιμη\u0301"))

    def test_all_subjects_have_accessible_light_dark_and_increased_contrast(self):
        for identifier in ["MATH_GYM", "FR_GYM"] + [f"CUSTOM_{i:04d}" for i in range(512)]:
            style = subject_style(identifier)
            for dark in [False, True]:
                for increased in [False, True]:
                    colors = style.colors(dark=dark, increased_contrast=increased)
                    self.assertGreaterEqual(contrast(colors.foreground, colors.surface), 7)
                    self.assertGreaterEqual(contrast(colors.accent, colors.surface), 7 if increased else 4.5)
                    self.assertTrue(style.glyph and style.cue and style.symbol_name)

    def test_shared_native_catalog_and_golden_export_vectors_are_identical(self):
        root = Path(__file__).parents[2]
        catalog = root / "src/services/subject_colors_v1.json"
        native = root.parent / "src/SchoolScheduleAI/Assets/subject-colors-v1.json"
        self.assertEqual(catalog.read_bytes(), native.read_bytes())
        records = json.loads((root / "src/services/subject_colors_contract_v1.json").read_text(encoding="utf-8"))
        for record in records:
            style = subject_style(record["subject_id"])
            self.assertEqual((hex_color(style.base), style.cue, style.glyph, style.symbol_name),
                             (record["base"], record["cue"], record["glyph"], record["symbol_name"]))
            for name, expected in record["appearances"].items():
                colors = style.colors(dark=name.startswith("dark"), increased_contrast=name.endswith("increased"))
                self.assertEqual({token: hex_color(getattr(colors, token)) for token in expected}, expected)

    def test_workbook_all_views_share_color_with_labels_links_and_no_data_mutation(self):
        data = sample()
        before = deepcopy(data.model_dump(mode="json"))
        book = load_workbook(BytesIO(export_schedule_views(data, data.base_schedule)))
        expected = subject_style("FR", "Γαλλικά")
        colored = []
        for sheet in book.worksheets[1:]:
            for row in sheet:
                for cell in row:
                    if cell.comment and f"{expected.glyph} {expected.cue}" in cell.comment.text:
                        colored.append(cell)
                        self.assertEqual(cell.fill.fgColor.rgb[-6:], hex_color(expected.colors().surface))
                        self.assertEqual(cell.border.left.color.rgb[-6:], hex_color(expected.colors().accent))
                        self.assertIn("Γαλλικά", cell.comment.text)
        self.assertGreaterEqual(len(colored), 9)
        home = book["Προβολές"]
        self.assertTrue(home["A11"].hyperlink.location.startswith("'Προβολές'!A"))
        self.assertTrue(any(expected.cue in str(cell.value) for row in home for cell in row))
        self.assertEqual(data.model_dump(mode="json"), before)

    def test_parallel_slot_styles_are_order_independent_and_keep_each_subject_label(self):
        from openpyxl import Workbook
        from src.services.subject_colors import workbook_subject_cell
        lessons = [{"subject_id": "MATH_GYM", "subject": "Μαθηματικά"},
                   {"subject_id": "FR_GYM", "subject": "Γαλλικά"}]
        book = Workbook()
        first, second = book.active["A1"], book.active["A2"]
        workbook_subject_cell(first, lessons)
        workbook_subject_cell(second, list(reversed(lessons)))
        self.assertEqual(first.fill.fgColor.rgb, second.fill.fgColor.rgb)
        self.assertEqual(first.border.left.style, second.border.left.style)
        self.assertEqual(first.border.left.color.rgb, second.border.left.color.rgb)
        self.assertEqual(first.comment.text, second.comment.text)
        self.assertIn("Μαθηματικά", first.comment.text)
        self.assertIn("Γαλλικά", first.comment.text)

    def test_html_subject_ids_and_labels_are_escaped_and_have_accessible_appearance_tokens(self):
        lesson = {"subject_id": 'custom-"<script>', "subject": "<img src=x>", "teacher": "A", "section": "Α1"}
        output = _lesson_cell([lesson], mode="section")
        self.assertNotIn("<script>", output)
        self.assertNotIn("<img src=x>", output)
        self.assertIn('data-subject-id="custom-&quot;&lt;script&gt;"', output)
        self.assertIn("--ssp-light-surface:", output)
        self.assertIn("--ssp-dark-hc-accent:", output)
        self.assertIn(subject_style(lesson["subject_id"]).cue, output)


if __name__ == "__main__":
    unittest.main()
