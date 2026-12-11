# Assistant parity audit: macOS → Windows/Avalonia

> Historical source review. The later Windows execution and UI parity pass supersedes its no-build status; see [current QA results](qa-results.md).

Scope: source-only parity pass for the in-app assistant and agent-control surfaces. macOS reference files inspected read-only include `AssistantOverlay.swift`, `AssistantComposer.swift`, `AssistantTextFormatting.swift`, `AssistantThinkingBubble.swift`, `AppStateAssistantActions.swift`, `AssistantAppControlActions.swift`, `AppStateTelegramBridge.swift`, `TelegramRelayService.swift`, `CodexModelPicker.swift`, `SourceImportChatCommand.swift`, and `WebsiteImportRouting.swift`. Windows changes in this pass are limited to assistant-owned source, `Models/AppModels.cs` for message attachment schema, and this QA note. No build, restore, package install, app launch, backend execution, Telegram network test, Windows runtime test, or Parallels test was performed.

## Parity matrix

| macOS assistant capability | Windows source status | Evidence / implementation |
|---|---:|---|
| Floating assistant panel | Done | `AssistantHost` exposes `Open()`/`Toggle()`, uses an Avalonia card panel, persists bounds, drags only from the title/header handle, resizes from the bottom-right grip, clamps on host resize, and leaves the overlay canvas hit-test transparent outside the panel. |
| Launcher/shell integration | Done | Public `Open()`, `Toggle()`, and `InitializeAsync()` remain stable. External `AssistantActionHandler` supports `open`, `toggle`, `close`, `live`, `history`, `codex`, `telegram`, `models`, `status`, `login`, `logout`, `new-chat`, `telegram-test`, `telegram-restart`, and `telegram-reset`. |
| Panel modes: Live / History / Codex / Telegram | Done | Header mode buttons switch a real body view between live chat, assistant history rows, Codex account/model controls, and Telegram relay/history detail. |
| New chat | Done | Saves the current conversation, clears the draft and attachments, resets active conversation id, switches back to Live, and persists state. |
| History list/open | Done | History mode lists saved conversations by updated time; rows open the selected conversation into Live. The older numeric chooser remains available through the “Επιλογή” button. |
| History delete / clear | Done | History mode provides per-conversation delete and full clear with confirmation, updates active state safely, and persists via `AssistantHistoryStore`. |
| Composer send shortcuts | Done | Enter and Ctrl+Enter send; Shift+Enter inserts a newline. |
| Send/cancel lifecycle | Done | `_sendCts` is assigned before the first await to block double-send races; cancellation adds a user-visible assistant message and clears the thinking state. Conversation/history switches are guarded while a response is active. |
| Thinking/progress state | Done | Live mode renders a “Σκέφτομαι…” thinking bubble while a request is active; `Engine.Progress` updates are mirrored into status text and unsubscribed in `finally`. |
| Attachment-only send | Done | Empty prompt plus attachments sends the default “Ανάλυσε τα συνημμένα αρχεία.” prompt. |
| Attach files via picker | Done | Supports the macOS attachment set: pdf/doc/docx/rtf/odt, ppt/pptx, xlsx/xls/csv/tsv, png/jpg/jpeg/webp/gif/heic/heif/tif/tiff, txt/text/md/htm/html/json/xml. |
| Drag/drop attachments | Done | Assistant panel accepts dropped local files and adds them to draft attachments. |
| Draft attachment strip | Done | Draft chips support remove and copy-path actions. |
| Sent-message attachment schema | Done | `AssistantMessage.Attachments` persists message-level attachment paths. `AssistantHistoryStore` serializes snake_case `attachments` and reads snake/Pascal/camel compatible message properties. |
| Sent-message attachment preview/thumbnails | Done source-side | Bubbles render stored attachments as chips. Image attachments try to render a small Avalonia bitmap preview; non-images render document chips. Each sent chip has “Άνοιγμα” to preview the original through the OS; HEIC/HEIF/TIFF fall back to icon/open if Avalonia cannot decode them directly. |
| Bubble copy | Done | Each bubble has “Αντιγραφή”. |
| Per-bubble reading size | Done | A-/A+ adjust `FontScale` per message and persist through the history store. |
| Bubble contrast | Done | User bubble text remains dark on the orange bubble for readable contrast. |
| Assistant reply formatting/copy | Done | Assistant bubbles and copy action use a C# implementation matching macOS `AssistantTextFormatting.naturalReply`: newline normalization, code-fence/backtick/asterisk removal, heading/list marker cleanup, dash-to-comma cleanup, and blank-line collapse. Raw stored content and user bubbles remain unchanged. |
| Draft restore | Done | Draft text, draft attachments, active conversation, conversations, panel bounds, and per-bubble font sizes restore from disk. |
| Dictation | Done with Windows-specific behavior | Uses Greek SAPI recognizer if installed. If not available, the explicit user button invokes native Windows Voice Typing through correctly sized `SendInput` for Win+H and reports any failure as status. |
| Codex status/login/logout | Done | Header and Codex mode call the existing `CodexAsync("status"/"login"/"logout")` contract and render human status text. |
| Dynamic Codex models | Done | `models` response populates model, reasoning effort, and service tier from backend data only; no invented model names remain. Blank/default remains valid. |
| Stale model/service-tier warnings | Done | Codex mode warns when a persisted model, effort, or tier is not in the latest loaded backend model catalog. |
| Free-first Codex auth | Done by contract | The assistant uses the existing Codex CLI/account bridge through `AppServices.Engine`; no OpenAI API key or paid direct API dependency was introduced. |
| Chat payload history | Done | `BuildChatPayload` excludes the current prompt duplicate, sends recent conversation history, attachments, model, reasoning effort, and service tier. |
| Chat attachments payload | Done | Local existing attachment paths are sent in `attachments` to `CodexAsync("chat")`; visible user messages keep attachment names and message-level attachment records. |
| Agent/data-writing requests | Done through active Codex agent loop | Natural-language data, timetable, duties, validation, and emergency requests are not guessed by UI shortcuts. They fall through to the existing validated Codex/backend agent path, matching the active macOS `handleAssistantAppControlPrompt` comment that timetable/data requests go through the agent execution loop. |
| Source import initial routing | Done | Image attachments, including HEIC/HEIF/TIFF, and URL prompts write `source_import_images`, `source_import_urls`, `source_import_prompt`, and `source_import_stale`, then open parent-owned `SourceImportDialog`. URLs are stored in the same string form the dialog reads. |
| Source import prompt commands | Done | Exact macOS commands only control import: “καταχώρισε/αποθήκευσε τα έτοιμα”, “ακύρωση εισαγωγής”, “αργότερα/παράλειψε αυτό”, and “επανέλεγχος”. Active preview clarification text that is not a competing app-control prompt routes to `photo-refine`. Leftover image drafts alone no longer hijack unrelated prompts such as saving the schedule. |
| Website import routing | Done | URL prompts route into the same session keys and dialog flow; runtime `website-preview` remains parent/runtime-owned, while assistant session handoff is implemented. |
| Telegram relay start/stop/reset/test | Done | Telegram mode and external actions can start/stop, reset offset, restart, and test `getMe`/`getChat` connectivity without sending a message. Bot token prompt is masked and stored through `SecureStorage`. |
| Telegram allowlisted chat | Done | `TelegramBridge` ignores non-allowlisted chat ids and never processes arbitrary senders. |
| Telegram media handling | Done | Photo/document updates download into bounded temp locations, captions become prompt text, supported document MIME types include the macOS attachment set, unsupported message kinds receive a safe reply, and temp files are cleaned. |
| Telegram callback handling | Done | Callback query ids are answered before processing; cancellation flows through the polling request. |
| Telegram long replies | Done | Replies chunk at a safe Telegram text limit rather than truncating. |
| Telegram export/sendDocument intents | Done | Telegram prompts can export PDF, ICS, FET, and Excel documents and send them back with `sendDocument`; ICS export includes expected schedule/teaching requirement guards. |
| Telegram conversation persistence | Done | Per-chat conversations persist to `telegram_conversations.json`, are used as future context, and are visible in Telegram mode. |
| Telegram conversation detail/open/delete/clear | Done | Telegram mode shows conversation cards, recent detail, attachment chips/previews, per-conversation delete, clear-all, and “Άνοιγμα στο Live”. Opening a Telegram conversation saves the current assistant conversation first and is blocked while a response is active. |
| Telegram offset/lifecycle safety | Done | Start captures CTS, resets webhook preparation on token changes, advances and saves offsets safely, replies to allowed-chat update errors, and avoids token leakage in errors. |
| Panel prompt shortcuts | Done | Natural-language assistant panel commands match the active macOS panel control path: new chat, history, Codex/OpenAI tab, live tab, open/show, and close/hide. They are handled before `_sendCts` is created so the assistant does not block its own UI command, while real conversation switches remain guarded during active responses. |
| Navigation prompt shortcuts | Done | Assistant app-control prompts call `RequestNavigationAsync` for the shell keys: `settings`, `archives`, `emergency`, `duties`, `validation`, `constraints`, `curriculum`, `teachers`, `subjects`, `sections`, `live`, and `schedule`, with macOS aliases such as rooms/αιθουσ → sections, availability/διαθεσιμότητα → constraints, and ζωντανά → live. |
| Theme/navigation rail shortcuts | Done | Router writes the actual Windows preference keys: `theme` and `navigation_visible`, matching the active macOS theme and navigation-rail control path. |
| Schedule editor shortcut | Done | “editor/επεξεργαστής προγράμματος” opens `ScheduleEditorDialog` with the current `Store.LoadAsync()` school snapshot and refreshes after close. This runs before generic page navigation so “άνοιξε τον επεξεργαστή προγράμματος” does not get swallowed as a schedule-page navigation prompt. |
| Schedule/timetable natural-language actions | Done via agent loop | Schedule creation, clearing, candidate generation, candidate accept/reject, and timetable edits are intentionally not deterministic UI shortcuts. Those prompts fall through to the existing Codex agent/backend validation flow; explicit page UI buttons still own candidate apply/reject actions. |
| Emergency natural-language actions | Done via agent loop/page UI | Emergency generation/refine/accept/reject is not guessed by the assistant router. Natural-language emergency prompts fall through to the validated agent/backend flow, while the Emergency page remains the owner of candidate buttons and saved-plan editing. |
| Validation and diagnostics | Done | Validation/data-quality prompts fall through to the Codex agent loop. Explicit diagnostics bundle prompts export `DiagnosticsBundle.ExportAsync` through a save picker. |
| Duties natural-language actions | Done via agent loop/page UI | Duty generation, clearing, and summaries are no longer deterministic assistant-router shortcuts; natural-language requests fall through to the validated agent/backend flow and page UI actions remain page-owned. |
| Export/import actions | Done | HTML, PDF, FET, Excel, diagnostics bundle, and ICS export/import prompts route through existing dialogs and engine contracts. ICS prompts open `ScheduleExportDialog` with initial ICS selection so date range, target, duty inclusion, `expected_schedule`, and `expected_teaching_requirements` are handled by the shared export UI instead of raw id prompts. |
| Secure storage and secrets | Done | Telegram token is never shown in status text, token prompt uses `secret: true`, and Telegram API errors are scrubbed before display. |
| Source-only safety | Done | No macOS files were edited and no build/restore/runtime command was run. |

## Source-only checks performed

Final integration also reuses the app-control intent gate before panel shortcuts, so an ordinary question mentioning Codex does not switch tabs. Diagnostics require an explicit export request. Calendar prompts preselect a matched teacher, and navigation retains the macOS move/page/tab aliases.

- Re-inspected macOS assistant, app-control, Telegram, Codex model picker, and source import entry points read-only.
- Re-inspected Windows shared contracts needed by assistant: `AppServices`, `NavigationPage`, `DiagnosticsBundle`, `SourceImportDialog`, `ScheduleEditorDialog`, `ScheduleExportDialog`, `EmergencyPage`, and the Python control command routing for source import, export/import, and agent-backed timetable/data actions.
- Updated only assistant-owned Windows files, the authorized app model attachment schema, and this QA document.
- Ran lightweight source checks only: line-count check for owned files, lexical delimiter/string scan for assistant C# files, and targeted grep for stale preference keys and old parity gaps.
- Did not run `dotnet build`, package restore, app launch, backend Python commands, Telegram network polling, or Windows/Parallels tests.

## Runtime validation still required tomorrow

These are not remaining source conversion items; they are runtime checks blocked by the user's instruction not to build/test Windows today:

1. Compile the Avalonia project and fix any compiler issues found by the real C# compiler.
2. Launch on Windows/Parallels and verify panel hit testing, drag/resize, focus, scrolling, and bitmap attachment previews.
3. Run a real Codex CLI status/login/models/chat pass with the user's Codex account.
4. Exercise source import preview/refine/recheck/apply/cancel/defer/resume against real photos and URLs.
5. Exercise Telegram relay against the allowlisted chat, including photo/document/callback/export flows.
6. Verify agent-backed data-writing requests with real data backups: schedule changes, emergency changes, duties changes, source import apply, and import/export commands.

## Codex agent resources verification

Source-only verification confirms the Windows runtime keeps the active agent-resource loading path expected by the macOS assistant:

- `runtime/src/services/timetable_agent_instructions.py` resolves the runtime root, reads `runtime/agent.md`, then reads every `runtime/agent_skills/*.md` file in sorted order and bundles them into the native Codex instruction block, capped by the prompt-budget guard.
- `runtime/scripts/timetable_codex_cli.py` imports `build_native_codex_instruction_block()` and includes that block in the `base_instructions` passed to the Codex agent path.
- `runtime/src/services/timetable_agent_loop.py` also adds the skill catalog and selected skill instructions with `skill_catalog()` and `skill_instructions(selected_skills(...))` for each looped request.
- Attachment and URL context are routed into the Codex request path by `timetable_codex_cli.py`, while `codex_agent_wrapper.py` sends the assembled instructions, conversation, and attachments to the Codex Responses endpoint with `store: false`.

No missing active Codex-mode external resource was found from source inspection. The parent inventory separately records the full source file count and hash comparison; this assistant parity note records the request-path verification only.
