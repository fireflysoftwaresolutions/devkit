### Changed

- The Chrome DevTools MCP server moves to 1.16.0: element-scoped
  accessibility snapshots, the DevTools comments tools, transparent
  screenshots, and network mocks. devkit still starts it with usage
  statistics and CrUX lookups off.
- The impeccable skill for Claude Code moves to 4.13.8 (tag
  `skill-v4.13.8`), the version the Codex plugin runs, with design engine
  0.1.42.
- The modern-web-guidance skill moves to 1.0.4, and its searches run the
  npm package 1.0.4 that matches its guides.
- The domain-modeling, codebase-design, improve-codebase-architecture, and
  grill-with-docs skills move to a newer mattpocock/skills commit that
  makes the ADR and glossary formats clearer.
- The Android skills move to tag v1.0.26: a photo picker guide and updated
  Compose stability advice.
- The OpenTelemetry skills move to dash0hq/agent-skills tag v1.5.0, which
  adds AWS Lambda and Rust instrumentation and Collector guidance for Lambda.

### Security

- The Angular CLI MCP server moves to 22.3.1, which checks path options
  against the MCP roots before it runs a command for the agent.
