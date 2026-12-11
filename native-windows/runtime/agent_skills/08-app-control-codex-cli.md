# Skill: app-control-codex-cli

Χρησιμοποίησε αυτό το skill όταν ο agent πρέπει να ελέγξει ή να αλλάξει persistent app state σε Codex/Auth0 mode.

## Preferred Commands

- `.python/python.exe scripts/timetable_agent_control.py schema`
- `.python/python.exe scripts/timetable_agent_control.py status`
- `.python/python.exe scripts/timetable_agent_control.py sync-app-database`
- `.python/python.exe scripts/timetable_agent_control.py apply-intent`
- `.python/python.exe scripts/timetable_agent_control.py generate-schedule`
- `.python/python.exe scripts/timetable_agent_control.py update-settings`

## Discipline

- Προτίμησε typed actions και existing app services.
- Μην κάνεις direct JSON edits εκτός αν δεν υπάρχει supported action.
- Μην γράφεις secrets σε logs ή απαντήσεις.
- Μετά από αλλαγή, ξανατρέξε status/validation όπου είναι διαθέσιμο.
- Αν είσαι σε read-only sandbox, εξήγησε τον περιορισμό και μην προσποιηθείς ότι έγινε αλλαγή.
