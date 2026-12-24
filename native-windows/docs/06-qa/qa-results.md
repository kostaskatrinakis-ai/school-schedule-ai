# Windows verification — 12–13 October 2026

The Windows application was restored, compiled, published and run in Windows 11 ARM64 under Parallels. The delivery is a self-contained **win-x64** application running through Windows x64 emulation, with .NET 10 and embedded CPython 3.12.10. It is no longer a source-only delivery.

All application changes are confined to `native-windows`. The 548 files in `macos-build-baseline.json` were checked again against their SHA-256 digests: **0 changed**. Earlier tests used synthetic fixtures. The final pass imported the actual macOS school into `%LOCALAPPDATA%\SchoolScheduleAI` and tested a separate copy in `%LOCALAPPDATA%\SchoolScheduleAI-QA\profile`. Test absences and test constraints were not applied to the default Windows school profile.

## Verification evidence

- Windows backend regression suite: **1,002 passed, 2 skipped, 0 failures, 0 errors**, 50.484 seconds. See `windows-regressions-verified.xml` and `.log`. The skipped cases are the POSIX-only `tzset` test and the opt-in live Codex integration test. A portable timezone check covers the Windows path.
- Actual installation of the 83 pinned Python wheel dependencies, including the solver, document import/export dependencies and HEIF support, completed in the Windows runtime. The old wheel and NuGet inventory JSON files record historical metadata checks, not the final installed dependency count.
- C# and XAML were compiled with the .NET 10.0.301 SDK. Build failures found in earlier passes were corrected. Windows subprocess encoding, runtime discovery, SQLite connection cleanup, Codex discovery and app-server communication were exercised.
- Static source audit: 283 Python files parsed, 5 XML project/XAML/manifest files parsed; 96 C# files compiled, 119 literal engine command calls checked, 205 original runtime resources present, 18 agent skill files present, no audit errors. The optional C# tree-sitter parser was unavailable; actual Windows compilation supplies the C# semantic check.
- Windows UI Automation was explicitly authorized by the user. `scripts/qa/Invoke-WindowsUI.ps1` restricts itself to the QA application process by default, or an explicitly supplied executable path for installed-app verification. Snapshots record accessible names, enabled states, supported actions and bounds; screenshots record the Windows rendering.

## Screen and action comparison

After the Mac was unlocked, all twelve main screens and the Live/History/Telegram/Codex assistant views were inspected in the running macOS application and compared with the Windows rendering and corresponding Swift source. This table distinguishes actual action tests from the source-level inventory. A loaded screen or an inventoried button alone does **not** certify every possible input or external integration.

| Screen | Windows changes and observed checks |
| --- | --- |
| Application shell | Twelve navigation entries, sidebar proportions, headings, icons, statistics and light/dark/system appearance. Navigation and all three appearance controls exercised. |
| Sections and structure | School settings, standard sections, rooms and teaching groups. Created `Α1 QA` with 25 students, a QA room and two split teaching groups. Group counts and subject identifiers corrected. |
| Teachers | Inline entry/edit form, specialty, contracted hours and summaries. Created two teachers, including a ΠΕ03 teacher with 23 hours. Greek input persisted correctly. |
| Subjects | Inline forms, grade-specific curriculum totals and second-language rows. Loaded the grade/weekly-hours view with the standard gymnasium catalog in the QA profile. |
| Assignments | Section/teacher modes, subject/type, eligible teacher and co-teacher, hours, coverage and editing. Created and persisted a four-hour mathematics assignment through the UI. |
| Constraints | Filters, inline editor, source catalog, five-step wizard and availability grid. Created a rule through all wizard stages and changed/saved an availability cell. Projected rules are distinguished from directly editable availability. |
| Live | Current/manual selection, day/period, timetable choice, teacher search, active-only filtering and refresh controls. Corrected reused controls during refresh. |
| Schedule | Five schedule scopes, compact/analytical presentation, assignment audit, candidate actions, report, teacher locks, archive reload, deletion scopes and exports. Generated and accepted a four-lesson schedule. Create/improve/edit/delete availability now follows the backend workflow state. |
| Schedule editor | Entity/day/week views, search, locks, target-cell move, Undo/Redo and save. Invalid saves with gaps/collisions were rejected; a valid move to Tuesday period 1 was saved. The drag event conflict was corrected in source; a physical pointer drag is not claimed as tested. |
| Reports | Native-style difficulty, teacher evidence, general statistics, assignment audit, gaps, fairness and active-rule sections replaced generic JSON tabs. Opened the report and teacher-evidence controls. Acceptance now presents a coverage summary and full-report action. |
| Emergency schedule | Day, absent teachers/sections, unavailable rooms, workers, budget, note, candidate/refinement/save and stored plans. Generated and saved a Wednesday emergency plan with a teacher absence. Other days remain fixed. |
| Archives | Summary, kind filters, search, comparison and export/restore/delete controls. Loaded the stored base/emergency records; restore/delete formats also have backend regression coverage. |
| Duties | Posts, exclusions, generation, per-assignment editing, load statistics and imports/exports. Created `QA Αυλή` and generated duty assignments through the UI. |
| Validation | Error/warning/info statistics, severity filters and findings table. Loaded validation against the populated QA school. |
| Settings | Assistant/account, Telegram, update, solver/FET and runtime sections. Opened Codex model/account controls and Telegram settings. No account login or external Telegram message was performed. |
| Assistant | Floating launcher/panel, four modes, new conversation, composer, attachments, dictation controls, import toggles, bubbles, copy and reading-size controls. Corrected dimensions, icons, readable surface, blue/white bubbles and final-message scrolling. A real local command navigated to Teachers and persisted in history; Live/History/Telegram/Codex modes were exercised. |

Representative successful action evidence includes `ui-assignment-created.json`, `ui-assignments-persisted.json`, `ui-groups-created.json`, `ui-constraint-saved.json`, `ui-availability-saved.json`, `ui-editor-valid-save.json`, `ui-emergency-saved.json`, `ui-duties-generated.json`, `ui-report-verified.json` and `ui-assistant-local-action.json`. Files from earlier failed attempts are retained as diagnostic evidence, and should not be mistaken for the final result.

## Corrections confirmed against the running macOS application

- Sidebar navigation now uses filled capsules, a blue selected outline, centered compact appearance controls and matching statistics. The floating launcher is blue and labeled **Timetable agent**.
- Disclosure headers use a small left chevron without the unrelated Fluent header box. Data tables alternate row backgrounds; import/export/delete controls use the corresponding green/blue/red outlines.
- Schedule actions use the native horizontal-or-vertical arrangement, 50-DIP controls and distinct accent colors. Export actions have their own row, exact labels were aligned, and the missing schedule Excel guide was added. Duty import guidance now correctly describes importing posts rather than assignments.
- Teachers and subjects have an explicit pencil edit button in addition to row selection. Leadership selectors show an empty choice rather than the misleading “All”.
- Archive cards include a type icon, date, placement count, school label and colored actions. Assistant mode pills, composer circles, panel border and history previews/message counts now follow the observed macOS layout. In narrow panels the mode controls wrap to a second row instead of being hidden; the final reply and its reading-size/copy controls remain above the composer. New profiles use a centered 700×760-DIP panel, constrained by available window size, and the launcher remains visible.
- Three appearance controls were invoked through Windows UI Automation and each saved value was checked in the QA preferences. Repeated Live refreshes completed without the reused-control parent exception.
- The schedule Excel export was invoked through its real Windows save dialog and created `ui_schedule.xlsx` in the isolated QA export folder. Native file-picker input needed committed keyboard entry; setting its UI Automation value alone did not update the dialog's internal filename.

The final UI pass repeated all twelve navigation pages, opened the explicit pencil editor and Excel disclosure, exercised all four assistant modes, created a new conversation, performed the local navigation command, and opened/cancelled the attachment picker. The exported workbook was reopened with openpyxl and contains the four lesson rows plus its staffing report. Relevant evidence includes `ui-pencil-edit-verified.json`, `ui-excel-workbook-verified.json`, `ui-assistant-new-local-final.json` and `ui-assistant-attachment-picker.json`.


## Final button audit, migration and real-school acceptance — 13 October

The follow-up audit checked native Swift button definitions and their Windows action handlers in addition to the twelve-screen UI inventory. It found and completed the following gaps:

- Settings now identifies **Παράλληλοι workers**, with 1/2/4/8 choices and the same 3/5/10/20/60-minute search presets as macOS. UI selection of 4 workers persisted; a real timetable run reported 8 configured/actual workers and a shared 180-second test budget.
- Teacher locks survive navigation between screens, and **Ξεκλείδωμα όλων** clears them. Both operations were exercised through UI Automation.
- The adjacency wizard and inline rule editor now have repeatable add/remove controls instead of limiting the user to two links or a text field. Three rows were added and the middle row removed through UI Automation.
- Filtered readable constraint exports retain rules from other configuration sources, matching macOS. Missing period cleanup and leadership-navigation actions were added to the inline rule editor.
- Emergency summaries show CP-SAT workers, stages and status, partial pupil-coverage notices, changed lessons and readable per-rule reports instead of an expanded raw internal structure.
- The history importer now understands the macOS conversation-array format, `text` message field and `filePath` attachments. It preserves unedited titles and timestamps. SQLite mirrors both macOS lists and Windows envelopes and accepts UTF-8 BOM files. A Windows C# round-trip test verified **8 conversations, 86 messages and 5 attachment references**, including all text, titles and dates.

### Migration

The real macOS application and source data agreed on the school identity. The default Windows profile received **24 teachers, 27 sections/teaching groups, 26 subjects, 12 rooms, 183 teaching requirements, 50 constraints and the accepted 311-entry timetable**, plus leadership/settings, two archived timetable workbooks, 20 school backups, import state, solver checkpoint, program memory and assistant history. The pre-existing synthetic QA profile was backed up before being replaced with a test copy. `windows-production-migration.json` and `windows-qa-real-migration.json` record file digests and counts.

Two of the five historical attachment files still exist on macOS and were copied into Windows-owned storage. The final installed-profile check caught that Parallels could not read the Photos-library paths directly. Explicit hash-verified copies were staged locally, imported into both Windows profiles, and their history references corrected. `windows-production-attachments.json` and `windows-qa-attachments.json` supersede the initial migration reports' attachment results. Three original image paths were already missing on macOS; their history references were retained. macOS credentials and platform executables were not moved; OpenAI sign-in remains platform-specific. The imported FET path is a macOS path; the selected engine is OR-Tools, and FET requires choosing a Windows executable if the user switches engines.

### Real-school execution

| Check | Observed result |
| --- | --- |
| Imported accepted timetable | Valid: 311 entries, zero hard-rule errors. Twelve staffing warnings already present in the source school remain visible. |
| Windows Create → Accept | Actual CP-SAT search, 8 workers, 180-second shared budget, FEASIBLE; 311-entry candidate accepted through the UI. The validated checkpoint supplied hints and the quality guard retained the better existing arrangement. |
| Independent creation from an empty timetable | Actual Windows engine, 4 workers, 180-second budget; no previous timetable, archive or checkpoint. FEASIBLE, 311 entries, accepted, zero validation errors, 182.11 seconds total. Telemetry confirms fresh search and no validated incumbent. |
| Accepted timetable report | 45/50 registered constraints fully satisfied; zero hard violations; five preference deviations; zero unevaluated constraints. |
| Emergency, absent teacher + absent Α1 | Selected through the UI, generated OPTIMAL and saved; 9 cancelled and 48 unchanged day entries, zero validation errors. |
| Emergency, teacher only | OPTIMAL, validated and saved by the Windows engine; weekly timetable unchanged. |
| Emergency, section only | OPTIMAL, validated and saved by the Windows engine, including shared teaching-group attendance; weekly timetable unchanged. |
| Descriptive local constraint | Parsed teacher unavailability for Monday periods 1–2, previewed without writing, confirmed and persisted. The test rule was removed by restoring the QA snapshot. |
| In-app chat navigation | The actual chat command opened Teachers and persisted the exchange. |
| In-app chat descriptive constraint | The actual request returned a clear OpenAI sign-in requirement and did not write a rule. The live model path is **blocked by missing login**, not certified as passed. |

Evidence: `real-school-generation-result.json`, `real-school-cold-start.json`, `ui-real-generation-summary.json`, `real-school-emergency-ui-plan.json`, `real-school-emergency-scenarios.json`, `real-school-local-constraint.json`, `ui-real-chat-auth-required.json`, `ui-workers-verified.json`, `ui-teacher-locks-final.json`, `ui-adjacency-three-links.json` and `windows-history-roundtrip.log`.

### Installed application acceptance

The final binary was installed for the current Windows user at `%LOCALAPPDATA%\Programs\SchoolScheduleAI`, with a Start-menu shortcut. It was reopened against the normal `%LOCALAPPDATA%\SchoolScheduleAI` profile. The installed assembly SHA-256 matches the verified ZIP. Read-only checks after opening Settings and History confirmed exact equality of the school JSON to the macOS original: 311 accepted entries, 50 constraints, zero test emergency plans, original 8 workers and 60-minute budget. The eight conversation titles and all 86 message texts survived first launch and UI persistence. Both available attachments exist locally and match their macOS hashes. Two archived workbooks and 20 school backups are present. See `windows-final-install.json`, `windows-installed-profile-verified.json`, `ui-installed-history.json` and `windows-installed-settings.png`.

At the user's follow-up request, **School Schedule AI.lnk** was created in the Windows Desktop known folder (`C:\Mac\Home\Desktop`, shared by Parallels). Launching that shortcut opened the installed application successfully; the application was then closed again. `windows-desktop-shortcut.json` records its target and the successful launch/close test.

### Final closure and source integrity

The Windows application was closed after testing, including the shortcut launch test. The user closed the macOS application; a subsequent process check confirmed it was no longer running. The task's single Parallels helper-terminal tab was also sent a close request. Unrelated browser windows and the user-started virtual machine were left available. `windows-closure-verified.json` and `macos-final-integrity.json` record the final checks. All 34 baseline macOS school/history/archive/attachment documents remain byte-identical, and the source audit confirms all 548 baseline macOS project files are unchanged. The temporary attachment-transfer folder was removed after both Windows copies were verified.

## Final package

`dist/SchoolScheduleAI-win-x64.zip` was built in Windows with the updated source, embedded Python and installed dependencies. `Verify-Windows.ps1` passed core imports, clean isolated initialization, schema and status commands. The ZIP contains 13,657 entries, has matching SHA-256, and every entry passed its CRC check. No school data, conversation history, credentials or application regression fixtures were included. See `windows-package-verified.json`, `windows-final-build.log` and `windows-final-runtime-verification.log`.

A Windows PowerShell long-path cleanup failure in repeat builds was reproduced and corrected using a constrained Python cleanup helper that only accepts build staging/backup directories directly inside `dist`.

## Remaining limits

- The running macOS application was inspected after unlocking; no macOS settings or school records were edited. Visual review confirms the corrected structure and controls, but is not a pixel-diff certification across every window size and DPI setting.
- Windows uses Avalonia controls, Segoe UI, original vector equivalents and Windows composition. Apple Liquid Glass, SF Symbols, native file dialogs and window chrome are platform-specific. The layouts and actions are ported; identical native rendering is not claimed.
- The user explicitly deferred live OpenAI/Codex sign-in. The official Codex executable and app-server/status path were checked, and local assistant commands were exercised. Authenticated model answers, online source/photo analysis and account-dependent model availability remain untested.
- Telegram sending, microphone recognition, physical printing and update-feed delivery were not exercised. Telegram needs the user's configuration, microphone testing needs usable input, and no production update feed is configured.
- This Windows machine runs the x64 package under ARM64 emulation. Native x64 hardware and other DPI/multiple-monitor configurations still need a separate compatibility pass.
- The final pass also exercised the actual school (24 teachers, 27 sections/groups, 183 teaching requirements, 311 timetable entries). This does not certify every possible combination of future inputs.

## Follow-up: apparent missing emergency lessons — 13 October

The user subsequently identified a misleading layout in the Α3, Γ1 and Γ3 emergency rows. Actual candidate and open macOS-view comparison showed the same occupied lessons; separate stacked Windows lesson cards made simultaneous groups look like additional rows with missing lessons elsewhere. The emergency grid now combines each section/period into one complete cell, includes pupil counts and distinguishes gaps from the end of teaching. A dedicated Windows C# comparison passed all 9 sections and 47 occupied section-period cells. The solver and the pending proposal were preserved. Details and evidence are in [the follow-up investigation](emergency-parity/findings.md). The delivery ZIP was rebuilt and its current hash is in `windows-package-verified.json`.


## 2026-10-13 — Emergency teacher idle periods

Emergency generation now fixes the achieved approved-exception cost, pupil-gap total and pupil departure total before minimizing the maximum daily teacher gap count, then total teacher gaps, lesson movements and remaining preferences. The teacher-gap switch remains respected. Actual primary and co-teaching participants are counted; empty, single-lesson and long-gap days are covered. Each stage receives the previous feasible timetable as a hint within one shared deadline.

The solver uses `src/solvers/emergency_teacher_gaps.py` (teaching span minus actual load). The independent receipt uses `src/services/emergency_teacher_quality.py`; candidate acceptance recomputes both maximum and total and rejects forged quality metadata. New diagnostics report teacher totals on both frontends.

The focused emergency/pupil regression suite passed 431 tests per backend, including six new priority/counting/acceptance tests. Existing CP-SAT worker-budget fixtures now expect six unrelaxed phases. All 11 real four-gap scenarios were regenerated and each pupil path was compared with its prior output: no path acquired additional gaps or a later departure. Group structure, actual absences, room constraints and the seven-period cap remained intact. Native Swift/C# projections and every Excel export were checked. The current Windows verification ran on macOS, not a fresh physical Windows GUI session.

The full before/after results, per-teacher timetables, pupil paths, bounded-search receipts and package hashes are in `native-macos/output/emergency-teacher-gaps-20261013` at workspace root. Reproduce the independent comparison with `scripts/qa/compare_emergency_teacher_gaps.py BASELINE_FOLDER RESULT_FOLDER`, after `review_conservative_pupil_outputs.py RESULT_FOLDER`. Solver fixtures contain no school-specific optimization logic.


## 2026-10-13 — Final native builds and launch verification

Fixed the observed macOS dyld/Sparkle launch failure by declaring the embedded-framework rpath in Package.swift. Package metadata validation now checks that rpath and the embedded Sparkle binary. The previous executable is rejected by the new check; the rebuilt signed bundle passes and launches successfully. Windows was freshly published in the Windows 11 Parallels VM and the actual LocalAppData installation was updated and opened. The common time-budget caption was corrected in both frontends.

Both actual GUIs generated the Monday full-day primary-teacher absence case and exported identical cell content across all 73 workbook sheets. Independent audit: 57 lessons, four primary substitutions, zero cancellations/pupil gaps, four teacher gaps with maximum one, six OPTIMAL phases. The absent teacher has no assignments. Practical path review passed 23 paths. Two additional scenarios were run on each installed runtime (late-hour absence; combined full/partial teacher absence, section absence and unavailable room): all four outputs passed independent checks over 84 possible pupil paths. One Windows output was FEASIBLE at the 90-second budget, with minimum pupil gaps proven but later priorities not all proven optimal.

School JSON hashes are unchanged on both systems; macOS SQLite contains identical school data with refreshed synchronization metadata. Test proposals were not accepted into the saved school schedule. Current builds, hashes, actual GUI exports, responses and the detailed Greek report are in `native-macos/output/launch-verification-20261013` at workspace root. This is a targeted installed-app acceptance check, not a rerun of every subsystem or the full earlier scenario matrix.


## 2026-10-14 — Emergency minute picker and subject colors

- Emergency time control uses shared Settings presets: 2, 3, 5, 10, 20, 60 minutes; initial value remains 3 minutes. Legacy emergency durations normalize to the next preset, within 2–60 minutes, when preparing a new search.
- Both emergency grids carry subject identity through projection and use the regular timetable subject palette. Parallel lessons retain separate colored tiles within the same period. Existing joined text projection remains available for compatibility.
- No solver constraints or saved timetable assignments changed in this UI work. This verification does not repeat the earlier full scenario audit.
- Fresh self-contained win-x64 Release publish passed on Windows 11 with .NET 10.0.301.
- Existing EmergencyReplacement console checks passed: actual replacement appears in both grids, absent primary is omitted, input plan is unchanged, and parallel pupil groups remain visible in compact class/period projection.
- Installed binary and ZIP binary match the new publish. The installed app was restarted and its process reports Responding=True with MainWindowTitle School Schedule AI.
- Final live dropdown/color inspection remains unverified: the computer-use connector repeatedly returned noWindowsAvailable for coordinate actions against Parallels, despite the running application. It was not counted as a successful visual check.
- Installed/packaged DLL SHA256: `e6040cf5c8663c5362da7c62419db3abeb117439282b9cd8ea55c0a6112493f0`.
- Final ZIP SHA256: `4fc0cff976e4b9a1bc197d6f3b3bc576f1c40730cdd4a9ca7e38f63dd0efcb71`.


## 2026-10-14 — Emergency grid visibility correction and live verification

This supersedes the pending live checks and package hashes in the previous entry. The user authorized closing the previous unsaved macOS proposal. Both installed applications were restarted with fresh Release builds and inspected through their actual GUI.

- All nine class rows (Α1, Α2, Α3, Β1, Β2, Β3, Γ1, Γ2, Γ3), all seven period columns, and both parallel lesson tiles were inspected in the detailed view. Compact view switching and separate parallel tiles were also inspected.
- Changes affect presentation and scrolling only; no solver constraints or lesson assignments were changed in this correction. No test proposal was accepted into the saved timetable.
- Windows single-lesson tiles previously occupied only the top of rows made taller by parallel groups. The unused lower halves looked like missing hours. A grid with stretching rows now fills the whole period cell, with parallel lessons sharing that same period. The inner timetable viewer only scrolls horizontally; the page owns vertical scrolling.
- Visually verified the installed corrected build in Windows 11 (Parallels), including full-height single-lesson cells in Α3, Γ1 and Γ3 and all lessons in the exact Monday proposal reported by the user. The seventh period is genuinely empty in that proposal.
- Read-only audit of the user's actual 57-lesson proposal passed: every actual teacher/section assignment is projected; no absent teacher is shown; projection does not mutate the plan. Evidence is in emergency-grid-layout/native-projection.json with the input copy and expected per-section lessons.
- Fresh self-contained win-x64 Release publish passed on Windows. Installed DLL matches the published and packaged DLL. The running card shows the minute dropdown. The full Windows dropdown option menu was not separately inspected; preset normalization is covered by the existing focused checks.
- Verified packaged executable SHA256: `d90a07b854b663d7bae859ba544ee832f3b009a5936d33578fe40ef16bbc78d7`.
- ZIP SHA256: `dc187211ec7849affc31a4dc900a1c99f634d007802e11973a833dd4cbe488f9`.


## Assistant Enter submission — 2026-10-15

The multiline composer consumed Enter in TextBox handling before the existing bubbling KeyDown subscription. The composer now intercepts plain Enter and Ctrl+Enter on the tunnel route, marks the event handled, and calls the existing send workflow. Shift+Enter remains a newline.

Windows regression command: `dotnet run --project tests/AssistantComposer/AssistantComposer.csproj -c Release`. It creates an actual Avalonia 11.3.13 TextBox with its Fluent template and dispatches headless keyboard input. Verified single submission and an empty composer for Enter/Ctrl+Enter, no submission for Shift+Enter, preserved multiline content, and ordinary text input. The same test fails with the previous bubbling route and passes with the tunnel route. Release win-x64 self-contained publish succeeded without warnings.

The updated `dist/SchoolScheduleAI-win-x64.zip` passed SHA-256 and all-entry CRC verification. ZIP SHA-256: `c510ebeed912542282f138a0f8a888a70a5acc735bfb032acf1ffbdfe4f5fa98`. Packaged assembly SHA-256: `40c81c67b923873877424a4e8dbd5dbfebcd22c006896da11534c4db2a62a8ef`.

Installation and visible acceptance remain pending: the installed Windows application is running and the computer-use tool reports that the host Mac is locked. The installation guard stopped before replacing files. No installed-app send or AI response has been certified by this check. The user has been asked to unlock the Mac so the active draft can be inspected and the application restarted safely.


## 2026-10-17–18 — Availability consolidation verification

Removed the separate source-rules card, renamed the saved-rules card to «Περιορισμοί και προτιμήσεις», and integrated subject/room availability and required-room selection. Required room and grid save in one transaction.

At the availability implementation checkpoint, 21 focused Python tests passed and the 14 actual Avalonia control checks passed both on the macOS host and inside Windows. A self-contained win-x64 Release build completed inside Windows and was installed. These control checks used isolated test data.

Final launch verification was delayed by a Parallels critical-error dialog and a stale per-user runtime importing Unix-only fcntl. After launching the updated installed package, its runtime synchronized to the Windows-aware msvcrt implementation and the application loaded the real school (24 teachers, 27 sections/groups), verified visually on 18 October. Concurrent later build/UI work was visible during the final check, so the earlier control-test checkpoint does not certify every later interaction change. No test restriction was saved into the real school during this task's live checks.


## 1.2.1 — Daytime GEL support, FET groups and emergency solver — 2026-12-25

- The published ZIP contains the application files of the build tested on 2026-12-20. `LICENSE` and `THIRD-PARTY-NOTICES.md` were added and the `.pdb` file was removed; the other 12,529 files are identical. All 262 engine files and all 141 C# source files match the committed source.
- Engine suite on macOS with the Windows source: **1,889 passed, 1 skipped**. The skipped case is the opt-in live Codex account test. The 22 FET cases ran against FET 7.11.0.
- Windows 11, synthetic GEL school (168 pupils, 7 sections, 16 groups, 20 teachers), run on 2026-12-20: OR-Tools and FET 7.14.0 each placed 242/242 hours with 0 mandatory violations, covered 25/25 duty posts and completed 11/11 emergency scenarios.
- The published ZIP was unpacked on Windows 11 and started with an empty data folder. Selecting GEL loaded and saved the 28 GEL subjects.
- Not verified: a real Lyceum, evening GEL and EPAL.
