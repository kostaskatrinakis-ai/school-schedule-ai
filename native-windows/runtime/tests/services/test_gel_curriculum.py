import unittest

from src.data_models import AssignmentType, SchoolScheduleInput
from src.gel_curriculum import (
    GEL_ASSIGNMENTS, GEL_SUBJECT_NAMES, GEL_TRACKS, GEL_VIRTUAL_SUBJECTS,
    gel_assignment_advisories, gel_subject_hours,
)
from src.greek_curriculum import get_default_hours, get_default_subjects, get_eligible_teachers


class TestGelCurriculum(unittest.TestCase):
    def test_weekly_targets_and_alternatives(self):
        for letter, greek, number, total in [("A", "Α", 1, 35), ("B", "Β", 2, 35), ("C", "Γ", 3, 32)]:
            for grade in (letter, greek, greek + "΄", str(number), number):
                with self.subTest(grade=grade):
                    targets = get_default_hours("gel", grade)
                    self.assertEqual(sum(targets.values()), total)
                    self.assertLessEqual(set(targets), set(GEL_SUBJECT_NAMES))
                    self.assertEqual(targets, get_default_hours("gel", letter))
                    options = gel_subject_hours(grade)
                    self.assertEqual(options["ETH_GEL"], options["REL_GEL"])
                    self.assertFalse(set(options) & GEL_VIRTUAL_SUBJECTS)
                    if letter != "C":
                        self.assertEqual(options["DE_GEL"], targets["2LANG_GEL"])
                        self.assertEqual(options["FR_GEL"], targets["2LANG_GEL"])
                    else:
                        self.assertEqual(options["HIST_GEL"], 2)
                        self.assertEqual(options["MATH_GEL"], 2)
                        self.assertNotIn("FR_GEL", options)
        self.assertEqual(get_default_hours("gel", "4"), {})
        self.assertEqual(get_default_hours("gel", "A")["ANC_GEL"], 5)
        self.assertEqual(get_default_hours("gel", "A")["GLOS_GEL"], 4)
        self.assertEqual(get_default_hours("gel", "B")["PHIL_GEL"], 2)
        self.assertEqual(get_default_hours("gel", "C")["GLOS_GEL"], 6)

    def test_each_path_covers_one_pupil_and_has_real_subjects(self):
        subjects = get_default_subjects("gel")
        self.assertEqual({s.id for s in subjects}, set(GEL_ASSIGNMENTS))
        self.assertEqual(len(subjects), len(GEL_ASSIGNMENTS))
        self.assertEqual(set(GEL_ASSIGNMENTS), set().union(*(gel_subject_hours(g) for g in "ABC")))
        for grade, common, orientation in [("B", 30, 5), ("C", 14, 18)]:
            totals = get_default_hours("gel", grade)
            self.assertEqual(totals.pop("OP_GEL"), orientation)
            self.assertEqual(sum(totals.values()), common)
            for path in GEL_TRACKS[grade].values():
                self.assertEqual(sum(path.values()), orientation)
                self.assertTrue(all(gel_subject_hours(grade)[sid] == h for sid, h in path.items()))
        self.assertEqual(set(GEL_TRACKS["C"]["health"]) ^ set(GEL_TRACKS["C"]["science"]),
                         {"OP_BIO_GEL", "OP_MATH_GEL"})
        self.assertEqual(get_default_hours("gel", "C")["OP_GEL"], 18)

    def test_history_depends_on_grade_and_orientation(self):
        for grade in ("A", "B", "C"):
            self.assertTrue(get_eligible_teachers("HIST_GEL", "ΠΕ33", "A", grade))
            self.assertTrue(get_eligible_teachers("HIST_GEL", "ΠΕ78", AssignmentType.B, grade))
            self.assertEqual(get_eligible_teachers("HIST_GEL", "ΠΕ06", "B", grade), grade == "A")
        self.assertFalse(get_eligible_teachers("OP_HIST_GEL", "ΠΕ33", "ANY", "C"))
        self.assertTrue(get_eligible_teachers("OP_HIST_GEL", "ΠΕ02 (Φιλόλογοι)", "A", "Γ"))
        self.assertFalse(get_eligible_teachers("OP_HIST_GEL", "ΠΕ02", "A", "Β"))

    def test_specialties_and_subspecialties_are_exact(self):
        self.assertFalse(get_eligible_teachers("ALG_GEL", "ΠΕ11", "ANY", "1"))
        self.assertFalse(get_eligible_teachers("ALG_GEL", "ΠΕ030", "ANY", "1"))
        self.assertFalse(get_eligible_teachers("ALG_GEL", "ΠΕ03.01", "ANY", "1"))
        self.assertTrue(get_eligible_teachers("ALG_GEL", "PE03", "Α", "1"))
        self.assertTrue(get_eligible_teachers("BIO_GEL", "ΠΕ87.01", "Β", "Β"))
        self.assertFalse(get_eligible_teachers("BIO_GEL", "ΠΕ87", "ANY", "2"))
        self.assertFalse(get_eligible_teachers("BIO_GEL", "ΠΕ87.02", "ANY", "2"))
        self.assertTrue(get_eligible_teachers("OP_BIO_GEL", "ΠΕ88.01", "B", "3"))
        self.assertFalse(get_eligible_teachers("OP_BIO_GEL", "ΠΕ87.01", "A/B", "3"))
        self.assertTrue(get_eligible_teachers("OP_BIO_GEL", "ΠΕ87.01", "C", "3"))
        self.assertTrue(get_eligible_teachers("OP_BIO_GEL", "ΠΕ87.01", "ANY", "3"))
        self.assertTrue(get_eligible_teachers("CHEM_GEL", "ΠΕ85 (Χημικοί Μηχανικοί)", "A", "1"))
        self.assertFalse(get_eligible_teachers("CHEM_GEL", "ΠΕ85", "A", "1"))
        for virtual in GEL_VIRTUAL_SUBJECTS:
            self.assertFalse(get_eligible_teachers(virtual, "ΠΕ02", "ANY"))
        self.assertFalse(get_eligible_teachers("OP_ANC_GEL", None, "A"))
        self.assertFalse(get_eligible_teachers("OP_UNKNOWN_GEL", "ΠΕ02", "ANY"))

    def test_gel_assignment_notes_follow_actual_teacher_hours(self):
        data = SchoolScheduleInput(
            school_type="gel", sections=[dict(id="C1", grade="3", name="Γ1")],
            teachers=[dict(id="T1", name="Α", specialty="ΠΕ04.02"),
                      dict(id="T2", name="Β", specialty="ΠΕ87.01")],
            assignments=[
                dict(id="a", teacher_id="T1", subject_id="OP_PHYS_GEL", section_id="C1", hours_per_week=6),
                dict(id="b", teacher_id="T1", subject_id="OP_BIO_GEL", section_id="C1", hours_per_week=6),
                dict(id="c", teacher_id="T2", subject_id="OP_BIO_GEL", section_id="C1", hours_per_week=6,
                     assignment_type="C"),
            ],
        )
        notes = gel_assignment_advisories(data)
        self.assertEqual(len(notes), 2)
        self.assertTrue(any("Γ΄ ανάθεση" in n for n in notes))
        self.assertTrue(any("12 ώρες" in n for n in notes))
        data.teaching_requirements[0].hours_per_week = 5
        self.assertEqual(len(gel_assignment_advisories(data)), 1)

    def test_gymnasium_remains_independent(self):
        self.assertEqual([sum(get_default_hours("gymnasium", g).values()) for g in "ABC"], [33, 33, 35])
        self.assertTrue(all(s.id.endswith("_GYM") for s in get_default_subjects("gymnasium")))
        self.assertTrue(get_eligible_teachers("HIST_GYM", "ΠΕ06", "B", "C"))
        self.assertTrue(get_eligible_teachers("CUSTOM", "ΠΕ11"))
        self.assertEqual(gel_assignment_advisories(SchoolScheduleInput()), [])


if __name__ == "__main__":
    unittest.main()
