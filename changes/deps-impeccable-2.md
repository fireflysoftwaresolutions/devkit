### Security

- `dev impeccable` runs only the impeccable skill's verbs, except the ones that wire hooks or connect a service, plus
  `logout`, and refuses `--trust-hooks` on any verb. The engine's other verbs, among them `hook-admin`, `skills`,
  `link`, and `agent-lines-refresh`, could wire hooks into your agents' settings, link skills, or sync with a service
  outside devkit. A refused `hooks` or `designer` says why.
- Only an explicit `0` or `false` that you set in your own terminal, in `IMPECCABLE_HOOK_DISABLED` or
  `IMPECCABLE_NO_SWITCH_SYNC`, turns hook wiring or switch sync back on for `dev impeccable`. In an agent's session,
  and for an empty value, devkit's opt-out stays.

### Fixed

- `dev doctor`'s impeccable sign-in row reads the sign-in where engine 0.1.42 keeps it, one folder per account service
  under `~/.impeccable/account/`, and goes red for a sign-in made after an earlier sign-out.
