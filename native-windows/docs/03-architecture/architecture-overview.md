# Architecture

The Avalonia desktop shell runs on .NET 10 for Windows. It owns navigation, forms, dialogs, theme/accessibility preferences, file selection, draft state, assistant presentation and OS integrations. The independent Python runtime owns the original data models, validation, solver, archive formats and import/export commands. No macOS bundle or source path is needed at runtime.

`AppServices` composes `PythonEngine`, `SchoolStore`, `UserPreferences`, `SecureStorage` and `DialogService`. First launch copies packaged code and the embedded interpreter to `%LOCALAPPDATA%\SchoolScheduleAI\runtime`. Only code and dependency resources are refreshed during updates; school files and conversation data are created locally. No development school snapshot is seeded.

C# sends UTF-8 JSON over stdin to a child process and reads JSON stdout. Stderr is drained independently. Each invocation has cancellation, a time budget and process-tree termination. Solver progress uses a unique temporary JSON file. Embedded Python is launched with `-X utf8 -B`; its isolated path includes the runtime root and packaged site-packages.

`SchoolStore` captures the exact school JSON SHA-256 revision. Form commits use the Python `commit-school-data` boundary, validating the complete data model and rejecting a stale revision. The Python store uses Windows byte-range locks, atomic replacement, SQLite synchronization and recovery backups. Candidate and editor workflows preserve captured data and validate changes before saving.

Assistant calls use the ported Codex app-server bridge. There is no new API-key billing integration or new OAuth service. Telegram is opt-in, restricted to an explicitly configured chat, and stores its bot token with Windows DPAPI. Documents and images are read by the Python attachment pipeline; PDFs use pypdf and pypdfium2 rather than a macOS executable. Dictation uses Windows speech services.
