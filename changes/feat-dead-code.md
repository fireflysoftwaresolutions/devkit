### Added

- `dev dead` finds code that nothing uses, imports a file never uses, and code that can never run, in Python, JavaScript,
  TypeScript, Java, Kotlin, PHP, Go, and C#. Each finding says why, how sure devkit is, and what to check before you
  delete it; devkit deletes nothing. `--all` reads the whole repository and `--duplicates` adds copied blocks.
- `dev dead --accept "<id>: <why>"` keeps a finding with a reason in `.devkit/dead-code.json`, which the team commits and
  shares; the reason ends when that code changes. `--baseline --why "…"` does it once for an old project, so that only new
  dead code fails.
- The end of a turn and a crew member's report go back once when their change adds code that surely nothing uses. The Code
  reviewer runs `dev dead`, and `dev flow map` counts what looks dead in each module.

### Removed

- Functions, constants, and imports inside devkit that nothing used.
