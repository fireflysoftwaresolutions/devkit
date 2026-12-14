### Changed

- `dev install` writes `gpt-6.3-astra` for Codex's `review_model` and the `deep` and `review` profiles. An account
  that does not list it gets the first model of `model_fallbacks` in `config/codex/config.json` that it lists
  (`gpt-6.2-astra`, `gpt-6-astra`, `gpt-6.2-sol`, then `gpt-6-luna`), never a hidden one, and the install says what
  it wrote instead. When Codex's model list cannot be read, it writes the preferred models and says they were not
  checked.
- `dev doctor` compares Codex's `review_model` and profile models with what `dev install` writes on this account, in
  the new rows `review model available` and `profile models available`, and warns, without failing, when the
  `model` you chose is not on your account.
- A remote catalog plugin that Codex updated itself, such as impeccable 4.3.1 → 4.13.8, is a warning to review in
  `vendor plugins match the lock` ("kept current by Codex; review before accepting"), no longer a failure, and
  `dev ext update <name> --apply` can now accept it. `dev ext outdated` reports Codex's own version for these
  plugins. On Codex older than 0.174, which installs them without a signature check, the warning says so and names
  `brew upgrade --cask codex`.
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
- `dev ext outdated` exits with `1` only when an upstream could not be reached, a pin is off its default branch, or
  a plugin was withdrawn from its catalog. Entries with nothing to compare by design, such as a marketplace entry
  without a version, are listed as not comparable and no longer make every run fail.
- `dev doctor` and `dev install` show the Claude Desktop extension with the text Desktop's status gives, so a
  different build of the same version reads as a different build, no longer as `26.12.0 (this checkout is 26.12.0)`.
