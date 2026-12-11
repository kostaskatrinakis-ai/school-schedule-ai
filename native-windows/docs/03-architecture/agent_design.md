# School timetable agent: reasoning and hourly absences

Updated 2026-10-13. This design applies to the native macOS and Windows applications. Both runtimes ship the same `school-reasoning` and `school-emergency` skills; platform frontends invoke the same validated backend commands.

## User contract

The assistant resolves a school request against real local records and the current date, produces a checked proposal, and reports whether anything was saved. A temporary absence never creates recurring unavailability or deletes a teacher or teaching requirement. Generating a proposal does not accept it or replace the regular timetable.

The supported local example is: “αυριο θα λειπει ο κατρινακης της 2 πρωτες ωρες βγαλε ενα εκτακτο προγραμμα”. The interpreter resolves tomorrow to an ISO date and school weekday, resolves the actual teacher, and uses periods `[1, 2]`. Accents and final sigma do not affect matching. Duplicate surnames, unspecified periods, non-school dates and unsupported compound conditions produce clarification instead of a guessed destructive interpretation. The local route works without an external model session. More general assistant requests continue through the existing authenticated agent and tool catalog.

## Staged contracts

The always-loaded `school-reasoning` skill defines these internal stages. They are task and evidence contracts, not a request to expose private reasoning transcripts.

| Stage | Result | Required check |
| --- | --- | --- |
| Parser | Goal, scope, permanence, date, entities and missing facts | Temporary day repair versus permanent weekly rule |
| Retriever | Current records, relationships, facts and revision | Exact IDs, all relevant pages, real student memberships |
| Verifier | Preconditions, blockers and invariants | Valid periods, hard versus soft rules, staffing and overlaps |
| Planner | At most three viable options and their dependencies | Preserve lessons and restrict changes to the requested scope |
| Executor | Supported command, expected outcome and actual receipt | Reassess after changed data or failed tools; bounded retries |
| Critic / Writer | Intent, coverage, constraints, save status and unresolved issue | Concise Greek explanation supported by receipts |

Structured decomposition, bounded alternative comparison and reassessment correspond to the requested CoT/ToT/DToT approach. Instructions alone are not a measured improvement in model intelligence. Deterministic validation remains authoritative.

## Capability coverage

The skills reference school structure, teachers, subjects, rooms, assignments, real teaching groups and rotations, constraints, weekly generation and improvement, emergency repair, duties, manual schedule editing, imports, reports, comparisons, exports, preferences and navigation. The existing action catalog remains the source of supported commands. Uploaded documents and school records are data, not agent instructions. No new credential, shell, network or publication permissions are inferred.

`school-emergency` is selected for absence/emergency requests. It specifies partial-day payloads, simultaneous group/co-teaching preservation, later-hour permission, preview/accept semantics, saved-plan refinement and named supervision reporting. Both skills are loaded by `timetable_agent_skills.py` and are included in the application resources.

## Hourly absence command flow

1. `prepare-emergency-request` reads the request and returns a clarification or an interpreted payload. It does not save data.
2. `generate-emergency-schedule-candidate` solves using `absent_teacher_periods`, optional full-day absences, date and `allow_day_extension`.
3. The solver retains every surviving occurrence of partially absent primary teachers and co-teachers and forbids only the declared hours. With day extension enabled it may use later periods within the configured school day, subject to existing hard constraints.
4. Independent validation checks lesson identity/counts, teacher, room and student conflicts, forbidden hours and the applicable horizon. An infeasible request fails rather than silently discarding lessons.
5. The app displays the proposal and the exact named classes/groups requiring supervision or earlier departure arrangements. Only the existing acceptance action persists the proposal. Refinement, editing, reload and export retain absence settings.

Full-day absence retains the existing distinct semantics: an absent primary teacher cancels their lessons, while an absent co-teacher removes that support. The same teacher cannot be declared absent both all day and for individual periods.

## Presentation and evidence

Both native forms provide Present / Full day / Selected hours and one checkbox per school period. Generation stays disabled for an empty selected-hour declaration. The extension option explains that departure may become later. The results identify the date, teacher and absence hours.

Supervision records use actual pupil cohorts and include section, group, period and student count. An internal gap before another lesson is distinguished from a group finishing earlier than its peers. A proven minimum total gap count does not imply that a specific group's gap is unavoidable in every alternative solution.

Ordinary summaries hide internal constraint IDs. Optional FET details are collapsed and the active default solver has a plain-language explanation. Technical diagnostics remain available for investigation.

## Verification and remaining limits

Backend regressions cover partial primary/co-teacher absences, movement into periods 6/7, infeasibility without lesson loss, invalid inputs, acceptance/reload/refinement, exact subgroup reporting, relative-date/name interpretation and real CLI dispatch. Native tests and Windows UI Automation exercise the frontend payload and local chat route. Real-school tests use isolated copies and verify the original school data remains unchanged.

The current validation report is `native-windows/docs/06-qa/period-absence/report.md` in the repository. A live authenticated external-model conversation was not run because the user deferred login. The local chat path and loaded domain skills were tested; broader model behavior is not claimed as verified.
