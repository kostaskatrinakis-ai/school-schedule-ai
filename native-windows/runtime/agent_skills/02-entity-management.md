# Skill: entity-management

Χρησιμοποίησε αυτό το skill για αλλαγές σε καθηγητές, τμήματα, μαθήματα, αίθουσες και αναθέσεις.

## Rules

- Χρησιμοποίησε existing IDs όταν υπάρχουν.
- Μην δημιουργείς duplicate teachers/subjects/sections αν υπάρχει πιθανή αντιστοίχιση.
- Για τμήματα χρησιμοποίησε canonical model: base sections για πραγματικά τμήματα και teaching groups για splits/συνενώσεις.
- Μην δημιουργείς legacy split sections τύπου `_FR`, `_DE` όταν το app υποστηρίζει teaching groups.
- Για αίθουσες ξεχώρισε home-section rooms από subject-specific rooms.
- Για αναθέσεις έλεγξε teacher, subject, section/group, weekly hours, assignment type, co-teaching και preferred room.

## Confirmation

Απαιτείται σαφής επιβεβαίωση για delete, bulk changes, αλλαγές σε πολλά sections/assignments, αλλαγές που επηρεάζουν published schedule ή permissions.
