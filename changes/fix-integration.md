### Fixed

- `dev install --only tools`, and every `dev install` and `dev update`, download the Chromium that the installed
  `@playwright/cli` starts when its folder (`~/Library/Caches/ms-playwright/chromium-<revision>`) is missing, so
  `dev visual` captures work after a pin moves to a new Playwright. Before, npm installed the CLI without a browser,
  and captures failed until someone ran `playwright-cli install-browser chromium`. With `packages.auto` off, or when
  the download fails, the step prints that command.
- `dev docs check` reads Vale's report with devkit's depth-limited JSON reader, as it reads every other program's
  output.
