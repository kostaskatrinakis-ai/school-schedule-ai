import unittest

from src.data_models import Section, Subject, Teacher
from src.greek_curriculum import get_default_hours
from src.services.assignment_import import (
    resolve_section_for_import,
    resolve_subject_for_import,
    resolve_teacher_for_import,
)


class TestAssignmentImport(unittest.TestCase):
    def test_curriculum_hours_split_philological_subjects(self):
        hours_a = get_default_hours("gymnasium", "A")
        hours_b = get_default_hours("gymnasium", "B")
        hours_c = get_default_hours("gymnasium", "C")

        self.assertEqual(hours_a["ANC_LANG_GYM"], 2)
        self.assertEqual(hours_a["ODYSSEY_GYM"], 2)
        self.assertEqual(hours_a["MOD_LANG_GYM"], 3)
        self.assertEqual(hours_a["MOD_LIT_GYM"], 2)
        self.assertEqual(sum(hours_a.values()), 33)

        self.assertEqual(hours_b["ILIAD_GYM"], 2)
        self.assertEqual(hours_b["MOD_LANG_GYM"], 2)
        self.assertEqual(hours_b["MOD_LIT_GYM"], 2)
        self.assertEqual(sum(hours_b.values()), 33)

        self.assertEqual(hours_c["HELEN_GYM"], 2)
        self.assertEqual(hours_c["ECONOMICS_GYM"], 1)
        self.assertEqual(sum(hours_c.values()), 35)

    def test_subject_aliases_match_school_excel_labels(self):
        french_teacher = Teacher(id="FR_1", name="Καθηγήτρια Γαλλικών", specialty="ΠΕ05 (Γαλλικής)")
        german_teacher = Teacher(id="DE_1", name="Καθηγητής Γερμανικών", specialty="ΠΕ07 (Γερμανικής)")
        subjects = [
            Subject(id="ANC_LANG_GYM", name="Αρχαία Ελληνική Γλώσσα"),
            Subject(id="ODYSSEY_GYM", name="Οδύσσεια"),
            Subject(id="MOD_LANG_GYM", name="Νεοελληνική Γλώσσα"),
            Subject(id="MOD_LIT_GYM", name="Νεοελληνική Λογοτεχνία"),
            Subject(id="ENG_GYM", name="Αγγλικά"),
            Subject(id="FR_GYM", name="Γαλλικά"),
            Subject(id="DE_GYM", name="Γερμανικά"),
        ]

        self.assertEqual(resolve_subject_for_import("Αρχαία Ελλ Γλώσσα Α", subjects).id, "ANC_LANG_GYM")
        self.assertEqual(resolve_subject_for_import("Λογοτεχνία Α", subjects).id, "MOD_LIT_GYM")
        self.assertEqual(resolve_subject_for_import("Νεοελ Γλώσσα Α", subjects).id, "MOD_LANG_GYM")
        self.assertEqual(resolve_subject_for_import("Αγγλικά Α", subjects).id, "ENG_GYM")
        self.assertEqual(resolve_subject_for_import("Γαλλικά Α", subjects).id, "FR_GYM")
        self.assertEqual(resolve_subject_for_import("Γερμανικά Α", subjects).id, "DE_GYM")
        self.assertEqual(resolve_subject_for_import("Γαλ-Γερμ Α", subjects, teacher=french_teacher).id, "FR_GYM")
        self.assertEqual(resolve_subject_for_import("Γαλ-Γερμ Α", subjects, teacher=german_teacher).id, "DE_GYM")

    def test_aliases_cover_official_second_half_ancient_texts(self):
        subjects = [
            Subject(id="ODYSSEY_GYM", name="Οδύσσεια"),
            Subject(id="ILIAD_GYM", name="Ιλιάδα"),
            Subject(id="HELEN_GYM", name="Ελένη"),
        ]

        self.assertEqual(resolve_subject_for_import("Ηροδότου Ιστορίες", subjects).id, "ODYSSEY_GYM")
        self.assertEqual(resolve_subject_for_import("Αρχαία Ελλάδα Τόπος και Άνθρωποι", subjects).id, "ILIAD_GYM")
        self.assertEqual(resolve_subject_for_import("Ανθολόγιο Φιλοσοφικών Κειμένων", subjects).id, "HELEN_GYM")

    def test_teacher_fuzzy_matching_handles_small_name_variants(self):
        teachers = [
            Teacher(id="RIGANAKI_E", name="Ρηγανάκη Ευμενία"),
            Teacher(id="KYPARISSAKIS_N", name="Κυπαρισσάκης Νίκος"),
            Teacher(id="MELISSIDI_P", name="Μελισσίδη Παναγιώτα"),
        ]

        self.assertEqual(resolve_teacher_for_import("Ρηγανάκη Ευγενία", teachers).id, "RIGANAKI_E")
        self.assertEqual(resolve_teacher_for_import("Κυπαρισσάκης Νικόλαος", teachers).id, "KYPARISSAKIS_N")
        self.assertEqual(resolve_teacher_for_import("Μαλισίδη Παναγιώτα", teachers).id, "MELISSIDI_P")

    def test_split_language_rows_route_to_shadow_sections_by_teacher_specialty(self):
        sections = [
            Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=24),
            Section(id="A1_FR", name="A1 ΓΑΛΛΙΚΑ", grade="1", count=12),
            Section(id="A1_DE", name="A1 ΓΕΡΜΑΝΙΚΑ", grade="1", count=12),
        ]
        german_teacher = Teacher(id="AMPELAKI_S", name="Αμπελάκη Σοφία", specialty="ΠΕ07 (Γερμανικής)")
        french_teacher = Teacher(id="DENDRINOU_C", name="Δενδρινού Χριστίνα", specialty="ΠΕ05 (Γαλλικής)")

        self.assertEqual(
            resolve_section_for_import("A1", sections, subject_id="2LANG_GYM", teacher=german_teacher).id,
            "A1_DE",
        )
        self.assertEqual(
            resolve_section_for_import("A1", sections, subject_id="2LANG_GYM", teacher=french_teacher).id,
            "A1_FR",
        )


if __name__ == "__main__":
    unittest.main()
