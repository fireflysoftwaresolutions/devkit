### Fixed

- `dev doctor`, `dev desktop status` and `dev install` read the Claude Desktop extension's version again.
  Claude Desktop 18.57950.2 and later no longer write it in `extensions-installations.json`, so devkit
  showed `devkit extension None`. devkit now reads the version Desktop unpacked, and the extension is
  current when its hash matches this devkit version's own bundle; an install of the same version from
  another build says which bundle it differs from. Older Desktop builds still work.
- `dev doctor` and `dev install` read Codex's plugins from `codex plugin list --json`, asked once per
  Codex binary with a 60-second limit. A list devkit could not read is a warning that says so, never
  `0/4 enabled`, and a doctor run no longer waits twice for the same answer. When Codex cannot reach
  its remote plugin catalog, devkit reports the remote plugins as not checked instead of
  missing, and `dev install` does not try to add them. Codex builds without `--json` are read from their table.
- `dev doctor` no longer fails "installed extensions in the catalog" on the Codex plugins the
  ChatGPT account installs by default (`plugin-management`, `work-pets`, `visualize`). devkit records
  Codex's own answer and lists such a plugin as installed by default for the ChatGPT account when
  Codex installed it by default at the version in its cache; any other plugin there stays outside
  devkit.
- A Codex plugin from the remote catalog that Codex updated itself, such as impeccable 4.3.1 to
  4.13.8, no longer fails "vendor plugins match the lock": `dev doctor` shows the change as kept
  current by Codex, and `dev ext outdated` lists it as current. While Codex cannot reach its catalog,
  both say it was not checked.
