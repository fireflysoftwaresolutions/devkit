### Fixed

- `dev doctor`, `dev desktop status` and `dev install` read the Claude Desktop extension's version again.
  Claude Desktop 18.57950.2 and later no longer write it in `extensions-installations.json`, so devkit
  showed `devkit extension None`. devkit now reads the version Desktop unpacked, and the extension is
  current when its hash matches this devkit version's own bundle; an install of the same version from
  another build says which bundle it differs from. Older Desktop builds still work.
