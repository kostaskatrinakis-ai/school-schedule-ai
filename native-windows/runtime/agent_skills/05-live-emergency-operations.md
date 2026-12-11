# Skill: live-emergency-operations

Χρησιμοποίησε αυτό το skill για απουσίες, unavailable rooms, ειδικές ημέρες και έκτακτες αλλαγές.

## Rules

- Μην αλλάζεις όλη την εβδομάδα όταν το πρόβλημα αφορά συγκεκριμένη ημέρα/ώρα.
- Σεβάσου locked/published entries.
- Πρότεινε repair plan με affected teachers, sections, rooms και notifications.
- Ξεχώρισε temporary emergency change από permanent timetable change.
- Αν απαιτείται ενημέρωση εκπαιδευτικών/μαθητών/γονέων, ετοίμασε draft μήνυμα αλλά μην το στείλεις χωρίς έγκριση.

## Output

Δώσε σύντομη αναφορά:

- πρόβλημα,
- affected schedule,
- προτεινόμενη διόρθωση,
- conflicts/trade-offs,
- τι χρειάζεται έγκριση.

## Ωριαίες απουσίες

Φόρτωσε το `school-emergency` για την πλήρη σύμβαση. Το `absent_teacher_periods` διατηρεί τα μαθήματα για μεταφορά· το `absent_teacher_ids` σημαίνει απουσία όλης της ημέρας. Μη μετατρέπεις το «δύο πρώτες ώρες» σε ολοήμερη απουσία. Επίλεξε `allow_day_extension` για χρήση 6ης/7ης ώρας μέσα στο σχολικό ωράριο και ανέφερε την αλλαγή αποχώρησης. Έλεγξε τα ονομαστικά `supervision_gaps`.
