### Changed

- In Claude Code and Codex, the Chrome DevTools MCP server runs `chrome-devtools-mcp` 1.16.0 and the Angular CLI MCP
  server runs `@angular/cli` 22.3.1. Chrome DevTools still starts with its usage statistics and CrUX lookups turned
  off.
- Third-party skills move to their newest reviewed upstream commits: `modern-web-guidance` v1.0.4, whose searches
  run `modern-web-guidance@1.0.4`; Google's Android skills v1.0.27; `angular-developer` and `angular-new-app`;
  `react-best-practices` and `composition-patterns`; the four design vocabulary skills; and the OpenTelemetry
  skills. Run `dev install --only skills` to get them.
- CI tests the docs checks with Vale 3.29.0 and markdownlint-cli2 0.24.2, scans dependencies with osv-scanner 2.7.1
  and workflows with zizmor 1.33.1, and sets up Node.js with `actions/setup-node` 7.2.0, pinned by its commit.

### Security

- CI scans the filesystem with Trivy 0.76.2, whose image is rebuilt with fixed `musl` and `libcurl` packages.
