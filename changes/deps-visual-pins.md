### Changed

- Visual captures run `@playwright/cli` 0.1.25 with Chromium 1255 (Chrome for Testing 159). Run
  `dev install --only tools`, then `playwright-cli install-browser chromium`, to get them; until then `dev doctor`
  reports the old version.

### Security

- The Playwright that `@playwright/cli` 0.1.25 brings no longer bundles versions of `hono` and `@hono/node-server`
  with published advisories, and its local trace server refuses WebSocket connections from other sites and pages
  that try to frame it.
- The `modern-web-guidance` skill no longer sends Google usage data: devkit adds `--telemetry=false` to every call
  of its pinned package, so the agent's searches and the guides it reads stay on the Mac. Run
  `dev install --only skills` to get the new copy. Skills and plugins describes how to turn it back on.
