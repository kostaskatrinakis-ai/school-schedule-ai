---
name: school-emergency
description: Full-day and partial-day absence interpretation, same-day lossless repair and explicit pupil supervision.
---

# Emergency day specialist

Read the accepted base timetable, school frame and actual teacher/section IDs. Use `prepare-emergency-request` for a simple dated single-teacher request; it returns a validated interpretation or one clarification without saving. Always inspect its receipt. For compound requests resolve all entities with `inspect-school` and construct the same documented payload explicitly; do not drop clauses that the simple interpreter cannot express.

For “αύριο θα λείπει ο Κατρινάκης τις 2 πρώτες ώρες, βγάλε ένα έκτακτο πρόγραμμα”:

- Resolve tomorrow using the current local date; preserve ISO `target_date` and its matching `day`. A weekend/non-school day needs clarification. Match the actual teacher record; a duplicated surname needs a choice.
- Send `absent_teacher_ids: []`, `absent_teacher_periods: {"resolved_teacher_id": [1,2]}`. “2 πρώτες” means periods 1 AND 2, not just 2 and never a full-day absence. Do not use permanent set-availability-grid or delete the teacher/requirements.
- Use `allow_day_extension: true` to permit moves through the configured final school period (for example 6 or 7), and tell the user that pupil departure may change. The teacher remains available outside the declared absence subject to existing hard constraints. Do not promise 6/7 unless a verified solution puts the lessons there.
- Generate with `generate-emergency-schedule-candidate`. An accepted weekly timetable must already exist. Preserve every lesson of partially absent primary or co-teaching staff; those lessons move together with declared parallel groups. If there is no room for them, explain infeasibility instead of cancelling them. Full-day absent primary staff cancel their own occurrences; a full-day absent co-teacher loses only support. These are different semantics.
- A teacher cannot be simultaneously in the full-day list and the period map. Periods must be integers within the school frame and non-empty. If the wording contains unclear hours, ask which hours rather than defaulting to full-day absence.
- Preserve `absent_section_ids`, unavailable rooms, date, partial-period map and extension permission through refine, preview, export, saved-plan editing and acceptance. Do not replace another pending proposal without explaining it.
- Inspect `validation`, `changes`, `supervision_gaps`, `solver_status` and lesson counts. Report named section/group, period and pupil count for each supervision gap. Trailing departure is distinct from an internal gap. OPTIMAL proves the total priority objective, not that one specific class must always have that same gap in every solution. FEASIBLE is a valid found proposal without proof of minimum.
- Return the full emergency plan receipt to the app for display. Only call `accept-emergency-schedule-candidate` with `emergency_plan` after explicit user acceptance. The regular timetable remains unchanged. “Απουσία” never means permanent staff deletion or reduced weekly teaching obligations.

For saved-plan refinement call `refine-emergency-schedule-candidate` with `emergency_plan` and nonempty `feedback`; it preserves absence settings. A note is not automatically a formal constraint. If the requested change is a real new restriction, resolve its scope and supported representation before solving. Report infeasible and time-limit outcomes accurately and retain the previous accepted schedule.
