"""Build a reviewable candidate without mutating the school's data."""
from copy import deepcopy
import re

from src.data_models import SchoolScheduleInput
from src.services.photo_import_rules import add_rule
from src.services.photo_import_support import add_support
from src.domain.scheduling import TeachingRequirement
from src.services.photo_import_matching import NeedsReview, identity, new_id, resolve
from src.services.photo_import_models import PhotoExtraction


def plan_import(original: dict, extraction: PhotoExtraction) -> dict:
    candidate = deepcopy(original)
    model = SchoolScheduleInput.model_validate(original)
    candidate.setdefault("teaching_requirements", [r.model_dump(mode="json") for r in model.teaching_requirements])
    candidate.setdefault("constraints", [])
    rows, additions = [], []
    uncertain_teachers = {identity(t.name, "teachers") for t in extraction.teachers if not t.certain}
    # Conflicting source rows must both be reviewed; input order cannot choose a winner.
    source_values = {}
    for record in extraction.assignments:
        if record.teaching_context != "general":
            continue
        for section in record.sections:
            key = (identity(record.subject, "subjects"), identity(section, "sections"))
            source_values.setdefault(key, set()).add((identity(record.teacher, "teachers"), record.hours_per_section))

    def transaction(title, record, record_ref, action):
        nonlocal candidate
        trial, created = deepcopy(candidate), []
        try:
            teacher_name = getattr(record, "teacher", getattr(record, "name", ""))
            if identity(teacher_name, "teachers") in uncertain_teachers:
                raise NeedsReview("Το όνομα του καθηγητή χρειάζεται επιβεβαίωση.", teacher_name=teacher_name)
            if not record.certain:
                raise NeedsReview("Η ανάγνωση δεν είναι βέβαιη. Διευκρίνισε το στοιχείο στο μήνυμα.")
            count = action(trial, created)
            SchoolScheduleInput.model_validate(trial)
            candidate = trial
            additions.extend(created)
            rows.append({"title": title, "evidence": record.evidence, "record_ref": record_ref,
                         "status": "ready" if count or created else "existing",
                         "detail": " · ".join(created) or ("Έτοιμο για καταχώριση" if count else "Υπάρχει ήδη — θα παραλειφθεί")})
        except (NeedsReview, ValueError) as error:
            rows.append({"title": title, "evidence": record.evidence, "status": "review", "detail": str(error),
                         "record_ref": record_ref, "teacher_name": getattr(error, "teacher_name", None)})

    for index, record in enumerate(extraction.teachers):
        def teacher(trial, created, record=record):
            # Separate explicit names on one source roster are distinct people; fuzzy
            # matching still protects every teacher that existed before this import.
            item = resolve(trial, "teachers", record.name, created,
                           existing_ids={t["id"] for t in original.get("teachers", [])})
            if record.specialty:
                code = record.specialty.upper().replace("PE", "ΠΕ").replace(" ", "")
                if not re.fullmatch(r"ΠΕ\d{2,3}(?:\.\d{1,2})?", code):
                    raise NeedsReview("Ποιος είναι ο ακριβής κωδικός ειδικότητας ΠΕ αυτού του καθηγητή;")
                if item.get("specialty") and item["specialty"] != code:
                    raise NeedsReview(f"Η υπάρχουσα ειδικότητα {item['specialty']} διαφέρει από {code}. Ποια ισχύει;")
                if not item.get("specialty"):
                    item["specialty"] = code
                    created.append(f"Ειδικότητα: {code}")
                    return 1
            return 0
        transaction(f"Καθηγητής · {record.name}", record, f"teachers:{index}", teacher)

    for collection, title in (("sections", "Τμήμα"), ("subjects", "Μάθημα")):
        for index, record in enumerate(getattr(extraction, collection)):
            transaction(f"{title} · {record.name}", record, f"{collection}:{index}",
                        lambda trial, created, record=record, collection=collection:
                        (resolve(trial, collection, record.name, created,
                                 existing_ids={item["id"] for item in original.get(collection, [])}), 0)[1])

    # General assignments exist before support is attached, regardless of page order.
    ordered_assignments = sorted(enumerate(extraction.assignments), key=lambda pair: pair[1].teaching_context == "special_support")
    for index, record in ordered_assignments:
        title = f"{record.teacher} · {record.subject} · {', '.join(record.sections)} · {record.hours_per_section or '?'} ώρες/τμήμα"

        def assignment(trial, created, record=record):
            if record.teaching_context == "special_support":
                if record.support_mode != "separate_group":
                    return add_support(trial, created, record)
            if record.teaching_context in {"language_group", "special_support"}:
                known_groups = {identity(item["name"], "sections") for item in trial.get("sections", []) if item.get("is_teaching_group")}
                if any(identity(name, "sections") not in known_groups for name in record.sections):
                    raise NeedsReview("Σε ποια καταχωρημένη ομάδα διδασκαλίας αντιστοιχεί αυτή η ανάθεση;")
            if any(len(source_values.get((identity(record.subject, "subjects"), identity(s, "sections")), set())) > 1
                   for s in record.sections):
                raise NeedsReview("Η πηγή περιέχει διαφορετικές αναθέσεις για το ίδιο μάθημα και τμήμα. Διευκρίνισε ποια ισχύει.")
            if record.hours_per_section is None:
                raise NeedsReview("Δεν δηλώνονται καθαρά οι εβδομαδιαίες ώρες ανά τμήμα.")
            section_keys = [identity(name, "sections") for name in record.sections]
            if len(set(section_keys)) != len(section_keys):
                raise NeedsReview("Επαναλαμβάνεται τμήμα στην ίδια γραμμή.")
            if record.total_hours is not None and record.total_hours != len(section_keys) * record.hours_per_section:
                raise NeedsReview("Το σύνολο ωρών δεν συμφωνεί με τα τμήματα × ώρες ανά τμήμα.")
            teacher = resolve(trial, "teachers", record.teacher, created)
            subject = resolve(trial, "subjects", record.subject, created)
            count = 0
            for name in record.sections:
                section = resolve(trial, "sections", name, created)
                existing = [r for r in trial["teaching_requirements"]
                            if r["section_id"] == section["id"] and r["subject_id"] == subject["id"]]
                if existing:
                    if len(existing) == 1 and existing[0]["teacher_id"] == teacher["id"] and \
                       existing[0]["hours_per_week"] == record.hours_per_section and not existing[0].get("is_co_teaching"):
                        continue
                    raise NeedsReview(f"Το {section['name']} έχει ήδη ανάθεση για {subject['name']} με διαφορετικά στοιχεία. Ελέγξτε τις Αναθέσεις.")
                requirement = TeachingRequirement(id=new_id("TR"), teacher_id=teacher["id"],
                    subject_id=subject["id"], section_id=section["id"], hours_per_week=record.hours_per_section)
                trial["teaching_requirements"].append(requirement.model_dump(mode="json"))
                count += 1
            load = sum(r["hours_per_week"] for r in trial["teaching_requirements"] if r["teacher_id"] == teacher["id"])
            if load > teacher.get("max_weekly_hours", 23):
                raise NeedsReview(f"Σύνολο {load} ωρών για {teacher['name']}, πάνω από το καταχωρισμένο όριο. Ελέγξτε τις ώρες ή το όριο στον καθηγητή.")
            frame = trial.get("schedule_frame", {})
            capacity = len(frame.get("days", [1, 2, 3, 4, 5])) * frame.get("periods_per_day", 7)
            for section in trial.get("sections", []):
                hours = sum(r["hours_per_week"] for r in trial["teaching_requirements"] if r["section_id"] == section["id"])
                old_hours = sum(r.hours_per_week for r in model.teaching_requirements if r.section_id == section["id"])
                if hours > capacity and hours > old_hours:
                    raise NeedsReview(f"Οι {hours} ώρες του {section['name']} υπερβαίνουν τις διαθέσιμες {capacity}.")
            return count

        transaction(title, record, f"assignments:{index}", assignment)

    for index, record in enumerate(extraction.rules):
        transaction(f"Περιορισμός · {record.teacher}", record, f"rules:{index}",
                    lambda trial, created, record=record: add_rule(trial, created, record))

    for index, question in enumerate(extraction.questions):
        rows.append({"title": "Διευκρίνιση", "evidence": "", "status": "review", "detail": question,
                     "record_ref": f"questions:{index}"})
    counts = {key: len(candidate.get(key, [])) - len(original.get(key, []))
              for key in ("teachers", "subjects", "sections", "teaching_requirements", "constraints")}
    old_teachers = {item["id"]: item for item in original.get("teachers", [])}
    updates = sum(item["id"] in old_teachers and item != old_teachers[item["id"]] for item in candidate.get("teachers", []))
    if updates:
        counts["teacher_updates"] = updates
    old_assignments = {item.id: item.model_dump(mode="json") for item in model.teaching_requirements}
    assignment_updates = sum(item["id"] in old_assignments and item != old_assignments[item["id"]]
                             for item in candidate.get("teaching_requirements", []))
    if assignment_updates:
        counts["assignment_updates"] = assignment_updates
    # Core records are authoritative; never leave stale legacy assignments for a later save.
    if "assignments" in candidate and any(counts.values()):
        candidate.pop("assignments")
    return {"candidate": candidate, "rows": rows, "counts": counts,
            "ready_count": sum(counts.values()), "review_count": sum(r["status"] == "review" for r in rows)}
