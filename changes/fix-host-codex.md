### Changed

- A remote catalog plugin that Codex updated itself, such as impeccable 4.3.1 → 4.13.8, is a warning to review in
  `vendor plugins match the lock` ("kept current by Codex; review before accepting"), no longer a failure, and
  `dev ext update <name> --apply` can now accept it. `dev ext outdated` reports Codex's own version for these
  plugins.
- The plugins Codex installs by default for the ChatGPT account (`plugin-management`, `work-pets`, `visualize`) are
  listed as the account's, no longer as installed outside devkit, when Codex's own answer names them at the version
  in its cache.

### Fixed

- `dev doctor` no longer reports every Codex plugin as missing (`0/11 enabled`) when `codex plugin list` is slow:
  it reads `codex plugin list --json` once per binary, devkit's own plugin from its marketplace alone (no wait on
  OpenAI's catalog), and says "could not read" or "remote catalog unreachable" as a warning instead. A cold doctor
  run waits for the catalog once, not twice.
- `dev doctor` and `dev install` tell plugins OpenAI withdrew from its catalog (such as `finances` and `sites`) from
  missing ones: the doctor row says `dev ext remove`, and the install no longer tries to add them.
- `dev doctor` no longer rewrites Codex's live copy of devkit's marketplace to check it: it builds the copy in
  devkit's temporary folder.
- `dev doctor` checks the devkit plugin folder Claude Code really reads (`Read from:`), not an unused cache copy.
- `dev ext outdated` reads the version of the plugins that live inside `claude-plugins-official` (frontend-design,
  commit-commands, claude-md-management, claude-security) from their own `plugin.json`.
- `dev doctor` and `dev install` show the Claude Desktop extension with the text Desktop's status gives, so a
  different build of the same version reads as a different build, no longer as `26.12.0 (this checkout is 26.12.0)`.
