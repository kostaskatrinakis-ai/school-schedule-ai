# Deferred Windows QA plan

This is the full release checklist. See `qa-results.md` for checks actually completed and the remaining external/visual checks. Use a disposable school and exported copies of representative macOS fixtures. Do not run against the only production school copy.

## Build and clean startup

- Run Build-Windows.ps1 on Windows x64, then Verify-Windows.ps1. Record SDK version, Windows version and package hash.
- Launch from a path containing Greek letters and spaces; repeat from the per-user installation.
- Verify empty initial school, no shipped personal data, second-instance handling and runtime startup without globally installed Python/.NET.
- On ARM Parallels, verify the x64 package under emulation and solver worker processes.

## School forms and persistence

- Import exported macOS JSON; verify record counts, enums, constraints, groups and all schedules. Save, reopen and compare.
- Add/edit/copy/delete each record type. Exercise all optional fields, nested relation rules, teaching groups, rotations and constraint forms.
- Compare the assignment overview by teacher against macOS, including remaining hours, overloads, teachers without assignments, co-teachers and parallel/rotating lesson groups; exercise its filters and edit/delete actions.
- Verify errors for invalid IDs, references and hours. Edit from two sources and confirm stale revision rejection.
- Reload teacher/subject/section/room availability, including whole days, all-day rules, disabled rules and overlapping hard/soft restrictions. Select weight proposals, apply their receipt and reject a stale receipt.
- Verify atomic recovery from interrupted saves and startup restoration from a valid backup.
- Exercise every step of the constraint creation wizard, including back/next, validation and cancel. Modify a record/list and verify reload, navigation and window close retain changes unless discard is confirmed.
- Check FET with valid/invalid executables and unsupported rules; edit its path or school data during a pending capability check and verify an old response cannot authorize a save.

## Schedule workflows

- Generate, optimize, cancel, refine, compare, accept and reject candidates. Reject candidates after conflicting school edits.
- Lock teachers including co-teachers; confirm their occurrence facts do not change on acceptance.
- Editor: section/teacher/all views, move/swap, invalid conflicts, unplace/place, day scope, undo/redo across optimization, resume draft, explicit save and draft export.
- Emergency: every absence kind, exclusions, worker/time settings, refinement, coverage, saved plan, editor and deletion.
- Live: periods, breaks, next lesson, manual day, co-teachers and emergency plan/day/date selection.
- Archives: preview frozen school names, relative paths, export, weekly comparison, restore and concurrent-change rejection.
- Open retained solver diagnostics after successful, failed and cancelled requests. Compare two selected sources with teacher/section filters and review weight proposals before applying selected recommendations.
- Duties: full/split posts, manual assignments, exclusions, generation, summary and clear.

## Imports and exports

- Import Excel variants and aSc XML with mapping/preview; verify stale-file digest rejection before apply.
- Photo and website previews: clarification, refine, recheck, defer/resume, cancel, expiry and confirmed apply.
- Inspect PDF text, Greek fonts, layout, subject palette, groups, co-teachers and multi-page clipping.
- Open all Excel variants, editable sheet, teacher seven-tab snapshots, constraints, emergency and archive exports.
- Validate HTML, ICS dates/time zone/scopes/duties, FET and aSc XML round trips with their target tools.
- Read PDF, DOCX, legacy DOC, RTF, spreadsheets and images as assistant attachments; verify understandable errors for unsupported/encrypted files.
- Verify rotated HEIC/HEIF/TIFF imports and general image attachments; originals must remain untouched and temporary prepared JPEGs must be removed. Open URL-sourced documents on Windows after the download writer is closed.

## Assistant and Telegram

- Codex unavailable, login, logout, models, message send/cancel, attachments and persisted history/draft.
- Exercise Live/History/Codex/Telegram assistant modes, individual conversation deletion, history clearing and Telegram conversation detail. Select unsupported/stale model options and verify the warning and valid alternatives.
- Use UI shortcuts to navigate, change appearance, open editors, manage assistant modes and export diagnostics. Send schedule/emergency/duty requests through the validated agent loop, including refine/accept/reject, and verify the resulting state against the equivalent normal-page operation. Check that ambiguous requests cannot guess absence dates or silently bypass validation.
- Exercise source preview/refine/defer/resume/recheck/apply/cancel, including exact import-control phrases and unrelated save/cancel prompts while old image drafts remain. Switch conversations or double-send while a response is running and verify the correct conversation receives the response.
- Send attachments without typed text, drop files, preview sent attachments after reopening history, copy a message/path, stop an active request and inspect progress/error states.
- Reopen multiple conversations after rapid typing and switching; verify message contents, roles, timestamps and per-message text sizes survive both legacy and current history formats.
- Panel drag/resize at minimum window size; clicks outside the panel reach the workspace; per-message font size persists.
- Greek dictation and Win+H path; preserve existing composer text when dictating.
- Telegram configured chat, ignored foreign chats, restart/offset behavior, callbacks, long replies, photo/document captions, export attachments and interrupted requests.
- Confirm no token appears in logs or exported school JSON; verify DPAPI storage under the Windows user.

## Visual and accessibility

- Compare all 12 pages against macOS with identical school data. Record screenshots only during the authorized QA session.
- Light/dark/system, theme changes while open, Windows high contrast and transparency disabled.
- 100/125/150/200% display scaling; Greek labels, long names, minimum window, horizontal/vertical scrolling.
- Keyboard focus/order, Ctrl+J, Ctrl+R, Ctrl+B, Ctrl+Comma, file dialogs, modal sizing and readable timetable colors.

Do not label the application tested or release-ready until this pass and any resulting fixes are complete.
