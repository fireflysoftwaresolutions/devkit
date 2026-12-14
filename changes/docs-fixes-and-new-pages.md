### Added

- New guides: Run CI on your Mac (`docs/local-ci.md`: what `dev ci --run` runs, what it skips and why, what blocks
  the evidence, and what to do on GitLab, Bitbucket, and Azure) and Sessions on one Mac (`docs/sessions.md`: see,
  talk to, claim from, and escalate between agent sessions on one Mac).
- Where to use devkit has a Host versions section: the Claude Code, Claude Desktop, and Codex versions this release
  was checked with, what devkit reads on each, and what to do on an older one.
- A root `AGENTS.md` tells an agent that changes devkit how to test and commit here, and which files are generated.

### Fixed

- CONTRIBUTING and Developing devkit no longer tell you to edit `CHANGELOG.md`, which `dev ci --run` refuses on a
  branch: each branch writes a change fragment in `changes/`.
- Git and GitHub no longer says `dev ci --run` works on GitLab, Bitbucket, and Azure: there, run your suite and record
  it with `dev ci --mark-passed --note "…"`.
- The README and the docs index list Visual diagnosis, sessions on one Mac, and the `configuration`, `mobile`, and
  `visual-diagnosis` skills; the code layout in Developing devkit lists every module.
