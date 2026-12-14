### Added

- `dev desktop status --json` adds `installed_hash`, `build_matches` and `version_text`: the installed extension's
  SHA-256, whether it is this version's bundle, and the text `dev doctor` and `dev install` show for it.

### Fixed

- `dev desktop status` reads the devkit extension that Claude Desktop 19 installs, whose record keeps no version: it
  takes the version from the unpacked `manifest.json` and compares the installed build with this version's bundle,
  so a reinstall under Desktop 19 no longer reads as "not current". An install of the same version from another
  build says so ("a different build than …") instead of "this checkout is" the same version.
- A turn that ends with no text is no longer scored by the text it said before a tool call. Since Claude Code
  2.1.339 an empty final message means the turn had no text, and Codex sends null for it, so the status block,
  role, language, Progress and auto-mode You rules, a crew member's report check and the development-turn test
  read the transcript only when the host leaves the field out.
