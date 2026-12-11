"""Combine source batches without picking a winner for conflicting values."""
from src.services.photo_import_matching import identity
from src.services.photo_import_models import PhotoExtraction


def merge_sources(photo: PhotoExtraction, website: PhotoExtraction) -> PhotoExtraction:
    merged = photo.model_dump(mode="json")
    other = website.model_dump(mode="json")
    # Expand surname-only references only when the combined explicit roster is unique.
    names = {identity(row.name, "teachers"): row.name for row in photo.teachers + website.teachers if row.certain and len(row.name.split()) > 1}
    def full_name(name):
        key = identity(name, "teachers")
        matches = [value for tokens, value in names.items() if key in tokens.split()]
        return matches[0] if len(key.split()) == 1 and len(matches) == 1 else name
    for key in merged:
        for row in other[key]:
            if row not in merged[key]:
                merged[key].append(row)
    for key in ("teachers", "assignments", "rules"):
        for row in merged[key]:
            field = "name" if key == "teachers" else "teacher"
            row[field] = full_name(row[field])
    # A mapping without hours adds evidence to a matching explicit hours row.
    # Different teachers/hours remain independent rows for conflict checking.
    result = []
    for row in merged["assignments"]:
        unresolved = []
        for section in row["sections"]:
            matches = [item for item in merged["assignments"] if item is not row and item["certain"] and
                       item["hours_per_section"] is not None and row["hours_per_section"] is None and
                       item["teaching_context"] == row["teaching_context"] and
                       identity(item["teacher"], "teachers") == identity(row["teacher"], "teachers") and
                       identity(item["subject"], "subjects") == identity(row["subject"], "subjects") and
                       any(identity(name, "sections") == identity(section, "sections") for name in item["sections"])]
            if matches and row["certain"] and row["total_hours"] is None:
                for item in matches:
                    item["evidence"] = (item["evidence"] + " · " + row["evidence"])[:1200]
            else:
                unresolved.append(section)
        if unresolved:
            row["sections"] = unresolved
            result.append(row)
    merged["assignments"] = result
    return PhotoExtraction.model_validate(merged)
