"""Special support must explicitly resolve to existing co-teaching or a teaching group."""
from src.services.photo_import_matching import NeedsReview, resolve


def add_support(trial, created, record):
    if record.support_mode != "co_teaching":
        raise NeedsReview("Η ειδική αγωγή γίνεται ως συνδιδασκαλία ή σε ξεχωριστή ομάδα;")
    if not record.primary_teacher:
        raise NeedsReview("Με ποιον εκπαιδευτικό γίνεται η συνδιδασκαλία;")
    if record.hours_per_section is None:
        raise NeedsReview("Πόσες εβδομαδιαίες ώρες αφορά η συνδιδασκαλία σε κάθε τμήμα;")
    if record.total_hours is not None and record.total_hours != len(record.sections) * record.hours_per_section:
        raise NeedsReview("Το σύνολο ωρών δεν συμφωνεί με τα τμήματα × ώρες ανά τμήμα.")
    support = resolve(trial, "teachers", record.teacher, created)
    primary = resolve(trial, "teachers", record.primary_teacher, created)
    if support["id"] == primary["id"]:
        raise NeedsReview("Η συνδιδασκαλία χρειάζεται δύο διαφορετικούς εκπαιδευτικούς.")
    subject = resolve(trial, "subjects", record.subject, created)
    count = 0
    for name in record.sections:
        section = resolve(trial, "sections", name, created)
        matches = [row for row in trial["teaching_requirements"] if row["teacher_id"] == primary["id"] and
                   row["subject_id"] == subject["id"] and row["section_id"] == section["id"]]
        if len(matches) != 1:
            raise NeedsReview("Χρειάζεται πρώτα η ανάθεση του βασικού εκπαιδευτικού για τη συνδιδασκαλία.")
        row = matches[0]
        if row["hours_per_week"] != record.hours_per_section:
            raise NeedsReview("Οι ώρες υποστήριξης διαφέρουν από τις ώρες της ανάθεσης. Χρειάζεται χωριστή ανάθεση για τις ώρες συνδιδασκαλίας.")
        if row.get("co_teacher_id") == support["id"] and row.get("is_co_teaching"):
            continue
        if row.get("co_teacher_id"):
            raise NeedsReview("Υπάρχει ήδη άλλος συνδιδάσκων. Ποιος είναι ο σωστός εκπαιδευτικός υποστήριξης;")
        row.update(is_co_teaching=True, co_teacher_id=support["id"])
        count += 1
    hours = sum(row["hours_per_week"] for row in trial["teaching_requirements"] if
                row["teacher_id"] == support["id"] or row.get("co_teacher_id") == support["id"])
    if hours > support.get("max_weekly_hours", 23):
        raise NeedsReview("Οι ώρες συνδιδασκαλίας υπερβαίνουν το εβδομαδιαίο όριο του εκπαιδευτικού υποστήριξης.")
    return count
