<!-- The entries for the installer, dev setup, dev install, dev update, the banner, and the setup screens go first in each section. -->

### Added

- `dev visual finding move VF-… --to VC-… --why "…"` puts a finding on a capture of its screen as it is now, for a
  screen whose route or steps changed, and `dev visual verify` replays that capture's recipe from then on. It finds
  the finding's element again by its locator, test id, id, selector, or role and name, or takes it from `--element`,
  `--mark`, `--selector`, or `--region`. The finding's history keeps both captures with their routes, and a verified
  finding is fixed again until verify shows the fix on the new recipe (#148, #158).

### Changed

- `dev install` opens the Claude Desktop extension's installer only when you are at the Mac: in your own terminal, or
  through `dev setup`. When a coding agent or a scheduled job runs it, it prints the bundle's path and how to install
  it by hand: double-click it, or drag it onto Claude Desktop → Settings → Extensions. When macOS cannot open the
  bundle, the line says why and gives the same step. The setup summary shows the extension's outcome on a row of its
  own.
- When a test file no longer loads, `dev test` names it, with its error, apart from the tests that failed:
  `✗ 1 test file did not load, so its tests did not run: tests/test_b.py:6 ModuleNotFoundError: …`.
- A `dev` command that cannot open its lock file or write a record, because the state folder is read-only or the disk
  is full, refuses, names the file, and says what to do, such as `sudo chown -R "$USER" ~/.local/state/devkit` after
  a `sudo dev` run.

### Fixed

- `dev setup` offers to install devkit's Claude Desktop extension again. Claude Desktop never showed its installer
  after setup, so the extension had to be found and opened by hand, or was never installed.
- In Ghostty and iTerm2, `dev setup` and the installer ask their questions again instead of taking every default,
  and the actions only you may take from your own terminal are no longer refused. devkit 26.12.0 and 26.12.1 took
  the shell these terminals start through `/usr/bin/login` for a coding agent.
- A hook that finds the session's records busy, or on a read-only or full disk, no longer files a devkit bug. It
  logs a line in `hooks.log` and keeps what a busy record kept it from recording: a
  crew launch, a member's start, and the files a read-only member wrote are applied at the session's next hook
  (#118, #120, #141, #142, #143).
- Hooks no longer run out of time on a large state folder. Session start reads the audit trail in blocks (0.26–0.29 s
  instead of 0.66–1.00 s, and under 51 MB of memory instead of 645 MB, on a Mac with a large audit trail), the Stop
  hook reads each live run once until it changes, and the after-tool hook walks the plans folder once (#144, #163,
  #164).
- A `dev` command run from a folder that was removed, such as `dev crew ask`, refuses with exit code 2 and says to
  `cd` into an existing folder, instead of a devkit bug notice. The hooks, `dev mcp`, and `dev prompt` keep working
  there (#129).
- `dev commit <paths>` commits a file you removed with `git rm` as a deletion, instead of failing with "pathspec did
  not match any files" (#150).
- `dev test prove` no longer calls a test of a test helper the change adds "does not test the change": the test ran
  the new helper, which the run without the change keeps. Such a test now cannot be proven, and the message gives the
  `--since <ref>` way to prove it (#137).
- A Python docstring that names a document no longer selects tests: changing `AGENTS.md` ran every test of a module
  whose docstring named it (#131).
- `dev test run --failed` runs every other recorded failure when one test file no longer loads, instead of none of
  them. A recorded pytest test that was renamed no longer makes devkit forget the failures that still fail.
- `dev sync` commits and pushes the handoff repository again after a git that was stopped left `.git/index.lock`
  behind: devkit removes the lock once nothing uses it, and records it. A commit that git still refuses is said and
  shown under Needs attention, instead of a sync that reported success and pushed nothing.
- A read-only state or handoff folder no longer crashes `dev sync`, `dev task start`, or `dev note set`. `dev sync`
  names the files it could not write and still commits and pushes the others.
- A devkit crash whose report cannot be stored (a read-only state folder, a full disk) says what failed and how to
  make room, instead of only that storage was unavailable.
- A Codex app-server that fails to start no longer leaves its process running.
- A `dev visual journey walk` that fails at a later step no longer leaves the earlier steps' captures in the audit
  while it says nothing was recorded, and neither does the walk `dev visual verify` repeats (#147).
- `dev visual verify` no longer judges a finding on a 404 page. When the replayed page answers 404 Not Found or 410
  Gone and the original did not, the finding keeps its status, and the message names `dev visual finding move` and
  `--accept --on` (#148, #158).
- The other open reports were fixed in 26.12.1: `dev test` (#127, #132, #133, #136, #138, #139, #145, #149,
  #151, #152, #153, #154, #155, #159, #160), `dev visual` (#134, #135, #140, #146, #156, #157), and the crew
  (#161, #162).
