### Added

- Agent setup explains the hook time budget: what a hook runs first, what it leaves to the next hook, and how a
  dropped crew binding is made later. Troubleshooting explains the `hooks.log` lines it writes and lists the
  folders for hook times, dropped bindings, and the git answers `dev ls` keeps.

### Changed

- The Agents guide is now Agent setup, `docs/agent-setup.md`. A Mac's disk ignores letter case, so `docs/agents.md`
  also opened as `docs/AGENTS.md`, and Claude Code loads a folder's `AGENTS.md` when it reads a file there: a
  session that read devkit's docs could take the page as instructions. Links to the old page need the new name.

### Security

- The first push of a new handoff repository, which `dev install` makes, refuses a commit that publishes a team
  policy file no Mac could load, as every `dev sync` push does. It names the file and the reason, and `dev sync`
  pushes once the file is fixed.
