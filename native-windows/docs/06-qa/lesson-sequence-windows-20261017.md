# Μαθήματα στη σειρά — Windows

The Constraints page now has an expanded, teacher-independent **Μαθήματα στη σειρά** card. The same editor is available from the additional rule catalog and from Edit on an existing saved rule.

## User flow

1. Open **Περιορισμοί → Μαθήματα στη σειρά → + Μαθήματα στη σειρά**.
2. Choose the section. The subject pickers use its actual teaching assignments, including applicable teaching groups. A teacher/group suffix distinguishes ambiguous subject choices.
3. Choose the first and second subjects. **Προσθήκη μαθήματος**, **Αφαίρεση**, and the arrow buttons change the number and order of subjects.
4. Optionally choose a day and the first period. The preview lists every resulting period. Leaving either field free lets generation choose it.
5. Save. The sequence applies once per week, in the chosen order, with no gap. Mandatory is the default; preference priority and activation are available in the secondary disclosure.

A repeated subject consumes multiple weekly occurrences of the selected assignment. The editor rejects more occurrences than the assignment provides. Existing invalid/missing assignment references and start times are retained visibly until explicitly corrected, rather than silently replaced. All subjects must fit within one school day.

The feature stores `scope=section`, `constraint_type=section_subject_sequence`, a section ID and ordered `sequence_requirement_ids`. Optional `day` and `period` specify placement. Existing flags and weight remain editable. Saved rows and spreadsheet descriptions display subject names and order; involved teacher/subject filters include the sequence. Solver enforcement and coverage REPORT are handled by the shared scheduling engine.

## Implementation boundaries

- `LessonSequenceData.cs`: assignment choices, section applicability, preview, validation and duplicate comparison.
- `LessonSequenceEditor.cs`: section, ordered rows, add/remove/reorder, timing and live preview.
- `DataCollectionPage.LessonSequence.cs`: discoverability, draft guard and save/edit flow.
- Existing catalog, validation, saved-description and filter code route this type to the dedicated editor.

Saving freezes the page until persistence and reload complete. Creation validates against a freshly loaded school and uses the existing revision-checked store commit. Editing uses the existing optimistic `edit-record` operation. An equivalent existing rule is rejected with a readable message, preserving the draft.

## Focused verification

Run from `native-windows`:

```sh
dotnet run --project tests/ConstraintsUi/ConstraintsUi.csproj --no-restore -- --lesson-sequence
```

Result: **52 focused Avalonia checks passed**. Tests operate actual editor controls and event handlers in headless Avalonia. They cover discoverability, section/teaching-group choices, simple and ambiguous labels, add/remove/reorder, time options, preview, repetition limits, invalid and deleted references, source immutability, existing-rule roundtrip, duplicate semantics, saved descriptions, involved teacher filters, and inline invalid-save feedback without persistence. Additional regressions cover the exact editable-only `edit-record` payload, explicit clearing of optional placement, exclusion of unschedulable base language assignments, and legacy `_FR` section mapping. The legacy suffix fallback applies only when `is_teaching_group` is false and explicit members are absent; an explicit teaching group without members remains independent, matching the shared engine.

The full existing `ConstraintsUi` run compiled and completed the catalog/roundtrip checks, then stopped at an unrelated external-school exact-JSON preservation assertion. `ExternalSchoolDialog.Week.cs` adds empty `subject_name` and `section_name` fields to records whose fixture omitted them. The new sequence implementation does not modify that dialog or the failing assertion. The headless checks above are distinct from the actual installed-app verification below.

## Actual installed Windows UI verification

Completed against the final installed build using explicitly authorized Windows UI Automation and the isolated `SchoolScheduleAI-QA-Sequence-20261017` data directory. The fixture is named **My School**, with teachers `QA_T1`, `QA_T2`, `QA_T3`; the driver's school guard and a separate exact-fixture guard ran before interaction. The user's ordinary school data was not used by these checks.

Initial live creation selected **Α1**, **Γαλλικά → Τεχνολογία → Οικιακή Οικονομία**, **Τρίτη**, starting **1η ώρα** through the actual controls. The preview named all three periods. Save created exactly one constraint in JSON and SQLite.

The final installed build then passed **7 live scenarios**:

1. The visible sequence card remains available after restarting the updated installed app.
2. The saved three-subject sequence survives the update with the same ID and JSON/SQLite contents.
3. Removing the middle subject and moving the final subject first updates the actual form preview to **Οικιακή Οικονομία → Γαλλικά**.
4. Saving that edit retains `CTR_C38D871695` and persists the exact two-subject order in both stores. The edit payload excludes the immutable ID from `changes`.
5. Reopening and saving without changes leaves one record with the same ID.
6. Creating the same sequence again produces the readable inline message **«έχει ήδη αποθηκευτεί»**, retains the draft, and creates no second record.
7. After discarding that duplicate draft, adding the third subject back and saving restores **Γαλλικά → Τεχνολογία → Οικιακή Οικονομία**, still with the original ID, Tuesday and first period.

Every persisted checkpoint checks all three storage representations: `school_data.json`, SQLite `constraints.raw_json`, and SQLite `app_documents`' complete school document. All agree, and every stage has exactly one constraint. The page disables its controls during saving/reloading and re-enables them afterward.

Evidence is under `tests/SectionSequenceLiveQa/evidence/`:

- `final-live-results.json`: the seven scenario results.
- `05-saved-three-storage.json`: first actual UI creation.
- `final-restart-storage.json`, `final-two-edited-storage.json`, `final-repeat-edit-storage.json`, `final-duplicate-rejected-storage.json`, `final-three-restored-storage.json`: per-stage identity, ordering and JSON/SQLite checks.
- Corresponding `*-data.json` and `*-uia.json` files: synthetic saved data and actual UI Automation trees.
- `final-three-preview-uia.json`: the final clean three-subject editor, left open for screenshot capture.

`run_final_ui.py`, `live_sequence_tools.py` and `verify_live_storage.py` reproduce the flow against the isolated fixture. One Parallels transport failure during Add was handled by re-reading the actual two-row UI before invoking Add once; the remaining final stage was resumed and verified. No uncertain mutation was blindly repeated. This UIA pass verifies real control interactions and persistence; visual screenshots and final package/real-school restoration checks are recorded separately by the packaging workflow.

## Editor viewport and focus correction

The screenshot review found that opening Edit created the controls while leaving the editor above the visible viewport. The first correction aligned the form after Loaded/layout, and immediate UIA rectangles passed. Those checks were transient: five seconds later the app restored focus to the previous control and scrolled back to the saved rules. The screenshot discrepancy was real. `IsOffscreen` alone did not reveal the problem; the rectangle containment check correctly detected the later negative Y coordinates.

A controlled UIA focus probe confirmed the cause. Giving focus to the sequence's section selector kept the form visible after five seconds and after the root agent activated Parallels and captured a screenshot. The final implementation therefore **focuses the first section selector after Loaded, then aligns the form title at the top of the page scroll viewer**. Positioning happens once for each opened sequence form, so normal edits do not keep resetting the scroll position. The 52 focused checks passed again after this correction.

The corrected canonical package was rebuilt and installed. In the final installed app, using the same isolated fixture (PID 7392), the actual UI passed these checks:

1. Open the saved rule through Edit. The form title, section picker and all three subject pickers have `IsOffscreen=false` and bounding rectangles fully contained in the page scroll viewport.
2. Wait five seconds for focus to return after the automation command exits. The title and all four pickers remain visible. The viewport spans y=642..1972; title y=712..770; section y=912..980; subjects y=1226..1294, 1380..1448 and 1534..1602.
3. Save once without changes. Exactly one constraint remains, `CTR_C38D871695`, with **Γαλλικά → Τεχνολογία → Οικιακή Οικονομία**, Tuesday and first period. JSON, SQLite constraint rows and the SQLite school document agree.
4. Reopen Edit, wait another five seconds and verify visibility again. The root agent then activated Parallels and independently confirmed the title, section and all three subject selectors in `form-final.jpg`. A fresh UIA read after that activation also passed full viewport containment (`scroll-postactivation-visible.json`).

The live helper now waits for the asynchronous save to finish rather than treating a still-empty inline status as a failure. In the earlier scroll-only run, a fresh read confirmed completion before continuing, and the same save was not invoked again.

Evidence under `tests/SectionSequenceLiveQa/evidence/`:

- `scroll-discrepancy-geometry.json` and `scroll-reopen-after-5s.json`: the earlier transient scroll-only behavior, caught by rectangle checks.
- `focus-probe-after-5s.json`: the controlled focus probe that remained visible.
- `scroll-edit-visible.json`, `scroll-edit-visible-after-focus-return.json`, `scroll-final-preview-visible.json`, `scroll-postactivation-visible.json`: final installed title/selector geometry immediately, after focus return, after save/reopen and after independent Parallels activation.
- `scroll-repeat-save-storage.json` and `scroll-repeat-save-data.json`: final unchanged-save identity and persistence checks.
- `scroll-live-results.json`, `scroll-final-preview-uia.json`: targeted results and clean reopened editor for screenshot capture.
- `scroll-build.log`, `scroll-build-console.log`, `scroll-install.log`, `scroll-package.json`: corrected build, installation and package verification. Previous scroll-only package logs are retained with the `before-focus-` prefix.

The corrected installed DLL SHA-256 is `f8fd05c5d1dee9221735170667fe57ea820cd0d1395237cd854a6748fb48ad63`. All 20 installed-file hashes match the canonical package, all 27 installed-engine checks passed again, and the installation guard confirmed the ordinary school data was unchanged. ZIP CRC passed; explicit-open streaming SHA-256 and whole-file bytes SHA-256 agree with the guest checksum, `9dbb81f6cf17b1a0c58db76f02440d5d18ba7db2723b5b81e63db3762c794c3a`. The recovery-retention step encountered the existing `C:\Mac\Home` symbolic-link guard after successful publication; the final independent activation screenshot passed, while host-side retention and ordinary-school restoration are handled by the root packaging workflow.

## Independent package and visual checks — 18 October 2026

The root agent independently activated Parallels and inspected the final installed app through CUA. The form title, section selector, all three ordered subjects, add/remove/reorder controls and timing controls were visible. The captured screenshot is `tests/SectionSequenceLiveQa/evidence/form-final.jpg`.

The host independently verified ZIP CRC, agreement of streamed and whole-file SHA-256, and the packaged DLL against the canonical build. Results are in `package-final.json`. The host retention command registered the two known verified preceding packages (`c329…` and `b221…`) as recovery builds; older unregistered folders were preserved by the retention guard.

## Restored ordinary school

The synthetic QA app was closed normally through the approved guarded UI Automation driver. `restore-and-open.ps1` verified the ordinary school hash, removed only the identity-checked synthetic fixture and known scratch fixture, cleared the process-specific test data override, verified the Start Menu shortcut target and launched the installed application through that shortcut. `evidence/restored.json` confirms `qa_removed=true` and `real_data_unchanged=true`. Independent CUA inspection showed the ordinary school again with 24 teachers and 27 sections.
