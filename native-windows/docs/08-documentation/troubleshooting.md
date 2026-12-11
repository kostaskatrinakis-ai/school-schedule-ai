# Troubleshooting

**Missing Python/runtime:** build with `Build-Windows.ps1` on Windows. A direct `dotnet build` without runtime preparation does not make a distributable application. Keep the runtime folder beside the executable.

**Runtime download or hash failure:** check network access and the exact pinned requirements. Do not bypass checksum validation. Delete only the named failed download and retry preparation.

**Cannot save because school data changed:** reload the current page and reapply the edit. The revision check protects concurrent changes made by another action or the assistant.

**School data cannot be opened:** use the startup recovery control to inspect a valid backup. Do not overwrite data with an empty file. User data is in `%LOCALAPPDATA%\SchoolScheduleAI\runtime`.

**No assistant connection:** inspect Codex status and use Login. Check that the Windows Codex executable is available and the account is signed in. The app does not use an OpenAI API key.

**Telegram not responding:** confirm the configured bot token and allowed chat ID, enable relay, check network access and the assistant status. Never share the token or include it in a report.

**Greek dictation unavailable:** install the appropriate Windows language/speech support or use Win+H in the focused composer. Availability follows the OS.

**Opaque background:** check Reduce Transparency, Windows transparency effects and high contrast. Opaque rendering is intentional in accessibility mode.

**Slow search:** use a suitable solver time budget and worker count. Cancel from the visible operation control; the previous saved schedule is retained unless a candidate is explicitly accepted.
