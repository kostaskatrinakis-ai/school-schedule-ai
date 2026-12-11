# Design tokens

The application uses Segoe UI Variable / Segoe UI at 14 px, 25 px semibold page headings and 17–18 px card headings. `Styles/Glass.axaml` contains light/dark dictionaries for panels, borders and primary/secondary text. Main navigation accent is blue `#367DF2`; assistant accent is orange `#F2941F` with dark `#182230` text.

The main window starts at 1320 × 860 with a minimum of 1040 × 700. Sidebar width starts at 270 and is adjustable. Buttons have a 34 px minimum height and 12 px radius; fields have 10 px radius; cards have 18 px radius and 18 px padding. Timetables scroll when available space is insufficient.

The subject palette is copied from the macOS catalog and deterministic FNV-64 / SplitMix color derivation. Foreground colors are selected for readable contrast. The assistant supports independent text size per message and persists its panel bounds.

Light, dark and system modes are user preferences. Background transparency uses Windows AcrylicBlur / Blur hints and an acrylic material. The app's Reduce Transparency setting and detected Windows accessibility/transparency settings select an opaque background. Windows material rendering and display scaling must be visually checked before release.
