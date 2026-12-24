from typing import List, Dict, Tuple
from src.data_models import Subject, Section
from src.gel_curriculum import (
    GEL_HOURS, GEL_SUBJECT_NAMES, GEL_SUBJECTS, GEL_TRACKS, GEL_VIRTUAL_SUBJECTS,
    gel_eligible, gel_grade_key, gel_subject_hours,
)

# --- GYMNASIUM (2025-2026) ---
GYMNASIUM_SUBJECTS = [
    # General
    {"id": "REL_GYM", "name": "Θρησκευτικά", "is_lab": False},
    # Philological subjects are split so assignments can track them independently.
    # For the translated ancient-text course, the app keeps one subject per grade
    # (Οδύσσεια / Ιλιάδα / Ελένη) because the scheduler has no term dimension.
    {"id": "ANC_LANG_GYM", "name": "Αρχαία Ελληνική Γλώσσα", "is_lab": False},
    {"id": "ODYSSEY_GYM", "name": "Οδύσσεια", "is_lab": False},
    {"id": "ILIAD_GYM", "name": "Ιλιάδα", "is_lab": False},
    {"id": "HELEN_GYM", "name": "Ελένη", "is_lab": False},
    {"id": "MOD_LANG_GYM", "name": "Νεοελληνική Γλώσσα", "is_lab": False},
    {"id": "MOD_LIT_GYM", "name": "Νεοελληνική Λογοτεχνία", "is_lab": False},
    {"id": "HIST_GYM", "name": "Ιστορία", "is_lab": False},
    {"id": "SOC_GYM", "name": "Κοινωνική και Πολιτική Αγωγή", "is_lab": False},
    {"id": "HOME_ECON_GYM", "name": "Οικιακή Οικονομία", "is_lab": False},
    {"id": "ECONOMICS_GYM", "name": "Οικονομικά", "is_lab": False},
    {"id": "MATH_GYM", "name": "Μαθηματικά", "is_lab": False},
    {"id": "PHYS_GYM", "name": "Φυσική", "is_lab": False},
    {"id": "CHEM_GYM", "name": "Χημεία", "is_lab": False},
    {"id": "BIO_GYM", "name": "Βιολογία", "is_lab": False},
    {"id": "GEO_GYM", "name": "Γεωλογία - Γεωγραφία", "is_lab": False},
    {"id": "ENG_GYM", "name": "Αγγλικά", "is_lab": False},
    {"id": "FR_GYM", "name": "Γαλλικά", "is_lab": False},
    {"id": "DE_GYM", "name": "Γερμανικά", "is_lab": False},
    {"id": "ART_GYM", "name": "Καλλιτεχνικά", "is_lab": False},
    {"id": "MUS_GYM", "name": "Μουσική", "is_lab": False},
    {"id": "TECH_GYM", "name": "Τεχνολογία", "is_lab": False},
    {"id": "IT_GYM", "name": "Πληροφορική", "is_lab": True},
    {"id": "PE_GYM", "name": "Φυσική Αγωγή", "is_lab": False},
    {"id": "SKILLS_GYM", "name": "Εργαστήρια Δεξιοτήτων", "is_lab": False},
]

# Hours per Grade (A, B, C) - 2025-2026
GYMNASIUM_HOURS: Dict[str, Dict[str, int]] = {
    "A": {
        "REL_GYM": 2,
        "ANC_LANG_GYM": 2,
        "ODYSSEY_GYM": 2,
        "MOD_LANG_GYM": 3,
        "MOD_LIT_GYM": 2,
        "HIST_GYM": 2,
        "MATH_GYM": 4,
        "PHYS_GYM": 1,
        "BIO_GYM": 1,
        "GEO_GYM": 1,
        "ENG_GYM": 2,
        "2LANG_GYM": 2,
        "ART_GYM": 1,
        "MUS_GYM": 1,
        "TECH_GYM": 1,
        "IT_GYM": 2,
        "PE_GYM": 2,
        "HOME_ECON_GYM": 1,
        "SKILLS_GYM": 1,
        # Total: 33
    },
    "B": {
        "REL_GYM": 2,
        "ANC_LANG_GYM": 2,
        "ILIAD_GYM": 2,
        "MOD_LANG_GYM": 2,
        "MOD_LIT_GYM": 2,
        "HIST_GYM": 2,
        "MATH_GYM": 4,
        "PHYS_GYM": 2,
        "CHEM_GYM": 1,
        "BIO_GYM": 1,
        "GEO_GYM": 2,
        "ENG_GYM": 2,
        "2LANG_GYM": 2,
        "ART_GYM": 1,
        "MUS_GYM": 1,
        "TECH_GYM": 1,
        "IT_GYM": 1,
        "PE_GYM": 2,
        "SKILLS_GYM": 1,
        # Total: 33
    },
    "C": {
         "REL_GYM": 2,
         "ANC_LANG_GYM": 2,
         "HELEN_GYM": 2,
         "MOD_LANG_GYM": 2,
         "MOD_LIT_GYM": 2,
         "HIST_GYM": 2,
         "SOC_GYM": 3,
         "MATH_GYM": 4,
         "PHYS_GYM": 2,
         "CHEM_GYM": 1,
         "BIO_GYM": 1,
         "ENG_GYM": 2,
         "2LANG_GYM": 2,
         "ART_GYM": 1,
         "MUS_GYM": 1,
         "TECH_GYM": 1,
         "IT_GYM": 1,
         "PE_GYM": 2,
         "ECONOMICS_GYM": 1,
         "SKILLS_GYM": 1,
         # Total: 35
    }
}

# Compatibility with older imports. All three grades are in GEL_HOURS.
GEL_HOURS_A = GEL_HOURS["A"]

# --- EPAL (Vocational Lyceum) - General Education Only ---
EPAL_SUBJECTS = [
    {"id": "GLOS_EPAL", "name": "Νέα Ελληνικά", "is_lab": False},
    {"id": "ALG_EPAL", "name": "Άλγεβρα", "is_lab": False},
    {"id": "GEOM_EPAL", "name": "Γεωμετρία", "is_lab": False},
    {"id": "PHYS_EPAL", "name": "Φυσική", "is_lab": False},
    {"id": "CHEM_EPAL", "name": "Χημεία", "is_lab": False},
    {"id": "ENG_EPAL", "name": "Ξένη Γλώσσα (Αγγλικά)", "is_lab": False},
    {"id": "PE_EPAL", "name": "Φυσική Αγωγή", "is_lab": False},
    {"id": "IT_EPAL", "name": "Εισαγωγή στις Αρχές της Επιστήμης των Η/Υ", "is_lab": True},
    {"id": "REL_EPAL", "name": "Θρησκευτικά", "is_lab": False},
    # Note: Specialties add many more subjects
]

# EPAL General Education Hours (Approximate / Common Core)
EPAL_HOURS = {
    "A": {"GLOS_EPAL": 4, "ALG_EPAL": 3, "GEOM_EPAL": 1, "PHYS_EPAL": 2, "CHEM_EPAL": 1, "ENG_EPAL": 2, "PE_EPAL": 2, "IT_EPAL": 2, "REL_EPAL": 1},
    "B": {"GLOS_EPAL": 3, "ALG_EPAL": 2, "GEOM_EPAL": 1, "PHYS_EPAL": 1, "CHEM_EPAL": 1, "ENG_EPAL": 1, "PE_EPAL": 1, "IT_EPAL": 1, "REL_EPAL": 1},
    "C": {"GLOS_EPAL": 3, "ALG_EPAL": 2, "GEOM_EPAL": 1, "PHYS_EPAL": 2, "CHEM_EPAL": 1, "ENG_EPAL": 1, "PE_EPAL": 1, "IT_EPAL": 1}
}

def get_default_subjects(school_type: str = "gymnasium") -> List[Subject]:
    if school_type == "gymnasium":
        return [Subject(**s) for s in GYMNASIUM_SUBJECTS]
    elif school_type == "gel":
        return [Subject(**s) for s in GEL_SUBJECTS]
    elif school_type == "epal":
        return [Subject(**s) for s in EPAL_SUBJECTS]
    else:
        return []

def get_default_hours(school_type: str, grade: str) -> Dict[str, int]:
    # Normalize grade (1->A, 2->B, 3->C)
    grade_map = {"1": "A", "2": "B", "3": "C"}
    normalized_grade = grade_map.get(str(grade), str(grade))

    if school_type == "gymnasium" and normalized_grade in GYMNASIUM_HOURS:
        return GYMNASIUM_HOURS[normalized_grade]
    elif school_type == "gel":
        return dict(GEL_HOURS.get(gel_grade_key(grade), {}))
    elif school_type == "epal" and normalized_grade in EPAL_HOURS:
        return EPAL_HOURS[normalized_grade]
    return {}

# --- Teacher Specialties & Hours ---

GREEK_SPECIALTIES = [
    "ΠΕ01 (Θεολόγοι)",
    "ΠΕ02 (Φιλόλογοι)",
    "ΠΕ03 (Μαθηματικοί)",
    "ΠΕ04.01 (Φυσικοί)",
    "ΠΕ04.02 (Χημικοί)", 
    "ΠΕ04.04 (Βιολόγοι)",
    "ΠΕ04.05 (Γεωλόγοι)",
    "ΠΕ05 (Γαλλικής)",
    "ΠΕ06 (Αγγλικής)",
    "ΠΕ07 (Γερμανικής)",
    "ΠΕ08 (Καλλιτεχνικών)",
    "ΠΕ11 (Φυσικής Αγωγής)",
    "ΠΕ78 (Κοινωνικών Επιστημών)",
    "ΠΕ79 (Μουσικής)",
    "ΠΕ80 (Οικονομίας)",
    "ΠΕ81 (Πολ. Μηχανικών - Αρχιτεκτόνων)",
    "ΠΕ82 (Μηχανολόγων)",
    "ΠΕ83 (Ηλεκτρολόγων)",
    "ΠΕ84 (Ηλεκτρονικών)",
    "ΠΕ86 (Πληροφορικής)",
    "ΠΕ87 (Υγείας-Πρόνοιας-Ευεξίας)",
    "ΠΕ88 (Γεωπονίας)",
    "ΤΕ01 (Τεχνολόγοι)",
    "ΔΕ01 (Τεχνίτες)"
]

TEACHER_HOURS_OPTIONS = [18, 19, 20, 21, 23, 24, 25, 26, 27]


# --- Assignment Mappings (Α', Β' και Γ' ανάθεση) ---
# Format: "SUBJECT_ID": {"A": [...], "B": [...], "C": [...]}
# Πηγή: ΦΕΚ Β' 2583/07-05-2026 (ΥΑ 54058/Δ2/05-05-2026) — Αναθέσεις
# μαθημάτων Γυμνασίου, ισχύς από το σχολικό έτος 2026-2027.
# Οι υποειδικότητες (π.χ. ΠΕ87.01, ΠΕ88.01) δηλώνονται με τον γονικό
# κλάδο (ΠΕ87, ΠΕ88) ώστε να ταιριάζουν με τις ειδικότητες των καθηγητών.

SUBJECT_ASSIGNMENTS = {
    # Φιλολογικά / Ανθρωπιστικά
    "ANC_LANG_GYM": {"A": ["ΠΕ02"], "B": [], "C": []},
    "ODYSSEY_GYM":  {"A": ["ΠΕ02"], "B": [], "C": []},
    "ILIAD_GYM":    {"A": ["ΠΕ02"], "B": [], "C": []},
    "HELEN_GYM":    {"A": ["ΠΕ02"], "B": [], "C": []},
    "MOD_LANG_GYM": {"A": ["ΠΕ02"], "B": [], "C": []},
    "MOD_LIT_GYM":  {"A": ["ΠΕ02"], "B": [], "C": []},
    "HIST_GYM":     {"A": ["ΠΕ02", "ΠΕ33"], "B": ["ΠΕ05", "ΠΕ06", "ΠΕ07", "ΠΕ34", "ΠΕ78"], "C": ["ΠΕ01"]},
    "REL_GYM":      {"A": ["ΠΕ01"], "B": ["ΠΕ02"], "C": []},
    "SOC_GYM":      {"A": ["ΠΕ78"], "B": ["ΠΕ01", "ΠΕ02", "ΠΕ80"], "C": []},

    # Θετικές επιστήμες
    "MATH_GYM": {"A": ["ΠΕ03"], "B": ["ΠΕ04.01", "ΠΕ86"], "C": ["ΠΕ04.02", "ΠΕ04.03", "ΠΕ04.04", "ΠΕ04.05"]},
    "PHYS_GYM": {"A": ["ΠΕ04.01"], "B": ["ΠΕ03", "ΠΕ04.02", "ΠΕ04.03", "ΠΕ04.04", "ΠΕ04.05"], "C": ["ΠΕ81"]},
    "CHEM_GYM": {"A": ["ΠΕ04.02", "ΠΕ85"], "B": ["ΠΕ04.01", "ΠΕ04.03", "ΠΕ04.04", "ΠΕ04.05"], "C": ["ΠΕ88"]},
    "BIO_GYM":  {"A": ["ΠΕ04.04", "ΠΕ04.03"], "B": ["ΠΕ04.01", "ΠΕ04.02", "ΠΕ04.05"], "C": ["ΠΕ87", "ΠΕ88"]},
    "GEO_GYM":  {"A": ["ΠΕ04.03", "ΠΕ04.05"], "B": ["ΠΕ04.01", "ΠΕ04.02", "ΠΕ04.04", "ΠΕ80"], "C": ["ΠΕ03", "ΠΕ85", "ΠΕ88"]},

    # Ξένες γλώσσες
    "ENG_GYM":   {"A": ["ΠΕ06"], "B": [], "C": []},
    "FR_GYM":    {"A": ["ΠΕ05"], "B": [], "C": []},
    "DE_GYM":    {"A": ["ΠΕ07"], "B": [], "C": []},
    "2LANG_GYM": {"A": ["ΠΕ05", "ΠΕ07", "ΠΕ34"], "B": [], "C": []},

    # Τεχνολογία / Πληροφορική / Οικονομικά
    "IT_GYM":        {"A": ["ΠΕ86"], "B": [], "C": []},
    "TECH_GYM":      {"A": ["ΠΕ81", "ΠΕ82", "ΠΕ83", "ΠΕ84", "ΠΕ85", "ΠΕ88", "ΠΕ89"], "B": [], "C": []},
    "HOME_ECON_GYM": {"A": ["ΠΕ80"], "B": ["ΠΕ78", "ΠΕ88"], "C": ["ΠΕ11", "ΠΕ87"]},
    "ECONOMICS_GYM": {"A": ["ΠΕ80"], "B": ["ΠΕ78"], "C": []},

    # Καλλιτεχνικά / Φυσική Αγωγή / Μουσική
    "PE_GYM":   {"A": ["ΠΕ11"], "B": [], "C": []},
    "ART_GYM":  {"A": ["ΠΕ08"], "B": ["ΠΕ89"], "C": []},
    "MUS_GYM":  {"A": ["ΠΕ79"], "B": ["ΤΕ16"], "C": []},

    # Εργαστήρια Δεξιοτήτων (ανοιχτό σε πολλούς κλάδους)
    "SKILLS_GYM": {"A": ["ΠΕ01", "ΠΕ02", "ΠΕ03", "ΠΕ04", "ΠΕ05", "ΠΕ06", "ΠΕ07", "ΠΕ08", "ΠΕ11", "ΠΕ78", "ΠΕ79", "ΠΕ80", "ΠΕ81", "ΠΕ82", "ΠΕ83", "ΠΕ84", "ΠΕ86", "ΠΕ87", "ΠΕ88"], "B": [], "C": []}
}

def get_eligible_teachers(subject_id: str, specialty: str, assignment_type: str = "A", grade=None) -> bool:
    """Check the teacher's branch and assignment rank. GEL rules also depend on grade."""
    if str(subject_id).endswith("_GEL"):
        return gel_eligible(subject_id, specialty, assignment_type, grade)
    mapping = SUBJECT_ASSIGNMENTS.get(subject_id)
    if not mapping:
        return True # Default to open if unknown

    # Extract clean code from teacher specialty (e.g. "ΠΕ02..." -> "ΠΕ02")
    # We do a 'startswith' check against the allowed list
    
    if assignment_type == "ANY":
        allowed_list = mapping.get("A", []) + mapping.get("B", []) + mapping.get("C", [])
    else:
        allowed_list = mapping.get(assignment_type, [])
    
    if not specialty:
        return False

    for allowed in allowed_list:
        # Check against simple prefix
        if specialty.strip().startswith(allowed):
            return True
            
    return False
