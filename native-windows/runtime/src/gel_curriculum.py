"""Ημερήσιο Γενικό Λύκειο, σχολικό έτος 2026–2027.

Ωρολόγιο πρόγραμμα: ΥΑ 43684/Δ2, ΦΕΚ Β΄ 2106/09.04.2026, σελ. 21162–21164.
https://www.minedu.gov.gr/images/joomlart/PDFs/6.%20PHEK%20B%202106_09_04_26_OP%20EM%20GEL.pdf
Αναθέσεις: ΥΑ 54058/Δ2, ΦΕΚ Β΄ 2583/07.05.2026, σελ. 26723–26726,
με την τροποποίηση 112867/Δ2, ΦΕΚ Β΄ 5555/11.09.2026 (Ιστορία Γ΄ ΓΠ).
https://www.minedu.gov.gr/site/71256-lykeio-anath-didaskalias
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter


# Targets count each pupil's hours once. REL also covers ETH for exempt pupils.
# The three virtual IDs label requirements only. They are never teaching subjects.
GEL_VIRTUAL_SUBJECTS = frozenset({"2LANG_GEL", "CHOICE_GEL", "OP_GEL"})
GEL_SUBJECT_NAMES = {
    "ANC_GEL": "Αρχαία Ελληνική Γλώσσα και Γραμματεία",
    "GLOS_GEL": "Νεοελληνική Γλώσσα και Λογοτεχνία",
    "ALG_GEL": "Άλγεβρα",
    "GEOM_GEL": "Γεωμετρία",
    "PHYS_GEL": "Φυσική",
    "CHEM_GEL": "Χημεία",
    "BIO_GEL": "Βιολογία",
    "REL_GEL": "Θρησκευτικά",
    "ETH_GEL": "Ηθική",
    "HIST_GEL": "Ιστορία",
    "ENG_GEL": "Αγγλικά",
    "FR_GEL": "Γαλλικά",
    "DE_GEL": "Γερμανικά",
    "PE_GEL": "Φυσική Αγωγή",
    "POL_GEL": "Πολιτική Παιδεία",
    "IT_GEL": "Εφαρμογές Πληροφορικής",
    "ITB_GEL": "Εισαγωγή στις Αρχές της Επιστήμης των Η/Υ",
    "PHIL_GEL": "Φιλοσοφία",
    "MATH_GEL": "Μαθηματικά",
    "OP_ANC_GEL": "Αρχαία Προσανατολισμού",
    "OP_LAT_GEL": "Λατινικά",
    "OP_HIST_GEL": "Ιστορία Προσανατολισμού",
    "OP_PHYS_GEL": "Φυσική Προσανατολισμού",
    "OP_MATH_GEL": "Μαθηματικά Προσανατολισμού",
    "OP_BIO_GEL": "Βιολογία Προσανατολισμού",
    "OP_CHEM_GEL": "Χημεία Προσανατολισμού",
    "OP_IT_GEL": "Πληροφορική Προσανατολισμού",
    "OP_ECON_GEL": "Οικονομία Προσανατολισμού",
    "2LANG_GEL": "2η Ξένη Γλώσσα (Γαλλικά ή Γερμανικά)",
    "CHOICE_GEL": "Ιστορία ή Μαθηματικά Γενικής Παιδείας",
    "OP_GEL": "Μαθήματα ομάδας προσανατολισμού",
}
GEL_SUBJECTS = [
    {"id": sid, "name": name, "is_lab": sid == "IT_GEL"}
    for sid, name in GEL_SUBJECT_NAMES.items() if sid not in GEL_VIRTUAL_SUBJECTS
]

GEL_HOURS = {
    "A": {
        "ANC_GEL": 5, "GLOS_GEL": 4, "ALG_GEL": 3, "GEOM_GEL": 2,
        "PHYS_GEL": 2, "CHEM_GEL": 2, "BIO_GEL": 2, "REL_GEL": 2,
        "HIST_GEL": 2, "ENG_GEL": 3, "2LANG_GEL": 2, "PE_GEL": 2,
        "POL_GEL": 2, "IT_GEL": 2,
    },
    "B": {
        "ANC_GEL": 2, "GLOS_GEL": 4, "ALG_GEL": 3, "GEOM_GEL": 2,
        "PHYS_GEL": 2, "CHEM_GEL": 2, "BIO_GEL": 2, "ITB_GEL": 2,
        "HIST_GEL": 2, "PHIL_GEL": 2, "REL_GEL": 2, "ENG_GEL": 2,
        "2LANG_GEL": 1, "PE_GEL": 2, "OP_GEL": 5,
    },
    "C": {
        "REL_GEL": 1, "GLOS_GEL": 6, "CHOICE_GEL": 2, "ENG_GEL": 2,
        "PE_GEL": 3, "OP_GEL": 18,
    },
}

# Science and health share Physics and Chemistry. They are two paths in one
# statutory orientation, distinguished by the choice of Maths vs Biology.
GEL_TRACKS = {
    "B": {
        "humanities": {"OP_ANC_GEL": 3, "OP_LAT_GEL": 2},
        "science": {"OP_PHYS_GEL": 2, "OP_MATH_GEL": 3},
    },
    "C": {
        "humanities": {"OP_ANC_GEL": 6, "OP_HIST_GEL": 6, "OP_LAT_GEL": 6},
        "science": {"OP_MATH_GEL": 6, "OP_PHYS_GEL": 6, "OP_CHEM_GEL": 6},
        "health": {"OP_BIO_GEL": 6, "OP_PHYS_GEL": 6, "OP_CHEM_GEL": 6},
        "economics": {"OP_MATH_GEL": 6, "OP_IT_GEL": 6, "OP_ECON_GEL": 6},
    },
}


def gel_grade_key(grade) -> str:
    token = str(grade or "").strip().upper().rstrip("΄'’ʹ")
    return {"1": "A", "Α": "A", "A": "A", "2": "B", "Β": "B", "B": "B",
            "3": "C", "Γ": "C", "C": "C", "G": "C"}.get(token, "")


def gel_subject_hours(grade) -> dict[str, int]:
    """Options for assignment forms. Sum GEL_HOURS for each pupil's total."""
    key = gel_grade_key(grade)
    result = {}
    for sid, hours in GEL_HOURS.get(key, {}).items():
        if sid == "OP_GEL":
            for path in GEL_TRACKS[key].values():
                result.update(path)
        elif sid == "CHOICE_GEL":
            result.update(HIST_GEL=hours, MATH_GEL=hours)
        elif sid == "2LANG_GEL":
            result.update(FR_GEL=hours, DE_GEL=hours)
        elif sid == "REL_GEL":
            result.update(REL_GEL=hours, ETH_GEL=hours)
        else:
            result[sid] = hours
    return result


# Assignment ranks are independent of the grade letters. Keep complete
# subspecialty codes, particularly for Biology in health studies.
_PHYSICS = {"A": ("ΠΕ04.01",), "B": ("ΠΕ04.02", "ΠΕ04.03", "ΠΕ04.04", "ΠΕ04.05")}
_CHEMISTRY = {"A": ("ΠΕ04.02", "ΠΕ85"), "B": ("ΠΕ04.01", "ΠΕ04.03", "ΠΕ04.04", "ΠΕ04.05")}
GEL_ASSIGNMENTS = {
    "ANC_GEL": {"A": ("ΠΕ02",)},
    "GLOS_GEL": {"A": ("ΠΕ02",)},
    "ALG_GEL": {"A": ("ΠΕ03",)},
    "GEOM_GEL": {"A": ("ΠΕ03",)},
    "PHYS_GEL": _PHYSICS,
    "CHEM_GEL": _CHEMISTRY,
    "BIO_GEL": {"A": ("ΠΕ04.04", "ΠΕ04.03"), "B": ("ΠΕ04.01", "ΠΕ04.02", "ΠΕ04.05", "ΠΕ87.01", "ΠΕ88.01")},
    "REL_GEL": {"A": ("ΠΕ01",)},
    "ETH_GEL": {"A": ("ΠΕ01",), "B": ("ΠΕ02", "ΠΕ33", "ΠΕ78")},
    "HIST_GEL": {"A": ("ΠΕ02", "ΠΕ33"), "B": ("ΠΕ78",)},
    "ENG_GEL": {"A": ("ΠΕ06",)},
    "FR_GEL": {"A": ("ΠΕ05",)},
    "DE_GEL": {"A": ("ΠΕ07",)},
    "PE_GEL": {"A": ("ΠΕ11",)},
    "POL_GEL": {"A": ("ΠΕ78", "ΠΕ80"), "B": ("ΠΕ02",)},
    "IT_GEL": {"A": ("ΠΕ86",)},
    "ITB_GEL": {"A": ("ΠΕ86",)},
    "PHIL_GEL": {"A": ("ΠΕ02", "ΠΕ33"), "B": ("ΠΕ01", "ΠΕ78")},
    "MATH_GEL": {"A": ("ΠΕ03",)},
    "OP_ANC_GEL": {"A": ("ΠΕ02",)},
    "OP_LAT_GEL": {"A": ("ΠΕ02",)},
    "OP_HIST_GEL": {"A": ("ΠΕ02",)},
    "OP_PHYS_GEL": _PHYSICS,
    "OP_MATH_GEL": {"A": ("ΠΕ03",)},
    "OP_BIO_GEL": {"A": ("ΠΕ04.04", "ΠΕ04.03"), "B": ("ΠΕ04.01", "ΠΕ04.02", "ΠΕ04.05", "ΠΕ88.01"), "C": ("ΠΕ87.01",)},
    "OP_CHEM_GEL": _CHEMISTRY,
    "OP_IT_GEL": {"A": ("ΠΕ86",)},
    "OP_ECON_GEL": {"A": ("ΠΕ80",), "B": ("ΠΕ78",)},
}
_GRADE_A_HISTORY_B = ("ΠΕ05", "ΠΕ06", "ΠΕ07", "ΠΕ78")
_GRADE_SUBJECT_IDS = {key: frozenset(gel_subject_hours(key)) for key in GEL_HOURS}


def _specialty_code(specialty: str) -> str:
    label = unicodedata.normalize("NFD", str(specialty or "").strip().upper())
    label = "".join(c for c in label if not unicodedata.combining(c))
    match = re.match(r"[ΠP][ΕE]\s*(\d{2}(?:\.\d{2})?)(?![\w.])", label)
    if not match:
        return ""
    code = "ΠΕ" + match.group(1)
    if code == "ΠΕ85" and not re.search(r"ΧΗΜΙΚ(?:ΟΙ|ΩΝ)\s+ΜΗΧΑΝΙΚ(?:ΟΙ|ΩΝ)\b", label):
        # Other engineering degrees in the same branch cannot teach Chemistry.
        return ""
    return code


def gel_eligible(subject_id: str, specialty: str, assignment_type="A", grade=None) -> bool:
    """Check one branch and rank. An unspecified grade offers the union of grades."""
    key = gel_grade_key(grade)
    if grade is not None and subject_id not in _GRADE_SUBJECT_IDS.get(key, ()):
        return False
    rank = str(getattr(assignment_type, "value", assignment_type)).strip().upper()
    rank = rank.translate(str.maketrans("ΑΒΓ", "ABC"))
    ranks = {"ANY": ("A", "B", "C"), "A/B": ("A", "B")}.get(rank, (rank,))
    code = _specialty_code(specialty)
    mapping = GEL_ASSIGNMENTS.get(subject_id, {})
    if subject_id == "HIST_GEL" and (grade is None or key == "A") and "B" in ranks:
        if code in _GRADE_A_HISTORY_B:
            return True
    return any(code in mapping.get(r, ()) for r in ranks)


def gel_assignment_advisories(data) -> list[str]:
    """Flags for decisions not recorded in teacher and assignment fields."""
    if data.school_type != "gel":
        return []
    teachers = {t.id: t for t in data.teachers}
    grades = {s.id: s.grade for s in data.sections}
    second_hours = Counter()
    notes = []
    for req in data.teaching_requirements:
        grade = grades.get(req.section_id)
        for teacher_id in (req.teacher_id, req.co_teacher_id):
            teacher = teachers.get(teacher_id)
            if not teacher:
                continue
            sid, spec = req.subject_id, teacher.specialty
            if gel_eligible(sid, spec, "B", grade):
                second_hours[teacher_id] += req.hours_per_week
            elif gel_eligible(sid, spec, "C", grade):
                notes.append(f"{teacher.name} · {GEL_SUBJECT_NAMES[sid]} — η Γ΄ ανάθεση απαιτεί απόφαση ΠΥΣΔΕ μετά τις 30 Σεπτεμβρίου.")
            elif sid in {"POL_GEL", "OP_ECON_GEL"} and _specialty_code(spec) == "ΠΕ80":
                notes.append(f"{teacher.name} · {GEL_SUBJECT_NAMES[sid]} — στον κλάδο ΠΕ80 έχουν προτεραιότητα οι πρώην ΠΕ09.")
    for teacher_id, hours in second_hours.items():
        if hours > 11:
            notes.append(f"{teachers[teacher_id].name} · {hours} ώρες Β΄ ανάθεσης. Η υπέρβαση των 11 ωρών απαιτεί απόφαση ΠΥΣΔΕ μετά τις 30 Σεπτεμβρίου.")
    return list(dict.fromkeys(notes))
