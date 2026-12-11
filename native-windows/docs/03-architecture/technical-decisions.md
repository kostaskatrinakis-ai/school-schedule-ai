# Technical decisions

- C# and Avalonia replace SwiftUI/AppKit presentation. Swift language availability on Windows does not provide Apple's SwiftUI/AppKit frameworks.
- Preserve the original Python domain engine instead of rewriting solver rules, file formats and validation semantics in C#. The Windows copy can change without modifying macOS.
- Target .NET 10 and Avalonia 11.3.13; pin CPython 3.12.10 x64. Windows wheels and release hashes are recorded in the dependency files. ARM-native packaging is outside this release configuration.
- Publish a self-contained directory, without trimming or single-file extraction. Ship the embedded Python beside the app and copy runtime code into a per-user writable directory.
- Recreate sidebar structure, Greek labels, timetable colors and translucent materials in Avalonia. Windows Acrylic/Blur and native window controls replace Apple-only materials and chrome. Windows visual parity requires the deferred visual QA pass.
- Preserve local Codex login and app-server communication. Do not introduce a separate Auth0 account, paid API or cloud storage into this port.
- Treat source validation as source validation. No build or execution result is claimed before the authorized Windows session.
