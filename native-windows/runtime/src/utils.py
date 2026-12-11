import re
import unicodedata

def transliterate_greek(text: str) -> str:
    """
    Transliterates Greek text to Latin (simple uppercase).
    """
    greek_map = {
        'α': 'A', 'β': 'V', 'γ': 'G', 'δ': 'D', 'ε': 'E', 'ζ': 'Z', 'η': 'I', 'θ': 'TH',
        'ι': 'I', 'κ': 'K', 'λ': 'L', 'μ': 'M', 'ν': 'N', 'ξ': 'X', 'ο': 'O', 'π': 'P',
        'ρ': 'R', 'σ': 'S', 'τ': 'T', 'υ': 'Y', 'φ': 'F', 'χ': 'CH', 'ψ': 'PS', 'ω': 'O',
        'ά': 'A', 'έ': 'E', 'ή': 'I', 'ί': 'I', 'ό': 'O', 'ύ': 'Y', 'ώ': 'O',
        'ϊ': 'I', 'ϋ': 'Y', 'ΐ': 'I', 'ΰ': 'Y', 'ς': 'S'
    }
    
    result = ""
    for char in text.lower():
        if char in greek_map:
            result += greek_map[char]
        else:
            # Keep ascii or numbers, skip others or normalize
            if 'a' <= char <= 'z':
                result += char.upper()
            elif '0' <= char <= '9':
                result += char
            elif char == ' ':
                result += '_'
                
    return result

def generate_teacher_id(full_name: str, existing_ids: set) -> str:
    """
    Generates a unique ID from a full name (e.g., "Γιώργος Παπαδόπουλος" -> "PAPADOPOULOS_G").
    Handles duplicates by appending _2, _3, etc.
    """
    if not full_name:
        return "TEACHER_UNKNOWN"
        
    parts = full_name.split()
    if not parts:
        base_id = "TEACHER"
    elif len(parts) == 1:
        base_id = transliterate_greek(parts[0])
    else:
        # Greek lists are usually "Surname Name"
        # parts[0] = Surname, parts[-1] = Name (or last name)
        surname = transliterate_greek(parts[0])
        # Try to take the first letter of the *last* part as initial (usually the Name)
        initial = transliterate_greek(parts[-1][0]) 
        base_id = f"{surname}_{initial}"
        
    # Clean up
    base_id = re.sub(r'[^A-Z0-9_]', '', base_id)
    base_id = base_id[:15] # Limit length
    
    candidate = base_id
    counter = 2
    while candidate in existing_ids:
        candidate = f"{base_id}_{counter}"
        counter += 1
        
    return candidate


def is_foreign_language_section(section_id: str, section_name: str = "") -> bool:
    """
    Returns True for split sections used for foreign languages, e.g. A1_FR, A1_DE.
    We keep the rule conservative and data-driven:
    - id suffix after "_" in {FR, DE, EN, IT, ES}
    - or Greek keywords in name (ΓΑΛΛΙΚΑ, ΓΕΡΜΑΝΙΚΑ)
    """
    sid = str(section_id or "").upper()
    sname = str(section_name or "").upper()

    if "_" in sid:
        suffix = sid.rsplit("_", 1)[-1]
        if suffix in {"FR", "DE", "EN", "IT", "ES"}:
            return True

    if "ΓΑΛΛΙΚ" in sname or "ΓΕΡΜΑΝ" in sname:
        return True

    return False


def filter_general_sections(sections):
    """Filter out foreign-language split sections from a list of Section-like objects."""
    return [
        s
        for s in sections
        if not bool(getattr(s, "is_teaching_group", False))
        and not is_foreign_language_section(getattr(s, "id", ""), getattr(s, "name", ""))
    ]
