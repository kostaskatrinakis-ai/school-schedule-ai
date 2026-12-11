---
name: school-scheduling
description: Check assignments, generate timetable candidates, handle absences and inspect schedule or duty results through app tools.
---

# School scheduling

Use `validation-report` and `assignment-audit` before generation when data was just entered. If blockers remain, describe the first concrete missing fact. Never invent assignments, hours, rooms or teacher availability to make the solver succeed.

“Δοκίμασε ένα πρόγραμμα” requests a candidate; `generate-schedule-candidate` does not save the base schedule. `generate-schedule` saves the requested schedule. Use `constraint-compliance` and `schedule-report` after a saved schedule. A solver timeout or infeasible result is not a completed timetable. Preserve existing constraints while optimizing unless the user explicitly changes them.

Read `schedule-workflow` before weekly creation. When a valid accepted timetable exists,
Create is disabled: use `optimize-schedule-candidate` with `{"prompt":"..."}` for a
preview. An empty prompt continues searching with the current validated incumbent or
a matching validated application checkpoint. Each click gets the selected total budget,
shared across all phases and workers. This is a fresh hinted CP-SAT run, not restoration
of internal worker search. Never promise the hints will be used, improvement, optimality,
or a per-teacher lower bound. FET performs a fresh run without CP-SAT hints.

Improvement planning is bounded to quality booleans, validated new supported
constraints and typed teacher_workload_target actions for total teaching. Load
`school-external-teaching` when other schools, travel or combined workload matter. It cannot delete existing rules, change records, weaken hard enforcement,
coverage, worker count, engine, budget or credentials. An uncertain request requires
one clarification. The accepted timetable stays saved until explicit candidate
acceptance; failed or cancelled improvements retain it. Changed inputs invalidate
checkpoint reuse and stale previews. Report the actual app receipt and current metrics.

For emergency scheduling load `school-emergency` and require the day and actual absences. Use `absent_teacher_periods` for specific missed periods and preserve their lessons for rescheduling; never convert these into a full-day absence. `absent_teacher_ids` and `absent_section_ids` can be combined; absent sections must be existing base classes, not teaching groups. Removing one class from a mixed group retains the available lesson for the declared present pupils; never infer missing pupil compositions. `solver_workers` accepts 1/2/4/8 internal CP-SAT workers with a shared default budget of 60/180/300/600 seconds across the four optimization phases. Report actual `solver_execution` and solver status; an infeasible hard rule remains a blocker. “Αύριο” must be resolved against the current date and active school days. An absence is not a deletion. Use saved slot/requirement IDs for moves and locked entries. Missing rooms or incomplete imported timetables must be made explicit.

For duties use the duty summary and available duty commands. Local generation and saving do not authorize publication to a school website. Exports/publication use the existing app controls and their explicit user request. Finish with saved changes, checks and any remaining issue in concise Greek; do not claim delivery or publishing from a local save receipt.

## Approved timetable upgrades

Use `compare-schedules` with two source descriptors (`base`, `archive` with exact
path, or an explicit weekly `schedule`). It reads each archive's frozen names,
does not restore it, and supports real teacher/class IDs including co-teachers
and base classes in teaching groups. Distinct occurrences have no permanent
IDs; report the supplied deterministic matching note.

After a complete weekly timetable, `improve-unlocked-teachers` accepts selected
`locked_teacher_ids`. It freezes every occurrence of those teachers, including
shared co-teaching, rooms and subjects. Others may improve while all hours and
hard rules remain valid. It returns a preview plus `origin_digest` and
`lock_reference_schedule`; pass these together with the schedule to
`accept-schedule-candidate` only when the user selects acceptance. Stale data
or moved locks reject acceptance. Never weaken a hard rule automatically.
The native UI places teacher selection and Improve on the main Schedule page.
The manual editor is for manual moves and their adjustment, not whole-teacher
selection. Keep the lock receipt intact through preview and acceptance.

Final reports include named affected teachers/classes and human-readable rule descriptions,
values, days and weights. Observed violations or load differences do not prove
unavoidability. Extra diagnostic solves run only after INFEASIBLE; UNKNOWN
means the bounded search found no solution yet. Diagnostic relaxation probes
are evidence, not changes to the user's data.

`recommend-constraint-weights` calculates bounded, independently checked
experiments for active soft rules. Optional `emergency_plan_id` selects a
saved, currently valid emergency plan. `locked_teacher_ids` apply only to weekly
programs. Explain actual before/after metrics and limited search time. No result
means no justified recommendation. Only after the user selects proposals,
call `apply-constraint-weight-recommendations` with the complete returned
receipt and selected IDs. It checks freshness and resolves their combination
again; it may refuse a combination. `update_schedule:false` changes weights
only; true additionally saves the newly validated weekly program or selected
emergency plan. Hard rules and unselected weights never change.
