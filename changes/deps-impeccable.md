### Changed

- Claude Code gets the impeccable skill at upstream commit `f62fb698` with engine 0.1.42, whose SHA-256 devkit checks
  at install as before. Run `dev install --only skills` to get it.

### Security

- `dev impeccable` refuses `install`, `update`, `hooks`, `login`, `loop`, and the `switches` verbs for every caller:
  they install or update impeccable outside devkit's pinned copy, wire its hooks into your agents' settings, sign in
  to its account, or sync its switches. devkit installs and updates impeccable itself.
- The engine runs with its hook wiring and switch sync turned off, and with `DO_NOT_TRACK=1`; your own
  `IMPECCABLE_HOOK_DISABLED` and `IMPECCABLE_NO_SWITCH_SYNC` still win. Codex sessions now turn off impeccable's
  telemetry, update check, and switch sync, as Claude Code sessions do.
- `dev doctor` reports an Impeccable sign-in kept in `~/.impeccable/account/`, since a signed-in engine starts
  background workers that write your agents' settings and upload DESIGN.md. Run `dev impeccable logout` to sign out.
