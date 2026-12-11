"""Website extraction contract and deterministic weekly-hour derivation."""
from collections import defaultdict
from typing import Literal, Optional

from pydantic import Field

from src.services.photo_import_matching import identity
from src.services.photo_import_models import PhotoAssignment, PhotoEntity, PhotoExtraction, PhotoRecord

Day = Literal["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class WebsiteLesson(PhotoRecord):
    teacher: Optional[str] = Field(default=None, max_length=160)
    subject: str = Field(min_length=1, max_length=160)
    section: str = Field(min_length=1, max_length=80)
    day: Day
    period: int = Field(strict=True, ge=1, le=12)
    version: str = Field(min_length=1, max_length=200)


class WebsiteCoverage(PhotoRecord):
    section: str = Field(min_length=1, max_length=80)
    days: list[Day] = Field(max_length=7)
    recurring_week: bool = Field(strict=True)
    version: str = Field(min_length=1, max_length=200)


class WebsiteExtraction(PhotoExtraction):
    lessons: list[WebsiteLesson] = Field(default_factory=list, max_length=3000)
    coverage: list[WebsiteCoverage] = Field(default_factory=list, max_length=150)
    source_notes: list[str] = Field(default_factory=list, max_length=20)


def import_records(extraction: WebsiteExtraction, school: dict) -> PhotoExtraction:
    extraction = extraction.model_copy(deep=True)
    names = {identity(item.name, "teachers"): item.name for item in extraction.teachers if item.certain}
    names.update({identity(item["name"], "teachers"): item["name"] for item in school.get("teachers", [])})
    def full_name(value):
        key = identity(value or "", "teachers")
        matches = [name for tokens, name in names.items() if len(tokens.split()) > 1 and key in tokens.split()]
        return matches[0] if key and len(key.split()) == 1 and len(matches) == 1 else value
    for item in extraction.assignments + extraction.rules + extraction.lessons:
        item.teacher = full_name(item.teacher)
    for item in extraction.teachers:
        item.name = full_name(item.name)
    data = extraction.model_dump(mode="json", exclude={"lessons", "coverage", "source_notes"})
    grouped, cells, coverage = defaultdict(list), defaultdict(set), defaultdict(list)
    for item in extraction.coverage:
        coverage[identity(item.section, "sections")].append(item)
    for item in extraction.lessons:
        section = identity(item.section, "sections")
        teacher = item.teacher or f"Άγνωστος καθηγητής ({item.subject} · {item.section})"
        key = (section, identity(item.subject, "subjects"), identity(teacher, "teachers"))
        grouped[key].append(item)
        cells[section, item.version, item.day, item.period].add(key)
    active_days = set(school.get("schedule_frame", {}).get("days") or
                      ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
    for key, lessons in grouped.items():
        section, _, _ = key
        versions = {entry.version for entry in lessons} | {entry.version for entry in coverage[section]}
        section_lessons = [entry for entry in extraction.lessons if identity(entry.section, "sections") == section]
        complete = (len(versions) == 1 and any(c.certain and c.recurring_week and active_days.issubset(set(c.days))
                                             for c in coverage[section])
                    and all(entry.certain and entry.teacher and entry.day in active_days and
                            entry.period <= school.get("schedule_frame", {}).get("periods_per_day", 7)
                            for entry in section_lessons)
                    and not any(len(values) > 1 for cell, values in cells.items() if cell[0] == section))
        first = lessons[0]
        hours = len({(entry.day, entry.period) for entry in lessons}) if complete else None
        evidence = first.evidence + (f" · Πλήρης εβδομάδα: {hours} διακριτές διδακτικές ώρες."
                                    if complete else " · Η πηγή δεν τεκμηριώνει πλήρη, συνεπή εβδομάδα· χρειάζονται εβδομαδιαίες ώρες.")
        assignment = PhotoAssignment(teacher=first.teacher or f"Άγνωστος καθηγητής ({first.subject} · {first.section})",
                                     subject=first.subject, sections=[first.section], hours_per_section=hours,
                                     certain=all(item.certain and bool(item.teacher) for item in lessons),
                                     evidence=evidence[:1200])
        # A section timetable can fill the hours missing from the staff-by-section page.
        matches = [item for item in data["assignments"] if identity(item["teacher"], "teachers") == key[2]
                   and identity(item["subject"], "subjects") == key[1]
                   and any(identity(name, "sections") == section for name in item["sections"])]
        if matches and hours is not None and all(item["hours_per_section"] in {None, hours} for item in matches):
            for item in matches:
                if len(item["sections"]) == 1:
                    item["hours_per_section"] = hours
                    item["evidence"] = (item["evidence"] + " · " + evidence)[:1200]
                elif item["total_hours"] is None:
                    # Split only the section with independently verified weekly hours.
                    item["sections"] = [name for name in item["sections"] if identity(name, "sections") != section]
                    data["assignments"].append(assignment.model_dump(mode="json"))
                else:
                    # Preserve aggregate totals for the existing arithmetic validation.
                    data["assignments"].append(assignment.model_dump(mode="json"))
        elif not matches or hours is not None:
            data["assignments"].append(assignment.model_dump(mode="json"))
    # Even a partial timetable reliably identifies its named subjects and sections.
    for key, field, collection in (("sections", "sections", "sections"), ("subjects", "subject", "subjects")):
        known = {identity(item["name"], collection) for item in data[key]}
        for assignment in data["assignments"]:
            values = assignment[field] if key == "sections" else [assignment[field]]
            for value in values:
                normalized = identity(value, collection)
                if normalized not in known:
                    data[key].append(PhotoEntity(name=value, certain=assignment["certain"], evidence=assignment["evidence"]).model_dump(mode="json"))
                    known.add(normalized)
    return PhotoExtraction.model_validate(data)
