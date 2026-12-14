### Changed

- `dev ls` and `dev overview` answer in about 2 seconds instead of 10 to 30 on a Mac with 15 repositories and
  14 worktrees. The projects map inspects the repositories and their checkouts at the same time, reads each
  checkout with one `git status`, and keeps the answers that depend only on refs (branches, last commits,
  commits to push, merged branches) in `~/.local/state/devkit/cache/git/` until a ref, a HEAD, or the git
  configuration changes. `git status` still runs every time, so an edit shows at once, and the hourly
  `dev sync` and `dev gc` read everything from git again.
- A project's commit activity counts whole days: from midnight 30 days ago.

### Fixed

- `dev ls` no longer cuts two long names to the same text. A name too long for its column keeps its
  repository name whole and shortens its owner (`signatu…/kit-consulting`, `firefly…/kit-consulting`); a
  wide terminal shows an `owner/name` alias without repeating the name; `dev ls --all` shortens the
  portfolio's names the same way.
