# Windows setup

These steps were exercised in the authorized Windows 11/Parallels build session. Current results and remaining checks are in `../06-qa/qa-results.md`.

1. Use Windows 10/11 with x64 support. On Windows ARM, x64 emulation is required for this package.
2. Install .NET 10 SDK and official Python 3.12 x64 with the `py` launcher and pip.
3. Open PowerShell at `native-windows`. Run `scripts\Build-Windows.ps1`. It downloads and verifies embedded CPython 3.12.10, installs hash-locked Windows wheels, restores NuGet packages and publishes a self-contained x64 directory.
4. Run `scripts\Verify-Windows.ps1`; it checks runtime imports and initializes a temporary empty school, without using live school data.
5. Start `dist\SchoolScheduleAI-win-x64\SchoolScheduleAI.exe` and follow the manual QA plan.
6. Optionally run `scripts\Install-Local.ps1` to install for the current user and create a Start Menu shortcut. Close the app before updating.

The packaged app does not require a global Python or .NET installation. Codex must be available to the user's Windows environment for assistant features; use the assistant's login/status controls. The ordinary scheduler and exports do not require Codex. Greek speech recognition is used when installed; otherwise Windows voice typing via Win+H is available according to installed Windows language support.

School data and preferences are under `%LOCALAPPDATA%\SchoolScheduleAI`; application files installed by the optional script are under `%LOCALAPPDATA%\Programs\SchoolScheduleAI`. Import an existing school JSON from Settings; local revision metadata and Telegram secrets are handled separately.
