# Release procedure

1. Complete the authorized Windows build with `scripts\Build-Windows.ps1`. Do not publish directly into an existing mixed output directory; the script creates a clean staged output and replaces the previous package only after publish succeeds.
2. Run `scripts\Verify-Windows.ps1` and the full manual QA plan. Record actual failures and results; source-only results are not a release gate pass.
3. Confirm no school data, SQLite files, assistant/Telegram history, `.env`, archives or credentials are inside the package. The public ZIP must contain `LICENSE` and `THIRD-PARTY-NOTICES.md` at its root and no `.pdb` files, which record local build paths.
4. Inspect the generated PDF, Excel, HTML, ICS, aSc and FET exports with representative Greek school data and co-teaching/teaching groups.
5. Verify clean install, update, cancellation and crash recovery in an ordinary Windows account.
6. Review the ZIP and `.sha256` generated under `dist`. Code signing and a signing certificate are not configured. Distribution is a separate user-authorized action; published versions are on the repository's GitHub Releases page.

The package includes the .NET runtime and embedded Python. Codex remains an optional external prerequisite for AI features. Preserve `%LOCALAPPDATA%\SchoolScheduleAI` when installing updates. Keep a user-exported school JSON before the first production migration.
