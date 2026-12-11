"""Text presentation matching the native timetable cards and teacher report."""
from src.services.schedule_web_export import SUBJECT_ALIASES


CARD_ALIASES = {name: SUBJECT_ALIASES[name] for name in (
    "Θρησκευτικά", "Αρχαία Ελληνική Γλώσσα", "Νεοελληνική Γλώσσα",
    "Νεοελληνική Λογοτεχνία", "Μαθηματικά", "Πληροφορική",
    "Τεχνολογία", "Φυσική Αγωγή",
)}


def short_subject(name):
    cleaned = name.replace("[FR]", "").replace("[DE]", "").strip()
    if "|" in cleaned:
        return " | ".join(short_subject(part.strip()) for part in cleaned.split("|") if part)
    if cleaned in CARD_ALIASES:
        return CARD_ALIASES[cleaned]
    words = cleaned.split()
    return "".join(word[0] for word in words[:3]).upper() if len(words) >= 2 else cleaned[:8]


def report_subject(name):
    cleaned = name.replace("[", " ").replace("]", " ").strip()
    if "|" in cleaned:
        return " | ".join(report_subject(part.strip()) for part in cleaned.split("|") if part)
    if cleaned in SUBJECT_ALIASES:
        return SUBJECT_ALIASES[cleaned]
    return cleaned if len(cleaned) <= 14 else short_subject(cleaned)


def teacher_initials(name):
    if "|" in name:
        return " | ".join(teacher_initials(part.strip()) for part in name.split("|") if part)
    words = name.split()
    return (words[0][0] + words[-1][0]).upper() if len(words) >= 2 else name[:2].upper()


def joined_unique(values):
    return " | ".join(dict.fromkeys(value.strip() for value in values if value.strip()))


def slot_text(lessons, mode, compact=False):
    from src.services.external_schedule_display import external_slot_text
    external = [lesson for lesson in lessons if lesson.get("external_kind")]
    local = [lesson for lesson in lessons if not lesson.get("external_kind")]
    if not external:
        return _local_slot_text(local, mode, compact)
    blocks = [_local_slot_text(local, mode, compact)] if local else []
    if local:
        blocks.insert(0, "⚠ Σύμπτωση με άλλο σχολείο")
    blocks.extend(external_slot_text(lesson) for lesson in external)
    return "\n\n".join(blocks)


def _local_slot_text(lessons, mode, compact=False):
    if not lessons:
        return "" if mode == "report" else "—"
    if mode == "report":
        blocks = [f"{lesson['section'].split()[0]}\n{report_subject(lesson['lesson'])}"
                  for lesson in lessons[:2]]
        if len(lessons) > 2:
            blocks.append(f"+{len(lessons)-2}")
        return "\n\n".join(blocks)
    if mode == "section":
        lesson = {**lessons[0],
                  "lesson": joined_unique(item['lesson'] for item in lessons),
                  "teachers": joined_unique(item['teachers'] for item in lessons)}
        displayed = [lesson]
    else:
        displayed = lessons[:3]
    blocks = []
    for lesson in displayed:
        secondary = lesson['section'] if mode == "teacher" else lesson['teachers']
        if compact:
            secondary = secondary if mode == "teacher" else teacher_initials(secondary)
            blocks.append(f"{short_subject(lesson['lesson'])}\n{secondary}")
        else:
            blocks.append(f"{lesson['lesson']}\n{secondary}")
    if mode == "teacher" and len(lessons) > 3:
        blocks.append(f"+{len(lessons)-3}")
    return "\n\n".join(blocks)
