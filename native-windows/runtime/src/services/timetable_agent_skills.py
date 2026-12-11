"""Small, bundled skills selected for the current task; no shell access required."""
from pathlib import Path
import unicodedata


SKILLS = {
    "school-external-teaching": ("Separate local timetable from total teacher workload, other schools and transit", ("αλλο σχολ", "αλλα σχολ", "αλλων σχολ", "συστεγ", "μετακιν", "συνολικ", "ισοκατανομ", "βελτι", "external", "other school", "workload")),
    "school-reasoning": ("Domain planning, alternatives, dependency checks and verified receipts", ()),
    "school-emergency": ("Dated full-day and period absences; lossless repair and named supervision", ("εκτακ", "απουσ", "λειπ", "absen", "emergency")),
    "school-groups": ("Synchronized split groups, fixed language groups and teacher versus pupil hours",
                      ("χωρισ", "σπα", "ομαδ", "πληροφορ", "τεχνολογ", "οικιακ", "γαλλ", "γερμαν", "ξεν", "συγχρον", "ενταξ", "συνδιδασκ", "split", "group", "rotation", "french", "german")),
    "school-rule-workflows": ("Safe room, leadership, early-finish and adjacency workflows",
        ("αμφιθεατρ", "διευθυν", "συμπιπτ", "σχολα", "διαδοχ", "αποχωρ", "μονο 1", "αρχιζ", "ξεκινα")),
    "school-records": ("Natural-language school records and identity matching", ()),
    "school-constraints": ("Availability, consecutive lessons and scheduling restrictions",
                           ("αμφιθεατρ", "διευθυν", "συμπιπτ", "αποχωρ", "σχολα", "ξεκινα", "διαδοχ", "περιορισ", "ωρα", "ωρες", "ωρο", "συνεχο", "δευτερ", "τριτη", "τεταρτ", "πεμπτ", "παρασκευ", "constraint", "availability", "period", "consecutive")),
    "school-source-reconciliation": ("Photos, websites, arithmetic and conflicting sources",
                                     ("φωτο", "εικονα", "συνημμ", "ιστοσελ", "http", "εισαγ", "σαρω", "σκαναρ", "πηγ", "photo", "image", "website", "import", "source")),
    "school-scheduling": ("Generate, inspect and improve schedules and duties",
                          ("προγραμμα", "εφημερ", "απουσ", "κεν", "βελτι", "schedule", "timetable", "dut", "absent")),
}


def selected_skills(text: str, *, source: bool = False) -> list[str]:
    folded = "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))
    names = [name for name, (_, terms) in SKILLS.items() if not terms or any(term in folded for term in terms)]
    if source:
        names = list(dict.fromkeys(names + ["school-source-reconciliation", "school-constraints", "school-groups"]))
    return names


def skill_instructions(names: list[str]) -> str:
    root = Path(__file__).resolve().parents[2] / "agent_skills"
    parts = []
    for name in names:
        if name not in SKILLS:
            raise ValueError("Unknown bundled agent skill")
        # Missing packaged skills are a release error; do not silently run without them.
        parts.append((root / name / "SKILL.md").read_text(encoding="utf-8"))
    return "\n\n".join(parts)


def skill_catalog() -> str:
    return "\n".join(f"{name}: {info[0]}" for name, info in SKILLS.items())
