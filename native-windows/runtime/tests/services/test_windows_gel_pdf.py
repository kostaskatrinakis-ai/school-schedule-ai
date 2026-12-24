import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from src.data_models import Assignment, SchoolScheduleInput, Teacher
from src.services.gel_groups import set_school_type, update_groups
from src.services.windows_pdf_export import export_schedule_pdf


@unittest.skipUnless(find_spec("reportlab"), "Requires Windows PDF dependencies")
class TestWindowsGelPdf(unittest.TestCase):
    def test_pdf_includes_shared_hours_only_for_participants(self):
        from reportlab.platypus import Paragraph

        data = SchoolScheduleInput(school_type="gel", sections=[
            dict(id="C1", name="Γ1", grade="3", count=2),
            dict(id="C2", name="Γ2", grade="3", count=1),
        ])
        set_school_type(data, "gel")
        update_groups(data, dict(kind="orientation", grade="3", section_ids=["C1", "C2"], groups=[
            dict(name="Θετική", track="science", shared="Κ", members={"C1": "1"}),
            dict(name="Υγεία", track="health", shared="Κ", members={"C1": "2"}),
            dict(name="Οικονομίας", track="economics", members={"C2": "1"}),
        ]))
        for n, (name, subject) in enumerate([
            ("Θετική", "OP_MATH_GEL"), ("Υγεία", "OP_BIO_GEL"), ("Οικονομίας", "OP_MATH_GEL"),
            ("Κοινή Φυσική και Χημεία · Κ", "OP_PHYS_GEL"), ("Κοινή Ιστορία ΓΠ · Κ", "HIST_GEL"),
        ]):
            group = next(s for s in data.sections if s.name == name)
            data.teachers.append(Teacher(id=f"T{n}", name=f"Teacher{n}"))
            data.assignments.append(Assignment(
                id=f"R{n}", teacher_id=f"T{n}", section_id=group.id, subject_id=subject,
                hours_per_week=1, schedule_entries=[dict(day="Monday", period=n + 1)]))
        data.sync_core_from_legacy()
        original = data.model_dump(mode="json")
        with TemporaryDirectory() as directory, \
                patch("src.services.windows_pdf_export.StateManager", return_value=SimpleNamespace(data=data)), \
                patch("src.services.windows_pdf_export._fonts", return_value=("Helvetica", "Helvetica-Bold")):
            for name, expected in [("Θετική", {0, 3, 4}), ("Υγεία", {1, 3, 4}),
                                   ("Γ1", {0, 1, 3, 4}), ("Γ2", {2})]:
                with self.subTest(name=name), patch("reportlab.platypus.Paragraph", wraps=Paragraph) as spy:
                    target = next(s.id for s in data.sections if s.name == name)
                    path = Path(directory, "test.pdf")
                    result = export_schedule_pdf(dict(target_id=target, output_path=path, staffing_notes=[]))
                    self.assertEqual(result["entities"], 1)
                    self.assertTrue(path.read_bytes().startswith(b"%PDF"))
                    text = " ".join(call.args[0] for call in spy.call_args_list)
                    self.assertEqual({i for i in range(5) if f"Teacher{i}" in text}, expected)
        self.assertEqual(data.model_dump(mode="json"), original)
