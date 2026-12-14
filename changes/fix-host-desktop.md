### Added

- `dev desktop status --json` adds `installed_hash`, `build_matches` and `version_text`: the installed extension's
  SHA-256, whether it is this version's bundle, and the text `dev doctor` and `dev install` show for it.

### Fixed

- `dev desktop status` reads the devkit extension that Claude Desktop 19 installs, whose record keeps no version: it
  takes the version from the unpacked `manifest.json` and compares the installed build with this version's bundle,
  so a reinstall under Desktop 19 no longer reads as "not current". An install of the same version from another
  build says so ("a different build than …") instead of "this checkout is" the same version.
