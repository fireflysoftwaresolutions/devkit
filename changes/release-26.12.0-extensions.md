### Changed

- The Chrome DevTools MCP server moves to 1.14.0: service worker requests
  and console messages, computed styles in `get_css_styles`, transparent
  screenshots, and network mocks. devkit still starts it with usage
  statistics and CrUX lookups off.
- The impeccable skill for Claude Code moves to 4.11.1 (tag
  `skill-v4.11.1`), with design engine 0.1.31.
- The modern-web-guidance skill moves to 1.0.2, and its searches run the
  npm package 1.0.2 that matches its guides.
- The domain-modeling, codebase-design, improve-codebase-architecture, and
  grill-with-docs skills move to a newer mattpocock/skills commit that
  makes the ADR and glossary formats clearer.
- The Android skills move to tag v1.0.26: a photo picker guide and updated
  Compose stability advice.
- The OpenTelemetry skills move to dash0hq/agent-skills tag v1.5.0, which
  adds AWS Lambda and Rust instrumentation and Collector guidance for Lambda.
- Agent sessions and the devkit shell turn off more usage data, so these
  tools send nothing from your machine unasked: `DISABLE_TELEMETRY=1` stops
  modern-web-guidance's usage events and Claude Code's own telemetry, and
  devkit also turns off impeccable's sign-in offer and the Chrome DevTools
  MCP server's update check and usage statistics. With `DISABLE_TELEMETRY`
  set, Claude Code passes no claude.ai sign-in to plugins, so
  security-guidance's model reviews, which devkit already turns off, cannot
  run on that sign-in.

### Security

- The Angular CLI MCP server moves to 22.3.1, which checks path options
  against the MCP roots before it runs a command for the agent.
