### Added

- `dev doctor` has a **gh and Homebrew telemetry** row. It reads the telemetry setting gh saves and Homebrew's
  analytics setting, which apps and terminals outside devkit's environment use, and warns while one is on, with
  `gh config set telemetry disabled` or `brew analytics off` as the fix.
- `codex.session_days` lets the unattended cleanup remove Codex chats untouched for that many days
  (`dev config set codex.session_days 30`). It is off unless you set it: Codex keeps every chat, with the code and
  output it saw, while Claude Code keeps 14 days.
- Configuration has a **Data that leaves your Mac** section: what devkit turns off on each surface, what stays on by
  design (the model providers, OSV lookups, GitHub API calls), and how to turn an opt-out back on.

### Changed

- The `doc-coauthoring` skill's entry says that its upstream states no license, instead of pointing at the
  repository.

### Fixed

- An MCP server's `env` reaches Claude Code and Codex: `dev install` and `dev ext add` pass it as `-e` and `--env`.
  Before, both dropped it.

### Security

- The GitHub CLI, Homebrew, the Azure CLI, the Google Cloud CLI, and tools that follow `DO_NOT_TRACK` no longer send
  usage data from Claude Code sessions, the commands Codex runs, or your shell. Codex's commands also get the
  scanner opt-outs Claude Code already had (Trivy, Semgrep, Syft, Grype). Run `dev install` and open a new terminal
  to get them. Claude Code's own telemetry stays as Claude Code sets it.
- The Chrome DevTools MCP server no longer sends usage statistics or checks for updates, and the Angular CLI MCP
  server sends no analytics, in either agent. Servers devkit registered before still count as devkit's, so
  `dev install` updates them.
- `install.sh` runs every Homebrew command, Homebrew's own installer included, with analytics off, and turns
  Homebrew's analytics setting off once Homebrew is in place.
