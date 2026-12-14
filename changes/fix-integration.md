### Fixed

- `dev install --only tools`, and every `dev install` and `dev update`, download the Chromium that the installed
  `@playwright/cli` starts when its folder (`~/Library/Caches/ms-playwright/chromium-<revision>`) is missing, so
  `dev visual` captures work after a pin moves to a new Playwright. Before, npm installed the CLI without a browser,
  and captures failed until someone ran `playwright-cli install-browser chromium`. With `packages.auto` off, or when
  the download fails, the step prints that command.
- `dev docs check` reads Vale's report with devkit's depth-limited JSON reader, as it reads every other program's
  output.
- `dev install` and `dev update` move an npm package devkit pins (`@playwright/cli`, `axe-core`) that is installed at
  another version to its pin, before they look for its Chromium, and the summary at the end names each move
  (`Moved to devkit's pins: @playwright/cli 0.1.24 → 0.1.25`). Before, a Mac kept the old version until someone ran
  the npm command `dev doctor` printed, so a new pin never reached it. A package devkit does not pin keeps the version
  it has. With `packages.auto` off, or when a move fails, the step prints the command, and a failed move that left
  no package behind says that the package is missing now.
