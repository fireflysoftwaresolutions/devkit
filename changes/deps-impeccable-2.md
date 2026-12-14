### Security

- `dev impeccable` runs only the engine verbs the impeccable skill runs, plus `logout`, and refuses `--trust-hooks` on
  any verb. The engine's other verbs, among them `hook-admin`, `skills`, `link`, `designer`, and
  `agent-lines-refresh`, could wire hooks into your agents' settings, link skills, or connect a service outside
  devkit.
- Only an explicit `0` or `false` in `IMPECCABLE_HOOK_DISABLED` or `IMPECCABLE_NO_SWITCH_SYNC` turns hook wiring or
  switch sync back on for `dev impeccable`; an empty value keeps devkit's opt-out.

### Fixed

- `dev doctor`'s impeccable sign-in row reads the sign-in where engine 0.1.42 keeps it, one folder per account service
  under `~/.impeccable/account/`, and goes red for a sign-in made after an earlier sign-out.
