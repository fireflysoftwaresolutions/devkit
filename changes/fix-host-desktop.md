### Added

- `dev desktop status --json` adds `installed_hash`, `build_matches` and `version_text`: the installed extension's
  SHA-256, whether it is this version's bundle, and the text `dev doctor` and `dev install` show for it.

### Changed

- `dev plugin validate` and the doctor's "Claude Code validator" row run `claude plugin validate --strict --json`:
  a warning that Claude Code tolerates at load time (an unknown field, missing metadata) now fails the check, and
  the row names the first three findings. A Claude Code without `--strict` still validates, and the row says that
  warnings were not checked.

### Fixed

- `dev desktop status` reads the devkit extension that Claude Desktop 19 installs, whose record keeps no version: it
  takes the version from the unpacked `manifest.json` and compares the installed build with this version's bundle,
  so a reinstall under Desktop 19 no longer reads as not current. An install of the same version from another build
  names that build's bundle (`26.12.0, a different build than …`) instead of saying the checkout is that same version.
- A turn that ends with no text is no longer scored by the text it said before a tool call. Since Claude Code
  2.1.339 an empty final message means the turn had no text, and Codex sends null for it, so the status block,
  role, language, Progress and auto-mode You rules, a crew member's report check and the development-turn test
  read the transcript only when the host leaves the field out. A development turn that ends with no text is
  recorded as a status block miss and reminded at the next prompt, never sent back; a crew member that ends with no
  text still has no report.
- `dev --help` lists `dev bug`, `dev visual` and `dev mcp`, the session coordination verbs and `dev progress note`,
  and no longer shows `ci init` as a command of its own. A test compares the overview with the parser, so a new
  command cannot ship without its line.
