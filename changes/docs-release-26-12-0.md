### Added

- Agent setup explains the hook time budget: what a hook runs first, what it leaves to the next hook, and how a
  dropped crew binding is made later. Troubleshooting explains the `hooks.log` lines it writes and lists the
  folders for hook times, dropped bindings, and the git answers `dev ls` keeps.

### Changed

- The Agents guide is now Agent setup, `docs/agent-setup.md`. A Mac's disk ignores letter case, so `docs/agents.md`
  also opened as `docs/AGENTS.md`, and Claude Code loads a folder's `AGENTS.md` when it reads a file there: a
  session that read devkit's docs could take the page as instructions. Links to the old page need the new name.
- Concepts and The crew explain that a devkit hook acts for its session only when it runs below its agent, and that
  devkit identifies an agent by its real executable and a process by the kernel's record of when it started. When an
  update deletes the program file of an agent that still runs, that session's hooks act as no session until you
  restart it, and Troubleshooting now has a section for it: progress and gates stop after a Claude Code, Claude
  Desktop, or Codex update.
- The audit trail guide lists `caller.hook-refused` with each reason a hook acts as no session, and the
  `caller.refused`, `caller.unverified`, and `calls.unclosed` records it left out.
- Agent setup says that each hook's time budget comes from its own agent's limit (Codex's SessionEnd hook has 3
  seconds) and what keeps a large crew run quick to read. The crew and Troubleshooting describe the settled messages
  in `~/.local/state/devkit/messaging-v2/settled/`, the call pins in the account's own temporary folder, and the
  `.unreadable` files a dropped binding's folder can keep.

### Fixed

- The security policy no longer lists a program started from a link to a real agent as a way past the hook checks: a
  link runs the program it points to. It now names what devkit takes for an agent: a program named `claude`, `codex`,
  `gemini`, or `opencode`, any program under a `/claude/versions/` path, and node running an agent's package.
- The `dev ext ls` example in Commands shows the pinned `chrome-devtools-mcp` 1.16.0.

### Security

- The first push of a new handoff repository, which `dev install` makes, refuses a commit that publishes a team
  policy file no Mac could load, as every `dev sync` push does. It names the file and the reason, and `dev sync`
  pushes once the file is fixed.
