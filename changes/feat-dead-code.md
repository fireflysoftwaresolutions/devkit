### Added

- `dev dead` finds code that nothing uses, imports a file never uses, and code that can never run, in Python, JavaScript,
  TypeScript, Java, Kotlin, PHP, Go, and C#. Each finding says why, how sure devkit is, and what to check before you
  delete it; only what is proven is sure, and devkit deletes nothing. `--all` reads the whole repository and `--duplicates` adds copied blocks.
- `dev dead --accept "<id>: <why>"` keeps a finding with a reason in `.devkit/dead-code.json`, which the team commits and
  shares; the reason ends when that code changes. `--baseline --why "…"` does it once for an old project, so that only new
  dead code fails. The same file says which paths are left out, and a broken or unknown setting is an error with its line.
- The answer of `dev dead` is the same on every machine, to the byte of `--json`: it depends on no installed tool, git
  setting, locale, or Python version.
- The end of a turn and a crew member's report go back once when their change adds code that surely nothing uses; when the
  time runs out, they say that it was not checked. The Code reviewer runs `dev dead`, `dev ci --run` names what the change
  adds, and `dev flow map` counts what looks dead in each module.

### Fixed

- `dev progress start` and `dev progress add` print the steps that are ready to launch in parallel, each with its member and
  command. The list was written for 26.11.28 and no command printed it.

### Removed

- Functions, constants, and imports inside devkit that nothing used.
