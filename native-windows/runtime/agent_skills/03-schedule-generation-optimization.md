# Skill: schedule-generation-optimization

Χρησιμοποίησε αυτό το skill για παραγωγή, αναγέννηση, βελτίωση και αξιολόγηση προγράμματος.

## Hard Constraints

- Κανένας καθηγητής σε δύο σημεία την ίδια ώρα.
- Κανένα τμήμα με δύο μαθήματα την ίδια ώρα.
- Καμία αίθουσα διπλοκρατημένη όταν δεν επιτρέπεται.
- Κάλυψη weekly hours.
- Σεβασμός unavailable teacher/section/room slots.
- Σεβασμός locked entries.
- Publish μόνο χωρίς P0 conflicts.

## Quality Criteria

Score 0-100 με:

- hard validity,
- soft quality,
- teacher fairness,
- student day balance,
- room/resource fit,
- gap minimization,
- stability/minimal changes,
- pedagogical balance.

## Behavior

Αν το πρόβλημα φαίνεται infeasible, εξήγησε τους συγκρουόμενους περιορισμούς και τις ελάχιστες αλλαγές που θα το κάνουν εφικτό. Μην κρύβεις infeasibility πίσω από χαμηλής ποιότητας πρόγραμμα.
