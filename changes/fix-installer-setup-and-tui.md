<!-- The entries for the installer, dev setup, dev install, dev update, the banner, and the setup screens go first in each section. -->

### Added

- `DEVKIT_PLAIN=1` prints words instead of the block-letter wordmark in the installer, `dev`, `dev help`, and
  `dev setup`, for a screen reader, which reads the blocks out one by one. `NO_COLOR` alone keeps the wordmark.
- `dev install --check-pin` says whether `dev install` would pin the checkout, and changes nothing. The installer
  runs it before the GitHub sign-in, and `dev setup` before its questions, so a checkout that `dev install` would
  refuse stops the setup in its first minutes, with the reason and the fix, instead of after 15 to 30 minutes of
  installing.
- `dev pr merge --on-local-evidence --why "<reason>"` merges a PR whose checks GitHub never started for an account
  limit (a billing lock or a spending limit), on a passed local run of what CI runs (`dev ci --run`) on its head
  tree, and records why in the audit trail. It merges only when the head contains the base branch's tip it fetches
  from origin (and refuses when that fetch fails), and an
  attestation (`--ci-passed`), `dev ci --mark-passed`, a commit status, or a job of another commit never counts.
  `--keep-branch` now says when GitHub deletes the remote branch anyway.
- `dev visual finding move VF-… --to VC-… --why "…"` puts a finding on a capture of its screen as it is now, for a
  screen whose route or steps changed, and `dev visual verify` replays that capture's recipe from then on. It finds
  the finding's element again by its locator, test id, id, selector, or role and name, or takes it from `--element`,
  `--mark`, `--selector`, or `--region`. The finding's history keeps both captures with their routes, and a verified
  finding is fixed again until verify shows the fix on the new recipe (#148, #158).

### Changed

- `dev setup` always says why it asks nothing (an agent started it, there is no terminal to answer from, or you
  passed `--yes`) and how to choose instead, with `dev setup` on a line of its own. When devkit sees an agent but the
  input and output are a terminal, as when it takes your own terminal for an agent's, the notice counts down 10
  seconds, in which Enter answers the questions there and `Ctrl-C` stops with nothing changed (exit code `2`).
- The installer names its five steps the same way everywhere. The welcome lists Check this Mac, Install the
  developer tools, Download devkit, Sign in to GitHub, and Choose your agents and tools, says that in step 5 you
  choose and review everything before it is installed, and asks for Enter; each step starts with its name, such as
  `Step 2 of 5 · Install the developer tools`. The GitHub sign-in is three numbered steps, and a step that fails or
  that you stop is named in the message, with the command that goes on, on a line of its own.
- `dev install` ends with its outcome first (`✓ devkit 26.12.2 is installed.`,
  `! … is installed, but 2 parts need you.`, or `✗ … did not finish installing.`), then each part that needs you,
  with the command that repeats only that part, such as `dev install --only claude`. Failures that share a reason
  are one line, and a step that linked no skills, or only some of them, no longer shows a check mark. The setup
  summary wraps a failure's reason, puts commands on lines of their own, and leaves out a Claude Desktop part that
  was skipped.
- The wordmark is four rows high and fits an 80-column window. Banners no longer carry the copyright, which
  `dev version` and the foot of `dev help` still show. In a terminal, `dev install` and `dev doctor` open with a
  one-line header instead of the banner, and so does the setup's welcome when it would not fit the window or the
  installer showed the banner already. Without a terminal, with `TERM=dumb`, or without UTF-8, the banner is words.
- The installer and the setup follow `DEVKIT_THEME` or `COLORFGBG`, and the installer passes the theme it found on
  to `dev setup`. When neither is set, as in macOS Terminal and Ghostty, the colors read on white and on black alike,
  and help text takes the terminal's own text color instead of a faint one that was hard to read on white.
- `dev` in a workspace with no projects shows `dev new <name>` and `dev clone <owner/repo>`, the two ways to start.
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
- Without network, `dev install` pins a verified release again from an intact pinned copy of the same commit and
  tree that GitHub confirmed as that release when it was pinned. Before, it refused every release it could not
  check on GitHub.
- The installer no longer loops on the GitHub sign-in when the GitHub CLI has an expired token for another host,
  such as GitHub Enterprise, or an older second account: it asks only about github.com.
- `dev update` from 26.12.0 and older no longer stops at the commit template question, because `dev install --yes`
  asks nothing. When the installer moved the checkout to a newer release but the agents still run the old one, the
  installer's last words and the setup's quit and failure messages say so and name the `bin/dev install` that
  finishes the update, and `dev doctor` reports it.
- The setup summary no longer says devkit is ready when a required part of `dev install` failed: it names the parts.
- The installer stops with `brew link python` when Homebrew's Python is not linked, refuses a Rosetta terminal before
  its welcome, waits for no Enter with `--yes`, keeps an argument with spaces whole in the command it gives to run
  again, and keeps the error of a full disk at its start. `dev setup` finds Claude Desktop in `~/Applications` too,
  and a Claude Desktop part that fails no longer keeps devkit from being ready. `dev update` on a branch with no new
  commits pulls it and reinstalls nothing, unless an earlier install did not finish.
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
- `dev test prove` and `dev test red` no longer count the unchanged tests of one test class as changed when another
  class has a changed helper of the same name: a method of a test class reaches only the tests of its class and of the
  subclasses that inherit it. A change to `setUp`, or to a helper it calls, now counts the tests of the subclasses that
  inherit it too.
- A Python docstring that names a document no longer selects tests: changing `AGENTS.md` ran every test of a module
  whose docstring named it (#131).
- `dev test run --failed` runs every other recorded failure when one test file no longer loads, instead of none of
  them. A recorded pytest test that was renamed no longer makes devkit forget the failures that still fail.
- `dev sync` commits and pushes the handoff repository again after a git that was stopped left `.git/index.lock`
  behind: devkit removes the lock once nothing uses it, and records it. A commit that git still refuses is said and
  shown under Needs attention, instead of a sync that reported success and pushed nothing.
- A `dev sync` you run whose commit or push of the handoff repository fails ends with a warning line and exits with
  `1`, and the "synced" time stays at the last sync that worked, instead of a check mark and a success time.
  `dev adopt` and `dev gc --apply` still exit with `0` after their own work when that sync's push fails, and
  `dev status` lists a failed handoff commit or push under Needs you.
- No command removes a worktree any more while `dev free` asks about it or deletes inside it: `dev gc --apply`, the
  nightly cleanup, the hourly sync's cleanup, `dev wt rm`, `dev branch prune`, `dev pr merge`, and `dev release` take
  the lock `dev free` holds. One that cannot take it within 5 seconds keeps the worktree and says how to remove it
  later, and `dev free` itself names the commands that hold it.
- `dev free`, `dev gc --apply` and the nightly cleanup no longer stop halfway, after removing a worktree, when the
  activity log cannot be written (a full disk, a read-only handoff folder): they warn once and go on.
- On a full disk, `dev du --refresh` and `dev free` no longer fail with a devkit bug notice: they say what they could
  not save, and `dev free` never acts on an older plan than the one you saw.
- `dev free` counts the space a folder freed when only part of it could go, and names what stayed, instead of
  reporting nothing freed. `dev du` and `dev free` offer a checkout's dependency folders and caches that a tool
  fills again (`node_modules`, `.venv`, `__pycache__`, `.next`, …) as `safe` items, as Disk use says.
- The cleanup purges old temp folders again: a process working in `/` or in your home folder no longer keeps every
  temp entry, and an entry is checked again right before it goes.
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
- A crew member that records its closed step again with a ✓ `dev progress step` (the commit's id added, a
  corrected Check) keeps the step closed when its report lands, so the tech lead no longer closes the same step
  twice. A ⚠ or ✗ record of a closed step, or one with no Check, is new work: the step ends unverified, and the tech
  lead hears of it.
- A `Waived proof: dev ci --run — <why>` line in the brief file that the launch prompt names, in the `briefs/`
  folder of the session's scratchpad, meets the proof, so the member is no longer sent back for a run its brief
  forbids. A file anywhere else, a lane's own scratch folder included, does not count.
- In a permission mode that checks your rules, a crew member that pipes a proof (`dev test prove … | tail`) hears
  before the call runs that it must run the proof alone, instead of being sent back after its report.
- A short continuation such as `go on`, `carry on`, or `continúa` takes the reply language of your earlier messages,
  whatever language its few words are in.
- A Spanish message rich in words Portuguese shares (que, de, por, no, dos) no longer asks for a reply in Portuguese;
  a message that reads as two close languages keeps the language of your earlier messages.
- A Portuguese message rich in words Spanish shares (porque, desde, sobre, entre, todos, vez, tu) no longer asks for
  a reply in Spanish, as a first message or after Portuguese ones; a Catalan message with tu, entre or sobre now
  asks for a reply in Catalan instead of none.
- The other open reports were fixed in 26.12.1: `dev test` (#127, #132, #133, #136, #138, #139, #145, #149,
  #151, #152, #153, #154, #155, #159, #160), `dev visual` (#134, #135, #140, #146, #156, #157), and the crew
  (#161, #162).

### Security

- With `--yes`, the installer clears the administrator sign-in it cached for Homebrew's installer (`sudo -k`) right
  after that installer and again when it ends, so the setup, `brew bundle`, npm's install scripts, and the agents'
  installers that run later never inherit it. A sign-in you made before is left alone. The installer calls
  `/usr/bin/sudo` by its absolute path, never a `sudo` that comes first on your `PATH`.
- Without network, `dev install` accepts a release only from a pinned copy that GitHub confirmed when it was pinned.
  That record is a file your user owns, like the local CI evidence, so a program that can write your home folder
  could forge it; that grants it nothing it could not do already. `SECURITY.md` says more.
