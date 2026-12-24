# Verification boundaries and platform differences

- The Windows x64 build runs on Windows 11 ARM64 under Parallels. The backend suite has 1002 passing tests and 2 skips; UI checks cover the flows listed in `../06-qa/qa-results.md`, not every possible data combination.
- Appearance follows the same navigation, content structure, palette and translucent design, with Windows fonts and window controls. The running macOS and Windows screens were visually compared and corresponding controls corrected. Exact pixel/material rendering at every scale is not claimed.
- School types: Gymnasio and daytime General Lyceum (GEL, 2026-2027 curriculum). GEL support was verified with a synthetic school, not yet with a real Lyceum. Evening GEL and EPAL use different curricula and are not supported. The app checks assignments against the recorded specialty; the school confirms qualifications and service priority. See [the GEL guide](../05-user-guides/gel.md).
- The package configuration is Windows x64. ARM Windows requires x64 emulation; this is not an ARM-native release.
- Windows transparency, high contrast and speech behavior depend on OS configuration. Dictation needs a supported recognizer or Windows voice typing.
- AI, photo/website analysis and Telegram need their respective existing account/network access. The app does not create an Auth0 integration or require an OpenAI API key.
- A clean Windows package starts with a blank school. This machine’s default Windows profile was populated with the actual macOS school and verified in the final QA pass. macOS Keychain credentials do not move automatically. Telegram credentials use Windows DPAPI.
- Legacy Word documents use the local binary reader; unsupported variants may use installed Microsoft Word automation or produce a clear import error. Encrypted files require an unencrypted export.
- Code signing, MSIX/MSI packaging and an automatic update service are not configured. Local installation and a self-contained ZIP are provided.


## 2026-10-13 — Emergency teacher-gap quality

Teacher-gap improvement preserves the achieved higher-priority exception, pupil-gap and pupil-departure objectives. With a finite shared budget, a verified feasible timetable is not necessarily the global minimum for teacher gaps; inspect the separate proof flags and lower bounds. Teachers can have unavoidable idle periods under protected pupil-group rules. In the audited remaining four-gap example, a maximum of three required at least one additional pupil-gap period, so the application retained the four-gap teacher day and reduced the other teachers' total gaps instead. No new availability exception is implied by optimization.

Pupil supervision messages describe staffing needs and do not assign a supervisor. The emergency solver now supports conservative possible group paths from declared counts; a pupil name roster is not required. Exact optional membership can tighten the bounds. Declared group/parallel/rotation rules and the seven-period cap cannot be waived; other exceptions still require explicit request-bound confirmation.
