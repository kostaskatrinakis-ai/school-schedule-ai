# Developer guide

Work only inside `native-windows` for this port. The Python copy is independent; never redirect runtime paths to the macOS bundle. Keep views and services separated by responsibility. Preserve the JSON contracts in `runtime/scripts` and their actual command handlers.

`PythonEngine` owns process startup, UTF-8 transport, timeouts and cancellation. `SchoolStore` owns full-school revision-checked commits. Use typed controls for ordinary user flows. Candidate edits must send the captured source and schedule; never apply positions from a visible candidate to a different saved schedule.

For source-only inspection, run `python3 scripts/static_audit.py`. If tree-sitter and tree-sitter-c-sharp are available, C# syntax is also parsed; otherwise the report explicitly says it was skipped. This does not compile or import application code. `--save` records the report. The macOS hash baseline is an integrity input and must not be regenerated to conceal changes.

Windows builds use `scripts\Build-Windows.ps1`; tests use `Verify-Windows.ps1` and the QA checklist. Use disposable school data. Do not commit or distribute generated user state, caches, tokens or local conversations.
