# Changelog

All notable changes to devkit. Versions follow CalVer `YY.MM.PATCH` (PATCH restarts at 0 each month); tags are
`vYY.MM.PATCH`. Sections follow [Keep a Changelog](https://keepachangelog.com/).

## [26.12.2] - 2026-12-28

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
  with the command that repeats only that part, such as `dev install --only claude`. With `--only`, the outcome
  reads `✓ The parts you named are installed.` or `! 2 parts need you.` Failures that share a reason are one line,
  and a step that linked no skills, or only some of them, no longer shows a check mark. The setup summary wraps a
  failure's reason, puts commands on lines of their own, and leaves out a Claude Desktop part that was skipped.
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
- `dev free`, `dev gc --apply`, and the nightly cleanup no longer stop halfway, after removing a worktree, when the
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
  a reply in Spanish, as a first message or after Portuguese ones; a Catalan message with tu, entre, or sobre now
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

## [26.12.1] - 2026-12-24

### Added

- New guide: Architecture (`docs/architecture.md`) explains how devkit is built, for a developer who has never seen it:
  what surrounds it, what runs and what is stored, the modules by responsibility, four flows step by step, the rules that
  hold the design, and what each decision costs. Its diagrams replace the single overview in the README and Concepts.
- `dev dead` finds code that nothing uses, imports a file never uses, and code that can never run, in Python, JavaScript,
  TypeScript, Java, Kotlin, PHP, Go, and C#. Each finding says why, how sure devkit is, and what to check before you
  delete it; only what is proven is sure, and devkit deletes nothing. `--all` reads the whole repository and
  `--duplicates` adds copied blocks.
- `dev dead --accept "<id>: <why>"` keeps a finding with a reason in `.devkit/dead-code.json`, which the team commits and
  shares; the reason ends when that code changes. `--baseline --why "…"` does it once for an old project, so that only new
  dead code fails. The same file says which paths are left out, and a broken or unknown setting is an error with its line.
- The answer of `dev dead` is the same on every machine, to the byte of `--json`: it depends on no installed tool, git
  setting, locale, or Python version.
- The end of a turn and a crew member's report go back once when their change adds code that surely nothing uses; when the
  time runs out, they say that it was not checked. The Code reviewer runs `dev dead`, `dev ci --run` names what the change
  adds, and `dev flow map` counts what looks dead in each module.
- Every request has a size: fix, feature, or product (`dev progress start --size`, `dev flow size`). A risk, such as money
  or personal data, raises it one step. A fix gets no plan and no document.
- In a product run, no step that builds product code starts before the architecture gate, whoever starts it. The gate opens
  when every stage before it is done and a member who wrote none of the design approved it, with nothing open in the
  documents. `--why` starts one step earlier and is recorded.
- The Progress line of a product run says its stage and whether there is code yet; `dev flow` says what is missing.
- Templates for the architecture, the decisions, the differences between documents, the alignment, and the gate review
  (`dev plan new --kind …`), and `dev flow check`, which names what each one lacks. Microservices need two measured reasons.
- `dev test red` records that new tests failed before the code, for the right reason, and `dev test mutants` plants faults in
  the code where a mistake costs most. Each surviving fault needs a case or a reason.
- Topics you close stay closed in every session of the project (`dev flow topic`), `dev flow promise` tells you once when
  something is ready, and `dev flow change` sends one correction to every member at work.
- `dev flow map` reads the architecture of a project that already exists from its code, and asks only what the code cannot
  say. Every brief names the map, and a product run in such a project needs it before the gate.
- A guide to choose an architecture style, from a script to microservices (`docs/architecture-styles.md`).
- `dev docker status` warns when Docker's disk has less than 5 GB free or its virtual machine does not answer, and lists
  the anonymous volumes no container uses. `dev ci --run` gives the same warning first in a repository that uses
  Testcontainers.
- `dev bug report --body "…"` adds a description of at most 200 characters, cleaned and reviewed as the title is.
- The hook that warns about known mistakes has three rules of its own, which need no recorded lesson: a wait loop on
  `pgrep -f`, a kill by command-line pattern (`pkill -f`), and a list in an unquoted zsh variable. They never refuse a
  call.
- A step's `--scope` takes exclusions: `identity/**,!identity/tokens.py` leaves that file to another member. `assign`,
  `delegate`, the edit advice, `dev crew owner`, `dev commit`, and `dev test` in a lane honor them.
- A proof that ran inside a pipe, a redirect, a compound command, or a time limit wrapper counts for the crew gates:
  the `dev` command records its own exit code and result. A run that was killed leaves no record and still does not
  count. The audit trail names each proof met this way, and the reviewer is told to run it again.
- `dev progress show` lists the plan's steps by state or name, with what each waits for, and `--json` for a script.
- `dev ext ls` lists the plugins Claude Code loads from your claude.ai account, with the layer `account`. They ran in
  every session with their hooks and servers, and devkit did not show them.
- `dev doctor` warns when one Claude Code plugin repeats another's skills, such as a synced copy of a plugin you also
  installed, and prints the command that turns the copy off.
- `dev docker volumes` lists the anonymous volumes no container uses, which crashed test runs leave behind, and
  `dev docker volumes --delete` deletes them. Only you can run it, in your own terminal: it shows the list and waits
  until you type the confirmation. A named volume is never touched, a Docker on another machine is refused, and an
  agent is told to give you the command.
- `dev team` and `dev doctor` say when another Mac on the same handoff repository runs an older devkit. Nothing is
  refused.
- `dev test prove --only <file>…` undoes only the changed files you name and keeps every other change, so a branch with
  a new module can prove one later change.
- `dev test prove --timeout <minutes>`: each run has a time limit, 10 minutes by default and at most ten times the run
  with your change for the run without it. At the limit, every process of the run stops, and devkit names the test that
  was running. Before, a test that hung without your change hung the command.
- `dev visual check <file>` checks an SVG or a local HTML page or slide deck at the size it is used at, before you
  hand it over. It fails on text that is cut off or runs out of its box, boxes of a row or column that almost line up
  or almost match in size, lines that stop short of the box they point at, parts that are missing, and slides that
  never showed. `--next` walks a deck slide by slide, and the result says how many states were seen. It refuses an SVG
  a browser would not draw, asks other hosts for nothing without `--remote`, says that contrast is not checked, and
  keeps no record.
- `dev visual capture VC-… --remove` takes a stray capture out of its audit, and `--move --audit VA-…` puts it,
  with its findings, into the right one. The audits' histories say who did it and why. A capture that somebody
  reviewed is not removed.
- `dev visual verify VF-… --accept --on VC-…` lets a reviewer accept a fix on another capture when the fix removed or
  moved what the finding's own recipe acts on. A capture of another route needs that route named with `--route`.
- `dev diagram check` reports an edge that runs along its target's box, so its arrowhead has no line into it.

### Changed

- Auto mode judges first. In a feature or product run, each decision has a class: technical ones are taken, those you will
  notice are taken and told, and taste, money, publishing, accounts, deletion, and legal risk wait for you.
- Every member who writes code starts from a failing test, and the QA engineer is consulted before the code.
- The tech lead writes to you when there is news. The reminder after a silence no longer asks for "still working" messages.
- A feature or product run that grows by half gets a new estimate by itself, and the next update says so.
- A decision for the developer takes a question of up to 600 characters and options of up to 300 each. The question
  dialog and the lists show the start of a long option, and the whole text stands beside it and in `dev crew read D3`.
- A file that changes during a reviewer's command is credited to the call that names it. A file no call names is the
  reviewer's, and ends its report unverified, only when its command can write and no other agent was at work; the
  notice says how to clear a file the developer edited by hand. Otherwise its writer is unknown: the tech lead hears of
  it once, and the reviewer is not blamed.
- devkit's skill descriptions are half as long. Claude Code drops descriptions when its skill list is full, so many of
  devkit's skills, `crew` and `handoff` among them, could show to Claude as a name only.
- Claude Code's skill list gets more room: devkit sets `skillListingBudgetFraction` to `0.015` when you have no value of
  your own, so Claude sees when to use every devkit skill. It costs about 15,000 more characters in every session; set
  `0.01`, or delete the key, for Claude Code's own limit: devkit does not put a deleted one back. `dev doctor` and
  `dev config diff` show it.
- A session start tells each extension change in full once, all of them, and later sessions only count it with
  `dev ext ls`. A new or different change is told in full again, and nothing is accepted for you.
- A plugin of Anthropic's official marketplace that Claude Code updated itself is a warning in `dev doctor`, no longer a
  failure. Files that are not the marketplace's still fail.
- Claude no longer runs devkit's slash commands by itself, and they take no room in its skill list. You type them as
  before.
- When a plugin was updated outside devkit, which Claude Code and Codex do on their own, `dev install` and
  `dev update` in your terminal ask once, at the end, whether to accept it. Your yes is also the acknowledgment, so
  session starts and `dev status` no longer ask for `dev ext ack` after every update. An agent's install is listed for
  you as before.
- `dev sync` asks GitHub its two questions about each repository at the same time, at most eight at once.
- On a branch that reaches 50 or more test files, plain `dev test` runs the tests your uncommitted changes reach and
  says how many it left out (`partial` in `--json`), instead of starting nothing. With nothing uncommitted it still
  exits with `2`, and names the command for your last commit.
- `dev test prove` counts only a failure inside a test's body as proof. A test whose fixture, `setUp` or teardown fails
  without the change, or that is skipped without it, is listed as "cannot be proven." Before, the failing fixture
  counted as proof, and the skip made the command exit with `1`.
- Captures under 768 px wide emulate a touch screen, so `(hover: none)` and `(pointer: coarse)` rules apply.
- After a scroll step, a full-page capture shows a sticky or fixed bar in its place at the top instead of over the
  middle of the page, and the checks no longer blame the content under it. A finding whose picture before was taken
  with the bar in the middle shows that change once as a changed region.
- `dev visual finding set VF-… --status open` also sends a fixed or verified finding back. The next fix then needs new
  evidence before a reviewer can accept it.

### Removed

- Functions, constants, and imports inside devkit that nothing used.

### Fixed

- `dev progress start` and `dev progress add` print the steps that are ready to launch in parallel, each with its member and
  command. The list was written for 26.11.28 and no command printed it.
- A short answer, or the name of an option the agent offered, no longer changes the language of the replies.
- `dev sync` names a folder with a `.git` of its own that the handoff repository cannot back up, instead of saving an empty
  link and reporting success. A second sync says who holds the first one and that it did nothing.
- The hourly sync and the nightly cleanup measure only sizes older than a day, so they end within their time limit.
- Listing tags (`git tag -l`) no longer asks for the release skills.
- `dev test prove` no longer crashes in a repository that holds another repository.
- `dev sec scan` says that a scanner did not finish, and stops it, instead of calling its cut output invalid.
- A crew member owes `dev ci --run` only in a repository that has a pipeline.
- `dev install` on a Mac whose handoff folder already holds files joins the team's repository without deleting anything of
  it. It committed the folder as it was, which removed for everybody each file this Mac lacked.
- `dev install` refuses a public handoff repository, and changes nothing when the repository cannot be read.
- `dev ci --run` reads a workflow value written over several lines (`>-`, `|`) as YAML does. A folded variable reached
  the step as the literal text `>-`, and a folded `if:` blocked the evidence.
- `dev ci --run` no longer runs a job that waits for a job GitHub skips, through any number of jobs, and plans nothing
  for a workflow that only a tag or a closed pull request starts.
- `dev ci --run` no longer skips a job quietly because its `if:` holds a word such as `release` or `github.ref`. A
  condition that can be true on a pull request runs, or blocks the evidence when devkit cannot tell.
- `dev ci --run --resume` keeps a passed test suite that no changed file can reach also when its command goes through
  `uv run` options, a package script, or `-m`/`-k`, or when the change is in a folder the suite does not collect. It
  names the changed file that makes a step run again.
- `dev diagram check` fails a straight edge between nodes that are not in line. It passed a line that touched neither
  node. It also refuses a node shape the engine does not draw, and anything the check of the rendered file refuses.
- The check of an SVG file finds the fill under a text inside a shape drawn with arcs or relative commands. It refused
  the text of an emphasized `store` node in the dark theme, which is easy to read.
- `dev docs check` no longer asks for a `<title>` in the icons of an interface: SVGs outside the documentation folders
  that no page shows. Every other rule still applies to them.
- `dev lesson prevent` takes several lesson ids at once; it read them as one title and found no lesson. When a rule
  needs a recorded command or error first, the refusal names the command that records it.
- `dev ci audit` reads the options of `uv tool install`, `uvx`, and `pipx`: it reported a pinned tool after
  `--python 3.12`, and missed one without a version after `--with <package>==…`.
- `dev ci --run` no longer runs `uv tool install` and `pipx install` steps on your Mac.
- `dev sec scan` lists each scanner's findings worst first and says how many it leaves out. It cut the list without a
  word, and an error could be among the hidden ones.
- devkit's own security gate gives the same verdict on a busy machine: it repeats the rules that ran out of Semgrep's
  fixed time, on their files, and fails only for a function that no scan finished.
- `dev sec scan docs` scans the folder `docs`. Without `./` it was read as a project's name.
- The registry's title of a `dev bug report --title` report names the `dev` command the text is about.
- `dev ci --run` no longer stops with an unhandled `FileNotFoundError` when a step removes its
  log file, the logs folder, or the folder for `$GITHUB_OUTPUT`. The folders are made again
  before the next step, and a log that is gone reads as empty text.
- A reviewer resumed with SendMessage takes its review again even when a later step assigned to it can't start yet. When
  another lane runs that review meanwhile, the refusal names the command that records the verdict.
- With many crew lanes, devkit's commands and hooks wait less for each other: a hook that changes nothing takes no lock
  and writes nothing, and a run's messages are written only when they change.
- The tech lead's notice and a step's history say why a crew member's report did not pass the crew gates: the missing
  proof, a Check that is not ✓, or gates that did not judge it.
- A reviewer's request for changes counts under a report whose Check is ✗ or ⚠, and takes back the approval it gave
  earlier. A ✓ it gives one step there counts when every proof holds.
- A review whose own last record is not ✓, or a step the reviewer sent back by name, is no longer approved by the ✓ of
  the report.
- On a branch too wide for plain `dev test`, `dev test run <test files>` meets the crew gate when it covers the test
  files the member changed, and the gate says so. A partial `dev test` does not meet it alone.
- A `Waived proof: dev ci --run — <why>` line reaches the gate when it is bold or numbered, and when the tech lead
  sends it to the member in a message.
- A step given to a crew member who works in two or more lanes joins none of them by itself: it waits for a launch
  that names it, or for the lane whose member closes it by name.
- A launch whose description names two steps equally, or none while several wait, takes no step, and the tech lead gets
  the line that says which it does. Before, it took the oldest one.
- `dev crew brief --step` holds its step for the launch it starts, and a launch takes the step it names from a lane that
  the step had only joined from the queue.
- A member's `dev progress step` without `--step` no longer closes a step that joined its lane after its earlier work.
- After a compaction gives the conversation a new session id, or it goes back to its first one, a new
  `dev watch --wait` waits instead of ending at once with exit 3.
- `dev progress assign --scope "+a,-b"` adds and removes globs of the scope a step has. The overlap notice between two
  steps of one member no longer names finished or waiting steps.
- A step a member closed stays closed when it goes on to a step without a scope on the same files.
- `dev progress step` and `note` print only the running steps and lanes of a plan with more than 40 steps, and the
  Agents line marks a lane that ended.
- The tech lead hears when a member's command has not started (it may wait for a permission) or has no process left.
- The tech lead is told before a launch for a step another lane already runs, and when a review still waits for work
  the same member approved in a later one.
- `dev progress begin` starts a working member's step in that member's lane, so the member can close it.
- A member can read a long crew message from a command that carries only its call token, such as a loop or a pipe.
- A message a member's lane ended without reading reaches the lane that takes its step next, and its sender is told.
- `dev crew ask --decision` takes `--why`, shown beside the question, and the help of `ask` and `answer` gives the
  limits.
- The tech lead hears at most every 15 minutes that a reading member's lane may have changed files.
- The tech lead's `dev watch --wait` in the background knows its caller while many crew lanes keep the session's record
  busy.
- An update no longer asks you to install the Claude Desktop extension again when only its version number changed.
- The extension's instructions no longer tell a session in Claude Desktop's Code tab that it is a chat.
- With Claude Code or Codex turned off in `dev setup`, `dev config` no longer lists every skill as removed from that
  agent, and `dev config repair` no longer reinstalls every skill at each session start.
- `dev bug report --title` sends one report, yours. It also sent an automatic copy without your description, and
  every such copy landed on one bug nobody could act on. A copy still waiting on your Mac is dropped, not sent.
- A Stop or a PostToolUse hook no longer runs into its time limit on a long turn: the check for required skills reads
  each part of the transcript once, matches a repeated command once, and gives up after 4 seconds.
- A hook that the agent stops at its time limit is reported with how long it ran and where it was, not only by name.
- A disk-size measurement stopped halfway keeps the sizes it had measured, so the next run does not start from zero.
- The installer can be run again after a first download that stopped halfway. It downloads devkit beside its folder and
  moves it into place when it is complete; a folder that an earlier installer left without its files is replaced.
  Before, the next run said the folder was "a git checkout, but not of devkit" and stopped.
- `dev install` that cannot write its copy (a full disk, a folder without permission) says so and names the version
  that stays installed, instead of ending as a devkit crash. When the copy being replaced cannot be replaced, the old one
  comes back; the same release installed again leaves its copy in place, so running hooks never miss it.
- Two `dev install` runs at once no longer write over each other: the second changes nothing and says why.
- An update no longer removes the copy that a running session's hooks still use. After three updates, every hook of a
  session that was never restarted failed.
- `dev install --version` of a release with no copy on this Mac says how to install it.
- An update without network no longer takes your skills away. When a skill's source cannot be reached, or one of its
  files cannot be copied, the skill stays as installed before, and `dev install` names it with the reason. It used to
  unlink every skill of that source and report `✓ 0 skills linked`.
- Without network, `dev install` tries the skills' host once, not once for each of its 45 sources, and says so in one
  line.
- `dev install` and `dev update` end with the truth: whether devkit is installed, each thing that did not finish, with
  its reason, and the running sessions to restart. When something did not finish, the exit code is `3`, no longer `0`.
  A plugin that could not be installed is no longer counted as installed.
- `dev doctor` says when the last install stopped before its last step. It no longer crashes when `gh auth status`
  answers in one line.
- Claude Code's MCP servers that did not change are left alone at each update, and one whose new version cannot be added
  comes back as it was.
- The impeccable engine's offer to sign in to its account service is off in Claude Code, Codex, and `dev impeccable`.
- `dev ext update` and `dev ext outdated <name>` can review a skill whose repository has no license file at its root,
  such as Angular's and Vercel's: they read the license from the skill's own `SKILL.md` or license file. A skill with
  no license, or not the recorded one, is still refused, with where devkit looked.
- A scheduled job no longer stays unloaded after an update when launchd was still removing the old one: devkit waits
  for it, tries five times, and says so with the reason when the job is still not loaded.
- `dev install` keeps the three newest Claude Desktop bundles it packed and removes older ones, which piled up.
- The Claude Desktop extension's help no longer says that devkit's repository is private. Claude Desktop asks you to
  install the extension once for this; later updates ask only when the extension itself changed.
- `dev test prove` no longer takes a failure around a test for proof in Jest, Vitest, Playwright, Node, and JUnit
  (`beforeEach`, `@BeforeEach`, and their relatives), in a unittest cleanup, or in a `TestCase` that pytest runs.
- `dev test prove` lists a test as "cannot be proven" when the process it starts cannot import what the change adds,
  whatever the other tests of the run imported.
- `dev test` and `dev test prove` work in a uv workspace, or any repository whose root configures pytest for its
  packages: the tests run from that folder, a parametrized or untracked test is matched to its result, and
  `dev test run --failed` reruns the failures it recorded. Before, every test read "did not run," or its path was
  doubled (`packages/a/packages/a/tests/…`) and the failure was forgotten.
- `dev test --all` passes in a repository whose root folder has no test outside its packages.
- `dev test prove` lists a test file that gave no result, instead of leaving it out.
- `dev test prove` says how to prove a later change to a module that the branch adds: `--since <ref>`.
- `dev test prove` runs the copy's sources in a project installed in editable mode (uv, hatchling, setuptools), also in
  the child processes and console scripts that a test starts, and a package that the change adds is gone from the run
  without the change. Before, that run imported the new package from your checkout, and one such import, or one child
  with an environment of its own, left every test unproven.
- `dev test prove` no longer changes your `.venv` when the project's tests are declared as `uv run pytest`: `uv run`
  synced the linked environment with the temporary copy.
- A document that code names only in a comment no longer selects that code's tests.
- `dev test` stops the processes its tests leave running, and its runner when it is interrupted or stopped.
- A relative `--storage-state` path works in `dev visual journey walk` and `dev visual map crawl`, and a missing
  sign-in file is named instead of advising to install the tools.
- Records name a sign-in file by its path in the project, and `dev visual verify` no longer refuses to compare two
  captures of one recipe because one of them holds the full path.
- `dev visual verify` walks a journey again at the address and with the sign-in file, widths, and emulation of its
  earlier walk, and crawls a map again with the options of its last crawl.
- `dev visual verify` reports an app that is down at once, for all the findings on it, instead of trying a browser for
  each one.
- `tap-target` measures the area that takes the tap, so a link stretched over its card passes.
- `overlap` leaves out text that is scrolled or clipped out of view, and `element-overflow` and `near-miss-alignment`
  no longer read the shapes of an inline SVG as page blocks.
- The line from a start dot in a state diagram begins at the dot, not 2 px away from it.

## [26.12.0] - 2026-12-15

### Added

- New guides: Run CI on your Mac (`docs/local-ci.md`: what `dev ci --run` runs, what it skips and why, what blocks
  the evidence, and what to do on GitLab, Bitbucket, and Azure) and Sessions on one Mac (`docs/sessions.md`: see,
  talk to, claim from, and escalate between agent sessions on one Mac).
- Where to use devkit has a Host versions section: the Claude Code, Claude Desktop, and Codex versions this release
  was checked with, what devkit reads on each, and what to do on an older one.
- A root `AGENTS.md` tells an agent that changes devkit how to test and commit here, and which files are generated.
- Agent setup explains the hook time budget: what a hook runs first, what it leaves to the next hook, and how a
  dropped crew binding is made later. Troubleshooting explains the `hooks.log` lines it writes and lists the
  folders for hook times, dropped bindings, and the git answers `dev ls` keeps.
- `dev time` shows how long devkit's hooks take on this Mac: for each hook event, its runs over the period, the
  median (p50), the time 95 percent of runs stay under (p95) and the longest run, beside the time limit the agent gives that hook.
  Each run is recorded in `~/.local/state/devkit/timing/hooks/`, one file per day, kept 92 days.
- `dev desktop status --json` adds `installed_hash`, `build_matches` and `version_text`: the installed extension's
  SHA-256, whether it is this version's bundle, and the text `dev doctor` and `dev install` show for it.
- `dev doctor` has a **gh and Homebrew telemetry** row. It reads the telemetry setting gh saves and Homebrew's
  analytics setting, which apps and terminals outside devkit's environment use, and warns while one is on, with
  `gh config set telemetry disabled` or `brew analytics off` as the fix.
- `codex.session_days` lets the unattended cleanup remove Codex chats untouched for that many days
  (`dev config set codex.session_days 30`). It is off unless you set it: Codex keeps every chat, with the code and
  output it saw, while Claude Code keeps 14 days.
- Configuration has a **Data that leaves your Mac** section: what devkit turns off on each surface, what stays on by
  design (the model providers, OSV lookups, GitHub API calls), and how to turn an opt-out back on.
- `dev visual scrub` takes the hostnames out of the visual records devkit wrote before it named each Mac by its
  machine id, since a hostname often names the person whose Mac it is and the records sync to the handoff
  repository. A record then names the Mac that took it by machine id when the evidence tells which Mac that was
  (this Mac's own hostnames and pictures, or the machine id its agent session names in other records), and names
  no Mac otherwise. It is a dry run until `--apply`, `--all` covers every project, and a second run changes
  nothing.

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
- Claude Code gets the impeccable skill at upstream commit `f62fb698` with engine 0.1.42, whose SHA-256 devkit checks
  at install as before. Run `dev install --only skills` to get it.
- Visual captures run `@playwright/cli` 0.1.25 with Chromium 1255 (Chrome for Testing 159). Run
  `dev install --only tools`, then `playwright-cli install-browser chromium`, to get them; until then `dev doctor`
  reports the old version.
- The Agents guide is now Agent setup, `docs/agent-setup.md`. A Mac's disk ignores letter case, so `docs/agents.md`
  also opened as `docs/AGENTS.md`, and Claude Code loads a folder's `AGENTS.md` when it reads a file there: a
  session that read devkit's docs could take the page as instructions. Links to the old page need the new name.
- Concepts and The crew explain that a devkit hook acts for its session only when it runs below its agent, and that
  devkit identifies an agent by its real executable and a process by the kernel's record of when it started. When an
  update deletes the program file of an agent that still runs, that session's hooks act as no session until you
  restart it, and Troubleshooting now has a section for it: progress and gates stop after a Claude Code, Claude
  Desktop, or Codex update.
- The audit trail guide lists `caller.hook-refused` with each reason a hook acts as no session, and the
  `caller.refused`, `caller.unverified`, and `calls.unclosed` records it left out.
- Agent setup says that each hook's time budget comes from its own agent's limit (Codex's SessionEnd hook has 3
  seconds) and what keeps a large crew run quick to read. The crew and Troubleshooting describe the settled messages
  in `~/.local/state/devkit/messaging-v2/settled/`, the call pins in the account's own temporary folder, and the
  `.unreadable` files a dropped binding's folder can keep.
- The SubagentStart hook's time limit is 10 seconds, like the other crew hooks, instead of 5, in both Claude Code
  and Codex. `dev install`, `dev update` and `dev config repair` write the new limit, and devkit trusts its changed
  Codex hook again.
- `dev install` writes `gpt-6.3-astra` for Codex's `review_model` and the `deep` and `review` profiles. An account
  that does not list it gets the first model of `model_fallbacks` in `config/codex/config.json` that it lists
  (`gpt-6.2-astra`, `gpt-6-astra`, `gpt-6.2-sol`, then `gpt-6-luna`), never a hidden one, and the install says what
  it wrote instead. When Codex's model list cannot be read, it writes the preferred models and says they were not
  checked.
- `dev doctor` compares Codex's `review_model` and profile models with what `dev install` writes on this account, in
  the new rows `review model available` and `profile models available`, and warns, without failing, when the
  `model` you chose is not on your account.
- A remote catalog plugin that Codex updated itself, such as impeccable 4.3.1 → 4.13.8, is a warning to review in
  `vendor plugins match the lock` ("kept current by Codex; review before accepting"), no longer a failure, and
  `dev ext update <name> --apply` can now accept it. `dev ext outdated` reports Codex's own version for these
  plugins. On Codex older than 0.174, which installs them without a signature check, the warning says so and names
  `brew upgrade --cask codex`.
- The plugins Codex installs by default for the ChatGPT account (`plugin-management`, `work-pets`, `visualize`) are
  listed as the account's, no longer as installed outside devkit, when Codex's own answer names them at the version
  in its cache.
- `dev plugin validate` and the doctor's "Claude Code validator" row run `claude plugin validate --strict --json`:
  a warning that Claude Code tolerates at load time (an unknown field, missing metadata) now fails the check, and
  the row names the first three findings. A Claude Code without `--strict` still validates, and the row says that
  warnings were not checked.
- The `doc-coauthoring` skill's entry says that its upstream states no license, instead of pointing at the
  repository.
- A long crew run stays fast to read: each save moves the messages settled for a day (closed, answered, or read
  by the member or session they went to) out of the live run into its settled archive,
  `~/.local/state/devkit/messaging-v2/settled/`. `dev crew read`, `dev crew inbox --all`, `dev crew answer` and the
  dashboard's run view still show them, and `dev gc` removes them only with the rest of an ended run's messages.
  On a run of 7,396 messages the run file went from 11.1 MB to 6.1 MB.
- devkit's hooks read a run once per process instead of up to 18 times, read devkit's own private state records
  without the JSON nesting check that files from teammates and other programs keep, and no longer parse a run idle
  for hours to learn that it is not live.
- `dev ls` and `dev overview` answer in about 2 seconds instead of 10 to 30 on a Mac with 15 repositories and
  14 worktrees. The projects map inspects the repositories and their checkouts at the same time, reads each
  checkout with one `git status`, and keeps the answers that depend only on refs (branches, last commits,
  commits to push, merged branches) in `~/.local/state/devkit/cache/git/` until a ref, a HEAD, or the git
  configuration changes. `git status` still runs every time, so an edit shows at once, and the hourly
  `dev sync` and `dev gc` read everything from git again.
- A project's commit activity counts whole days: from midnight 30 days ago.
- Every test module starts the test sandbox before it imports devkit, so running one file alone never reaches your
  real devkit state; seven tests that only checked mocks or plain waits now check real results.

### Fixed

- `dev doctor`'s impeccable sign-in row reads the sign-in where engine 0.1.42 keeps it, one folder per account service
  under `~/.impeccable/account/`, and goes red for a sign-in made after an earlier sign-out.
- CONTRIBUTING and Developing devkit no longer tell you to edit `CHANGELOG.md`, which `dev ci --run` refuses on a
  branch: each branch writes a change fragment in `changes/`.
- Git and GitHub no longer says `dev ci --run` works on GitLab, Bitbucket, and Azure: there, run your suite and record
  it with `dev ci --mark-passed --note "…"`.
- The README and the docs index list Visual diagnosis, sessions on one Mac, and the `configuration`, `mobile`, and
  `visual-diagnosis` skills; the code layout in Developing devkit lists every module.
- The security policy no longer lists a program started from a link to a real agent as a way past the hook checks: a
  link runs the program it points to. It now names what devkit takes for an agent: a program named `claude`, `codex`,
  `gemini`, or `opencode`, any program under a `/claude/versions/` path, and node running an agent's package.
- The `dev ext ls` example in Commands shows the pinned `chrome-devtools-mcp` 1.16.0.
- A branch counts as one the delivery policy names only when its branch model or release flow names it as a step
  of its own (`feat/* → staging → main`) or in backticks, and such a branch exists here or on origin. A merged
  branch named after a word of the flow's prose, such as `dev` or `release`, is no longer kept, and the reason for a
  kept branch names the policy field.
- `dev pr merge --keep-branch` no longer waits on origin for an answer it does not use. After an auto-merge GitHub
  completes at once, the merge gives GitHub a moment to delete the branch and says the branch is not deleted yet
  when it is still there, instead of blaming a branch protection rule.
- `dev ci --run` reads a quoted workflow value followed by a comment (`UV_LOCKED: "1" # note`) without its
  quotes, so a step sees `1`, as on CI.
- `dev ci --run` keeps a variable or a `cd` set inside `$(…)`, `( … )` or one element of a pipeline in that
  subshell, as the shell does: `LOG=~/.bashrc; X=$(LOG=pytest.log; echo); pytest > "$LOG"` now blocks the
  evidence instead of running into `~/.bashrc`.
- `dev pr merge` never deletes a long-lived branch: the default branch, `develop` and the other permanent branches,
  and any branch the delivery policy names in its branch model or release flow stay here and on GitHub. The merge
  says the remote branch was deleted only once origin no longer has it. `dev branch prune`, `dev branch clean`,
  `dev release` and the nightly cleanup keep the branches the delivery policy names too.
- `dev docs check` reads the same files with markdownlint, lychee, Vale and the diagram check: the files git shows
  (tracked, or untracked and not ignored), without dot folders, dependency and build folders, and test fixtures.
  It prints this rule first, so a gitignored folder of generated Markdown no longer fails the check, and named
  folders get their diagrams checked too.
- `dev docs check` no longer stops with an `OSError` traceback: a long list of files runs in parts that fit the
  system's argument limit, and a linter that cannot start fails the check with its name, the reason, and how to
  reinstall it, while the other linters still run.
- `dev ci init` gives a `node --test` script that names its files (`node --test test/*.test.js`) its reporter
  flags before the files, so it writes the JUnit report.
- `dev ci audit` reads `npm install -g` as the shell does: the value of an option such as `--prefix "$dir"` and a
  line continuation are no packages, and `pkg@${VERSION}` is pinned. `curl --retry` in a download step no longer
  counts as a test retry.
- `dev config repair` no longer crashes when two repairs run at once, as they do when several sessions start
  together or a repair's own write fires the settings hook of every open session. One repair runs at a time on a
  Mac; the next one waits, then compares what the first one left. Each skill copy is built in a private folder and
  renamed into place, and a backup that another process already rotated out no longer stops the rotation.
- A repair that wrote nothing, because the settings already held devkit's values, no longer logs them as
  repaired.
- `dev doctor`'s "no project switches devkit off" row reads a project's `disableAllHooks` as Claude Code does:
  any value but `false` at the top level counts, and one nested in another object does not.
- `dev config` names the right fix for user settings that are JSON but not an object: make the file an object,
  then run `dev install --only claude`. It no longer suggests `dev config repair` or `dev config edit`, which
  cannot fix that file.
- `dev config unlock` says so when it could not remove the managed-settings file: the lock is still on, devkit's
  hooks are in both settings tiers, and it prints the command that removes the file.
- The first commit of a new handoff repository that `dev install` creates leaves out a team policy file that no
  Mac could load and a file over the handoff size limit, as `dev sync` does.
- A background command's record that its writer could not finish (the process ended before the record was in
  place) no longer leaves a temporary file in the call ledger forever: the cleanup of ended calls removes it once it
  is older than a kept record lives.
- Claude Desktop's helper processes (`Claude Helper.app`) no longer read as agents, and an agent whose program file
  an update deleted while it runs still reads as one.
- In Claude Desktop's Code tab, `dev progress start`, `dev progress step`, `dev crew ask --decision` and every other
  command that changes the run work again, for the tech lead and for crew members. devkit did not recognize Claude
  Code there, because the app runs it from a folder whose path has a space in it (`Application Support`), so each
  such command was refused with "devkit could not tell which agent process runs this call." devkit now reads a
  process's program path whole, from the kernel.
- The cleanup of calls that ended without their session reaches every session folder alike when the call ledger's
  folder holds many thousands of names: the folders listed first no longer wait thousands of cleanups for their turn.
- A background command's record of its call is written whole before anyone can read it, so a `dev watch --wait` or
  another read that a background command starts no longer loses its caller when another command reads the records at
  that moment.
- A crew lane's stop no longer closes a step on evidence the lane gave before it took that step. A step that joined
  the lane from its member's queue, or came back to it after a reopen, stays open when the lane stops without working
  on it since, and the member's next lane takes it. Before, a passing mention in the report or an earlier
  `dev progress step` closed it as done, so a new launch of the member found no step, and `dev commit` in a resumed
  lane refused its files: "your crew lane runs no step."
- A step given to a lane by its launch description goes to the member's next launch once that lane has ended, as
  the crew guide says; a resume of the ended lane still takes it. `dev progress assign` to the launch description
  of a lane that has already ended says so. Before, only a launch that named the step took it.
- A follow-up launch (one that names a finished step) takes a step given to its member after it started, when it
  is the member's only lane and free. Before, the step waited for another launch.
- `dev progress begin` refuses a member's step that waits for a decision the developer has not answered, and names
  `dev crew decide` and `dev crew withdraw`. Before, the step ran while the developer was still asked.
- A launch whose description names a step by one shared word (`Tank: build the api`) no longer takes a later step
  with that word (`api-orders`) as its own once the first step closes: it joins the lane, and the member is told to
  close it with `--step`.
- A reviewer's `dev progress step` without `--step` is about the one review its lane runs. Before, it said the lane
  ran no step.
- `dev crew brief --step` assigns a step nobody was given to the briefed member, so the launch holds it. The
  RACI and scope checks of `dev progress assign` apply; when the assignment is refused, it prints no brief and says
  why. The brief's record command names the step (`dev progress step "…" --step "<step>" --check "…"`).
- `dev crew owner` and the holder check of `dev commit` read a lane's files in the checkout each of its steps counts
  in. A lane whose reviews count in two worktrees held both scopes in the first one only.
- A Claude Desktop Code-tab session no longer reads as started by another session when an older Code-tab session's
  record holds Claude.app's pid, so its prompts still count as the developer's. A session started from any
  session's shell is still nested.
- `dev du` measures each Colima profile on its own: its status, its disk on the Mac, and, for a running profile,
  what its virtual machine uses. Only running profiles count as space to return to macOS, so stopped profiles'
  disks are no longer reported as free space that the trim gives back.
- `dev du` lists each stopped profile other than the default one as a `check first` plan item. The item says that
  deleting the profile deletes its containers, images and volumes, and gives the `colima delete -p <profile> --data`
  command to run yourself. `dev free` never deletes a profile.
- The Colima section points only at plan items the plan shows, names the profile Docker's numbers come from, and
  says when devkit measured Colima. `dev du` measures again instead of showing a report that an earlier version
  cached.
- devkit's hooks no longer run past the time limit the agent gives them, which made Claude Code and Codex stop them
  and skip what they do for that event. Each hook run now has a time budget, its limit less a margin: every wait for
  a busy session record ends by its deadline, and what keeps devkit correct (a call's identity and lane, a crew
  member's binding to its step, and the checks that send a turn back) runs first. Bookkeeping that the next hook
  does again (the reconciler, continuity, the shell prompt's facts, the status block's record, message delivery)
  waits for a hook with time to spare once half the budget is spent, and the hook log says once what it skipped.
- A crew member's link to its lane and step is made more often under load: the hook that makes it waits for a busy
  session record for most of its time budget, before any bookkeeping, instead of 2 seconds. One that still cannot
  be made is recorded (`crew.bind-dropped` in the audit trail) and made by the session's next hook, also when the
  member has already stopped.
- A hook that the agent stops at its limit is now recorded with the session it ran in.
- Hooks read a large crew run faster: a run's messages are no longer copied whole on every read when they need no
  upgrade (each body is still checked against its digest), and the audit trail reads the run once while it is
  unchanged instead of once per record.
- `dev doctor` no longer reports every Codex plugin as missing (`0/11 enabled`) when `codex plugin list` is slow:
  it reads `codex plugin list --json` once per binary, devkit's own plugin from its marketplace alone (no wait on
  OpenAI's catalog), and says "could not read" or "remote catalog unreachable" as a warning instead. A cold doctor
  run waits for the catalog once, not twice.
- `dev doctor` and `dev install` tell plugins OpenAI withdrew from its catalog (such as `finances` and `sites`) from
  missing ones: the doctor row says `dev ext remove`, and the install no longer tries to add them.
- `dev doctor` no longer rewrites Codex's live copy of devkit's marketplace to check it: it builds the copy in
  devkit's temporary folder.
- `dev doctor` checks the devkit plugin folder Claude Code really reads (`Read from:`), not an unused cache copy.
- `dev ext outdated` reads the version of the plugins that live inside `claude-plugins-official` (frontend-design,
  commit-commands, claude-md-management, claude-security) from their own `plugin.json`.
- `dev ext outdated` exits with `1` only when an upstream could not be reached, a pin is off its default branch, or
  a plugin was withdrawn from its catalog. Entries with nothing to compare by design, such as a marketplace entry
  without a version, are listed as not comparable and no longer make every run fail.
- `dev doctor` and `dev install` show the Claude Desktop extension with the text Desktop's status gives, so a
  different build of the same version reads as a different build, no longer as `26.12.0 (this checkout is 26.12.0)`.
- `dev desktop status` reads the devkit extension that Claude Desktop 19 installs, whose record keeps no version: it
  takes the version from the unpacked `manifest.json` and compares the installed build with this version's bundle,
  so a reinstall under Desktop 19 no longer reads as not current. An install of the same version from another build
  names that build's bundle (`26.12.0, a different build than …`) instead of saying the checkout is that same version.
- A turn that ends with no text is no longer scored by the text it said before a tool call. Since Claude Code
  2.1.339 an empty final message means the turn had no text, and Codex sends null for it, so the status block,
  role, language, Progress and auto-mode You rules, a crew member's report check and the development-turn test
  read the transcript only when the host leaves the field out. A development turn that ends with no text is
  recorded as a status block miss and reminded at the next prompt, never sent back; a crew member that ends with no
  text still has no report.
- `dev --help` lists `dev bug`, `dev visual` and `dev mcp`, the session coordination verbs and `dev progress note`,
  and no longer shows `ci init` as a command of its own. A test compares the overview with the parser, so a new
  command cannot ship without its line.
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
- An MCP server's `env` reaches Claude Code and Codex: `dev install` and `dev ext add` pass it as `-e` and `--env`.
  Before, both dropped it.
- A capture driver that fails no longer leaves its design detector running: devkit now finds the detector by the
  run's folder in its environment after the driver has ended, and never stops another process that took the
  ended driver's process id.
- `dev visual verify` gives advice that works when the picture before is on another Mac: a finding found again
  only by its old position asks the reviewer to look at the new capture before accepting it, and a comparison
  that cannot read the picture before points to `dev visual verify`, which needs none, instead of a new capture
  of the page as it is now.
- A question from a crew member that had ended, which nobody waits on any more (moot), is told to the tech lead and
  closed once, instead of coming back every minute with a rewrite of the run and a new audit record each time.
- Once a hook has spent half its time budget, crew messages wait for the next hook instead of being delivered
  late. A message the agent was shown at that moment comes back once more; none is lost.
- A Codex SessionEnd hook keeps to its own 3-second limit: each agent's hooks get a time budget from that agent's
  own limits, not from the longest limit either agent gives.
- The retry of a crew member's dropped link to its lane no longer deletes a record it cannot read, and leaves its
  folder alone when that folder is a symbolic link.
- `dev` asks the developer an interactive question only when no parent process could be an agent: a parent whose
  program the system could not confirm now counts as one.
- `dev ls` no longer cuts two long names to the same text. A name too long for its column keeps its
  repository name whole and shortens its owner (`acme-in…/kit-consulting`, `firefly…/kit-consulting`); a
  wide terminal shows an `owner/name` alias without repeating the name; `dev ls --all` shortens the
  portfolio's names the same way.

### Security

- CI scans the filesystem with Trivy 0.76.2, whose image is rebuilt with fixed `musl` and `libcurl` packages.
- `dev impeccable` runs only the impeccable skill's verbs, except the ones that wire hooks or connect a service, plus
  `logout`, and refuses `--trust-hooks` on any verb. The engine's other verbs, among them `hook-admin`, `skills`,
  `link`, and `agent-lines-refresh`, could wire hooks into your agents' settings, link skills, or sync with a service
  outside devkit. A refused `hooks` or `designer` says why.
- Only an explicit `0` or `false` that you set in your own terminal, in `IMPECCABLE_HOOK_DISABLED` or
  `IMPECCABLE_NO_SWITCH_SYNC`, turns hook wiring or switch sync back on for `dev impeccable`. In an agent's session,
  and for an empty value, devkit's opt-out stays.
- `dev impeccable` refuses `install`, `update`, `hooks`, `login`, `loop`, and the `switches` verbs for every caller:
  they install or update impeccable outside devkit's pinned copy, wire its hooks into your agents' settings, sign in
  to its account, or sync its switches. devkit installs and updates impeccable itself.
- The engine runs with its hook wiring and switch sync turned off, and with `DO_NOT_TRACK=1`; your own
  `IMPECCABLE_HOOK_DISABLED` and `IMPECCABLE_NO_SWITCH_SYNC` still win. Codex sessions now turn off impeccable's
  telemetry, update check, and switch sync, as Claude Code sessions do.
- `dev doctor` reports an Impeccable sign-in kept in `~/.impeccable/account/`, since a signed-in engine starts
  background workers that write your agents' settings and upload DESIGN.md. Run `dev impeccable logout` to sign out.
- The Playwright that `@playwright/cli` 0.1.25 brings no longer bundles versions of `hono` and `@hono/node-server`
  with published advisories, and its local trace server refuses WebSocket connections from other sites and pages
  that try to frame it.
- The `modern-web-guidance` skill no longer sends Google usage data: devkit adds `--telemetry=false` to every call
  of its pinned package, so the agent's searches and the guides it reads stay on the Mac. Run
  `dev install --only skills` to get the new copy. Skills and plugins describes how to turn it back on.
- The first push of a new handoff repository, which `dev install` makes, refuses a commit that publishes a team
  policy file no Mac could load, as every `dev sync` push does. It names the file and the reason, and `dev sync`
  pushes once the file is fixed.
- The skills step does not link a skill folder that holds `.claude-plugin/`. Claude Code would load that folder
  as a plugin, with its own hooks and MCP servers outside devkit's catalog. The step names the folder in a
  warning.
- devkit reads which program a process runs from the kernel (its whole argument list, the path it was started from
  and its executable) and never by trying words of its command line on disk. An empty file planted where the first
  word of Claude Desktop's program path would be (`~/Library/Application`) no longer hides the Code tab's Claude
  Code, so a `claude -p` that a crew member starts there reads as nested and its prompts never count as the
  developer's.
- A Claude Desktop session that an earlier devkit recorded under Claude.app's process claims its own Claude Code
  process again at its next prompt or shell call, so a `claude -p` that a crew member's shell replaces itself with
  reads as nested too.
- A session counts as another's parent only while its record's process is still the one that started at the recorded
  time, not another process that took its pid.
- A devkit hook that a crew member's tool call runs (`dev hook prompt`, `dev hook pre-tool`, `dev hook
  session-start` with a payload the member wrote), or that the call's shell replaces itself with, acts as no session:
  it settles none of the developer's escalations, gives no call the tech lead's identity, and takes no session's
  process or run over. A Claude Code hook must also run below its session's agent process. Each such run is recorded
  as `caller.hook-refused` in the audit trail.
- A process that only calls itself `claude` or `codex` (`exec -a claude`) no longer counts as an agent: devkit reads
  the path the process was started from and its executable from the kernel.
- The pin of a background command's call stays while the command runs, so a hook that the command starts after its
  call closed still reads as inside that call.
- A session record that another session id took over gets its process back at the session's next prompt or
  main-session tool call.
- A session started from another session's shell reads as nested, and so never settles the developer's
  escalations, whatever time zone it runs in: devkit compares the kernel's record of when a session's process
  started, not a start time that `ps` prints in the caller's time zone. The same holds for the check that a Claude
  Code hook runs below its session's process.
- A devkit hook that a crew member's tool call runs with a `TMPDIR` of its own, or with `HOME` spelled another way,
  still acts as no session: the call pins live in the temporary folder the system gives your account, which no
  environment variable moves.
- That holds for `DIRHELPER_USER_DIR_SUFFIX` too, which macOS would add to that folder's name: devkit asks for the
  folder without it, and takes only an answer of the form `/private/var/folders/…/…/T`; with any other, the pins stay
  in devkit's own state folder.
- A shell call that goes out without its call token (its session record was busy) still pins its shell, so a hook it
  runs acts as no session too.
- Only a real executable named after an agent proves one: a process started from a link named `claude` or `codex`
  is no agent. An agent whose program file an update deleted while it runs reads as one devkit cannot confirm, so
  its hooks act as no session until it restarts.
- A devkit hook with no agent among its parent processes acts as no session, on Claude Code and on Codex: a process
  that a crew member's call left running (backgrounded, or forked twice) can no longer register a session or settle
  the developer's escalations from outside every tool call.
- From a command, devkit takes off only the stamp its own hook wrote for that call, compared word for word: shell
  code shaped like the stamp (a function named `dev` hidden in it) now stays in the command devkit keeps and in the
  crew gates' receipts, so a receipt never shows a `dev sec scan` or a `dev progress step` that did not run.
- A hook whose origin devkit cannot check (the system's process records fail) acts as no session and is audited as
  `caller.hook-refused`, instead of acting in the session its payload names.
- devkit checks where every hook runs, also when its input names no session: no input, an empty object, JSON that is
  no object, or text that is no JSON. Such a hook run from a crew member's tool call could otherwise act as the
  session it inherited, and a `dev hook session-start` there took over the main session's process and its run. A
  refused hook now also drops the session it inherited. A hook whose input is no JSON object no longer logs a hook
  error.
- A pin that is no regular file (a FIFO, a folder or a link left at a pin's name in the call-pin folder) no longer
  makes every hook wait until its time limit. devkit reads pins without waiting and without following links, treats
  such a pin like one that holds no text (a hook reads as inside a tool call while it is new), and removes it once it
  is ten minutes old, or dated more than ten minutes ahead.
- `dev sync` checks a team policy file under any letter case. macOS reads `policy/audit.json` from
  `Policy/audit.json` or `policy/AUDIT.json` too, so a broken file under such a name was committed and pushed, and
  every Mac then loaded it as its team policy and withheld all audit text. A sync now holds it for repair, and a push
  refuses a commit that has it, naming the file, the reason, and the repair.
- `dev handoff-import` commits through the same guards as `dev sync`: a file over the size a handoff file may have
  stays on this Mac, and an import that finds the handoff repository busy leaves its files for `dev sync` instead of
  committing without the lock.
- `dev handoff-import` skips a document whose path in `docs.txt` would leave the initiative's `docs/` folder (a `..`
  part, a leading `/`, a backslash, `?`, `#`, `%` or a control character), and says which line it skipped.
- The GitHub CLI, Homebrew, the Azure CLI, the Google Cloud CLI, and tools that follow `DO_NOT_TRACK` no longer send
  usage data from Claude Code sessions, the commands Codex runs, or your shell. Codex's commands also get the
  scanner opt-outs Claude Code already had (Trivy, Semgrep, Syft, Grype). Run `dev install` and open a new terminal
  to get them. Claude Code's own telemetry stays as Claude Code sets it.
- The Chrome DevTools MCP server no longer sends usage statistics or checks for updates, and the Angular CLI MCP
  server sends no analytics, in either agent. Servers devkit registered before still count as devkit's, so
  `dev install` updates them.
- `install.sh` runs every Homebrew command, Homebrew's own installer included, with analytics off, and turns
  Homebrew's analytics setting off once Homebrew is in place.
- `dev visual scrub` names the Mac a record's agent session names before it trusts this Mac's own evidence, so a
  picture this Mac also holds, which may have been synced or copied in, never names this Mac for a capture another
  Mac took.
- A browser run of `dev visual` accepts a folder from its caller only when devkit made it for that run: new, empty,
  owned by you, and below the temporary folder or devkit's own folders. Stopping the run finds its processes by that
  folder, so a shared folder such as your home folder could have named processes the run never started.

## [26.11.28] - 2026-11-23

### Added

- Work on Vue, Svelte, ASP.NET Core, SwiftUI and Android asks the agent to load that stack's skill:
  vue-best-practices, svelte-core-bestpractices, dotnet-webapi, swiftui-pro, android-permissions-security and
  jetpack-compose-performance, pinned at reviewed commits. Next.js work points the agent at the docs Next.js ships
  with the installed version (`node_modules/next/dist/docs/`) instead of a separate skill.
- A `mobile` skill for iOS and Android apps; the Mobile engineer loads it with the platform skills instead of only
  the web design skills.
- The backend skill covers .NET, Go, Rust and Ruby. Their route code, migrations, and web or database dependencies
  require it, and Rails and EF Core migrations on Postgres require the Postgres skill.
- `dev bug drop --old-format` drops every report an older devkit queued, which can never be sent, and lists them.
- `dev task show` and `dev task history` find a closed item by a part of its title, and list each matching item with
  its command when the part names several.
- `dev progress start` and `dev progress add` list the steps that are ready for the crew, with the member the RACI
  makes Responsible for each step's declared kind of work, and say to launch them in parallel when crew slots are
  free.
- `dev test` runs the project's declared test command (the delivery policy's `test_gate`, the CI step, the
  `package.json` script) before inferring one; `--json` and `plan` give `source` and `declared_by`. `--listed`
  (config `test.listing`) selects test files from the runner's own listing, cached.
- An approver's `dev progress step --approves "<step>" --check "✓ …"` closes a step that ended unverified, as a
  review step's ✓ does, and says why the step was unverified.
- The Stop hook reminds the agent when its status block asks you to approve or decide while the work runs in auto
  mode: a bullet that names a decision (D2) or offers options (A or B) always counts; approving something only you
  can do on your account ("approve the GitHub OAuth app") does not.

- Change fragments: in a repository with a `changes/` folder, each branch writes its CHANGELOG lines in
  `changes/<branch>.md` (its name with `/` as `-`) instead of editing `CHANGELOG.md`, so parallel branches no longer
  collide on it. `dev release` on a `release/`, `hotfix/` or `integration/` branch writes every fragment into that
  version's section of `CHANGELOG.md`, in Keep a Changelog order, and removes the files; on the default branch it
  refuses while a fragment is left. `dev ci --run` and `dev ci --mark-passed` fail a branch that edits `CHANGELOG.md`
  outside a release branch, and a fragment or file in `changes/` they cannot use, naming its file and line.
- Change fragments: in a repository with a `changes/` folder, each branch writes its CHANGELOG lines in
  `changes/<branch>.md` (its name with `/` as `-`) instead of editing `CHANGELOG.md`, so parallel branches no longer
  collide on it. `dev release` on a `release/`, `hotfix/` or `integration/` branch writes every fragment into that
  version's section of `CHANGELOG.md`, in Keep a Changelog order, and removes the files, and refuses a version that
  is already tagged; on the default branch it refuses while a fragment is left. `dev ci --run` and
  `dev ci --mark-passed` fail a branch that edits `CHANGELOG.md` outside a release branch, and a fragment or file in
  `changes/` they cannot use; the error names its file and line number. devkit takes its own CHANGELOG lines from
  fragments from this release on.

### Changed

- CI installs pinned Vale and markdownlint-cli2, checked against their release checksum, so the generated-documents
  docs check runs in CI.
- `dev progress assign --scope` refuses a secret, a URL or remote, a `..` segment and a path outside every checkout
  other than this project's handoff plans folder and the member's own scratchpad, with `dev crew delegate`'s rule.
- When devkit refuses a command on purpose, it exits 2 with `dev <command>: <the reason>` and a `fix:` line on
  stderr, instead of a devkit bug notice and a bug report. When another devkit process holds the record the command
  needs, it exits 75: run the command again. devkit's own bugs still exit 70. Troubleshooting lists every exit code.
  `dev ext ack` follows it: 75 when the acceptance list is busy, 2 with the reason when the list cannot be written
  safely.
- `dev ci audit --fix` sizes each job's new `timeout-minutes` from its last 20 successful runs on GitHub: 1.5 times
  the longest, rounded up to 5 minutes, never below the policy's `job_timeout_minutes`. Without readable runs it
  writes no number and says why.
- Now lists this Mac's runs before other machines' runs in each state. Copying a command says _Copied. Run it in
  your terminal._; copying a path says _Copied the path._
- `dev stubs -p` and `dev test -p` find the one project instead of inspecting every checkout on the Mac first.
- `dev gc` removes the Vale configurations of devkit copies that are gone.

### Fixed

- Outside bypass mode, a plain `dev` call goes out exactly as written, so an allow rule such as
  `Bash(dev progress:*)` or `Bash(dev crew:*)` runs it without a prompt. devkit names its caller from the call's own
  shell (facts the kernel keeps and a pin), and makes no permission decision.
- `dev sec scan` lists the Semgrep findings the repository reviewed (`REVIEWED_DISPOSITIONS` in
  `scripts/security_corpus.py`, as committed) as reviewed and exits 0 when only those remain, as CI's gate does; it
  skips `node_modules`, `.venv`, `build` and the other skip folders at any depth in the trivy stage.
- `dev commit`, `dev crew owner` and `dev watch` no longer stop as a devkit crash when devkit cannot tell which crew
  lane calls them or refuses a step change: they refuse with the reason and what to do.
- A crew member's `dev progress step` no longer starts the tech lead's next step or calls the review of its own work
  `your step`. A review never goes to a member whose work it follows, directly or through other steps and across
  reopens: `dev progress assign` refuses it, none of that member's lanes takes it from the queue, a new launch of
  that member does not take it back when it ended unverified, and a lane whose description names no crew member
  takes no review.
- A verdict covers only the work it saw. A member's `--approves` ✓ given before a step was reopened and reworked no
  longer closes the reworked step or dates it before the rework, and a review's ✓ no longer closes or approves work
  redone after the review took it: the tech lead is told and the review is flagged for recheck. A reopen drops the
  verdicts members still hold on the step, and a verdict still counts when the author's lane stops later without
  working on the step again.
- A member who ran any earlier version of a reopened step can no longer approve it.
- `dev crew delegate`, `decline` and `withdraw` save their change and its notice together, or refuse the whole command
  with nothing saved; a retry no longer adds a duplicate step.
- `dev progress assign` refuses a review with a clear message, not a traceback, when the crew roster cannot be read.
- A member can close a step from its brief while its lane holds a step that only joined from the queue; the joined
  step goes back to the member's next lane. A step the launch does not name waits its turn, and the refusal says so.
- A reviewer launched for two reviews it names fully takes both, and its report closes both; one launched as
  "Seraph: review" no longer takes a later review that shares only that word.
- `dev progress begin` on a member's blocked step sends it back to its lane, or first in that lane's queue, instead
  of running it next to the lane's other step.
- `dev progress assign` says where a scope counts: only in the worktree its paths name, or in every checkout. The
  commands a scope clash suggests put every glob in the worktree and name the member by id. `dev crew owner` and
  `dev crew next` show the checkout a bound scope counts in, and `dev crew next` names the step a resumed lane runs.
- `dev commit` in a crew lane counts the lane's files in the worktree its scope was given for, so a member no longer
  commits another member's staged files in another checkout; `dev test` takes the same files.
- The crew gates accept a `dev progress step` piped into `tail` once the lane recorded it, and keep the hidden exit
  code in the audit trail.
- `dev test prove` proves a project installed as a built copy (`uv sync --no-editable`, `pip install .`); when it
  cannot, it names the package and says how to make it provable. It no longer takes a fake class's `test_…` method
  for a changed test.
- `dev test` runs Playwright specs with Playwright, including specs that take `test` from a local fixtures file, and
  no longer sends Vitest tests to Playwright under `testDir: '.'` or a commented-out `testDir`. Angular unit-test
  builder specs run through `ng test`, and Angular `include` patterns are matched against file names.
- `dev test prove` says it proves the change only when the run without the change recorded where it imported each
  file from, and says `cannot be proven`, naming the file, when a changed file came from the checkout. It counts only
  the tests whose own text changed and those that call a changed helper, counts `it.each` cases, and ends a
  JavaScript test at its call's closing bracket.
- `dev test` selects the tests that walk a source folder or quote a changed file's path, splits a list of tests passed
  as one shell word, forgets a last failure in a file that is no longer a test, keeps a unit test that imports only
  Playwright's types with vitest, and a partial CI rerun stops all its processes at its limit.
- `dev test --since REF prove` applies `--since`, as do the other options written before the subcommand. A
  production module named `test_…` outside pytest's `testpaths` or `python_files` is no longer run as a test, and a
  nested Python project's tests no longer run inside the outer project's pytest run.
- `dev ci audit` no longer says jobs skip draft pull requests when the skipped jobs never run on a pull request, and
  `--fix` no longer adds `ready_for_review` there; when it leaves a draft gate to you, it says to add the type.
- `dev ci --run` stops every process of a step that passes its time limit, or that you stop with Ctrl-C (also a
  second Ctrl-C), SIGTERM or SIGHUP, then exits 124, 130, 143 or 129. A timed-out suite no longer runs on in the
  background writing the step's log.
- `dev docs check` passes the plans and design notes devkit writes: titles with a colon, tabs or line separators are
  written as valid YAML, Vale no longer checks a plan's record fields as prose, an adopted note's own `#` title is
  not counted twice, and a file Vale stops on is named with its line and reason. A branch checkout's docs check no
  longer changes the Vale configuration your installed devkit uses.
- The Stop hook's `dev plan revise` reminder works from any folder: `dev plan revise`, `approve` and `supersede` take
  a plan's path in the handoff repository (`plans/…`).
- `dev sec scan .` outside a checkout scans that folder instead of crashing; a project not on this Mac is refused
  with the `dev clone` command.
- `dev task done` and other item changes no longer crash or report an item as gone when the pull before them, or
  another Mac during the push, moved it.
- Two Macs that each record a lesson's third repeat no longer get a conflict warning and two automation items: the
  sync keeps one, keeps a duplicate someone already started and names both, and numbers the repeats in order.
- Work items keep only the sections that have text, and `dev task show` hides only the templates' own unfilled
  lines, never lines you wrote in italics or boxes you checked.
- Skill rules no longer fire on look-alikes: a Unity or iOS `…Controller.cs`, a `spec/` folder outside Ruby, a Go
  module's `// indirect` requirement, Block's goose agent, or TypeScript that resembles .NET, Rust, Ruby or Nuxt
  code. Rules read an option written with its value (`-dir=db`), and no content pattern backtracks on large files.
- `dev test prove` records what the run without the change imports as it runs, from every thread, by file identity,
  and counts a changed data file read from the copy. A patched `sys.modules`, a checkout path in another letter case, a
  flat-layout built install, or a Python child that skips the record (`-I`, `-E`, `-S`, a cleared `PYTHONPATH`, behind
  `env`, `NAME=value`, `sh -c` or `executable=`) no longer lets a test count as proven; only the test files that start
  such a child lose their proof. It restores a changed helper inside a test module whole, so a test the change never
  touched no longer crashes on the helper's old signature and counts as proof.
- `dev test prove` undoes a test-module hunk that both edits a helper and adds one line by line, or calls that file's
  tests `cannot be proven`, and counts a helper added to a test class as changing only the tests that call it; a file
  whose only change is a helper no test calls is left out. The import recorder finds a Python child behind a runner
  that starts a shell or `env` (`timeout 30 bash -c "python -I …"`), and no longer flags the words of `echo` or
  `printf`.
- `dev test prove` rebuilds each helper changed inside a Python test module from its own base text,
  matched by class and name, and checks the result; a test that reads a name only the change's helper edit gives cannot
  be proven, and a helper the test framework calls (`run`, `__init__`, a `name=` fixture, `pytestmark`, `load_tests`,
  a pytest hook) reaches every test.
- `dev test prove --isolated-imports` keeps a checkout's evidence on a busy machine: the snapshot is bounded by its
  number of files and bytes, never by time.
- `dev ci --run` reads the test runner of a multi-line CI step that runs one test command beside lines that cannot
  change it (comments, assignments, `export`, `echo`, `cd`, `set`), so `--resume` reruns only the failed and affected
  tests, in the step's folder and with its exported variables; the unittest observer wraps that line, never a comment
  or `echo` that names it.
- `dev test` keeps the project's own test command for a bare `pytest` CI step (`uv run pytest` in a uv project),
  `--listed` keeps a unittest module or package that fails to import as a failing test, and `dev test run` keeps a
  pytest id with a space in its parameters, or after a `[` that never closes, whole.
- The crew gates count a piped `dev progress step` by its recorded step only when the lane recorded it after the call
  started; execution receipts carry the time their call started.
- An automatic bug-report flush waits only for a flush of the same outbox: a flush of another outbox no longer makes it
  skip its reports.
- The tech lead's plain `dev` call is no longer refused when you approve it after its tool timeout, or when a quick
  member call or the lead's own background call opens just before its shell starts. devkit registers Claude Code's
  `PermissionDenied` hook, so a call auto mode denies closes at once (run `dev install` to get it); after a denial at
  the prompt, the refusal of a retry says how many minutes remain. A command whose use devkit cannot record says so and
  asks you to run it again.
- A review no longer approves unverified work its author or the tech lead redid after the review began: the step's
  end moves to that close. An author's work after an approver, a review or the tech lead closed its step makes the step
  unverified again when the author's lane stops, and shell writes recorded for read-only lanes and their helpers count
  as work on a step. Held audit records are kept per thread.
- A member's edits for its next step no longer make an earlier step someone else closed unverified again: only work on
  that step counts (its scope in the project's checkouts, files its lanes edited for it, progress records that name
  it). Who closed a step is kept on the step, and a step's scope refuses invisible Unicode characters.
- Each crew lane keeps its scratch files in its own folder, `scratchpad/<member id>-<step>/`, named in its brief and
  created when the lane binds to its step, so two lanes of one member no longer replace or delete each other's files.
  A review's ✓ no longer approves work an idle lane redid before it was given its next step, and editing a file for a
  lane's next step no longer makes the step it just closed unverified again, even when their scopes overlap; `dev
  progress assign` warns when one member's open steps get overlapping scopes.
- A teammate's audit line with a long `dev.config.set` detail no longer makes each team audit query take seconds or
  minutes, and a line an older devkit wrote with bytes that were not UTF-8 no longer stops the daily audit publish or
  `dev audit verify`.
- A crew call denied at its permission prompt keeps its contest audit, and the call ledger's sweep leaves a contest
  flag younger than a minute, or whose call closed within one, and never follows a session folder swapped for a link.
- A `dev` command whose detail, reason, or folder holds bytes that are not UTF-8 is recorded in the audit trail with
  their escapes instead of being left out, and `dev audit show`, `export`, and `--format json|csv` read older such
  records instead of stopping.
- `dev visual capture` asks `npm root -g` again when it prints nothing, fails, or times out, and keeps a good answer for
  the rest of the process; when npm still names no folder, the capture says so instead of reporting the pinned
  Playwright as not installed.
- A capture recorded under a hostname counts as this Mac's only when its user is this user too, and `dev visual
  compare`, `check`, and a finding on an element say where a missing picture or description is, as the other commands do.
- A deeply nested JSON value in a teammate's lesson rule file no longer crashes every hook call (the file is ignored and
  `dev lesson` says why), a deeply nested presence file from another Mac is skipped instead of breaking the dashboard's
  team view, and `dev crew set <member> procedure` refuses nested values instead of writing a team crew file every
  reader then ignored.
- `dev test prove` rebuilds a changed Python test module only when its code outside the tests differs from the base
  inside the bodies of helpers that both sides hold in the same places (a fix in a property getter beside its setter),
  so the run without your change gets exactly the base module with your tests in it, never base helpers mixed with
  the module's other changes. Any other change keeps the module as it is now: a test that fails without the
  production change proves it, and one that passes is `cannot be proven`, named by the module's first difference. In
  a rebuilt module only an assertion failure counts as proof; another error is `cannot be proven`, naming what it
  raised. A module holding a carriage return without a new line is kept, naming the cause.
- `dev test prove` rebuilds only Python test modules. A JavaScript or TypeScript test module whose code outside its
  tests changed runs as it is now without your change: a test that fails there proves the change, and one that passes
  is `cannot be proven`, naming why. devkit's own JavaScript reader could misread where a template literal ends and put
  a base fixture back under a new test, which then read as proven.
- `dev test prove` runs a test that failed on an error once more from a fresh copy, with its own temporary folder,
  and counts that rerun as proof only on an assertion failure: a folder the first run left in the home folder, beside
  the copy, or at a fixed path no longer proves a change the test never reaches. It removes folders a stopped test
  left unreadable one inside another before the rerun, no longer crashes on a read-only folder in the copy, and never
  counts pytest-timeout's `Failed: Timeout` message, in either form, as an assertion.
- `dev visual verify`, `compare`, and the marks, `dev doctor`'s pinned npm packages row, and the packages step ask
  `npm root -g` again when it fails or prints nothing, keep a good answer for the process, and say `npm root -g gave
  no folder` instead of reporting no browser or every pinned package as not installed. Each try waits at most 30 s
  (15 s in `dev setup` and `dev doctor`), a wizard run asks a hung npm once instead of on every change of stacks, and a
  missing npm says to run `dev install --only tools`.
- A deeply nested tool input in a transcript, Codex rollout, or proof receipt no longer crashes the Stop hook, the
  reply canary, the crew gates, continuity, language detection, or the skill checks: the deep record reads as
  unreadable and the rest of the turn is still read. A deeply nested state record or lesson rule file reads as one
  that does not parse, and writers never write over it.
- A file of a step's scope that its lane rewrites while a review of that step is at work counts as that step's rework,
  so the review's ✓ never approves unseen work; a crew lane keeps the scratch folder its brief named after another
  step joins it; `dev progress start` and `add` refuse a step whose name differs from another's only in case, accents,
  spaces, or punctuation; and a step's scope refuses every space character but the plain one.
- The call ledger's sweeps never follow a session folder that is a link, so they no longer delete JSON files in the
  folder it points to; a contested crew call keeps its contest audit however it ends (its result, SessionEnd, expiry,
  or its session gone); the contest flag sweep keeps a flag when the record of closed calls cannot be read; and one
  sweep handles at most 1,000 entries of a folder planted at a flag's name.
- `dev mcp` answers a client message nested too deep with a JSON-RPC parse error and keeps serving instead of exiting;
  an agent settings file, a repository's `package.json`, Codex shell-call arguments, a public issue's JSON block, a
  teammate's audit line, and synced visual records nested too deep read as unreadable instead of crashing a hook or a
  command.
- A run saved with step names that share a scratch folder takes other steps again, a review queued behind another
  on the same reviewer begins when the reviewer gives its verdict on the earlier one, two lanes of one member never
  share a scratch folder, and scopes refuse the Hangul fillers and the blank Braille pattern.
- `dev release` refuses a version already tagged with or without the `v`, writes a blank line after a code block that
  ends a changelog entry, and keeps the changelog's most common line ending.
- Visual messages name another Mac by its machine id (`another Mac (m-…)`) and this one as `this Mac (m-…)`, never by
  a hostname, as the dashboard does, and no longer crash on an older record that names a hostname.
- A visual capture whose browser is slow to start no longer runs past its 90 s bound: the start gets what is left of
  the bound, and a browser that starts after it is closed before it loads anything.
- A visual capture stopped at its time bound no longer leaves its temporary folder behind on a loaded Mac: it waits
  for the browser to exit and stops one that has not exited within 5 s, and it stops a detector still running together
  with the engine it started, so `dev impeccable` no longer keeps the capture alive past its bound. A capture stopped
  by its timeout or Ctrl-C also stops the detector and its engine.
- The ConfigChange hook refuses a settings file with a byte that is not UTF-8 when it sets `DEVKIT_*` variables (it
  crashed and let the change through), and any settings file it cannot read; session start reads a repository's or an
  agent's settings, and a Codex MCP value, nested too deep as unreadable.
- `dev progress assign` and `dev crew delegate` refuse a scope holding a mark that draws nothing (the combining
  grapheme joiner, Khmer inherent vowels, Mongolian free variation selectors, variation selectors), keeping marks that
  show, such as a decomposed accent.
- A crew member's plain `dev watch --wait --for me` takes only that member's events, in the foreground and the
  background, through the call's text pin.
- devkit's call ledger never reads, writes, or removes a file through a session folder that is a link, a FIFO in the
  ledger no longer blocks the hooks or a `dev` command, the ledger sweep reads a bounded number of entries starting at
  a different folder each time, and a contested call writes one audit record even when two processes end it. Its audit is
  written whatever is planted at its claim, and anything planted at a call's contest flag or use mark still counts
  (devkit fails closed). Each sweep starts at a random name in the ledger root, so a flooded root keeps no session
  folder out, and anything but a file planted at a background record is removed.
- A change to `~/.claude/settings.json` that devkit cannot read (a byte that is not UTF-8, text that is not JSON,
  nesting deeper than 64 levels, a path that does not open) is refused, because devkit cannot check the settings it
  manages there; the refusal names the reason and leaves the file as it is, and a deleted user settings file is
  refused and repaired like an empty one. The Claude Desktop extension's fallback server answers a message nested too
  deep with a parse error and keeps serving.
- In a repository with version tags in both spellings, `dev delivery`, `dev release`, and `dev ci init` take the tag
  format from the newest version tag (git lists every `v` tag first), and the release workflow `dev ci init`
  generates also runs on SemVer pre-releases and PEP 440 pre-, post-, and dev releases, one pattern per form, and on no
  other tag.
- The ConfigChange hook refuses (exit 2) a settings change devkit could read but not check (a JSON array or string, a
  hooks event that is not a list, a failure of devkit's own configuration) instead of letting it pass, and the
  PostToolUse hook reads a call's use mark only from its real session folder.
- The ConfigChange hook still refuses a change when its logs, its background repair, or the logs folder cannot open,
  and any error in the check refuses instead of letting the change through. It refuses settings with NaN or Infinity,
  which Node's JSON parser rejects, and `disableAllHooks`, which `dev config repair` now removes. devkit's own hooks
  count only as `dev install` writes them (matcher, type, timeout, no async). Refusals name a value that is not a
  settings object, a number Python cannot read, and a file devkit could not restore.
- A project or local Claude settings file that sets `disableAllHooks` to anything but false is refused and left as
  written, and `dev doctor` names such a file in the current project with the fix. devkit never writes NaN or Infinity
  into Claude settings, and refuses a number past a float's range (`1e400`) like them. When devkit's own settings
  check fails, the refusal says the file keeps the change, a new session reads it, and to run `dev bug report`.
- A settings file Python cannot parse but Claude Code reads can no longer hide a top-level `disableAllHooks: true`
  behind a `false` nested elsewhere: in such a file any value but `false` counts as hooks off. `dev install`,
  `dev config repair`, `dev config lock` and `dev config unlock` fail when they cannot write `~/.claude/settings.json`
  instead of reporting success, and devkit leaves a user settings file it cannot parse (a byte order mark, a byte that
  is not UTF-8, deep nesting, a huge integer) as it is, naming the problem, instead of replacing it with its own keys.
  `dev doctor` never reads a project settings link out of the repository, and never opens a FIFO or a device.
- A crew member's `dev progress step` piped into a read-only filter passes the proofs gate only when its lane holds the
  step that call recorded, with its text and Check, since the call started; the audit trail says the pipe hid the exit
  code, and a call with no start time or an earlier step with the same text is still sent back to run alone.
- The dark theme's red meter fills, run bars and segments have 3:1 against their track.
- The dashboard's ranked bar lists show the focus ring on a focused project name, and a copy button that shows its
  command is named by that command first. Visual reports and `dev visual verify` name a Mac by its name and machine id,
  say when this Mac's own picture before is no longer in its store, and show an old record's hostname only when it is a
  plain short hostname. The copy toast reads `$'…'` as one quoted value.
- A contest of a text call is kept in a flag file of its own, so it never brings a closed call back as open; the
  `calls.text-use-without-result` record keeps its caller; the refusal for a command several open calls run says an
  earlier one may still run; `dev config` says what the permission-denied and compaction hooks do.
- `dev ci --run` keeps its step logs and records per checkout, so two worktrees of one repository can run it at once
  without deleting or swapping each other's logs, and `--resume` reruns only the failed and affected tests of
  devkit's own unit step. It resolves `${VAR:-word}` and `${VAR-word}` log targets, reads a later assignment after a
  `mktemp` one, treats variables set by `read`, `for` or `printf -v` as unknown, and holds `cp`, `mv`, `dd of=` and the
  other writing commands to an unknown path.
- `dev visual describe`, `marks`, `share` and `verify` say a capture's picture or description is no longer in this
  Mac's store when this Mac took it and pruned it, also under this Mac's former hostname; `verify` then compares
  nothing. The visual report replaces a machine id with the Mac's name only where a verification wrote it.
- `dev audit verify` and the daily publish no longer block publishing for good after a redaction pattern is removed,
  the team policy breaks, or devkit changes its cleaning wording: a text difference is a note, while edits to outcome,
  time, actor or keys still fail. It reports a line added to a published copy after the local file ends.
- `dev ci --run` stops a step whose Ctrl-C, SIGTERM or SIGHUP lands while its shell is starting, instead of exiting
  while the step's processes run on.
- The dashboard counts another Mac's run from the summary its presence publishes, quotes every value in the commands
  it builds (a branch name can hold `;` or `$`), draws one amber bar per screen, shows whole commands on a phone,
  reads 24-hour times, and gives the first-run screen's sections their own headings.
- `dev release` refuses a version whose tag the repository wrote without the `v` (`26.11.4`), as it already refused
  one tagged `v26.11.4`, so a repository whose tag format has no `v` cannot release a shipped version twice.
- `dev release` creates, pushes, and names its GitHub release with the tag in the project's format: `26.11.4` where
  the delivery policy's tag format, or the repository's own version tags, have no `v`, and `v26.11.4` otherwise. It
  tagged `v26.11.4` everywhere, so the release workflow that `dev ci init` generates for a repository without the
  `v` never started. `dev calver` and devkit's CI watch name the tag the same way.
- In a repository with version tags in both spellings, `dev delivery`, `dev release`, and `dev ci init` take the
  tag format from the newest version tag: `26.11.3` follows `v26.10.0` and `26.11.2`. They took the `v` wherever any
  tag had one, because git lists every `v` tag first.
- A tag the delivery policy refuses is told in the repository's spelling when the policy names no tag format
  (`Use MAJOR.MINOR.PATCH`), not always with the `v`.
- The release workflow that `dev ci init` generates also runs on SemVer pre-releases (`v1.2.3-rc.1`) and PEP 440
  pre-, post-, and dev releases (`v0.1.0a17`), one GitHub pattern per form, and on GitHub and GitLab on no other tag;
  it ran on `X.Y.Z` tags only. `dev ci audit` no longer reports a PEP 440 tag format as a mismatch with that workflow.

### Security

- A team audit policy that is cut off, unreadable, not a JSON object, or whose `redact` section was rejected no
  longer drops the team's redaction patterns without warning. Until you repair the file, devkit replaces each text it
  would redact with its length, so a token only the team's patterns know never shows in clear. An unknown top-level
  key in the policy (`redcat`, or a policy wrapped in `audit`) counts as broken too, and so does this Mac's own
  `audit.redact.extra` written as a string or with a pattern that does not compile. Audit records keep their action,
  outcome, devkit's own ids, sessions, members, projects and outcome words, and say why their text is missing, so
  `dev audit show --project` still finds them; a refused command or message names the file to repair, and
  `dev audit config` lists its errors.
- Bug reports, the lesson screen and captured hook payloads check for secrets with the team's and this Mac's
  `audit.redact.extra` patterns, not only the built-in rules, through the one screen refusals and records use.
  Lessons are screened again when the patterns change.
- A refusal whose reason cannot be redacted shows a fixed line instead of the reason.
- `dev sync` records a refused team policy push, and a broken policy it cannot move aside, once per file and reason,
  and still warns at every sync. A refused push says to undo the unpushed commits (`git reset --soft @{u}`) or amend
  the commit, since a repair committed on top still published the broken text. A staged deletion of a team policy
  stays staged when a broken new copy is moved aside, and a policy moved aside goes back in place when git cannot
  restore the repository's version.

- `dev sync` refuses to push while any unpushed commit, not only the last one, holds a team policy that no Mac could
  load, and names the file and the commit; the refusal gives its repair (`git reset --soft @{u}`) before its files. A
  broken policy is held with its reason when the handoff repository's own copy is broken too, and a broken new policy
  that cannot be deleted stays out of every commit without stopping the sync.
- Every `dev` command names an unknown configuration key only when it is a short word; a token pasted as a key is shown
  by its length and the group it is in.
- The handoff repository names a Mac by its machine id only: sync commit subjects, audit records, presence files, and
  the project note's refresh and lock lines. Teammates show as `user@<machine id>`; this Mac's own SIEM export still
  finds the hostname it had at each record's time.
- Configuration errors no longer quote what you typed: a wrong value is named by its path, type and length (`work.mode
  must be one of auto, guided (got a string of 40 characters)`), and a name you chose inside a path, such as a job's or
  a Codex profile's, only when it is a short word, otherwise by its length. This applies to every `dev` command's
  error, `dev config set`, `show` and `validate`, the writers, `dev update`, `dev install` and `dev doctor`.
- A crew member can no longer pass a forged tech-lead `dev` command through a decoy shell of a later call, an
  interrupted call, or a busy record of closed calls; a plain `dev` call runs one `dev` command, a second one is
  refused, and a contest holds even when its marker cannot be written. devkit never writes a call's use list or
  contested marker through a planted link.
- A state change under a tech-lead call that then failed, was denied, or was still open when its session ended or was
  killed is recorded (`calls.text-use-without-result`): at once, or at the next session start or `dev sync`.
- `dev crew delegate --scope` refuses anything that is not a path in the repository, secrets and URLs included.
- `dev config set`, `dev jobs` and job runs no longer write a typed key, a job name or a value into the audit log or
  its export: a key you chose shows as `<key of N characters>`, a value by its type and length, and a custom job keeps
  one short id across its records, which `dev jobs show` prints. The session context names other Macs by machine id.
- `dev sync` reads each unpushed commit's policy files from `git log -z`, so a file named `policy/\x01<hex>` can no
  longer hide a broken team policy. `dev audit` and its jsonl, csv, ocsf and cef exports clean records an older devkit
  wrote the same way as new ones, and a scheduled job's audit id uses built-in rules only, so it is the same on every
  Mac and over time.
- `dev audit --publish` and the daily `audit` job clean each line with the rules `dev audit` reads with before
  publishing it, so a typed key, a job name, a whole `jobs.set` detail, a value digest or a secret the redactor learned
  since, held in a line an older devkit wrote, no longer reaches the handoff repository or its git history; nothing is
  published while the redaction patterns cannot load. `dev audit verify` matches a cleaned published line to its local
  line by id, hash and how both read today.
- An audit line nested very deeply in a teammate's handoff copy no longer stops `dev audit --team`, `dev audit verify`,
  the audit publish, or the embargo check of `dev push`, `dev backup` and `dev sync`; it reads as unreadable. A team
  audit policy nested that deeply is rejected as invalid JSON, and redaction stays blocked until it is fixed.
- Audit records devkit 26.11.3 to 26.11.18 wrote for `dev config set` no longer show the value: readers, exports and
  the handoff copy say only the new value's type and length. The handoff copy no longer carries an old line's number
  or boolean that readers hide, or the hidden value of a duplicate JSON key. A JSON file nested far deeper than any
  devkit file, such as a teammate's crew overlay or progress policy, reads as invalid instead of crashing every command
  that reads it.
- An extension an agent accepted stays listed at every session start until you run `dev ext ack` in a terminal; an
  agent's acknowledgment is refused and recorded.
- The bug registry guide says that GitHub's edit history keeps reporter text removed from an issue, and how to have
  it deleted; a test pins that only the registry workflow may write issues.

## [26.11.27] - 2026-11-20

### Added

- `dev ci --run` gives each step the time its workflow allows: the step's own `timeout-minutes`, else its job's,
  else 1.5 times its longest local pass when that is over 30 minutes, else 30. A step past its limit ends with exit
  124, says where the limit came from, and names the `--resume` command with twice the limit.
- `dev ci watch` without `--timeout` lasts as long as the workflows' longest chain of jobs that need each other, at
  their `timeout-minutes`, plus 30 minutes for the queue (90 to 360 minutes).
- A CI job that never started is classed and named with its next action: `not_started` (its annotation), `budget`
  (an account limit: check billing, do not push again) and `workflow_invalid` (GitHub could not start the run). A
  job that has waited 30 minutes for a runner gets one line in the `--wait` stream.
- The audit trail records how devkit knew each caller (`caller.*`), each call's pin (`calls.pin-*`), and state
  changes made through a call's token by commands its text does not run (`caller.token-unlisted-use`).

### Changed

- The crew's coordination rules live in one module whose invariants every change is checked against. A step given
  to a member waits for that member's next free lane and is claimed oldest first, whatever happens to the lane it
  was meant for. A blocked step frees its lane and comes back first once its decision is answered. A lane's files
  are the union of its running steps' scopes, and a resumed member takes its step and can write.
- A member's `dev progress step` without `--step` closes its lane's only running step; with two or more running it
  is refused, and with none it says so.
- A review recorded with ✗ lets the step after it start; the reviewed work stays unapproved.
- The crew gates judge every stop. A member is sent back once per lane life, its next clean report with Check ✓
  passes, and a stop let through with findings approves nothing; the tech lead gets one notice with the findings.
- A launch that names one of the member's done steps and none of its waiting ones is left unchanged; one that names
  a waiting step takes it. A lane that runs no step holds no file: an edit gets advice to ask for a step, and
  `dev commit` refuses its files. `dev crew delegate` starts its step through the same claim rule.

### Fixed

- A crew member's review or approval no longer stays unverified when it reported ✓, on Claude Code and on Codex,
  whose gates now read a member's commands without devkit's own stamps in front of them.
- A main-session `dev` command is no longer attributed to a crew member that has a long or waiting call open, and a
  session started from another's shell (`codex exec`, `claude -p`) no longer acts as that session's tech lead.
- A literal filename no longer overlaps a glob it cannot match, so `docs/crew.md` and `docs/**/bug*.md` can go to two
  members.
- `dev ci watch --timeout 0` takes the derived limit, as 0 meant the default before.

### Security

- Each shell call carries a token that names its caller, and the call's prefix pins it to the process it runs in, so
  a copy of the token is useless to another process. A state change devkit cannot verify is refused, never made as
  the tech lead's. Outside bypass mode only calls that visibly run `dev` carry it, so permission prompts do not grow.
- On Codex, `CODEX_THREAD_ID` decides no state change under the `never` approval policy; where Codex asks, a thread
  names its caller only for the exact command of that caller's own open call.
- Project code devkit runs for you (the steps of `dev ci --run`, the tests of `dev test`, and git hooks that
  devkit's git commands start) runs without the token. `SECURITY.md` lists what remains: code the tech lead starts
  with a raw command acts with the developer's permissions, and its state changes are audited.

## [26.11.26] - 2026-11-19

### Added

- A Claude Code crew launch whose description names none of the member's steps no longer starts with no step: when
  exactly one step waits for that member, the launch gets that step's name and binds to it, and the tech lead is
  told. With two or more waiting, the tech lead gets the exact description that takes each.
- A member whose queued step is assigned to someone else is told: `dev progress assign` sends its lane a notice that
  names the step, its new owner, and the step the lane goes on with.
- `dev lesson review` counts the lessons with no fix and no evidence, which nothing traces to a real event, in one
  line; `dev lesson review --untraced` lists them, one per line, with how to retire one.

### Changed

- On a phone, the dashboard's project page shows its tabs on the first screen: the three most serious health
  reasons with a Show all button for the rest, and one row of figures in place of the four chart tiles. At every
  width, a tab chosen from the stuck tab bar starts the new panel right under the bar; the panel used to start out
  of view, or the page jumped to its end.
- Code comments and four devkit messages say what the code does, in place of the labels of the plans and reviews
  that produced it.

### Fixed

- The bug registry posts each record anew and deletes the old comment, instead of editing it in place, because
  GitHub keeps every earlier body of an edited comment in a public edit history, which still showed the old shared
  voter digests that linked one person's votes across reports. The manual workflow run also posts anew, once, the record of each
  issue closed more than 90 days ago whose comment was ever edited or still uses the older digests, with the same
  votes and counts; a run after that writes nothing.
- A peer box that is not a JSON object is set aside as `<name>.<time>.unreadable`, so delivery starts a new box and
  the hourly sweep goes on cleaning up; a box a newer devkit wrote is kept as it is. The sweep removes the lock file
  of each box and escalation it removes, and a waiter on a removed lock file no longer becomes a second holder.
- `dev ci --run` treats shell redirects (`>`, `>>`, `2>`, `&>`, `>|`) as writes: next to a check, one into a dotfile
  or dot folder of the home folder blocks the evidence instead of overwriting the developer's settings
  (`pytest > ~/.bashrc`). A check whose output is written as root (`sudo tee`, `sudo dd of=`) blocks the evidence
  instead of being skipped as the runner's setup, so its tests no longer go unrun with evidence recorded; a root write
  into a system folder fed only by a download or key unpacking (`curl`, `wget`, `gpg`) is still setup.
- The test guard refuses a detached `dev sync` from any test module, not only the hook tests, so no test leaves a
  real sync running after the suite; it reads the `&` of a redirect such as `2>&1` as part of the redirect, not as a
  background marker.

## [26.11.25] - 2026-11-18

### Fixed

- `dev pr merge` works again: 26.11.24 asked `gh repo view` for an auto-merge field it does not have, so every merge
  failed with `Unknown JSON field: "autoMergeAllowed"`. Only `--auto` now reads the setting, from GitHub's REST API.
- `dev ci --run` blocks the evidence for a check piped into the home folder through `sudo tee`, or into a dotfile or
  dot folder there (`pytest | tee ~/log ~/.bashrc`, whatever the order of the targets), instead of skipping the step
  as setup or overwriting the developer's settings; the same writes with no check beside them are still the runner's
  setup.
- `dev docs check` no longer applies the diagram rules to images in test fixture folders (`fixtures`, `__fixtures__`,
  `testdata`), which tests load rather than readers see, and judges only the folders inside the checkout, so a
  managed worktree, or a checkout under a folder named `build`, `dist` or `testdata`, has its images checked again.

## [26.11.24] - 2026-11-18

### Fixed

#### Crew and progress

- `dev progress begin` refuses a step that is already closed, and gives the lines that add evidence to it or reopen
  it.
- `dev progress step` without `--step` closes only the step you began, never another one whose name shares a word
  with the description, and short step names match their step.
- A plan step whose name holds "and" can be named in another step's `after` clause.
- The crew gates get 6 of the SubagentStop hook's 10 seconds, so a slow gate no longer leaves a member's lane open.
- The crew gates follow background launches, count a member whose stop failed as ended only once its task no longer
  runs, and skip a malformed transcript record instead of turning off.
- Members in two worktrees can own the same files: a scope given as paths in one checkout counts in that checkout
  only, for `assign`, the edit check and its advice, and `dev crew owner`.
- A lane that went stale no longer counts as working.
- A step sent back keeps its lost lane and names the exact relaunch, and a new launch of the member takes over the
  unverified step its ended lane left.
- A resumed member is told the line that gives it a new step.
- `dev crew owner` names the calling member even when its call carries no lane mark.
- A command that two members' open calls typed alike is refused and names both, instead of acting as one of them.
- The call ledger matches whole words, records each agent's process, and judges a Codex call in its own folder.
- A Codex member's work that its rollout records late still counts when it stops.
- The edit check reads a JavaScript regular expression in a Codex member's script as one literal, a slash after an
  object literal or after `++` or `--` as division, and a slash after a block as a pattern whose text it still
  scans, so no call is skipped.
- A run that follows the saved mode, once it is auto, takes the decisions left waiting from guided time.
- A question whose answer approves steps reaches you word for word.
- The crew-slot limit no longer flips back and forth near its threshold, and its notice comes once.
- A hook and `dev watch --wait` no longer report the same item twice.
- `dev crew delegate` to a busy member queues the step for its lane, as `dev progress assign` does; reassigning
  a queued step takes it out of that queue and records it.
- `dev status` shows only this project's issues, not those of a project whose name contains its name.

#### Lessons

- `recur`, `prevent`, `retire`, `anchor`, `supersede`, `release`, and `restore` reach only the lessons of their
  scope, its initiatives, and the global ones, and name the scope of a lesson outside them.
- `dev lesson --search` finds archived lessons too, marked `·archived`, so you can recur or restore them.
- The third repeat of a global lesson opens its work item in the project where it happened.
- Lesson usage counts include this Mac's uses since the last sync, and `dev sleep` merges duplicates from the files
  on disk.
- `dev lesson review` lists the lessons whose root cause is a devkit bug, which belong in the bug registry.
- A one-word command anchor that is a program that erases disks or files, such as `dd`, `shred`, or `mkfs`, is
  refused.
- A flag that skips the checks, or a path in the agents' or devkit's configuration folders, holds a lesson only in
  the fields agents act on, so What happened and Root cause can name what ran.

#### Sessions and handoff

- Each Mac writes only its own part of a handoff note's auto block, so two Macs no longer trade its lines.
  `dev sleep` removes the parts of Macs not seen for 30 days, and a Mac without a machine id writes no part.
- Work item ids have a fixed-width time part, so they keep sorting by time after 2027-12-01; items made in the same
  second sort by id.
- Lock renewal reads each work item again under its lock, so it never writes back an older copy.
- `dev branch` run by `dev sync` no longer waits on the notes lock sync already holds, and a plan revision waits as
  long as the repository lock does.
- Each file a sync set aside gets its own conflict entry that names its kind and project.
- The project map skips orphaned worktrees, and the pull request cache keeps a merged pull request that the newest
  200 no longer list while its branch is here or for 90 days, and writes the cache under its lock.
- `dev sync --finish` reads GitHub again for projects with a branch due for backup.
- The continuity brief reads code spans in double backticks as Markdown does.
- A `release:<project>` claim takes its project from the checkout it runs in, and renews only until one session has
  held it 16 hours.
- A crew member sees only other sessions' metadata in `dev session ls`, `claims`, and `escalations`, and so does
  any caller devkit cannot name; JSON rows with other sessions' words carry the same warning as the text output.
- A busy lock closes its lock file, so a second handoff flusher no longer leaks a file descriptor.

#### Setup and doctor

- `dev doctor` checks that Google Chrome is installed when the Chrome DevTools MCP server needs it, and that the
  `dev` on your PATH is the `~/.local/bin/dev` link to the pinned copy.
- Codex hook trust is judged on devkit's own hooks, so another hook on the same event no longer decides it.
- Setup on a pinned checkout that is on a branch names the checkout to go back to.
- The reply language is read from the user records of Codex 0.167.
- The status block check reads a crew name that opens a sentence before "the" or "a" as a verb, not as a name
  without its role.
- Wizard and consent text wraps only at spaces, never inside a hyphenated word.
- Configuration backups sort and number by time, and the restore hint offers only copies of the file that broke.
- File locks check their file again after locking, and `dev sleep` removes lock files over a day old that no
  process holds.
- Bash completion unquotes the word you typed.
- A skill source's `pin_npx` also catches a quoted or sentence-final `@latest`.

#### Security and privacy

- The bug registry's voter id is keyed per report, so one person's votes can no longer be linked across reports.
- The audit trail records run goals, step names, `dev codex` prompts, crew launch labels, and made-up options before
  a shell's `-c` as their length, and masks a name option whose value holds a space, however it is spelled.
- The public audit context finds its caller as a record does, so a crew member is never recorded as the developer.
- The lesson screen holds eleven more destructive forms, such as a `+main` push, `find -delete`, `dd of=/dev/…`,
  `shutil.rmtree`, and `core.hooksPath=/dev/null`.
- `dev ext outdated` checks that every SHA pin is on the extension's default branch, as `dev ext update` does.
- `dev ext ack` sends a desktop security notice, and every session start for 24 hours shows the last one, so an
  acknowledgment you did not make shows; an accepted extension's audit record is written only once the list is
  saved.

#### Dashboard and visual

- The dashboard's CI rows copy `dev run view` with a `cd` to the project's checkout, so it reads the right
  repository.
- On a phone, the bar of a page's tabs scrolls to keep the selected tab in view.
- `dev visual` stops a redirect of the captured page to another host before the browser follows it, so that host
  gets no request, and a window the page opens follows no redirect.
- The `overlap` check compares text one line box at a time, so wrapped inline text no longer crosses what sits
  beside it.
- A mask's cover is cut to the boxes that clip the masked element, including a `clip-path: inset()`.
- Visual records name your GitHub login, never your Mac's own login, since they sync to the handoff repository.
- Visual record ids keep a fixed width, so they sort by time after 2027-12-01.
- A finding joins its map component however its selector was spelled.
- Stopping a capture no longer stops another run's browser whose folder name starts the same way.
- `dev visual map crawl` loads each page from the app itself, so a page's scripts, images, and fetches on another
  port of this Mac load, and a redirected script imports from where its redirect ended.
- `dev visual map crawl` holds a shared worker's requests to its guards, so a shared worker on a crawled page sends
  no POST and reaches no avoided path.

#### Tests

- `dev test prove` gives each test a verdict from its own result: a module that fails to load, a failing class or
  module setup, or a test that did not run is no longer credited with another test's error.
- `dev test prove` restores helper code changed inside a Python test module, and links setuptools-mapped packages
  to its copy, so the run without the change runs the old code.
- In a crew lane, `dev test`, `dev test plan`, and `dev test prove` take only the lane's changed files and name the
  rest.
- A branch cut from a release or integration branch measures its change from where it left that branch.
- A package without its own environment uses the nearest parent folder with `.venv` or `uv.lock`.
- Plain Node scripts keep the project's Node options and their blast radius.
- A deleted test file's recorded failures are forgotten, and the folders of killed runs are removed.
- Claude runs' logs are kept and pruned under the same lock as Codex's, so parallel runs keep each other's logs.
- `dev test audit` and `dev diagram` refuse an abbreviated option, as every other `dev` command does.
- devkit's own suite no longer starts real background syncs or opens the Claude app or a browser on your screen,
  keeps the variables its Chrome and impeccable tests need and its npm guard across a replaced PATH, reads
  `env -i -u`, `env -S`, and `unset` in launcher options, and runs module cleanups on Python 3.9 too.

#### Git, pull requests, and CI

- `dev pr merge --auto` is refused while checks run that nothing on GitHub holds the merge for, since GitHub could
  merge before they end, and in a repository that does not allow auto-merge.
- `dev pr merge --auto` on a pull request that can merge now does a plain merge with its cleanup, and devkit reads the
  pull request again after `gh` returns: a merge GitHub did at once gets its cleanup and its CI watch, a waiting one
  says what it waits for, and one GitHub did not take fails instead of being reported as enabled.
- `dev pr ready` for another branch's pull request needs local CI evidence for that pull request's head; `--ci-passed`
  counts only for your HEAD.
- `dev commit` and `dev git commit` follow the repository's own commit convention, read from its default branch
  without a call to GitHub: plain imperative sentences where its commits use them, Conventional Commits otherwise.
- In the main session, `dev commit` without paths is refused while a crew member at work holds one of the staged
  files, and names each file and its owner; `dev commit <paths>` commits only what you name.
- `dev push` and `dev backup` hold the embargoed commits of every project, whatever checkout they run in, and hold
  everything, naming the cause, when a project's handoff note or an audit trail file with embargoes cannot be read.
- `dev push` counts a commit as public only when the push target has it, so a commit that only another remote has
  stays held by its embargo; a push to a URL that no remote names counts no commit as public.
- `dev branch ls` no longer marks a branch as merged because an older pull request with the same name was merged.
- `dev ci --run` skips a Linux runner's own system setup, such as `fc-cache`, `ldconfig`, and `locale-gen`, and
  writes into the home folder outside the checkout, each with a line that says why; a pipeline that also runs a
  check, such as `pytest | tee ~/pytest.log`, still runs.
- In `dev ci --run`, a test or a reporting command with a substitution run under `sudo` is a check that runs as
  root, which blocks the evidence instead of being skipped as setup; a here-string no longer reads as a heredoc.
- `dev ci --commands` leaves out workflows that never run on a push or a pull request, as `dev ci --run` does.
- `dev ci status --watch` waits up to 3 minutes for the run of the branch's commit, so right after a merge it follows
  the new run instead of the last finished one, and exits with `4` when none appears.
- On GitHub Actions, a release's tag is watched only when a workflow of its commit runs on tags, so a release turn
  is no longer asked to wait for a run that never comes.
- The end-of-turn CI check counts a `dev ci watch --wait` only when it follows the repository the work went to, by
  its `-p` or the folder it runs in.
- `dev ci watch --wait` lists the jobs of finished runs on GitLab, Bitbucket, and Azure, as it does on GitHub.
- `dev release` releases projects that use PEP 440 versions, such as `0.1.0a17`, and reads such a version in
  `pyproject.toml`.
- devkit's security gate keeps the exact Semgrep rules it ran in its evidence (`rules.yml`, with its SHA-256 and rule
  ids), and `security_corpus.py --rules` replays a scan with them.
- devkit's Semgrep security step runs in a worktree too: it mounts the worktree's shared git directory, read-only.
- devkit's own CI runs its tests in two parts per Python version, so a pull request shows four test checks, such as
  `tests (Python 3.13, part 1 of 2)`, that together run every test file once, with the full git history the
  installer's upgrade tests need; `dev ci --run` still runs the whole suite in one step.

## [26.11.23] - 2026-11-18

### Added

- **Visual reviews with traced evidence: `dev visual` and the `visual-diagnosis` skill.** Agents reviewed screens
  with screenshots nobody could reproduce, in no fixed order, and could not prove a fix. Now every picture is a
  capture (`VC-…`) with the recipe that reproduces it and a description of the screen's elements, every problem is
  a finding (`VF-…`) pinned to a capture and the product map, and a fix counts only when `dev visual verify`
  captures the same recipe again and the problem is gone. A capture takes about a second, runs devkit's checks, axe-core
  4.14.0 and impeccable in an isolated world the page cannot fake, folds duplicate signals, and writes nothing
  before redaction: masks reach every frame and shadow root, gitleaks scans every string, and a page that leaves for
  another host fails the capture unless you pass `--remote`. Scopes run from one screen to a whole product:
  `dev visual screen`, `component`, `journey walk`, `section` and `product`, with a safe crawl (GET only, one origin,
  destructive links and controls never followed). The structure passes find broken or over-budget journeys, orphan
  and dead-end screens, loops, mislabeled links, lost context and inconsistent concepts on the map; decks and PDFs
  get a map of their pages, links and storyline. `dev visual compare` lists the pixels and the elements that moved,
  resized, appeared or disappeared, `dev visual check` reruns the checks on a recipe, and `dev visual report`
  writes an HTML audit report and a Markdown summary for a pull request. Triage scales with
  `signal dismiss --check … --why` and `pass --covered-by`. See docs/visual-diagnosis.md.
- **UI work requires `visual-diagnosis`.** A new `visual` skill rule requires it for `ux`, `frontend`,
  `accessibility`, `design-system` and `mobile` work and for `dev visual` and `playwright-cli screenshot`. The UX
  designer (Sati) captures and critiques with `dev visual` and proves the critique with `dev visual report`; the
  Frontend engineer (Trinity) captures each state and verifies visual fixes with `dev visual verify`.
  `dev crew show` now prints each member's procedure with the commands that prove it.
- **Two settings for visual diagnosis.** `visual.mask` lists the selectors painted black in every capture, and
  `visual.crawl.avoid` the words that keep the crawl away from a link or control.
- **Pinned npm packages, checked by `dev doctor`.** `config/npm-globals.txt` names exact versions (`@playwright/cli@0.1.24`,
  `axe-core@4.14.0`), pinned packages install with `--ignore-scripts`, and a new `dev doctor` row compares each pin
  with the installed version and prints the command that fixes a drift.
- **`dev gc --apply` prunes old pictures.** Pictures older than 30 days that no open finding uses are removed with
  their marks.

### Changed

- **The crew gates owe `dev visual report` only after `dev visual`.** A design step that captured nothing is not
  sent back for a report it never needed.

## [26.11.22] - 2026-11-17

### Added

- **Browser tests require `playwright-cli`.** A new `e2e` rule requires the `playwright-cli` and `testing` skills for
  `playwright.config.*` files, spec and test files that import `@playwright/test`, and `playwright test` runs. The
  Frontend engineer (Trinity) names it in its Browser check, and the QA engineer (Mouse) drives a web UI with it in
  its Hunt. Before, only the global instructions named it.
- **A copy of your devkit configuration before every write.** Each write that changes `~/.config/devkit/config.json`
  first keeps the previous file in `~/.local/state/devkit/backups/devkit-config.json.<UTC time>` (readable by you
  alone; the newest 20 are kept). While the configuration is invalid, every `dev` command names the newest valid
  copy with the `cp` command that restores it. Before, a bad write could lose every key with no way back.

### Changed

- **One rule for auto and guided modes, everywhere.** The global instructions, seven skills, the crew procedures,
  and fifteen docs pages now say the same thing. Auto is the default mode: there the tech lead and the crew take the
  recommended option, record it, and go on. In guided mode, the decisions that are yours wait for you. The status
  block's **You** line holds only what you alone can do on your Mac or account, each open decision in guided mode,
  and in both modes each decision that approves a step.

### Security

- **Skills that run npm packages run the version devkit pinned.** Chrome's `modern-web-guidance` skill and its guides
  call `npx -y modern-web-guidance@latest`, so each search ran whatever npm published next. A source in
  `config/skills.json` can now name `pin_npx`, an exact version per package; the skills step rewrites each
  `<package>@latest` in the installed copy to that version. When the pin is not an exact version, no longer matches
  the skill, or leaves a call of the package unpinned (`npx <package>`, `<package>@next`), the step fails and installs
  nothing of that skill. `modern-web-guidance` runs `1.0.1`.

### Fixed

- **`dev` commands start in about a tenth of a second.** Every command took about 2 s, and 4.5 s for `dev task` on a
  Mac with 100 projects, because finding the project it runs in inspected every project again, with about 25 git
  calls each and a scan of every process's folder, and each command built the parsers of all the others. Commands now
  find their project in the map the last `dev sync` cached, and build the map only when it no longer describes this
  Mac: a clone, move, worktree, or remote change since the sync, or a teammate's project whose note a handoff pull
  brought. `dev status` inspects only the project it shows, and `dev` builds only the parser of the command it runs,
  which halves the cost of each hook call. On that Mac, `dev task` takes 0.15 s and `dev status` 1.25 s.
- **Auto and guided modes behave as the docs say.** In auto mode, a decision that approves a step was answered on
  its own, but an automatic answer never counts as an approval, so the approval stayed owed and nobody asked you:
  such a decision now waits for you in either mode. `dev crew mode auto` now takes the decisions already waiting that
  have a recommendation and approve no step, frees the member that asked, and lists what it took. `dev progress
  start --replace` keeps a mode you set for the run. An invalid `work.mode` reads as guided, so decisions wait for
  you, instead of refusing them. The session start says the current mode, and tells the tech lead to ask decisions
  first only when this session's own decisions wait for you, never in auto for decisions it records itself. The
  continuity brief after a compaction shows the mode the run follows, and a decision or ready-step notice is never
  marked as told without being delivered.
- **The crew gates work in a session started in your home folder.** In a Claude Desktop session or a terminal opened
  in `~`, every proof a crew member ran in its repository (`cd <repo> && dev test`) read as outside the repository,
  so its step closed only on the tech lead's evidence, while the stubs check, the checks of its changed tests, and the
  check of files its shell wrote were skipped, so unfinished work passed. The gates now read proofs and changes in the
  checkout of the session's project when the session's folder is no repository. A proof run in another repository
  still does not count.
- **A crew member's wait ended after 2.5 minutes and said nothing arrived.** Claude Code moves a crew member's
  foreground command to the background after 3 minutes, whatever Bash timeout it asks for, so a member's
  `dev watch --wait --for me --timeout 9` could never last 9 minutes and members started it with `--timeout 2.5`.
  A Claude Code member's wait now stops at 2.5 minutes, says why, and prints the command to arm it again; the main
  session and Codex members keep their whole timeout. The wait-and-wake skill no longer tells members to raise the
  Bash timeout.
- **The tech lead's own command was refused when a word looked like a secret.** `dev progress start --plan` with a
  step named `ci-token=15m` said no open call of the session typed it. devkit keeps each call's text with secrets
  redacted, and matched the command against that text. It now matches a redacted call by the hashes of its `dev`
  arguments, as it already did for a long command it cuts.
- **A missing token input in CI is an access failure.** GitHub's `Error: Input required and not supplied: token`
  means the secret behind the input is not set, but devkit classed it as a pipeline failure and said to fix the
  workflow. A missing `token`, `github-token`, `password`, or `api-key` input is now `access`; any other missing
  input stays `pipeline`.

## [26.11.21] - 2026-11-17

### Added

- **The Chrome team's web platform guidance for frontend work.** `modern-web-guidance` (GoogleChrome, tag `v1.0.1`,
  Apache-2.0) reaches Claude Code and Codex, and the `ui` rule requires it with `frontend-design` and `impeccable`:
  more than 200 guides to current HTML, CSS, and client-side JavaScript, Core Web Vitals, accessibility, security,
  and browser support, searched before an agent writes a web platform feature. The Frontend engineer (Trinity) uses
  it in its Build phase, and the UX designer (Sati) loads it too. Its searches run `npx modern-web-guidance@latest`;
  the guides are also Markdown files in the skill's folder.
- **Architecture, incident, and performance work require their skills.** `architecture` work now requires the
  `architecture` (decision records) and `system-design` skills, not only `research` and `diagrams`; `incident` work
  requires `incident-response` and `root-cause`; and `performance` work requires `root-cause`, which the Performance
  analyst (The Merovingian) now loads. Go code that declares HTTP routes (`net/http`, Gin, Echo, chi, Fiber) requires
  the `backend` skill, as Python, PHP, and Node routes already did.

- **CI failures name their cause more often.** Of the failures devkit's CI watch diagnosed, most came out as
  `unknown`, with only "read the log" as the next action. The first error is now the first line that both reads as an
  error and says what failed, so a notice before it is no longer taken for it. Job and step names with spaces, and
  the byte order mark GitHub opens each step's log with, no longer hide it. When it says too little, the end of the
  failed log decides. A new class, `access`, covers a secret or variable that is not set, bad credentials, and a token
  without the permission it needs, as git, gh and GitHub Actions word them; its next action is to set it, since no
  code change fixes it. A test of an API that answers 401 or 403 stays a test failure.
- **`dev doctor` shows a scheduled job that is off.** A job turned off had no row, so the nightly `sleep` job could stay
  off for weeks unnoticed while lessons stopped decaying and devkit's logs grew. It is now a warning row that says
  what stops and gives `dev jobs enable <name>`; a job you turned off in your configuration gets a passing row that
  says the same.

### Fixed

- **A PR made ready was not watched to its end.** `dev pr ready` starts a new CI run on a commit that often has a
  run already: the draft's push, which CI skipped. devkit's watch saw that skipped run, reported "CI skipped" at once,
  and ended, so `dev watch --wait` had nothing to wait for while the real run went on. A watch after `pr ready` now
  leaves out the runs CI skipped before the command and waits up to five minutes for a run that is not skipped; it
  then reports the ready's own run. Where CI does not run on `ready` (GitHub's default `pull_request` trigger), it
  reports the commit's earlier run instead. A watch of the draft's push that still runs, an agent's
  `dev ci watch --wait` on the commit, and the Stop hook's check for an unwatched run follow the same rule.
- **The same CI result reached a session more than once.** Each `pr ready` or push of one commit joined the session
  to a new watch, and each told it the same result. A session now gets each result once, however long each watch
  waited.
- **Reading or acknowledging messages through a shell variable was refused.** `dev crew read "$r"` or
  `dev crew ack "$r" …` in a loop said the caller was not the tech lead, because devkit matched only the words typed.
  For `dev crew read`, `dev crew ack`, `dev session read` and `dev session ack`, a word with a shell expansion now
  stands for the argument in its place. Commands that decide, answer or assign still need their words as typed.
- **A finished run's unread messages kept coming back.** Reports and notices nobody acknowledged came back every
  minute after `dev progress done`, and each needed its own `dev crew read` and `dev crew ack`. They now close with
  the run. `dev progress done` names them, and `dev crew read` still shows each one.
- **An urgent handoff pull could take another command's work item into its own commit.** The commit before a pull
  took every change, including a work item another command had just written and not yet committed. That command's
  commit and audit record were then lost. A record stays out of the sync's commit until its writer commits it, or
  for two minutes at most. Each writer keeps its own marker, so two writers of one file never clear each other's.
- **An interrupted record write could leave its temporary file in the handoff repository.** A handoff made before its
  template ignored such files committed it, and nothing removed it. Each Mac now ignores them in its own
  `.git/info/exclude`, and `dev gc` removes one once it is an hour old.
- **A work item an editor saved with a byte order mark or Windows line ends lost its frontmatter.** devkit read it
  without its id and title, and refused its next write as losing lines. Such a record now reads as it is. A blank
  line inside a multi-line `--why` also stays in the item's history.
- **`dev progress start --plan` without `--estimate` told you to plan for `~0m`.** The steps set the run's
  estimate, but not the copy corrected by how long runs here really take, which the ETA uses.
- **`dev progress assign`, `add`, `begin`, `reopen`, `skip` and `confirm` print what changed.** They printed the
  whole plan, 70 lines and more on a long run, after every change. They now print the changed steps and one line
  with the run's progress; `--verbose` prints the whole plan.
- **`dev progress step "api: …"` closes the step named `api`.** A description that starts with an open step's name and
  a colon closes that step, instead of the running one, which it does not describe.
- **`dev plan revise`, `approve` and `supersede` take a plan's id.** `dev plan approve P-…` refused the id that
  `dev plan ls` shows; it finds the plan now.

## [26.11.20] - 2026-11-17

### Changed

- **The handoff repository pushes in batches.** A background `dev sync` (the hooks' syncs, queued runs) now commits
  and pushes the handoff repository at most once every `sync.push_interval` seconds (default 300; `0` pushes on every
  sync, as before). One background flusher per Mac pushes what waited, on time. Claims, embargoes, the end of a
  session and a `dev sync` you run yourself still push at once. A heavy day on one Mac goes from about 700 handoff
  commits to under 300.
- **Generated files stop churning.** `registry.json`, a cache only one Mac reads, now lives in devkit's state folder
  on each Mac instead of the handoff repository, where it had been committed thousands of times and made up a third
  of the history; devkit no longer writes the handoff copy. Generated views are not
  rewritten when only a timestamp changed, a project note's generated block is written only by a Mac that has the
  project cloned, and presence is written when its sessions or locks change, otherwise at most every 10 minutes.
- **The audit trail's handoff copy is one file per day.** Every month is published as
  `audit/<user>@<machine id>/YYYY-MM/YYYY-MM-DD.jsonl`, one file per closed UTC day, each written once. A month past
  45 MB publishes again (November had been stuck since Nov 12), a single day over 45 MB is held with a small marker
  and named by `dev doctor`, and `dev audit verify` follows one chain across the files. A copy an earlier devkit
  published stays as it is. Records now wait up to about 29 hours to be published, instead of about 24. Update every
  Mac to 26.11.20: until then, `dev audit verify` on a Mac still on 26.11.19 reports each day file as not linked.
- **`dev audit` is fast on a heavy month.** Time, action and other stored fields are checked before a record is
  cleaned, and the table view cleans only the rows it shows: a 7-day query of a 90,000-record month went from 8 s to
  under 1 s.
- **`dev doctor`** judges its own weekly job by whether it ran, shows a used-up agent quota as a warning, and prints
  each section header once; the setup wizard says how many warnings remain.

### Fixed

- **`dev watch` reported one message twice.** The wait printed a crew or peer message before claiming it, so a hook
  that delivered the same message in between reported it too. The wait now claims under the lock first, and gives the
  claim back if printing fails.
- **Tests in devkit's own repository.** `dev test run` marked a passing run incomplete because the repository's test
  guard refused the runner's completion file; the runner now writes its files to its own temporary folder.
  `dev test prove` no longer counts a test that stops at an import or collection error without the change as proof.
  The dashboard's browser tests retry once with a fresh Chrome after a hang, instead of failing every later test.
- **Task commands.** `dev task start`, `done`, `cancel`, `reopen`, `move` and `edit` print only their own result,
  and a command given several ids acts on each.
- **Reply language.** A short message such as "¿cómo vamos?" decides the reply language when its words or marks
  name one; an unclear one follows most of the recent messages, not only the newest.
- **Plans.** `dev plan revise` versions only Markdown plans and leaves other files in the plans folder untouched, and
  the Stop hook asks only for those.
- **Writers that collided between sessions** (the status line's quota, the dashboard, the settings repair) use unique
  temporary files.
- **Crew messages.** An answered question and a delivered answer count as read, so the continuity brief no longer
  lists hundreds of messages waiting for acknowledgement.
- **`dev progress`** skips another Mac's malformed presence file instead of crashing.
- **Bug reports** queued by an older devkit in a format that cannot be sent are named as such, with
  `dev bug drop <id>`, instead of being said to go with the next sync.
- **`dev release <version>`** takes the version as a plain argument too.

## [26.11.19] - 2026-11-16

### Removed

- **The command guard.** devkit no longer judges what an agent runs: it refuses no tool call and asks no
  permission question, in Claude Code or Codex. Agents act with the permissions you give them in the agent itself
  (`bypassPermissions` in Claude Code, `danger-full-access` in Codex), at your risk; see
  [Agents act with your permissions](docs/concepts.md#agents-act-with-your-permissions) and `SECURITY.md`. The
  PreToolUse hook is now `dev hook pre-tool`; sessions started before the update keep calling `dev hook guard`,
  which runs the same handler. It records calls, routes a crew member's devkit commands to its lane, and adds
  advice where it used to refuse: a member writing outside its scope, a launch past the crew slots, an edit of a
  file a working member holds, a lane call it cannot route, and a commit that would take untracked stubs. Claude
  Code reads that advice with the call; a Codex member gets it as a devkit notice at its next tool call. On Codex,
  a rewrite that routes a member's call carries `allow` only when Codex is set never to ask, or for one plain
  `dev progress`, `dev crew`, `dev watch`, or `dev session` call with nothing the shell would expand, so devkit
  never approves a command your Codex settings would ask you about. Any other member call is left as it is and
  the member is told; on a Codex that asks, members pass message text in single quotes.
  `dev guard`, the push budget, the `DEVKIT_*` escape hatches, and the guard's refusal titles in the bug registry
  are gone. Old audit records and bug reports stay readable.
- **Grants, pre-approvals, and developer-only commands.** No devkit command asks for a typed `grant …` or
  `approve D<n>` line, a pre-approval (`dev crew mode --approve`, `DEVKIT_PREAPPROVE`), or your terminal.
  `dev config set` and `edit`, `dev setup`, `dev install`, `dev update`, `dev ext`, `dev impeccable`,
  `dev backup --public`, `dev backup policy`, `dev branch embargo --lift`, `dev lesson release`, `dev bug send`,
  `drop`, `confirm` and `share`, `dev session release`, and `dev gc --apply` run for any caller, and ask a question
  only when a person is at a terminal. Crew decisions are plain questions: in guided mode the member who asked
  waits for your answer, and in auto mode the crew goes on with the recommended option. `dev status` and the
  dashboard show the `dev crew decide` command the tech lead runs with the answer you give in the chat. `dev crew ask
  --irreversible`, `--target`, `--repo`, and `--performs` are gone.
- **Blocking lesson rules.** A lesson rule shows its lesson with the matching call and never refuses. `--block`
  and `dev lesson prevent --by guard` are gone (use `--by rule`); a lesson an earlier version recorded as prevented
  by the guard stays prevented.

### Added

- **Skills.** A configuration skill for both agents covers validated settings and retired keys.

### Changed

- **Upgrade: run `dev config validate` right after upgrading.** The configuration schema is now strict. A saved
  key devkit does not read, one 26.11.18 allowed or one written by hand, makes the configuration invalid; while it
  is, crew decisions and `dev crew mode` stop and name the problem, and everything else keeps working.
  `dev config validate` lists such keys and `dev config edit` removes them; `dev install`, `dev update`, and
  `dev doctor` name them and go on. The `safeguards` settings are retired: devkit ignores them, `dev config
  validate` and `dev doctor` say so, and the next configuration change removes them.
- **What devkit's own commands still check.** `dev branch new` checks branch names. `dev commit` refuses a header
  that is not a Conventional Commit, a `fix` or `revert` with no root cause, AI attribution, and staged secrets, and
  `dev gh pr`, `issue` and `release` refuse AI attribution. `dev push` refuses the default branch, a push without
  local CI evidence, a diverged branch without `--force-with-lease`, WIP commits, and an embargoed branch.
  `dev release` follows the delivery policy and CI evidence, and stops while another session holds the release
  claim, naming how to break a stale one. `dev git push` runs the same checks for `--all`, `--branches`,
  `--mirror` (a force push), `--tags`, `--follow-tags`, and a delete of the default branch, refuses an abbreviated
  long option or a refspec with `*`, and `dev gh release create` checks the tag format. An embargo stops `dev backup`, `dev sync`, `dev push`, and `dev git push`; a raw `git push` checks
  nothing. `dev crew rules` shows the rules that now only advise as advised.
- **Backups.** When you run `dev backup` in your terminal for a project whose policy is `ask`, it asks you. A
  backup with no terminal to ask in (an agent's call, `dev sync`) asks nobody: in auto mode it backs up a private or
  internal repository's branches, and a public repository's branches wait for `dev backup --public` or a policy of
  `on`; in guided mode every branch waits and the message says so.
- **Bug reports.** A report an agent files in its own words (`dev bug report`, a detour) is cleaned of this
  machine's private words, paths, URLs, e-mail addresses and secrets, and sent as soon as it is filed, like an
  automatic report, while you share reports and `bugs.sync` is on; it no longer waits for your review. A
  security report goes at once and only to GitHub private vulnerability reporting, never to a public issue, and
  waits for you only when that channel refuses it. Filing a report starts a background send instead of waiting
  for the hourly sync. At most 10 reports in an agent's own words, security ones included, go out in any 24
  hours; the rest go with the next send the limit allows, oldest first, and `dev bug pending` says how many wait.
  A report that duplicates a queued one adds nothing, and a security report never merges into a public one.
  Sending without review needs your consent to the
  new text: `dev update` asks once in your terminal (`dev bug share on` gives it too), and until then such
  reports wait. Reports queued before this version still wait for `dev bug send`; `dev bug share off` stops all
  of it.
- **One reply per turn.** When a reply misses a presentation rule (the status block, a crew member's role, the
  Progress line, the reply language), devkit records it and reminds the agent at your next message instead of
  sending the reply back, so you never read the same reply twice. A turn sent back for missing work (skills,
  tests, waits) ends with an instruction to write only what is new, and the reminder reaches only a development
  turn. `dev canary` counts misses reminded at the next prompt apart from those added to a send-back. A message
  you type while the session works no longer restarts the turn, in Claude Code and in Codex.
- **Documentation.** The guard page is gone. [Agents act with your permissions](docs/concepts.md#agents-act-with-your-permissions)
  says what the pre-tool hook records and advises and what each `dev` command still refuses, and the global
  instructions and skills follow it.
- **Install exit codes.** `dev install` exits with `3` when only optional parts failed (packages, Docker, the docs
  tools, the background jobs): devkit works, the install is recorded, and `dev doctor` names what is left.
### Fixed

- **Configuration.** Settings share a strict schema across readers and writers. Unknown keys, malformed dotted
  paths, invalid types, and malformed JSON are reported without overwriting saved configuration. Editor changes
  use a private validated candidate and refuse concurrent saved-file changes, preserving the other writer's
  values and retaining failed edits for recovery.
  Doctor and update read saved-file diagnostics before acting, even when cached defaults remain usable.
  A saved key devkit does not read, such as one another version wrote, blocks neither other changes nor the
  install or update: writers save as long as they leave it as it was, each message names `dev config edit` to
  remove it, `dev update` names it and goes on, and `dev doctor` lists it as a failing check and runs the rest.
  Crew decisions wait until it is removed (see the upgrade note under Changed).
- **Setup and install.** Claude Code's MCP servers are registered even when a retired extension cannot be
  removed, and an unexpected answer from `gh api user` counts as no signed-in account.
- **Audit.** Message cursors and retry keys are masked as free text; message body contents remain excluded.
- **Extension privacy.** Execution audits keep command and result digests instead of raw arguments or output.
  App MCP acceptance records and notices identify configuration by digest without exposing URLs or credentials.
- **Codex crew.** Native launch recovery reads a bounded-cost, consistent snapshot, including launches outside
  the recent transcript tail. Incomplete, conflicting, or changed evidence leaves ownership unresolved for retry.
  Lines the main session appends to its log meanwhile do not void the snapshot, and large logs are filtered before
  they are parsed, so a member registers while the main session keeps working. Commands a Codex member runs under
  your login shell, such as fish or Homebrew's bash, count as proofs.
- **Verification.** Execution receipts distinguish completed checks from inspection and planning commands.
  Test proof retains failure attribution and distinguishes skipped tests, expected failures, and tests blocked
  by imports of newly added files from successful behavioral proof. A check run in a worktree of the same
  repository counts, and so does one that merges its error output (`2>&1`) and pipes into a read-only command such
  as `tail`; a send-back names exactly what was missing. A member's step closes done only with a check that starts
  with ✓: words alone are no verdict, so `dev progress step` now says when a check left a step unverified and how to
  mark it, and briefs show `--check "✓ <evidence>"`. A report without a readable status block never borrows an
  earlier ✓ of its lane.
- **Tests.** Unittest completion belongs to the outer invocation, so nested summaries and early exits cannot
  certify a complete selection or erase unresolved failures. Buffered output after completion remains valid.
  Local CI reruns the whole test step after an interrupted full or partial run, or when an older record lacks
  completion evidence, while preserving shell expansion, quoting, working directory, and interpreter.
  The other runners (pytest, Jest, Go, Maven, and the rest) keep their rule: a run that exits with `1` and names its
  failures is complete, each failure counts once, and `dev ci --run --resume` reruns only those failures. A renamed
  pytest test leaves the failed-first list when pytest answers its name with exit code `4` ("no tests ran").
  Ignored build output such as `dist/` does not void `dev test prove --isolated-imports` evidence. A proof copy that
  a crashed run left in `~/Development/.tmp` is removed after a day, and `dev du` names such copies.
- **Failure reporting.** Safe devkit failures are captured automatically before truncation and retried durably;
  security-sensitive and legacy rich payloads remain held. Acknowledged recurrences update the existing issue at
  most once a day. Recovery handles uncertain writes and concurrent senders. `bugs.sync: false` stops every send,
  and `bugs.share: off` holds public automatic reports while private security reports still go. A burst of the
  same failure writes one overflow file per report, merges do not count toward the send limit, the send schedule
  is compacted, a failed write leaves no temporary file, and a report that has not happened again for 30 days is
  retired until it does.
- **Lessons.** Exposure and observed repeats replace inferred success. A prevented lesson leaves recall whether or
  not this Mac holds a verification receipt for its check; without one, `dev lesson prevent`, `dev lesson ls`, and
  `dev lesson review` flag it unverified. The nightly check reopens a prevented lesson only when its test, rule, or
  skill is gone. `dev test prove --isolated-imports` isolates eligible unittest runs and reports when observed
  inputs prevent a receipt.
  Reading historical error text does not count as a new failure; delayed Codex outcomes count only after a
  completed failing execution, using the exposure recorded before that call's advice. Queued repeats that cannot
  apply (malformed, out of scope, or older than 30 days) are dropped instead of filling the queue.
- **Records.** A multi-line reason in a plan, lesson, or work item changelog is written indented, so a line that
  starts with `- ` or `## ` no longer splits or voids the entry. Rewriting a handoff note's Tasks section ignores
  headings inside code fences.
- **Messaging.** Crew and session messages retain full bodies behind stable references, paged reads, explicit
  digest acknowledgments, and idempotent send retries. A devkit or CI notice, and a message whose whole body fits
  in the preview a hook or a wait delivers (180 characters), is read on delivery and does not come back; a longer
  message comes back about once a minute until `dev crew read` (or `dev session read`) and an acknowledgment of its
  digest. Alerts, inbox listings, and briefs never acknowledge or approve. Messages delivered before the upgrade do
  not come back, and messages and flags written by sessions still on older hooks are merged by id.
  Two sends in one shell call are two messages. A CI result whose log excerpt shows a masked secret is stored
  redacted, so the waiting session still hears of it. `--text-file` and `--stdin` work with `--decision`.
  Qualified replies cannot close a question from another run. Durable delivery retries restore missing wake
  markers, and canonical filesystem operations retain their directory handles across concurrent replacements.
  Decision withdrawal keeps the original recipient instead of resolving an ended lane to its role, and the tech
  lead hears of any answer, decision result, or withdrawal that reaches a lane that already ended.
- **Continuity.** The brief lists the newest waiting messages, and its count of messages that await
  acknowledgment leaves out devkit notices and CI results.
- **Notifications.** The CLI install builds the branded DevKit macOS notification app. Permission refusal or a
  failed delivery leaves durable messages available for retry and inbox recovery.
  Crew, peer, and security alerts use their own categories instead of falling back to generic progress
  notifications. A crew message alerts only the tech lead, and only while no wait is armed for the main session.
- **Cleanup.** `dev gc` removes the message stores of runs that ended more than 30
  days ago, and an automatic bug report 90 days after its last occurrence once it was filed, or 60 days after it
  when it expired unsent. A report still to send, a quarantined one, and one that comes back while the cleanup
  runs stay.
- **Dashboard.** Copies of external data preserve field merge order without treating special object keys as
  prototype setters. An invalid configuration shows as "Mode unknown" instead of guided.
- **Security scans.** `dev sec scan` fails when an installed scanner encounters an operational error, returns
  empty or invalid report data, or reports an incomplete scan. Findings decoded before an error remain visible,
  while error summaries omit raw stderr and report contents that could expose secrets. OSV's legitimate
  no-packages result and Semgrep informational-only findings remain accepted. Missing optional scanners are still
  reported and skipped; skipped checks do not establish security coverage.
  `dev sec scan` and the CI security gate run the same Semgrep command, so they reach the same verdict on the same
  tree. It runs serially with no per-rule time limit: Semgrep's taint analysis budget reads CPU time that parallel
  workers share, which made results depend on machine load. Any error, rule timeout, fixpoint timeout, or skipped
  rule makes the scan incomplete, and `dev sec scan` names each one by type, path, and rule. Three framework rules
  (boto3 hardcoded token, Flask and Django NaN injection) are left out only when no Python file imports those
  packages, and the scan says so.
- **Release checks.** Security qualification covers rendered pipeline templates and the assembled dashboard;
  macOS runs complementary Clang analysis for the notification app. Both gates retain source-bound evidence.
  The dashboard script is one strict-mode block instead of one closure, so Semgrep's taint analysis completes on
  it. The qualification manifest records the rules a scan left out, and the CI security job allows 60 minutes.

### Security

- **devkit is not a security boundary.** With the guard gone, the agent's own permission settings decide
  what it may do. `SECURITY.md` names the controls that hold: the agent's permission mode, branch protection on
  your git host, and narrow tokens.
- **Secret scans.** `dev commit` and the scan before a `dev backup` push read gitleaks' `.gitleaks.toml` and
  `.gitleaksignore` only as committed in HEAD, so an untracked or changed copy cannot hide a secret, and
  `dev commit` says when the scan did not run, or when a commit changes what the scan sees (`.gitleaks.toml`,
  `.gitleaksignore`, or a `.gitattributes` line that hides a diff). A refusal tells the agent to remove the
  secret, or to tell you about a false positive.
- **Bug registry.** A report names a refusal only by one of the old guard's ids, and a detour whose step runs an
  irreversible or configuration command is not served, whatever global options come before git's or gh's
  subcommand.
- **Peer sessions.** A `settle E-…` line reaches other sessions as settled in that session's prompt, not as
  verified by the developer.
- **Hook errors.** The traceback a failing hook logs is redacted like an audit record.
- **Secrets in messages.** In a crew or session message, a key name followed by an ordinary-looking word
  (`password: letmein`) is treated as a secret and refused. Only words that describe a setting, such as `write`,
  `read`, `required`, `none`, `true`, `false`, `on`, `off`, `enabled`, or `set` (`id-token: write`), a small number
  after a key named for a count (`token_count: 5`, not `token_admin: 5`), masks such as `***`, placeholders such as
  `<token>` or `<your-api-key>` (not `<hunter2>`), and references such as `$API_TOKEN`, pass.
- **State folder.** devkit resolves its state folder once and checks that you own it, and refuses links inside
  it. A symlink in the path to `~/.local/state/devkit` itself keeps working.

## [26.11.18] - 2026-11-13

### Fixed

- **Diagnostics.** The handoff size check counts authored text rather than complete generated auto and Tasks
  blocks; malformed or incomplete blocks still count. Audit publication warnings now explain the existing size
  hold and local verification without claiming that a released version provides daily segments.
- **Codex crew.** A child tool hook can recover a missed registration when the parent launch and child metadata
  agree. Reopened work keeps its valid owner, while reassignment revokes obsolete write scope and old launches
  cannot acquire a new run's assignments. Missing or conflicting evidence grants no ownership; recovery still
  requires a genuine child lifecycle or tool hook from Codex.
- **Dashboard.** Keep month and current-day labels inside roadmap timelines at phone widths,
  including month boundaries reached in a different timezone.
- **Approvals.** Decisions and typed grants can name another repository with `--repo owner/repository`.
  The displayed approval and its verified evidence retain that scope; legacy approvals keep their original
  repository. Scope mismatches explain both repositories and leave the approval unused.
- **Browser tools.** Opening a local tab with Claude in Chrome no longer requires an external-message grant.
  The exact tool remains subject to write-lane controls; other external operations remain guarded.
- **Initial commits.** An empty GitHub origin no longer makes every current feature branch look like the
  protected default. Devkit validates GitHub's declared default; unavailable or invalid metadata remains guarded.
- **Tests.** Continuity fixtures use recent request timestamps when their readers use the real clock, so the
  seven-day retention policy no longer makes unrelated provider-isolation and hook tests expire.
- **Releases.** `dev release` excludes verified GitHub Dependabot update automation from release CI, so a failed
  dependency update proposal does not block a commit whose CI passed. The API must confirm the exact run,
  repositories, commit, event, path, and bot actor; uncertain details and repository workflows still count.
  General CI status and watches continue to show the updater.
- **Releases.** `dev release` accepts Python versions with equivalent numeric components despite different zero
  padding, such as `pyproject.toml` version `26.11.8` for `--version 26.11.08`. The tag keeps the requested spelling;
  `VERSION` and `package.json` still require an exact match.

## [26.11.17] - 2026-11-12

This release lets crew members combine their lane commands with other commands on Claude Code, keeps review lanes
to reads, the repository's tests and their own scratch files, makes agents reply in the developer's language, delivers crew messages whole, keeps the
handoff sync pushing through any conflict, and corrects the docs where they had drifted from the code.

### Added

- **Reply language.** Agents reply in your language. `language` now defaults to `auto`, which follows your latest
  message, then your earlier ones when the latest is too short to tell (`ok`, a command), then American English; a set
  locale such as `es-ES` fixes it. Code, comments, commits, PRs, docs, and devkit's records stay in American English.
  When the reply language is not English, a context line before the turn names it. A message that brings text to work
  on, such as an email to translate, counts only for the words you wrote around it, and a turn whose words cannot
  decide gets no reply language.
- **Reply language.** The Stop hook sends a final message back once when its prose is surely in another language than
  yours ("reply in Spanish"), and keeps the status block's marker and labels as they are. `canary.language: false`
  turns the check off.
- **Crew.** `dev crew inbox --all` prints every crew message the run keeps for you, the ones already delivered too,
  whole and oldest first.
- **Guard.** `tools/guard_replay.py` replays the guard refusals recorded on a Mac against a checkout and prints, per
  rule, how many still refuse. On the maintainers' refusals recorded from November 1 to 12, this release refuses 1,378
  of 3,191 recorded calls, down from 2,038 of 3,122: lane calls in compound commands 340 → 30, read-only lanes
  535 → 370, and unknown programs 310 → 171.
- **Tests.** `tests/test_regex_budget.py` times every module-level pattern of the hook modules on hostile text, so a
  pattern that backtracks fails the suite instead of stalling a hook.
- **Docs.** The concepts guide explains how devkit fits together: its parts, what happens in a turn, and which check
  enforces which rule. The tutorial "A request from start to release" follows one request from the plan to its
  release.

### Changed

- **Crew.** On Claude Code, a crew member's command that holds `dev progress` or `dev crew` calls runs with the
  member's lane exported for the whole command, so those calls work inside lists, loops, pipes, and `bash -c`. A
  refusal names what kept the command back. Codex keeps the narrow form: a lane call as the whole command, or joined
  to `cd` and reads.
- **Crew.** Review lanes run the repository's tests (never a test file in a scratch or temporary folder),
  `node --test`, arithmetic on numbers, their own `dev watch --wait --for me`, and writes, copies, and deletes inside
  their own scratch folder. They run no program of their own, typed in the command or from their scratch folder,
  as in 26.11.16: no reading of a program's code can tell every way it may write. For a probe, a reviewer asks the
  tech lead to run it. A checkout inside a temporary folder counts as a repository, not scratch.
- **Crew.** A crew message arrives whole in `dev watch --wait` and the hooks, up to the 1,500 characters a message
  holds. In one recorded run, 91% of members' questions had arrived cut at 300 characters.
- **Crew.** A SendMessage answers only the crew questions its text names (`M3: …`). One that names none, such as a
  new work item, leaves them open, and a notice tells the tech lead which still wait.
- **Crew.** A reviewer's lane holds more than one review step, and its report closes them all.
- **Crew.** A member's `dev progress step --step` waits until the background commands it started have ended.
- **Crew.** Members report to the tech lead in American English, and the tech lead replies to you in your language.
- **Pull requests.** `dev pr create` writes in American English unless `--lang` names another language: `language` is
  for devkit's replies only.
- **Configuration.** `dev config set language` accepts only `auto` or a locale, such as `es`, `es-ES`, or `pt_BR`.
- **Handoff sync.** The sync pushes this Mac's commits whatever the conflict. It settles a lesson two Macs changed
  differently, keeps the remote's version of anything else and saves this Mac's aside with the command that brings it
  back, and falls back to a merge when a rebase cannot finish. The rebase runs in a private checkout, so it no longer
  takes away this Mac's files or a writer's uncommitted changes.
- **Docs check.** `dev docs check` lists every Vale error first, then up to 40 warnings, then a count of the rest and
  the command that shows them all.
- **Testing.** `dev test prove` lists a test its runner skips as skipped, neither proven nor failing, and exits 2 when
  nothing could be proven.
- **Docs.** The docs, skills, and global instructions match the code again: how `assign` binds a step to a lane and
  queues it for a busy member, the Codex wait, how the tech lead routes a request by its kinds of work, crew members
  named by role, and the folders of the handoff repository.

### Fixed

- **Guard.** The guard reads `$((…))` as arithmetic and a `case` header as no command.
- **Guard.** Variables set to `~/…` or to a choice between two literal echoes (`$( [ … ] && echo A || echo B )`), and
  loops next to quoted heredocs, are judged by their values.
- **Guard.** The rule against a commit after a pipeline without `pipefail` ignores quoted text and heredocs, and checks
  the shells the command starts.
- **Guard.** A Python program that writes only paths written out in its code is judged by those paths, not by the
  words it mentions.
- **Guard.** Test files named after a deploy (`test_deploy.py`), files git tracks that are named like a backup copy,
  and `--config` reads of the installed copy are no longer refused.
- **Guard.** Three patterns that backtracked on hostile text are bounded.
- **Crew.** `dev watch --wait --for me` no longer takes another member's wait when two members type the same command:
  the wait belongs to neither, and `dev watch` says to read `dev crew inbox --all` or wait again.
- **Crew.** A step assigned to a member busy in more than one lane joins the first of those lanes that frees.
- **Crew.** After you approve an irreversible action in a dialog devkit did not record, the context says the answer
  grants nothing and gives the `grant` line to type.
- **Canary.** The Stop hook's role check and its language reader read a message in one pass: long backtick runs,
  dotted words, runs of blank lines, or a name repeated many times no longer stall them.
- **Testing.** `dev test` no longer gets stuck rerunning a `unittest:.` failure that no runner can load: it never
  records such a name and drops the ones an older run left.
- **Testing.** `dev test prove` reports a test that imports a file the change adds as "cannot be proven" instead of
  counting its import error as proof. A new test helper stays in place, so the tests that use it are judged on their
  assertions, and a pytest module that cannot be imported no longer stops the other tests.
- **Testing.** `dev test` runs pytest files that share a name in folders without `__init__.py`
  (`tests/unit/x/test_api.py` and `tests/integration/x/test_api.py`) in separate pytest processes, so both collect. A
  project in `--import-mode=importlib` stays in one process with pytest's own collection.
- **Testing.** `dev test` and `dev test prove` read the result of a unittest test that writes to stderr while it runs.
  On Python 3.9, a test that starts on the line of one whose subtests failed is no longer lost.
- **CI.** `dev ci --run` passes each job's outputs to the jobs that need them. Every step gets a `$GITHUB_OUTPUT` file,
  and a job's `outputs:` and result become `needs.<job>.outputs.<name>` and `needs.<job>.result` for `if:`, variables,
  scripts, and expression matrices (one run per entry). A value this Mac cannot know is named and blocks the evidence
  instead of failing a gate job.
- **CI.** `dev ci --run` reads a retry script that a step hands its install to: the install and the script's own
  `sudo` repair are skipped as runner setup, a check handed to such a script blocks the evidence, and
  `apt-get -o … update` counts as an OS package install.
- **Commits.** `dev commit` refuses while a revert, cherry-pick, merge, rebase, or `git am` is stopped halfway, and says
  how whoever started it can finish it.
- **Worktrees.** `dev wt rm` says a removed branch is "still on the remote as origin/<branch>" only when that branch is
  there.
- **Lessons.** `dev lesson recur` and every lesson read find the lessons recorded on this Mac while a rebase is left
  stopped in the handoff repository.
- **Plans.** The Stop hook asks a session to run `dev plan revise` only for the plans it left unrevised itself, not for
  another Mac's change that a sync brought.
- **Bug registry.** A `dev bug detour --dev` step may keep a number for a numeric flag or one of a flag's listed
  choices, such as `watch --wait --for me --timeout 9`.
- **Sessions.** `dev session carry --from`, and `--session` for `brief` and `forget`, accept a session id with its
  agent prefix (`claude-<id>`).
- **Shell.** Tab completion knows `dev crew inbox --all` and the new help texts.

### Security

- **Guard.** Any value the shell reads as arithmetic and that is not proven a number is refused everywhere, the main
  session included: the shell evaluates a name's value as an expression, so `x='a[$(cmd)]'; echo $((x))`, `((x))`,
  `let x` and `[[ $x -eq 1 ]]` run `cmd`. Output of `date`, `seq` or `wc` with a format argument is not trusted as a
  number. Names built from values that may hold code are refused too (`declare "$x"=1`, `${!x}`, zsh's `export $x`,
  `printf -v "$x"`, `read -t "$x"`).
- **Guard.** Crew members' Python and JavaScript programs (scripts, `-c` and heredocs) are judged against an allow
  list: a module or call outside a small set that cannot start a process, run code, or write where it should not
  makes the program unknown, as before this release. Review lanes run no program of their own. A list of forbidden calls is never complete: aliases, `io.FileIO`, `fileinput`, `pydoc.pipepager`,
  `timeit`, `pdb.run` and `pickle.loads` got through it. `exec(open(f).read())` and an escape through
  `__subclasses__` used to pass.
- **Guard.** A program's writes into devkit's state or the handoff repository are judged by the same allow list, in
  the main session too, so `o = open; o(path, 'w')` no longer gets past the path check.
- **Guard.** A heredoc whose delimiter mixes quotes (`<<E\OF`, `<<E''OF`, `<<"E"OF`) no longer hides the commands
  after it: the guard reads the whole delimiter word with its quotes removed, as the shells do.
- **Guard.** `--config F` drops only the option's own value, so `curl --config X -o X` is judged as the write it is.
- **Guard.** The guard reads the command strings that awk (`system()`, `print |`, `| getline`), `trap`, vim's `!`
  commands, `less +!`, `launchctl submit` and make's `$(shell …)` run. `at`, `batch`, `crontab`, `launchctl load`,
  `make -f -` and an awk program built at run time are unknown actions, and setting `BASH_ENV`, `ZDOTDIR`,
  `PROMPT_COMMAND`, `LESSOPEN` or `LESSCLOSE` is refused.
- **Guard.** In the main session, a program that starts a process with a command it builds at run time is an unknown
  action.
- **Guard.** `set -o pipefail` opens the commit-after-pipeline gate only where it holds (the same shell, before the
  first pipeline, never turned off), and the gate reads commits inside `if` and `while` bodies, groups, after `|&`,
  after `source <(…)`, and through `/usr/bin/git`.
- **Crew.** A member's lane stamp is readonly; a command that rebinds it (`read`, `for`, `select`, `printf -v`,
  `mapfile`, `getopts`, a computed name, `exec -c`) is refused; and the call ledger overrules a lane variable that
  another member's open call contradicts. Review lanes write only inside their own scratch folder, never through
  braces, patterns, `..` or a link.
- **Pull requests.** `dev pr create --lang` keeps only a locale, so its value never names a file outside the
  templates folder.

## [26.11.16] - 2026-11-12

This release makes the bug registry's issues readable by people, names each Mac by a stable machine id, tightens
how lessons are recorded and counted, and closes gaps in how the guard reads commands.

### Added

- **Bug registry.** Registry issues people can read. Each has a title from devkit's title table, such as
  `dev progress step crashes with KeyError`, and a body that says what broke, how much it hurts, the workaround, and
  what to do, with the report data in a collapsed block. The workflow rewrites the text whenever the record changes.
- **Bug registry.** Seven `verdict:*` labels let a maintainer say what a bug is, and the issue states the verdict in
  one sentence.
- **Bug registry.** A manual run of the registry workflow (`gh workflow run bug-registry.yml`) creates the verdict
  labels and rewrites every registry issue, open or closed in the last 90 days.
- **Bug registry.** The bug registry guide explains what a registry issue looks like and what stays public about
  you, for how long, and how to stop posting or ask the maintainers to remove something.
- **Machines.** Each Mac has a stable machine id, and its hostname becomes a display label. Locks, presence, lesson
  usage, and the audit trail follow the id, so a Mac that macOS renames keeps its locks and shows once in `dev team`.
- **Progress.** `dev progress note "…" --step <step> --check "…"` keeps partial evidence on a step that stays open,
  and the crew gate accepts it as the step's record.
- **Delivery.** PEP 440 versions (`0.1.0a16`, `1.0.0.post1`) are a scheme of their own: `dev delivery` keeps it
  instead of recommending CalVer, and the guard refuses a tag that is not a PEP 440 version in such a project.
- **Dashboard.** `tools/dashboard_shots.py --page` takes screenshots of a dashboard page built elsewhere, and
  `--help` prints the tool's whole guide.

### Changed

- **Bug registry.** The consent text that `dev bug share on` prints now says that devkit's workflow writes and
  updates the text of issues you open.
- **Bug registry.** `dev bug pending` prints the exact issue title and body, comment, or private report each held item
  would post.
- **Bug registry.** Every write of a registry record drops what it kept about accounts quiet for 90 days.
- **Bug registry.** Each lane refusal reports under the refusal id of the guard rule that made it, and a lane check
  that failed reports as `hooks:lane-check`, so one issue no longer collects unrelated causes (#20).
- **Lessons.** `dev lesson add` refuses a lesson with no anchor, lists every problem of a refused lesson at once, and
  records each refusal in the audit trail as `dev.lesson.refused`.
- **Lessons.** A new lesson is a duplicate only when it shares an error anchor with one on record. A shared command,
  file, or kind of work alone is another mistake.
- **Lessons.** Anchors that match almost everything are refused: one word that is a common program or shell, a shell
  keyword, or a variable, and a file anchor that matches every file.
- **Lessons.** A shown lesson counts as missed only when its mistake comes back, in a refusal or a tool's output, and
  as heeded when the session or the crew lane ends, or at the nightly fold after a day idle.
- **Lessons.** Recall, crew briefs, the lessons gate, and `dev lesson` include the lessons of the project's
  initiatives.
- **Crew.** Lane scopes match folder by folder: `*` stays inside one folder, `**` spans folders, no relative glob
  reaches outside the repository, and two members can split one folder. `*.md` means root-level Markdown only.
- **Crew.** A member's `dev progress step --step <its step> --check "…"` closes that step at once, so the next steps
  start while the member works on. A review step still ends with the member's report, and ends done only when the
  crew gates pass it.
- **Crew.** A step assigned to a member whose lane works on another step joins that lane, with its scope, when that
  step closes, instead of waiting for a launch of its own. Queued steps join one at a time, in the order assigned.
- **Crew.** The lessons gate counts only a lesson that was recorded or counted, never a refused `dev lesson add`.
- **CI.** `dev ci --run` skips a hosted runner's own setup: deletions outside the checkout, Docker prunes, setup run
  with `sudo`, OS package installs, `playwright install`, and `git config --global`. In a step that installs a tool
  and runs it (`brew install gitleaks && gitleaks detect`), only the setup is left out, so the check runs and a tool
  missing on this Mac fails the evidence. A script run with `source` or `.`, and a command or process substitution
  (`test -z "$(gofmt -l .)"`), count as checks too. A check that cannot be separated from its setup, a check run with
  `sudo`, and a step that names a Docker context this Mac lacks block the evidence. `dev ci --commands` and the
  delivery test gate leave out the same setup.
- **Pull requests.** `dev pr create`, `dev pr ready`, and the squash check follow the repository's own title
  convention: a plain imperative sentence where recent pull request titles are sentences, a Conventional Commit
  otherwise.
- **Cleanup.** The nightly cleanup and `dev free --safe` delete only folders a tool fills again, such as
  `node_modules` and caches. Generic build output such as `build`, `dist`, and `target` is checked first.
- **Plans.** A new plan keeps its title only in the front matter, and a revision line reads `<change>—why: <reason>`,
  so plans pass `dev docs check`.
- **Dashboard and `dev team`.** People show as `user@hostname`, with the machine id beside it.

### Fixed

- **Worktrees.** `dev pr merge`, `dev wt rm`, `dev branch prune`, `dev free`, and the nightly cleanup removed a merged
  worktree together with ignored files no tool rebuilds, such as 3.6 GB of release evidence under `build/`. They keep
  such a worktree now and name those paths with their sizes; `dev pr merge` prints the reason on a line of its own.
- **Handoff sync.** A pull stopped on every sync after two Macs wrote the monthly operations log or recorded a repeat
  of the same lesson. Append-only logs merge as a union, a lesson's repeats add up, and `dev update` adds the missing
  merge rules to an existing handoff repository.
- **Guard.** An unnamed program that runs a read-only `plugin` or `mcp` form claude and codex share, such as
  `./node_modules/.bin/ng mcp`, is no longer refused (#21).
- **Guard.** An extension refusal now says which case it found: a form that is not read-only, with the list of
  forms; a program the guard cannot name, with how to name it; or a command line a program keeps as data (#17).
- **Guard.** Words right after a `$(…)` in a crew member's command (`ls $(echo x)/*`) were refused as a program named
  at run time.
- **Guard.** A lane call with a substitution in its double-quoted message, and a `dev crew` word that is no command,
  got refusals that pointed the wrong way. Each now says what to change.
- **Guard.** A member's refused push now names the grant that is missing and what to ask the developer and the tech
  lead.
- **Progress.** `dev progress` lists the calling session's run first, and a long `dev progress assign` typed by the
  tech lead is recognized as its own command.
- **Crew.** A member whose brief or project forbids `dev ci --run` was sent back for the missing proof and ended
  unverified. The tech lead now meets that proof with a `Waived proof: dev ci --run — <why>` line in the brief, or a
  passed `dev ci --run` on the tree the member leaves; the member's own `dev ci --mark-passed` does not count.
- **Crew.** A member's `dev progress step --step` on a step its lane does not hold was kept in its lane with exit 0,
  so the member reported a step closed that stayed open. It now exits 2, records nothing, and says what to do.
- **Crew.** A review lane's report was marked unverified for files the tech lead or another member was editing at the
  same moment. An edit still in flight now counts as a possible writer of its file. A member's scope alone still
  credits it with nothing, so a review's write into an idle member's files still marks the review unverified.
- **Audit trail.** A crew member's records, such as `dev commit` and `dev task`, were filed under the tech lead's
  running step. They go under the member's own lane and step, and a record devkit cannot tie to a lane is marked
  `crew: unknown` (`dev audit --member unknown`).
- **Session start.** One initiative folder without its `README.md` made the session context drop both lists of
  claimed tasks, so a session could start on a task someone else holds. Such a folder now hides nothing.
- **CLI.** A `dev` command whose reader closed the pipe (`dev audit --json | head`) reported a devkit crash. It now
  exits quietly with 141.
- **Bug registry.** `dev bug detour --dev "dev push"` was refused; a leading `dev` is accepted, and the help says what
  a step and free text may hold.
- **Lessons.** One unreadable lesson file stopped every `dev lesson` command. Such files are left out,
  `dev lesson lint` lists them first, the session start names them, and `dev lesson` warns when the handoff stopped
  syncing.
- **Lessons.** A lesson whose text held a `##` line lost part of a section or could no longer be updated.
- **Lessons.** On Codex, a lesson rule's warning counted as shown although Codex never reads it.
- **Lessons.** A Mac's lesson usage counted once for each hostname macOS gave it.
- **Testing.** `dev test prove` called real tests "does not test the change" in a Python project installed in
  editable mode with a `src` layout.
- **Skills.** The UI rule asked for the UI skills after changes to scratch probes, JUnit XML with `classname=`, or a
  Python list named `styled`.
- **Dashboard.** The 390-pixel screenshots were a wider page cropped; they are taken at a true viewport, and the Now
  screenshots were retaken from the current page.
- **Brand.** The hero banners' text is set in Manrope again.

### Security

- **Guard.** The guard reads commands that ran past it: what a launcher starts (`taskpolicy`, `sandbox-exec`,
  `xcrun`, `op run`, `direnv exec`, `mise exec`, `asdf exec`, `dotenv`, `nix run`, `ccr code`), alias bodies,
  hyperfine's command lines, and a command after a `PATH+=` prefix. It reads at most 64 commands, 128,000
  characters, and 4 launchers deep, and refuses a launcher call it cannot read in full.
- **Guard.** A call the guard cannot judge within its time (the guard hook's timeout less 5 s: 10 s) is refused
  instead of running unjudged when the agent stops the hook. Every judge of the call shares that time, a crew lane's
  edit-scope check and lock waits included. An `apply_patch` that names more than 1,000 files is refused, and the
  scope check asks git once per call instead of once per file, so a large patch in a lane's scope can no longer hide
  a file outside it.
- **Guard.** One long word with no separator, such as a 40,000-character quoted string, took the guard past the
  hook's timeout, so the call ran unjudged. The check for other devkit copies now reads a command in linear time.
- **Guard.** The extension rule reads claude calls hidden by zsh's `=claude`, a brace list, a glob, `$X` word
  splitting, `hash -p`, or zsh's `path` array.
- **Guard.** A lane's `dev commit` and the MCP scope check keep `*` inside one folder, so one lane cannot commit
  another lane's staged file in the same folder.
- **Crew.** A lane's relative scope glob holds a path only when its real path, links resolved, is inside the
  repository, so a tracked link that leads out of the repository no longer lets a member write there. The Write and
  Edit check also judges the file a write lands on, so a link no longer lets a member edit another lane's files.
- **Crew.** A member's review approved the work before the crew gates read its report: its `--approves` verdict
  counted when it ran the command, and a report the gates sent back still approved. A member's review step and
  `--approves` verdicts now count only at the end of its lane, when the gates pass its report without a finding;
  otherwise the work stays owed. The tech lead's `--approves` still counts at once.
- **Machines.** A lock that another Mac took under a network hostname this Mac carried at another time does not count
  as this Mac's, so this Mac cannot release, edit, or renew it.
- **Presence.** `dev team`, `dev progress`, and the session context show another machine's presence fields only as
  plain text, so control characters or planted sentences in a presence file reach neither your terminal nor the
  model.
- **Bug registry.** Reports keep this Mac's machine id and former hostnames out, as they keep its hostname.
- **Bug registry.** Free text appears in issue text only escaped and only in the reporter's own issue or comment, so
  no mention, link, HTML, or code fence can start in it.

## [26.11.15] - 2026-11-11

### Added

- Framework choices for Angular, React, Next.js, NestJS, Spring Boot, Laravel, and Symfony, separate from language
  stacks. Each adds its runtime and existing tools and guidance; project dependencies stay in the project.
- A Frameworks section in setup. New installations save detected choices or none; existing installations without
  a framework setting keep their previous defaults until customized.

### Fixed

- Framework choices align package selection, language-server plugins, MCP servers, skills, and installation
  checks. Per-skill filtering preserves documentation/security skills that share a source with framework skills.
- One-run package skipping survives setup, CLI dispatch, and repinning without changing saved requirements.
- Missing npm tools are repaired even when Homebrew packages are complete. Disabling automatic packages also
  prevents installation of the Azure DevOps CLI extension.
- Invalid framework choices stop updates before the checkout changes.
- MCP cleanup preserves quoted sibling tables and multiline strings, and retains exact ownership candidates
  after catalog removal or replacement. Personal servers with different environments remain untouched.
- Text prompts accept `none` to clear saved selections instead of silently restoring them.
- Installation health checks follow the saved Claude and Codex selection, including plugins, skills, MCP servers,
  desktop integrations, and extensions. An unselected agent's installed CLI or app no longer makes it required;
  selected components and remaining managed files still receive their checks.
- Claude's permission check accepts the configured mode, including `acceptEdits` and `default`.
- Optional skill groups respect explicit selections, including an empty list. Installation checks do not restore
  default groups that were removed; task rules still require the skills needed for the work.
- Setup keeps saved empty stack, host, and cloud choices. Detection supplies initial defaults without adding
  intentionally removed integrations back during setup or updates.
- Kubernetes checks require Helm as well as kubectl, and Azure DevOps checks require its Azure CLI extension.
- Installation, update, and troubleshooting documentation distinguish selected integrations from base tools and
  explain which choices control package installation, optional skills, and Docker startup.

## [26.11.14] - 2026-11-10

This release repairs Codex crew coordination and verification evidence. Native interruptions, resumed work, and
late answers retain their original ownership. A bounded foreground wait still requires an active host turn;
installed-host acceptance remains a separate check.

### Fixed

- Codex crew state reads native interruption events so a stopped member can release its lane. When child work
  resumes, the existing tool hook checks admission again; a continuation message alone grants no admission.
- Unanswered Codex questions remain actionable while the member still owns unfinished work. New questions also
  record their originating steps, preserving that obligation when interruption returns work to the lead.
- A completed Codex foreground wait no longer counts as an armed wake source. The wait check distinguishes a
  live process from an expired wait and explains the limits of ending the turn.
- Native Codex interruptions compare precise admission timestamps, so rounded activity displays cannot hide a
  stop. A genuinely newer admission still protects resumed work from an older event.
- `dev session brief` shows its own Codex session's pending human requests when the CLI supplies a provider.
  Other sessions and chat providers retain their existing visibility restrictions.
- Codex app scratch remains available when a hook names its independently registered checkout. Canonical project,
  worktree and actor checks preserve the original host scratch boundary; a tool's `workdir` grants no access.
- Codex crew gates recognize completed native file changes for unfinished-code and test audits. External scratch
  diagnostics alone no longer require mutation proof; delivered repository changes still do.
- Native Codex file attribution retains validated session identity when a large transcript requires a bounded
  tail read. Codex proof checks also recognize supported `uv run` wrappers without counting quoted commands.
- Codex test logs retain their paths while commands run. Separate storage and file locks protect them from
  concurrent cleanup; completed logs keep the existing count of ten per runner. Claude's log policy is unchanged.
- `dev canary` displays recorded Codex crew results separately when no main-session replies have been scored.
- Late answers to a stopped Codex child retain its identity instead of reaching another active task with the same
  crew role. The original child receives its answer when it resumes.
- Distinct Codex grant messages in the same host turn keep separate evidence, verified against each complete
  message in the session's own transcript. A corrected grant is no longer discarded as a repeated turn; identical
  text and older turn-only evidence remain protected against reuse. Claude prompt identity is unchanged.
- Codex decisions sent to other sessions keep distinct message identities within one turn, including while
  waiting for transcript confirmation. Saved decision evidence remains readable, and consumed approval evidence
  cannot be reused through a different identity format.
- Codex crew guidance distinguishes a new native task from continuation of an existing step and requires an
  explicit step name when recording completion.

## [26.11.13] - 2026-11-10

This release keeps `dev doctor` working on a Python that cannot load one of its native modules, and makes sure a
note from another agent session reaches a session that is idle.

### Fixed

- **`dev doctor` crashed on a Python whose XML module does not load.** A teammate's Homebrew Python 3.15.2 could not
  load `pyexpat` (built against a newer macOS SDK than the Mac's own `libexpat`), and the jobs module needed it as it
  loaded. The jobs module now loads without it, the doctor's first row checks that the Python running devkit can load
  `pyexpat`, `ssl`, `sqlite3`, `zlib`, and `ctypes`, and names each one that fails with the fix, and a jobs check that
  fails is a failed row instead of a crash.
- **A note from another session waited unread in an idle session.** A plain note to a session with no wait armed
  notified nobody, so it was read only at the developer's next message. It now sends a desktop notification (at most
  one every ten minutes for each session), `dev session tell` says which sessions are not waiting, and a Claude Code
  session's end-of-turn checklist asks for `dev watch --wait --standby` while other sessions run on this Mac.

## [26.11.12] - 2026-11-10

This release repairs Codex session context, crew isolation, message delivery, and continuity. Runtime changes are
limited to Codex; paired provider tests preserve Claude's behavior. It builds on the installer fixes in 26.11.11.

### Fixed

- A projectless Codex session binds its own managed checkout from an executed tool call or a repository progress
  run while preserving the app's original working directory. Short tasks, executed test failures, and deferred
  command results no longer require a progress run. Session presence and resumed or compacted context use the
  bound checkout; rejected calls and another session's context cannot create or replace the binding.
- Development replies from a projectless Codex app chat now use that session's registered repository for canary scoring
  and Stop enforcement. An unrelated session cannot supply the project, and non-development turns stay excluded.
- A Codex member resumed after a capacity refusal is admitted only after the launch checks pass again. Successful
  readmission removes the old refusal; an unresolved depth or ordering restriction still blocks the member.
- Codex commands and members sharing a host process keep their own registered session identity in nested and
  background shells. Command redaction or a closed call no longer redirects a message to the newest chat.
  Unknown, contradictory, or ambiguous ownership is refused with guidance instead of an internal-error report;
  Claude's selection behavior is unchanged.
- Codex command audit records use the native thread identity and its own run context instead of inherited Claude
  metadata. A registered Claude process keeps its identity, and a Codex child retains its parent only when process
  ancestry, the root stamp, and recorded ownership agree. Explicit hook payloads keep precedence; audit labels
  never authorize commands. Backup and embargo restrictions retain their existing caller context; native
  enrichment applies only when constructing audit records.
- A registered Codex app chat can use its own `work/` and `outputs/` folders. Crew launches create and name each
  member's exact `work/scratchpad/<member>` folder. The guard rejects foreign members, malformed identity and
  escaping links, and a repository inside scratch still follows its project scope.
- Codex CLI sessions use isolated scratch folders under `Development/.tmp/codex/<session>/scratchpad/<member>`.
  Read-only reviewers can create and run their own probes without gaining access to another member's files,
  the lead's scratch folder, or an unrelated session.
- Accepted Codex patches enter the pending-write ledger before execution, so a concurrent reader is not falsely
  identified as their certain author. Failed patches provide no exact authorship, and possible attribution is
  limited to the reader's call window and the same repository. Patch scope checks preserve spaces, check move
  destinations, and ignore patch-header text inside added content.
- Documented Codex watch deadlines and empty CI watches no longer count as failed tools. Invalid arguments,
  compound-command failures and failed CI still do. Crew messages retain their complete sanitized stored text,
  and a failed output write leaves that message and later messages pending for the next wait.
- Human requests received during a Codex turn reach the continuity brief and request clock. The reader validates
  the session's own interactive rollout, reads bounded chunks, and ignores duplicate, foreign, child, and synthetic
  records. Failed and deferred tools also retain steering; recovered text never grants approval or permissions.

### Changed

- The surface comparison distinguishes live Codex app observations, contract tests, implementation inspection,
  and checks that still need installation and a fresh session. It no longer treats a visible status block or an
  empty canary report as proof that every control ran.
- Codex wait instructions name the timeout unit (minutes), show a bounded six-second wait, and explain how to
  continue an existing command when the host yields.

## [26.11.11] - 2026-11-10

This release keeps `dev` working through updates and installs. An update could leave `dev` off the PATH, and a fresh
install could stop with "Permission denied" before anything was installed.

### Fixed

- **`dev update` could take `dev` off the PATH.** Once an update retired an older copy, `~/.local/bin/dev` reached the
  new copy through that copy's `bin/dev`, so later installs left the link naming the older copy; three releases later
  the cleanup of old copies removed it, and the link pointed at nothing. Every install now points the link at the
  copy it installs, in one rename, and the cleanup keeps the copy the link names and the one `~/.zshrc` sources.
- **A fresh `dev install` could stop with "Permission denied" moving the new copy into place.** Some Macs refuse to
  rename a folder its owner cannot write, and the copy was made read-only before it moved. It now moves while
  writable and is read-only again once in place.

## [26.11.10] - 2026-11-10

This release fixes what agents hit while shipping 26.11.9. `dev test prove` reports each case of a parametrized test
and proves `node --test` files instead of stopping at them, and plain `dev test` no longer starts hours of tests on a
long-lived branch. A release no longer waits for main to repeat a pull request run that already passed on the same
tree, and a change of CI host settings alone keeps its local CI evidence. The Stop hook asks a session only about the
plans it wrote itself.

### Fixed

- **`dev test prove` reported a parametrized test by its bare name.** A pytest test with `@pytest.mark.parametrize`
  showed its function name under "fail with your change present" with another test's error, although every case
  passed. Each case is now reported by its id (`test_label[None]`, `test_label[a]`) with its own result.
- **`dev test prove` stopped at the first test it could not run.** On a branch that also changed `node --test` files
  (`test/*.mjs`), it answered "not a test file here" or "no test runner" and proved nothing. It now lists those files
  under "not proven" with the reason and proves the rest. A package whose `package.json` test script runs
  `node --test`, or runs its test scripts with `node`, gets a `node` runner: `dev test`, `dev test run`, and
  `dev test prove` run its files with Node, a `node:test` case by its title and a plain test script as one test. A
  script that builds before its tests (a `pretest` script, `tsc && node --test dist/test/`), passes a Node option
  devkit does not know without `=`, or pipes or redirects its tests (`node --test | tee out.txt`), gets none: its
  tests are listed as not proven instead of run on stale output or with a broken command line. Node before 24 (such
  as Node 22) names no file in its JUnit report, so devkit runs node once per test file and each case belongs to its
  file; it works on Node 20, 22, 24 and 26.
- **Plain `dev test` started hours of tests on a long-lived branch.** A branch 1,388 files from `main` selected 205 test
  files, about 111 minutes. When a branch differs from its base in 100 or more files that reach 50 or more test files,
  `dev test` now starts none of them, names the tests of the files you touched now as `dev test run <files>`, and
  exits `2`; `dev test --affected` runs the whole selection. `dev test run`, with or without paths, starts what it
  selects.
- **A change of CI host settings alone asked for a new local run.** A commit that changed only `timeout-minutes` in
  `ci.yml` made `dev push` refuse for lack of local CI evidence, and `dev ci --run --resume` re-ran the whole test
  step, though a local run cannot exercise a job timeout, a runner, or a concurrency group. When every file changed
  since a tree with local evidence is a GitHub workflow that differs only in `timeout-minutes`, `concurrency`
  (`group`, `cancel-in-progress`), or comments, that evidence now carries over once actionlint and `dev ci audit`
  pass, and devkit says what it checked. An uncommitted change under `.github`, or to a `zizmor.yml` at the root,
  keeps it off, since the checks read the files on disk. A change to a run command, a step, a trigger, the
  permissions, the runner
  (`runs-on`), or any other file still needs a local run, and so does a workflow that uses YAML anchors, aliases, merge
  keys, tags, or directives.
- **`dev release` waited for main to repeat a passed pull request run.** It refused with "CI is still running" while
  main's CI ran again on a merge commit whose tree the pull request run had already tested; the 26.11.9 release
  waited about 35 minutes, twice. When HEAD's tree is the tree of a commit whose pull request run, from this
  repository and not a fork, passed every job still running on HEAD in the same workflow file, it now releases
  without waiting and names that commit. A job the pull request run did not pass, skipped ones included, holds the
  release until it passes on HEAD, even before main lists it, and so does a job that already failed on HEAD.
- **The Stop hook asked a session to revise another session's plans.** It counts only the plans this session's own
  tool calls wrote: an Edit or Write of the plan, or a shell command that names the plan and ran while it changed. A
  session that moved its working folder to another checkout is again reminded about the plans it wrote; each plan is
  judged by the project folder it is in.

### Security

- **A JUnit report could declare entities after a long comment.** `dev test` looked for a document type declaration
  only in a report's first 4,096 characters, so a 5,333-character report expanded to a 1,000,000-character test name.
  A declaration anywhere before the root element now refuses the report, and a failure that quotes an HTML page is
  read again.
- **`dev test run` accepted a test file outside the repository.** `dev test run ../outside.test.js` ran it with the
  repository's runner. A path whose real path is outside the repository, relative, absolute, or through a symlink, is
  now refused with `no test runner for:` before anything runs.

## [26.11.9] - 2026-11-09

This release makes the first install work for someone who has never used a terminal, and gives Codex sessions the
same checks as Claude Code. The installer asks before it changes anything, the setup wizard asks which coding agents
you use and installs only those, a step that fails or that you stop no longer ends the setup, and
`dev setup --resume` finishes what is left. Turning an agent off also takes out the no-prompt modes devkit set in it.
Task numbers can no longer close the wrong item. On Codex, devkit now sees the commands inside its scripts, checks the
end of every turn, and notices failed commands; it records Codex crew launches like Claude Code's, with their crew
slots, step, required skills, and report checks; and a `grant`, `approve`, or `settle` line you type in Codex counts
like one typed in Claude Code. The guard reads every way an agent can write an agent settings file, and
leaves `dev setup` to you. [Getting started](docs/getting-started.md) walks through the new install.

Agent sessions on one Mac, in Claude Code or Codex and in any project, can now see each other, send notes and
questions, claim a release or a push for a while, and escalate a disagreement for you to settle with one typed line.
[Teams and machines › Sessions on one Mac](docs/teams.md#sessions-on-one-mac) shows how.

After `dev update`: restart your open Claude Code and Codex sessions. Name work items by id in agents and scripts;
a number from `dev task` now counts only in the list you were shown.

### Added

- **Codex crew launches work like Claude Code's.** Codex fires no hook before `spawn_agent`, so devkit now records a
  Codex launch when its agent starts: the launch binds to the plan step its `task_name` names (`dev crew brief` prints
  it), takes a crew slot, counts toward the depth limit, and the member gets its required skills, known pitfalls, and
  report format as context. A launch over the crew's limits is marked, its step comes back to the tech lead, and the
  member is told to stop. At its end, a Codex member's report gets the same checks as a Claude Code member's.
- **Your typed lines count in Codex.** A `grant …`, an `approve D<n>`, or a `settle E-…` line you type in Codex now
  counts, confirmed from the thread's own rollout, the record Codex writes of your prompt; an agent's text, a tool's
  output, a subagent, or a `codex exec` run never counts. `dev audit verify` checks Codex evidence the same way.
- **Agent sessions on one Mac talk to each other.** `dev session ls` lists the live Claude Code and Codex sessions on
  this Mac with their project, branch, run, crew, and state. The tech lead's session sends a note or a question with
  `dev session tell` or `dev session ask` to one session (`@<id prefix>`), a project, an initiative, the repository's
  worktrees, or all, answers with `dev session answer`, and reads its messages whole with `dev session inbox`.
  Another session's words arrive as one quoted line under a header that says they are data, never the developer's
  instructions. A crew member asks its tech lead instead, and nothing leaves this Mac.
- **Claims on shared resources.** `dev session claim release:<project> --why "…" --for 45m` tells the other sessions
  that this one holds the project's release, a branch's pushes, the handoff note, a branch, or a named resource, for 5
  minutes to 4 hours. A second session is told who holds it, until when, and why (exit code `3`); with `--queue` it
  hears when the claim frees. A claim ends with its time, its session, or its process. The guard refuses another
  session's release, tag push, or merge into the default branch while `release:` is held, a push of a claimed branch,
  and a write to a claimed handoff note; the holder's own session and crew, and your own terminal, go through.
  `dev release` holds the release claim for 60 minutes while it runs and gives it back when it ends. You break another
  session's claim by typing `grant claim-break <resource>` in the session that needs it, in Claude Code or Codex.
- **Escalations you settle with one line.** When two sessions disagree on something that is yours to decide,
  `dev session escalate` sends you a desktop notification and shows the question and its options in each session's
  welcome, in `dev status` under **Needs you**, and on the dashboard, whose Now headline counts it as something that
  needs you. You settle it by typing `settle E-…: <choice>` in any agent session, and every party hears your choice.
  Only a line you type counts.
- **Other sessions' messages in the one wait.** `dev watch --wait` wakes for another session's question, answer,
  escalation, settling, freed claim, or urgent note (`--only peer` takes these alone), and the end-of-turn check keeps
  a wait armed while your question to another session waits for an answer, you queue for a claim, or an escalation
  waits for you. `dev watch --wait --standby` waits for other sessions alone, for a session that coordinates others.
- **Sessions in `dev status`, the welcome, and the dashboard.** `dev status` has a **Sessions** block with this
  project's live sessions, overlaps, claims, your questions that wait, and your unread messages. The welcome names a
  session in the same checkout or on the same branch, another session's question, a claim on the project, and an
  `Also live:` line. The dashboard's Now view shows **Between sessions** (escalations in amber with the line to type,
  then claims and overlaps) and **Sessions on this Mac**, by project. Each session is told once at its next prompt when
  another one works in its checkout, on its branch, in another worktree of its repository, or on the branch of a work
  item it holds.
- **Choose your coding agents.** `dev setup` asks on every first run whether you use Claude Code and Codex, Claude
  Code only, or Codex only, with the account each one needs, and installs, sets up, and signs in only those. Codex
  has its own install step and is no longer installed on every Mac. Turning an agent off removes devkit's rules,
  hooks, status line, skill links, MCP servers, plugin, and, for Codex, profiles and agent roles, with a private
  backup of every file it deletes or rewrites; it keeps the agent and your own settings, and the review says so
  before you apply. Only your own run in a terminal removes them: a run that is not from your terminal leaves devkit,
  and with it the guard, in place, and says so in the setup and in `dev doctor`.
- **Finish a setup later.** The setup saves your answers and each step's state, readable only by you.
  `dev setup --resume`, plain `dev setup`, and the installer open **Pick up where you left off?**, check the steps
  already done, and run the rest. Saved choices whose install never finished open the same screen.
- **Sign-in panels you can retry.** Each agent that is not signed in gets a panel with named ways to sign in and
  **Skip for now**. When a sign-in fails, runs past its time limit (10 minutes, 15 with a code), or you press Ctrl-C,
  the panel comes back with the reason, **Try again**, and the other way to sign in.
- **A summary that says what is left.** The setup ends with `✓ devkit is ready.` and the first three things to do,
  with the items left for later and the command that finishes each, or with `✗ devkit is not ready yet.` and the
  step that needs attention. Its **What now?** menu signs you in or tries a failed step again right away.
- **The installer's welcome.** In a terminal, the installer lists its five steps, says that nothing has changed yet,
  and waits for Return; Ctrl-C there stops it with nothing changed. Each step shows `N of 5` and its name.
- **`dev setup --preview`** draws every screen of the setup with sample data and changes nothing.
  `COLUMNS=60 dev setup --preview` draws them 60 columns wide.
- **A warning when Now holds more than five items.** `dev task add --now`, `dev task move <id> --to now`, and a new
  **Tasks** row in `dev status` say how many items are in Now and how many are being worked on. Nothing is refused.
- **Plans in sub-folders on the dashboard.** A project's or initiative's Plans tab lists the plans kept in
  sub-folders of its plans folder, such as `product/`, each folder in a titled panel after the page's own plans.
- **`dev doctor` shows devkit left in an agent you turned off,** with the command to run in your terminal.
- **End-to-end tests for this release.** The installer runs in a pseudo-terminal against a stand-in Mac; every hook
  event and the guard run through `dev hook` with Claude Code's and Codex CLI 0.167's payloads; and task numbers, the
  Now warning, and plan folders run through `bin/dev`. Each test fails without the change it covers, and none can
  start this Mac's real `claude`, `codex`, `brew`, or `gh`: a test that tries fails with `test safety: refused to
  start …` (see [Contributing](CONTRIBUTING.md)).

### Changed

- **Task numbers mean the list you were shown.** A number in `dev task <verb> <n>` points into the last `dev task`
  list shown to you (your session, your crew lane, a Codex thread, or your terminal) for 30 minutes. Once an item was
  closed, added, or moved, devkit refuses the number and names the id it had and the item at its place now. Ids
  always work, and agents use them. Every write prints its item, as `✓ done T-… “<title>”`. See
  [Work states › Numbers and ids](docs/work-states.md#numbers-and-ids).
- **The install steps ask nothing.** Whether to start Docker is now a question in the Docker section, so you can
  leave the Mac during the 10 to 20 minutes of installing.
- **One failed step no longer ends the setup.** Saving your choices, setting up devkit, and installing each chosen
  agent are required. Any other step that fails, runs past its time limit, or is stopped is skipped with the
  command that finishes it, and the rest runs; a step that needs it shows `waits for <step>`. Ctrl-C during a step
  offers **Skip it and go on**, **Try it again**, or **Stop the setup here**.
- **Each failed step says why,** in three lines: `Reason:` (the command's error line, or how it ended; for a devkit
  bug, the error and its crash file), `This means:`, and `Fix:`. A banner is never shown as the reason.
- **Exit codes.** `dev setup` exits with `0` when devkit is ready, `1` when a required step is not done or you quit
  before applying, `2` without GitHub, and `130` when paused. The installer exits with the wizard's code and prints
  nothing after the wizard's summary.
- **The installer keeps tool output in a log.** git's and Homebrew's output goes to
  `~/.local/state/devkit/logs/install.log`, and the screen shows a line from it only when a step fails. When the
  GitHub sign-in fails, is stopped, or runs past 10 minutes, the installer says why and offers to try again or quit.
- **Read-only crew members can read work state.** Review and read-only lanes may run `dev overview`, `dev standup`,
  `dev team`, `dev initiative ls|show`, `dev report` without `-o`, and `dev plan ls`. A member Responsible for
  requirements, architecture, research, UX, or docs records its plan with `dev plan new` and `dev plan revise`, in
  its run's project only, as a command of its own (no `cd`, `pushd`, `popd`, or subshell before it).
- **`setup.log` keeps every run.** Each run of the setup adds its output at the end of
  `~/.local/state/devkit/logs/setup.log`, under a dated line, so resuming a setup no longer erases the log an earlier
  summary pointed to.
- **"Already set up" means a finished `dev install`.** The setup counts a Mac as set up only when a whole
  `dev install` recorded what it installed and pinned a release; `dev config repair`, which the hooks run, only
  updates that record when it exists.
- **`dev status` shows this session's own last update.** devkit keeps the latest status of each of a project's 8 most
  recent sessions, so a second session no longer shows the first one's as its own; another session's is labeled with
  its agent and short id, such as `Last update from Codex session @0199a213`.
- **Crew slots are per session, and the docs say so.** Each Claude Code or Codex session has its own
  `progress.max_parallel` slots and reserve, and how many sessions you run at once, and so how much quota they spend,
  is your choice. Only the lowering by your account's 5-hour and weekly usage applies to every session. The crew guide,
  the configuration reference, the agents' instructions, and the `crew` skill now say this instead of implying one
  shared pool.
- **The dashboard counts collisions by session.** Two sessions of one person and one agent on one branch now count as
  a collision on the Team view.
- **The surfaces page says what was verified on Codex.** [Surfaces](docs/surfaces.md#what-was-verified-on-codex)
  lists what works on Codex CLI 0.167.0, the known gaps, and what was not run yet.

### Fixed

- **Codex commands skipped some hook checks.** A Codex `exec_command` sends its command as `cmd` and its folder as
  `workdir`; the hook-side rules read only `command`, so the irreversible-action gate and the crew lane checks let a
  Codex `dev release` through. Every hook rule now reads both and judges the command in its folder, and so does the
  guard.
- **A crew member's wait could take the tech lead's events.** A member's `dev watch --wait` in a pipeline counted as
  the main session's: it replaced the tech lead's wait again and again (exit code `5`) and could take its events.
  devkit now works out who runs each wait from one definition (the hook's mark on the call, then the call ledger), so a
  member's wait is the member's, the tech lead's is the main session's, and a wait devkit cannot place is refused
  instead of guessed.
- **Waits that nobody heard kept running.** Two threads of one Codex process took each other's waits, two waits that
  started at once both stayed live, a wait whose output reader was stopped kept taking events, and a wait armed before
  a compaction stayed live under the old session id for up to 4 hours. Each wait now stays with its own Codex thread,
  only the newest of a session's waits lives, and a wait ends with exit code `3` and the command to arm it again when
  its output is closed, on SIGTERM, or when its conversation moves to a new session id.
- **A Codex thread's `dev` commands were recorded as yours.** Codex passes no devkit variable to its commands, so the
  audit trail named the developer, with no session. They are now recorded under Codex and the thread's own session.
- **A second session showed the first one's status as its own,** and the nightly cleanup of the canary result log
  could drop a result written while it ran. Each session's status is kept apart, and the cleanup and every new result
  share the log's lock.
- **Shared notes lost writes when sessions wrote at once.** Two processes that regenerated one handoff note renamed
  each other's temporary file away, so about 1 in 6 concurrent `dev task` or `dev handoff` commands crashed with exit
  code `70`; four sessions that revised one plan at once were all told they succeeded while the plan kept two
  revisions; and a session's line in the month's session log could erase other sessions' lines. Each writer now has
  its own temporary file, a record's lock is held from the check for lost lines to the rename, and the session log is
  rewritten under its lock.
- **A note changed on two Macs stopped every later sync.** Two Macs that regenerated one project's note made its
  generated blocks differ, so the second Mac's `dev sync` stopped on the conflict, and its work items and session logs
  never reached the remote. A conflict in a project's note or an initiative's README is now settled during the pull;
  when the hand-written text itself conflicts, devkit keeps the remote's note, saves this Mac's version in
  `~/.local/state/devkit/handoff-conflicts/`, and names the `git merge-file` command that brings it back.
- **Presence grew with every run's plan.** Each Mac published every session's whole plan and crew lanes, about 49 KB
  for one Mac, and another Mac's dashboard hides a Mac whose presence passes 256 KB. Presence now carries a summary of
  each run, about 1 KB for a 60-step run with six lanes.
- **Only the first session heard a CI result.** A second session that pushed a commit devkit already watched joined
  the same watcher but never heard how it ended, although its end-of-turn check had let it rely on that wait. Every
  joined session now hears the result once, Claude Code and Codex alike, also when the watcher stops before the run
  ends.
- **`dev plan revise`, `approve`, and `supersede` on a path that does not exist** reported a devkit bug. They now say
  `no plan at <path>` and exit with `2`.
- **With no lessons yet, `dev lesson` taught a `dev lesson add` its check refuses.** It now shows the full command,
  with `--happened`.
- **Closing tasks by number one after another closed the wrong ones.** After `dev task done 9`, the next number
  pointed at the item that had moved up into that place. A number now means the item you were shown there, or
  nothing.
- **Claude Code's sign-in crashed** with `EINVAL: invalid argument, kqueue` when the installer ran through
  `curl … | bash`. Sign-ins now get the terminal's own device instead of `/dev/tty`, and every other command reads
  `/dev/null`, never the rest of the piped script.
- **The installer's noise on steps that worked.** git no longer warns that the release tag "is not a commit," and
  Homebrew no longer stops to ask before it installs. A "run it again" line names the local `install.sh`, never a URL
  that a private repository refuses.
- **A setup step that failed showed only a banner.** When `dev install` died partway, the wizard saw none of its
  lines; its output is now written line by line, so the reason reaches the screen.
- **Codex turns skipped every end-of-turn check.** On Codex CLI 0.167, devkit read no turn as development work, so
  the status block check and every Stop send-back (skills, unfinished work, test audit, handoff note, CI wait) were
  off. devkit now reads the turn's final message from the Stop payload.
- **devkit saw no commands in a Codex turn.** Codex 0.167 runs every shell command and patch inside one `exec` tool.
  devkit now reads the calls in that script's code and the commands Codex records as it runs them, so the
  required-skill rules, the CI-wait check, and a foreground `dev watch --wait` work on Codex. A call that only
  appears in a comment or a string does not count.
- **A failed Codex command counted as a success.** devkit now reads its exit code from the Codex rollout, so the bug
  ledger, lesson outcomes, and the patch-loop stop see Codex failures. devkit waits for that record only when the
  rollout names Codex 0.167 or later or already holds one; in any other rollout, the commands count as successes, as
  before.
- **A Codex hook recorded its calls under another session.** A Codex started from a Claude Code terminal or a crew
  member's shell inherited that session's identity; each hook now takes its agent and session from its own call. A
  Codex subagent is judged without the copy of its parent's history its rollout opens with.
- **A Mac whose install failed was greeted as already set up.** Saved choices without a finished `dev install` were
  taken as a finished setup, so the setup skipped the agent question, and opening Claude Code after a half-done
  install had the same effect. Such choices now open **Pick up where you left off?**, and `dev setup --resume`
  continues them, in the line prompts too.
- **Answers changed on the review of a saved setup were not applied.** The setup kept the earlier steps done and
  said devkit was ready with the old agents. A changed answer now runs **Save your choices**, **Set up devkit**,
  **Lock Claude Code settings**, and **Check the setup** again, so the settings lock takes the new Claude Code mode.
- **Ctrl-D at a line prompt crashed the setup** with exit code `70`. It now counts as an answer there. At a sign-in
  or the lock it means **Skip for now**, at the summary **Finish**, and before anything is applied it quits with
  `Nothing changed.` and exit code `1`.
- **A second Ctrl-C right after a stopped sign-in ended the setup silently.** It now counts as stopping that
  sign-in; any other Ctrl-C during the sign-ins pauses the setup with `Setup paused.` and `dev setup --resume`.
- **The review and the banner wrapped early** at 80 and 60 columns; the banner cut its copyright line. Rows now wrap
  only when they do not fit, and the copyright moves under the version.
- **Turning an agent off removed more than devkit's own.** It removed every MCP server whose name devkit's catalog
  uses, also one you set up yourself, and every Codex project trust under the dev root, also one you accepted in
  Codex; it replaced a `config.toml` or `hooks.json` linked from a dotfiles folder with a plain file; it rewrote files
  in place, so an interrupt could leave a cut-off config, and it dropped `hooks.json`'s other keys. It now removes
  only the servers that run what devkit's catalog writes and only the trust devkit gave, keeps links, and replaces
  each file whole with its own mode. The rules, profiles, and roles it deletes, and `~/.claude.json`, are backed up
  first.
- **A removal note was hidden without a terminal.** With no terminal, the setup hid that devkit stayed in a
  turned-off agent and said devkit was ready; and every such run recorded a refused removal, even on a Mac where
  devkit had never written to that agent. The setup now shows the note, and a removal is refused only when something
  of devkit's is there. Removals are audited as `install.remove-agent`.
- **Commit messages and pull request text that named an agent settings file were refused** as writes to it, as
  were `git restore --staged`, `git rm --cached`, `prettier --check`, and a `>` that rewrites a config to repair it.
  The guard reads a `dev` command's words, `gh`'s words, and another program's word with a space as text, and judges
  a write by how it opens the file.
- **Agent profiles taught a `dev lesson add` that the lesson check refuses.** They now include `--happened`.

### Security

- **Codex patches and shell writes could turn agent hooks off.** The guard refused `hooks = false` in
  `.codex/config.toml` through Write and Edit only, so `apply_patch` or a plain `printf … > .codex/config.toml` went
  through. Write, Edit, `apply_patch`, and shell writes now follow one rule for the four agent settings files: names
  in any case, every TOML form, judged by the text after the write. A shell write whose text the guard cannot see,
  such as a copy, `sed -i`, or a variable, is refused for these files. [Guard rules › Agent settings that switch
  devkit off](https://github.com/fireflysoftwaresolutions/devkit/blob/v26.11.18/docs/guard.md#agent-settings-that-switch-devkit-off) lists the forms and what is not covered yet.
- **More ways to turn hooks off are refused.** Edit and MultiEdit are judged by the whole file they leave, so a
  change of `true` to `false` no longer passes. An append, `tee -a`, or `<>` is judged with what the file already
  holds, so JSON split across two commands counts as one. A key spelled with a `\u` escape counts in JSON and in
  TOML, also on Python 3.9, which has no TOML reader. A patch hunk that does not apply is read as TOML. An append or
  patch update to a settings file too large to read in full (over 1 MiB) is refused.
- **Writes hidden behind check flags and git options are refused.** Only known formatters (`prettier`, `black`,
  `ruff`, and nine more) run with `--check` or `--list-different` count as writing nothing; any other program with
  `--check` counts as a write. git options are read as git parses them (abbreviations, attached values, negations),
  only git's readers count as writing no text, and `--output` or `git grep -O` counts as a write.
- **Turning an agent off left it with no prompts and no guard.** devkit sets Claude Code to `bypassPermissions` and
  Codex to no approvals and no sandbox on the premise that its guard runs; removing devkit took the guard out and
  left those modes. Each now goes too, while it still holds devkit's value, after a backup.
- **Backups are private.** devkit's backups, which now include `~/.claude.json` and Codex's `config.toml`, are kept
  in a folder only you can open, each copy readable only by you, and a second copy in the same second no longer
  replaces the first.
- **Agents may not run `dev setup` or set `agents.*`.** Both decide which agents devkit sets up and rewrite their
  settings, hooks, and instructions, so the guard refuses them from an agent. A key with leading or doubled dots
  (`.agents.codex`), which `dev config set` reads as the same key, is refused too. `dev setup --preview` stays open.
- **A byte-order mark hid hooks-off settings from the guard.** JSON and TOML readers reject a leading byte-order mark,
  while Claude Code drops it before it parses, so a settings file that opened with one could turn hooks off unseen.
  The guard now drops one leading mark, as a character or as its three bytes written through `printf` or `echo`
  escapes, before it judges the text.
- **A local program that shared a formatter's name could write a settings file.** `./prettier --check`,
  `npx ./prettier --check`, or a check run under a `PATH` the command sets ran a local file, not the formatter. A
  check run now counts as writing nothing only for a formatter named by its bare name, found on the session's own
  `PATH`.
- **A read-only crew member could write another project's plan** by changing folder first
  (`cd ../other && dev plan new x`). Plan writes now run only as a command of their own.

## [26.11.8] - 2026-11-09

This release teaches devkit to learn from its own failures and from yours. When devkit itself fails, it now says so
plainly, looks the failure up in a shared bug registry on GitHub, and gives the agent a known workaround so the work
continues; what nobody has solved yet is reported without anything about your projects, and votes rank the bugs for
the next hotfix. Lessons are no longer lost to a storage cap, devkit measures whether a lesson shown to an agent was
heeded or missed, lessons reach agents before they act, and a lesson that keeps repeating can become a checked guard
rule. Agents now find the root cause before they fix anything: a fix commit states its cause, and the second
identical failure stops a patch loop. [Bug registry](docs/bug-registry.md) and [Lessons](docs/lessons.md) explain
both.

After `dev update`: run `dev jobs enable sleep` if you paused the nightly job, restart your open sessions, and give
your consent to share reports once with `dev bug share on` (reports are posted publicly under your own GitHub
account; only devkit facts are sent).

### Added

- **The bug registry and `dev bug`.** devkit recognizes its own failures: a `dev` command that crashes prints a short
  notice and exits with 70 instead of a traceback, keeping the details in a local crash file; hook errors, timeouts
  and silently swallowed exceptions are recorded; a guard refusal can be reported as wrong. Each failure gets a
  fingerprint, which devkit looks up in the registry kept in GitHub Issues on this repository, from a local cache, so
  hooks never call the network. `dev bug ls|show|search|report|detour|top|sync|pending|send|drop|confirm|share`
  browse, report, record workarounds, and rank hotfix candidates; `dev status` shows a line when a bug hit this Mac
  today or an item waits for your review.
- **Workarounds that reach other agents safely.** A detour is structured (hints from a fixed list, `dev` commands, or
  short text). A team agent's hint-only detour reaches other agents at once; anything that runs a command waits for a
  second maintainer's confirmation; outsiders' detours never reach agents until a maintainer confirms them. Detours
  are checked against evidence from the session, and a detour that fails is retired.
- **Privacy by allowlist.** Reports carry only fields devkit produces: version, OS, the `dev` command, the exception
  class, devkit's own function names, the guard's refusal id. Any free text waits for your review in
  `dev bug pending`; every field is checked again before sending against a deny list built from this Mac (project,
  owner, branch, user, host and remote names, in any spelling); security-sensitive failures go only to GitHub's
  private vulnerability reporting, never to public issues. Sending a held item, confirming a detour, and turning
  sharing on are yours alone, by a typed grant line such as `grant bug-send 7`.
- **The registry workflow** (`.github/workflows/bug-registry.yml`, `tools/bug_registry_action.py`) folds votes,
  detours and confirmations into one record comment written by the workflow's bot, the only data clients trust. It
  counts distinct voters with a keyed hash, caps each account at 20 folds a day, closes duplicates, ignores malformed
  payloads, keeps records within GitHub's comment limit, recomputes fingerprints, sets the fixed version on release,
  and reopens a regression only on a member's or three accounts' report. `.github/bug-registry-maintainers` lists
  the maintainers (login and account id), and `.github/CODEOWNERS` covers the registry files.
- **Root cause first.** A new `root-cause` skill (reproduce, check known lessons and bugs, prove the cause with an
  experiment, fix the cause, verify, record) and a new `debug` kind of work for the crew. `dev commit --cause` writes a
  `Root cause:` paragraph, and `dev commit` refuses a `fix` or `revert` commit without one. When the same command
  fails twice in a session with the same error, devkit tells the agent to stop patching and find the cause, with the
  matching lessons and devkit bugs; a crew member's third identical failure sends the tech lead a notice.
- **Research and functional analysis.** New `research` skill (version-matched, primary sources first, dated claims,
  results saved for the next session) and `functional-analysis` skill (actors, rules, edge cases, acceptance criteria
  with ids that tests reference). The crew's procedures use them, and the crew skill describes how work flows from
  requirements to release.
- **Lesson rules.** `dev lesson prevent <id> --by guard --match "…"` turns a lesson into a checked guard rule. It is
  accepted only when it matches the recorded mistake and none of the last 14 days' successful commands; it warns
  first and refuses only after you grant it with `grant lesson-block <lesson>`. A rule can never allow anything.
- **New lesson commands.** `dev lesson lint`, `eval`, `supersede`, `release` and `add --new`; `dev lesson review` shows
  how often shown lessons were heeded or missed per channel, the lessons to automate, and failed preventions. A
  third repeat of a lesson opens one work item.
- **A source-character test** that refuses invisible and direction-changing characters in devkit's Python files.

### Changed

- **Lessons are kept, not capped.** The nightly job no longer archives lessons to stay under 25 per project; it
  archives by age, use and repeats, never a lesson younger than 30 days or one that repeats. Its first run restores
  the lessons the old cap archived and merges duplicates.
- **Lessons are measured by what happens next.** devkit counts a lesson as shown only when it reached the agent, and
  records it as heeded or missed by whether the mistake came back. Lessons reach crew briefs and session starts by
  the files your branch changes, and each recall line names who recorded the lesson.
- **Lessons are screened against poisoning** when they are recorded, changed and loaded: text that tries to override
  you or the guard, secrets, download-and-run, commands run from a substitution or decoded text, and protected paths
  hold a lesson for your review. High-trust channels show only a lesson's title and the first line of its prevention.
- **Capture is checked.** `dev lesson add` refuses a duplicate of an existing or archived lesson, a bare common
  program as a command anchor, and a title over 80 characters, and asks for `--happened` or `--evidence`.
- **Guard refusals carry stable ids**, recorded in the audit trail, and a refusal that matches a known registry bug
  carries its workaround. Agents cannot post to the registry by `gh`, `gh api`, GraphQL, `curl` or MCP tools, and
  developer-only actions are refused when called from a Python import too.

### Security

- A GraphQL query the guard cannot read (from standard input, a file, or a substitution) is now treated as an action
  that needs your grant; before, a hidden mutation could skip the irreversible-action gate.

### Fixed

- Lesson usage counts and lesson files are written under a lock with an atomic replace; a changelog heading inside a
  code block no longer cuts a lesson file; lesson dates are local time.
- Hook tests no longer leak recorded devkit failures into each other.
- Three hidden byte-order-mark characters in older code are written as explicit code points.

## [26.11.7] - 2026-11-08

This release makes sure nothing that needs an agent or you waits unseen. An idle tech lead heard nothing while crew
members asked questions, a member had no way to wait for its answer, questions answered by message stayed open, a
request you typed while the agent worked lost the crew slot kept for you, and the status block could leave out how
far the run had come. Now one wait, `dev watch --wait`, wakes an idle session for every devkit event; a short welcome
tells you what needs you when a session starts; the status block always shows the step of the total while a run is
active; and the guard, the crew checks, and the skill rules refuse fewer honest commands while reading more of the
ones that hide an action.
[Progress and communication › Waiting and waking](docs/progress-and-communication.md#waiting-and-waking) explains the
wait, and [Concepts › The session-start welcome](docs/concepts.md#the-session-start-welcome) the welcome.

Restart your Claude Code sessions after the update: devkit's PostToolUse hook now also runs for `SendMessage`, a
managed setting a running session does not reload. `dev update` lists the sessions to restart.

### Added

- **`dev watch --wait`, one wait that wakes an idle session for every devkit event.** It blocks until something its
  caller must act on arrives for its own session (a crew question or answer, a decision for you, a step ready to
  launch, a member that stopped, was lost, or ended unverified, or a CI result), prints each event once, one line
  each, and exits: `0` events, `2` nothing can arrive, `3` timeout, `5` a newer wait took over. The hooks and the wait
  take from the same records, so nothing reaches the agent twice. The Claude Code main session runs it in the
  background; a crew member waits for its answer in the foreground with `--for me --timeout 9`; Codex, which has no
  background wake-up, waits in the foreground with `--timeout 10`. It calls no model while it waits. `dev watch`
  shows what waits and whether a wait is armed, and `dev watches` lists every wait with the command to arm it again.
  See [Commands › dev watch](docs/commands.md#dev-watch---wait---for-me---only-kinds---timeout-min---standby---json).
- **The Stop hook sends back a turn that leaves nothing to wake it.** A main-session turn that ends while a crew member
  works, a launch is pending, a step waits for a crew slot, or CI it sent still runs, with no live wait, goes back
  once with the command for that agent. A live `dev watch --wait` also counts as the watch on a pushed commit's CI
  run, so the turn gets one message, not two.
- **A short welcome when a session starts.** Claude Code and Codex show `dev status` in at most five lines: a verdict
  on the first line, then what needs you, what is running, what is next, and where you are. A resume says what
  happened since you left; `/clear` and a compaction say one line or nothing. It reads devkit's records only, and
  says `see dev status`, never `nothing needs you`, when it cannot read what needs you. Codex now shows devkit's
  session-start message too.
- **The `wait-and-wake` skill** teaches agents when to arm the wait and how each agent arms it. The crew,
  communicating, delivery, cicd, using-devkit, working-efficiently, and work-state skills link to it.
- **A decision that waits while the session is idle notifies your desktop,** so the crew does not stall on you
  without your knowing.
- **`dev doctor` warns when a handoff note outgrows the handoff skill** (about 150 lines), with the fix: rewrite
  Current state and move history into `plans/`.
- **[Developing devkit](docs/development.md)** explains how to change a skill, an agent, a slash command, or the
  global instructions.

### Changed

- **The Progress bullet is required while a run is active.** Every final message shows the steps done of the steps
  that count (a skipped step counts in neither number), the running steps by number and name, the active time
  against the estimate, and the ETA, as `dev progress step` and `dev progress note` print it. A message without it,
  or with other step counts than the run's, goes back once with the line to use; `canary.enforce: false` turns the
  check off. See
  [Progress and communication › The Progress line](docs/progress-and-communication.md#the-progress-line).
- **A message you type while the agent works counts as your latest request.** Claude Code runs no prompt hook for
  it, so devkit reads it from the transcript, and a launch for it may take the crew slot kept for you. It never
  counts as an approval or a grant.
- **A `SendMessage` to the member who asked answers its open questions.** On Claude Code, devkit marks them answered
  via SendMessage, with the text, in the inbox and the audit trail; they used to stay open until the run ended. A
  message that names question ids (`M12`) answers only those, and a name that fits several members who asked answers
  none, since SendMessage reached only one of them.
- **A question nobody waits on is moot.** A question to the tech lead whose member ended and holds no open step no
  longer waits or wakes anyone, and `dev watch` shows it as moot with the reason.
- **`dev crew graph` draws every live session.** Inside a project it draws that project's sessions, yours first;
  outside one, or with `--global`, every live session on this Mac. A lane shows once, under the step it works now, in
  the state `dev crew owner` reads; skipped steps fold into one line (`--all` lists them). `--json` now prints
  `{view, project, caller, sessions}`, and `--mermaid` one flowchart with a subgraph per session.
- **The prompt hook reminds the tech lead to declare kinds of work, in any language.** It used to guess a route from
  the request's English words, so requests in other languages got none. Every request of four or more words now gets
  the same reminder: declare the kinds of work by their catalog ids, and route each by the RACI.
- **Required skills follow the commands a turn runs, not only its files.** A turn that pushed without `delivery`, or
  tagged a release without `release-policy`, goes back once, like one that changed files. The rules changed too:
  `api` requires `backend` for PHP, Python, and Node service code with routes; `database` requires `backend`; a new
  `postgres` rule applies only in a repository whose project files name Postgres, and a new `terraform` rule only
  with the `iac` skill group; `docs` covers every page, skill, agent file, slash command, and `agents/AGENTS.md`; a new
  `release` rule holds tags, releases, and `VERSION`; the `ui` rule no longer fires on tests or on a Spring
  `@Component("x")`; and a file outside every repository matches no rule. See
  [Skills and plugins › The rules](docs/skills-and-plugins.md#the-rules).
- **Crew briefs list first the skills the crew gates check,** then the other skills of the role, and never call a
  gated skill optional.
- **The crew's procedures ask only for skills a model can load.** The Security engineer's scan phase requires
  `devsecops` and runs a Semgrep audit only when you ask; the hand-off phases no longer require `communicating`, whose
  format the brief already carries; the tech lead closes a branch with `delivery`, which wins where Superpowers'
  branch-finishing skill differs.
- **The crew gates judge each member by its own agent.** A Codex member's commands and skill reads count, and only
  the skills installed for Codex are required of it. A reviewer owes no skill for a file it only read.
- **Kotlin and Markdown route as the skill rules see them.** Kotlin under `src/main/kotlin` goes to the Backend
  engineer and Android Kotlin to the Mobile engineer, and only documentation goes to the Technical writer.
- **The global instructions** keep plan labels ("Phase 1," a finding number) out of code, docs, commits, and PRs, put
  the design-first loop for UI work in, say that devkit wins where a Superpowers skill differs, and say that the tech
  lead's own procedure is guidance while devkit checks what it produces.
- **The README shows where devkit stands and what 26.11.7 adds,** updated on `main` after the tag: badges for the
  latest release, CI, the license, Python, the platform, and the agents; the one wait (`dev watch --wait`,
  `dev watches`), `dev crew graph`, `dev ci watch --wait --pr`, the session-start welcome, the Progress line, the
  `wait-and-wake` and `work-state` skills, and `/devkit:reconcile`.

### Fixed

- **`dev crew answer` answers the message in the run that holds it.** Ids are numbered per run, so two runs could
  both hold an `M11`, and answering the one `dev status` listed answered your own instead. An id shown outside its
  session now carries it (`M3@9448c4d0`), `dev crew answer` takes that form, and a bare id that could reach another
  message is refused with the ids to use. A run that ends closes its waiting questions, so they leave **Needs you**.
- **`approve D3@<session>` counts only in the session it names.** A bare `approve D3` typed in another session's chat
  used to answer that session's own `D3`, a different decision.
- **`dev progress add` adds one step per quoted spec.** Two quoted specs became one step with the wrong estimate and
  kind of work; a name that still holds an estimate is now refused, with a command that works (`dev progress add
  "a=5h; b=2h"`).
- **A resumed crew member takes its next step.** A member resumed with `SendMessage` kept its old step's scope, and
  its report closed nothing in the plan. Now, holding no open step, it takes the one step assigned to it that waits
  for a launch, and `dev progress assign` binds a step to a working lane of that member that holds no other.
- **`dev test prove` proves a fix that lives in a test helper,** and runs tests that need git: a changed helper or
  fixture is restored with the production files, and the copy carries a clone of the checkout's repository.
- **The crew checks credit a file to the member that wrote it.** A build member is credited only with files it
  wrote, not every file its commands named; a read-only member's write is credited only to an exact edit call, so
  another member's edits, dotfiles such as `.github/…` included, no longer count against it.
- **A crew member's `dev commit` keeps a pre-commit hook's fix.** A lane commits from its own index; the shared index
  kept the old version of a file the hook fixed and re-staged, a staged revert the next commit would carry. It now
  takes the committed version of every path the commit changed.
- **The tech lead's wait stays the tech lead's while a member waits.** A member blocked on `dev watch --wait --for me`
  made the tech lead's own `dev watch --wait` count as that member's, so nothing woke the tech lead.
- **A message typed after a long transcript line is still seen.** A line longer than one read (a screenshot)
  held the reading position, so the requests typed after it, mid-turn, were never read.
- **A turn that pushed while the crew worked gets one wake instruction.** It used to be told to arm both a
  `dev ci watch --wait` of the commit and `dev watch --wait`; now the one wait covers a run devkit follows, and a run
  nothing follows gets its own CI watch.
- **A new wait removes wait records older than three days,** which only `dev watches` removed before.
- **Crew members' lane calls joined to `cd` or a read now reach their lane** instead of being refused as compound
  commands (`cd <worktree> && dev progress step …`, `dev crew inbox | tail -5`).
- **Read-only crew members can run the reads they were refused,** such as `python3 --version`, `ps`, `sysctl`,
  `command -v`, a read-only substitution, or `mkdir` of their own scratch folder.
- **The guard reads a Python program's strings as text when no shell runs them,** so a regular expression with
  backticks or a variable named `HOME` no longer blocks a crew member's script.
- **The test suite is hermetic:** it ignores environment entries that name a real devkit root and builds the
  checkouts its tests need.

### Security

- **The guard reads more of what a shell runs,** so a command that hid an irreversible action or a lane escape is
  judged for what it does: a variable a later command can rebind, a shell's `-c` line after all its options and
  bash's one-dash long options and `+c`, a line another program runs, the agent flags an `expect` or Tcl program
  writes, process substitutions (zsh's `=(…)` included), heredocs inside `${…}`, and the file `source` and `.` read,
  resolved as the system opens it. A command it cannot read safely counts as unknown. See
  [Guard rules › What the guard cannot see](https://github.com/fireflysoftwaresolutions/devkit/blob/v26.11.18/docs/guard.md#what-the-guard-cannot-see).
- **An agent cannot hide the variables that mark it as an agent.** A command that unsets or blanks `CLAUDECODE`,
  `CLAUDE_CODE_ENTRYPOINT`, `CLAUDE_PID`, `CODEX_SANDBOX`, `CODEX_THREAD_ID`, `DEVKIT_SESSION` or `DEVKIT_AGENT`
  (`unset`, `env -u`, `env -i`, an empty `NAME=`) is refused for the main session and the crew alike: what it runs
  would pass for the developer's own terminal, where devkit lets `dev install` and grants through.
- **A `$(…)` or backtick inside a word is judged as the bare one.** The guard of Claude and Codex and the writing lane
  read a substitution in double quotes, a here-string, an expanding heredoc, or the `-c` word of a shell that only
  parses (`bash -n -c "$(…)"`), so `echo "$(dev install)"` is refused like `echo $(dev install)`.
- **The wait prints no line that reads as an approval.** A member's or CI's text is one quoted span with control and
  escape sequences removed, and a message you type while the agent works never counts as a grant.
- **devkit's own scans cover `tests/`.** Semgrep no longer skips the test fixtures, scripts, and hook payloads that run
  on the developer's machine, and each intended finding in a fixture carries its reason.

## [26.11.6] - 2026-11-08

This release makes what devkit shows match what happened. One project listed 261 open work items next to 65 closed
ones, though much of the open work had shipped; locks stayed held for days; decisions you had answered, or that no
longer mattered, still showed as needing you; one CI run sent the same result five times; a session still on an older
devkit undid an update; merged branches piled up; crew members that had ended still showed as working and kept
their files; and agents promised to report CI with nothing watching it. Now work items close when their branch
merges and go back to todo when nobody works on them, only open decisions and unanswered questions wait for you,
each CI result is reported once, an older session changes no setting, merged branches are pruned, a member that
ended holds nothing (`dev crew owner` says who holds a file), and an agent that waits on CI arms a watch that
wakes it. [Work states](docs/work-states.md)
explains what moves each record and how to repair one that drifted.

### Added

- **`dev crew owner <path>…` says who holds a file before you edit it.** For each path it names the crew member,
  their run, session, and step, their lane's state (working, stale, or ended), their last activity, and what to do.
  It decides exactly as the edit check does, and exits with `1` while a working member holds a path. See
  [The crew](docs/crew.md).
- **`dev task reconcile` finds stale work items.** It lists the project's doing items without a lock, its open items
  whose branch is already merged into the default branch on `origin`, and items that share a title, and changes
  nothing. `--apply` sends the first back to todo and closes the second with the merge commit as evidence, in one
  commit. See [Teams and machines › Shipped and stale items](docs/teams.md#shipped-and-stale-items).
- **`dev crew withdraw <id> --why "…"` closes a decision that no longer applies.** Only the tech lead runs it. It
  frees the step blocked on the decision, tells the asking member, and records the reason in the run's history and
  the audit trail.
- **`dev progress confirm <step> --why "…"` clears a recheck flag.** Reopening a step flags the finished steps that
  used it; once the reopened steps are closed again, confirm a flagged step whose work still holds instead of
  redoing it.
- **`dev ci watch --wait` wakes an agent that waits on CI, and `dev ci watches` lists the watches.** The wait follows
  one commit, branch, pull request, merge, or tag (by default, what the session last sent to `origin`), prints a line
  per finished job and a last line with the result, retries host errors, and ends on its own; its exit code says
  passed, failed, nothing to watch, ended first, or none. `dev ci watches` lists the live watches and the ones that
  stopped before their runs ended, each with the command to arm it again. See
  [CI/CD pipelines › Wait on a run](docs/ci-cd.md#wait-on-a-run-a-watch-that-wakes-the-agent).
- **`dev branch prune` closes merged branches.** It lists every local and remote branch with its state: merged and
  how (its tip is in `origin/<default>`, its pull request from this repository merged, or every commit has an
  equivalent there), an open pull request, not merged, or protected. `--apply` deletes the merged ones nothing
  protects, with their clean worktrees; `--remote` or `--local` limits it to one side, `--offline` leaves `origin`
  alone, and `--json` prints the rows. The same merge test drives `dev gc`, `dev wt rm`, `dev pr merge`,
  `dev release`, and the branch map. See
  [Git and GitHub › Close merged branches](docs/git-and-github.md#close-merged-branches).
- **`dev doctor` checks the work state, and the dashboard's Health view shows it.** The `work state` check lists doing
  items without a lock, open items of merged branches, duplicate titles, runs with no step change for
  `work.lock_hours`, and runs begun before the latest release tag, each with its fix, and changes nothing. See
  [Troubleshooting](docs/troubleshooting.md#dev-doctor-reports-the-work-state-as-stale).
- **`dev install` and `dev update` name the sessions to restart.** Before they change anything, both list the running
  Claude Code and Codex sessions that use devkit and ask once in a terminal; `--yes` goes on without asking. See
  [Getting started › Updating](docs/getting-started.md#updating).
- **[Work states](docs/work-states.md)**, a new page on the states of work items, runs, crew lanes, decisions, CI
  watches, the install, and branches, with a diagram of a decision's life.

### Changed

- **A lock is renewed only while someone works on the item's branch.** Every live session used to renew every lock
  its machine held, so locks on untouched work stayed for days. Now the background sync renews a lock only while one
  of your live sessions is on the item's linked branch, and an expired lock sends a doing item back to todo, in one
  commit. `dev branch new` and `dev wt new` link the one item you hold that has no branch.
- **`dev pr merge` closes the work items of the branch it merges.** Each open item linked to the merged branch becomes
  done, with the pull request and the merge commit in its changelog; `--auto` closes nothing until GitHub merges.
- **`dev pr merge` and `dev release` delete the branches they merge.** When the merge test finds the branch merged,
  `dev pr merge` removes its clean worktree with the local branch, or switches the main checkout to the updated
  default branch and deletes it; uncommitted changes keep it, and the output says why. Inside the branch's own
  worktree it names `dev wt rm` instead. Once a release is out (not a `--draft`), `dev release` deletes the branches
  it merged, on `origin` and on this Mac, and names the merged ones it kept; branches merged before the previous tag
  stay for `dev gc` and `dev branch prune`.
- **The nightly `gc` job closes merged branches.** An idle, clean worktree whose branch is merged goes with its
  branch; a merged local branch goes once it has not moved for `gc.grace_hours` (24); a merged remote branch goes
  only when its pull request merged or devkit pushed it as a backup. Anyone else's merged remote branch is listed as
  kept, with `dev branch prune --apply` to delete it. See
  [Disk and cleanup › Merged branches](docs/disk-and-cleanup.md#merged-branches).
- **`dev delivery apply` makes the host delete a merged pull request's branch.** The delivery policy has a new field,
  `delete_branch_on_merge`, on unless you set it to `false`. On GitHub, `dev delivery apply` sets the repository's
  setting, which needs an administrator, and records `true` only when GitHub took it; on GitLab, Bitbucket, and
  Azure DevOps it names the setting to change there. `dev doctor` lists each GitHub project you administer where it
  is off.
- **`dev release` refuses while items of merged branches are open.** It and `--dry-run` list the open items linked to
  the branches merged since the previous tag; `--why "<reason>"` releases anyway and records the reason in the output
  and the audit trail.
- **Only what is open needs you.** A decision belongs to its run: ending or replacing the run closes its pending
  decisions, with the reason. A decision whose asking member ended (its lane done, stopped, lost, or closed unverified)
  and that no step waits on is moot: it shows on a
  quiet line under its run, never under Needs you, and no longer stops `dev progress done`. `dev status`, the
  dashboard, and the continuity brief list only open decisions and unanswered questions.
- **Crew messages have a kind.** A question waits until someone answers it. A notice and an answer close once
  delivered; CI results and the results of decisions are notices. A message to the tech lead by role name reaches the
  main session.
- **`dev status` lists the crew questions nobody answered**, each with its `dev crew answer` command, and no longer
  repeats the last status block's You bullet, which may be done already.
- **`dev progress done` refuses while a crew member owns a running step**, and names each member and step; neither
  `--force` nor `--why` passes it.
- **A prevented lesson that recurs reopens.** `dev lesson recur` on a prevented or retired lesson makes it open
  again, so sessions recall it, and its changelog line names the prevention that did not hold.
- **A revised approved plan goes back to draft when its text changed.** The changelog line names the version the
  approval covered; a revision that leaves the text as it was keeps the approval.
- **The end of a turn checks that something wakes the agent when its CI ends.** The Stop hook, on Claude Code and
  Codex, sends back once a turn that sent work to `origin` and leaves its unfinished CI run with nothing that wakes
  the agent, and the reminder after the push says the same.
- **CI results use the host's own words.** Cancelled, timed out, startup failure, and action required count as
  failed; skipped, neutral, and stale are named and count as none; a cancelled or timed-out run has its own failure
  class.

### Fixed

- **A crew member that ended no longer holds its files.** After a compaction gave the conversation a new session id,
  a member's stop closed nothing in the run that listed it, so the edit check refused its files for hours. Now the
  stop closes the lane in every run that lists it, and a stale lane (its session's process gone, or silent for
  `progress.stale_agent_minutes`) holds nothing. `dev session carry` closes such lanes with the reason instead of
  refusing, and `dev status` marks stale members.
- **An ended or stale crew member no longer shows as working.** `dev progress`, the status block's Crew line, the
  crew's slots, `dev crew next`, the continuity brief, and the dashboard counted every lane its run still listed as
  running, so a run whose members had all ended still showed 6 agents working. They now decide as `dev crew owner` does:
  only members that still work count and hold a slot, a stale one is marked stale (Stopped reporting on the
  dashboard), and one that ended is left out; the brief after a compaction names it on an "Ended since" line. The
  scheduled sweep reads Claude Code's records beside every session transcript devkit knows, so it closes such
  lanes, with the reason in the run's history. `dev crew delegate` and `dev progress assign` give no step to such a
  member and refuse no scope it held: the step waits for a new launch, and the sweep sends a step that started after
  its member ended back to pending, never to unverified. A message for such a member (`dev crew ask --to tank`) waits
  for their next launch instead of their old lane, and devkit tells the sender; answers (`dev crew answer`),
  decision results (`dev crew decide`), and the notice of a withdrawn decision (`dev crew withdraw`) follow the same
  rule. A step such a member blocked on a decision waits for a new launch, with its scope, once the decision is
  decided or withdrawn, instead of running again in the old lane. A step such a member owned closes on the tech
  lead's evidence (`dev progress step --step`), and the run's history says its owner had ended.
  `dev progress done` no longer waits for such a member either: their running step closes with the run, and its
  history says its owner had ended; a member that still works still holds the run's end.
- **The dashboard no longer warns about commits merged by content.** A project's health, its actions, and the
  worktrees to reclaim count only commits with no equivalent on `origin`'s default branch.
- **A stopped rebase no longer stops every handoff sync without a word.** devkit ends it before reads, pulls, commits,
  `dev sync`, and `dev install`, records it as `handoff.rebase-aborted`, and shows the problem under Needs attention
  until a push succeeds. Changes to one item from two machines are settled field by field. See
  [Teams and machines › The handoff repository stopped syncing](docs/teams.md#the-handoff-repository-stopped-syncing).
- **A claim reports success only when its lock is on the remote.**
- **Lock times are right in summer.** They were read one hour off during daylight saving time.
- **Squash, rebase, and fast-forward merges and reused branch names close the right items.** A merge counts for an
  item only when it is newer than the item's link to the branch.
- **One CI result reaches you once.** One run used to send five identical messages. A ledger of reported runs and
  conclusions now keeps a result from coming back across watches, sessions, and restarts, and a failure that a later
  passing run supersedes is dropped.
- **A run cancelled by its job timeout is no longer reported as passed.**
- **The CI watch follows only what reached `origin`:** the pushed branch or tag, the merge commit on the default
  branch, and the release tag. A branch that was never pushed is no longer watched.
- **A stopped crew member frees its lane and slot at once.** TaskStop fires no SubagentStop, so a stopped agent held
  its lane and crew slot for hours; the hook now ends the lane, and its step waits for a new launch. A lane whose
  transcript says it was interrupted ends the same way.
- **A crew member's report is never dropped.** A SubagentStop that met a busy hook is saved and applied at the next
  one.
- **An answer no longer brings back a crew lane that ended.** The step the decision blocked goes back to pending,
  ready to launch.
- **`dev session carry` takes back an orphaned run,** and a resumed session takes back its own, with the reason in the
  run's history.
- **`dev progress start --replace` no longer drops a run's pending decisions without a trace.** They close with the
  reason.
- **A step that goes back to pending is announced again, and a run blocked on a step runs again once the step moves.**
- **A read-only member's write is credited to the right lane.** A file that a review or read-only member's shell
  call changed inside a working member's scope counts as that member's write only while that member has a call open;
  otherwise it is the read-only member's own write, and its step ends unverified. The review that follows the working
  member's step lists those files. When a step and its files go to another lane, a lane that kept those files may
  read but not write until the tech lead assigns it a step.
- **A resumed crew member takes a slot.** A member that worked again after it stopped took no crew slot, so the crew
  could run over its limit. Now it takes a slot like a launch; while none is free, it may read but not write, the
  tech lead is told once, and it takes its slot at its first tool call after one frees.
- **A session whose id changes keeps its run.** Claude Code gives a running conversation a new session id after a
  compaction, and the session lost its lanes, so the tech lead's own commands were refused as caller unknown. Every
  hook registration now records the agent's process, the new id takes that process over from the older record, and
  the older session's open run moves to the new id with its working lanes (`session.adopt` in the audit trail). A
  `dev` command finds its session by the open call that typed it.
- **A closed work item stays closed until you reopen it.** `dev task unblock` on a done item set it back to todo or
  doing, `dev task release` set it back to todo, `dev task done` turned a cancelled item into done, `dev task start`
  locked a done item, and `move`, `block`, and `cancel` changed done and cancelled items too. Now `start`,
  `release`, `done`, `move`, `block`, and `cancel` apply to open items only (todo, doing, blocked) and name
  `dev task reopen <id> --why "<what is left>"`, and `unblock` applies only to a blocked item.
- **A branch merged by content is no longer pushed back to `origin`.** The branch map, `dev gc`, and `dev wt rm`
  knew only ancestry, so a cherry-picked branch, or one a release branch carried, read as unpushed, and the hourly
  backup pushed it back after its remote branch was deleted. They use the merge test now, and so do `dev free`, the
  unpushed count of `dev wt ls`, and `dev branch clean`, so a branch merged by squash or cherry-pick reads as merged.
- **A squash-merged branch is no longer pushed back to `origin`.** A branch squash-merged from two or more commits
  has no ancestor and no equivalent in the default branch, so once GitHub deleted its remote branch, `dev wt ls`
  and the session context counted its commits as unpushed, `dev free` and `dev wt rm` asked to push them first, and
  the hourly backup pushed the branch back. The registry's pull request list now carries each pull request's head,
  merge commit, and origin (the same one `gh` call and cache), and a branch whose own merged pull request had its tip
  as head reads as merged everywhere (`merged by PR #7`); `dev backup` skips it and names the pull request. A fork's
  pull request never counts, and without the cached list nothing changes.
- **`dev branch prune` keeps the branch of every open pull request.** It read only the 200 newest pull requests, so
  in a busy repository an older open pull request whose commits the default branch had cherry-picked lost its branch
  on `origin`, and GitHub closed the pull request. Open pull requests now come with a call of their own, and remote
  branches stay when GitHub cannot list them or there are 1,000 or more. The nightly cleanup counts only a branch's own
  merged pull request, never a fork's of the same name.
- **`dev sync --offline` and `--no-push` delete nothing on `origin`.** When the `gc` job is not installed, the hourly
  sync applies the cleanup itself, and the cleanup deletes merged branches on `origin`. An offline or no-push run now
  keeps every remote branch and says so.
- **Crew members have their scratch folder.** Briefs never named it, so members wrote at the scratchpad's top level
  and were refused, and read-only members could not create theirs. Briefs now name `scratchpad/<member id>/`, and
  devkit creates it when the member's lane opens.
- **`dev test` forgets a renamed test.** A recorded failure that no longer selects a test is named and removed,
  instead of failing every rerun with `ModuleNotFoundError`. Parallel runs no longer overwrite each other's record or
  log: each run writes its own log, and the newest 10 per runner stay. `dev test prove` counts tests with a docstring.
- **The dashboard shows standing failures and hides what is over.** A job failure stands until a run succeeds, even
  when a later run was skipped; moot decisions and notices no longer show as waiting; Now shows a CI failure only
  while it is the newest settled result of its branch.
- **`dev time` lists only live runs, presence drops ended sessions, and `dev pr create`, `ready`, and `merge` refresh
  the pull request cache.**
- **An older devkit no longer overwrites a newer install.** Sessions still on 26.11.4 rewrote the hooks, `CLAUDE.md`,
  `AGENTS.md`, and the global git config right after `dev install` pinned 26.11.5. A copy older than the pinned
  release now changes no devkit-managed setting, records `config.repair-skipped`, and tells you once to restart, and
  background commands run the pinned release. Copies from 26.11.5 and earlier have no such check, so `dev install`
  retires the other pinned copies: their `bin/dev` runs the installed release, and a session that started before the
  install runs it from its next hook. `dev install --version <version>` gives a retired copy its own code back, for
  a rollback. `dev doctor` names a hook, the status line, or instructions that an older copy wrote back, with that
  copy, and any copy that still runs its own code. See
  [Troubleshooting](docs/troubleshooting.md#a-session-says-it-runs-an-older-devkit).

### Security

- **A backup policy keeps the visibility it was decided for.** A policy set to `on` while a repository was private
  kept publishing its branches after the repository became public, and an `on` recorded without a visibility kept
  publishing while `gh` failed or the Mac was offline. Now a policy decided while devkit cannot read the visibility
  records it as `unknown`, and an `on` decided for another visibility, or with none recorded, counts as `ask` until
  you answer again in a terminal, unless the repository reads as private. The skip reason names the visibility it
  was decided for. See [Delivery](docs/delivery.md#back-up-early-ci-once).
- **A forged merge commit can no longer close others' work items.** devkit counted every merge commit whose message
  named a branch, also one inside a merged branch, where any author writes the message. Now only first-parent merges
  count, on GitHub only with their merged pull request from the repository itself and its `mergedAt`, and a merge
  dated more than ten minutes ahead counts for nothing.
- **The guard refuses running devkit from another release folder.** An older pinned copy may lack newer safeguards,
  and its repair writes its hooks, guard, and instructions back for every session. An agent's shell command that
  names a copy in `~/.local/share/devkit/releases` other than the pinned release, or the folder itself, is refused;
  run `dev` from the PATH. See [Guard rules](https://github.com/fireflysoftwaresolutions/devkit/blob/v26.11.18/docs/guard.md#devkits-own-state-configuration-and-install).
- **Deleting branches on `origin` is an irreversible action.** `dev branch prune --apply` without `--local` or
  `--offline`, `dev gc --apply`, and `dev sync --scheduled` in every form, whose cleanup can delete merged branches on
  `origin`, are tier 2 of the irreversible-action gate, like `git push --delete`: a crew member never runs them, and
  the main session runs them under `safeguards.irreversible_main` with a grant for the exact target (`origin:merged-branches`
  or `origin:merged-branches-of-every-project`); a branch glob grant never covers them. See [Guard rules › Git](https://github.com/fireflysoftwaresolutions/devkit/blob/v26.11.18/docs/guard.md#git).
- **devkit trusts its install record only when it holds up.** `install.json` counts only when it names a pinned copy
  whose manifest and checksums match, so an edited record cannot make an older copy, with older guard rules, look
  current.
- **A withdrawn decision never counts as your answer**, so it cannot open a push, a merge, a release, or any other
  irreversible action.

## [26.11.5] - 2026-11-07

This release hardens the guard against more than twenty ways a command could pass unjudged, including commands taken
from another program's input, deep nesting, scripts it could not read, and the Monitor tool; when the guard itself
fails while judging a call that acts, it now refuses the call. Audit records keep only the words devkit knows to be
safe. `dev doctor` asks only for the tools of the languages you chose, the setup wizard reads on light terminals, the
installer stops early on an Intel Mac or in a Rosetta terminal, plans and tasks keep every line when devkit writes
them, and the tech lead hears when each crew member finishes.

### Changed

- **The documentation matches what devkit does.** The README, the docs index, and the guides now show what 26.11.4
  added where you look for it: `dev ext`, `dev update --check`, Tab completion and the zsh helpers, `dev impeccable`,
  the dashboard's Now view (the tutorials say the dashboard opens on it), how your answers to irreversible decisions
  count, and the guard's refusals of terminal typing and of commands it cannot read, each with a Troubleshooting
  entry. The 16 command blocks whose `#` comments held an apostrophe, which the guard refused when an agent copied one
  whole, are reworded. Pages that promised guard fixes, a kernel-level terminal check, and an audit re-seal for
  26.11.5 now say they are planned. The Next.js MCP server is added with `dev ext add`, because agents cannot run
  `claude mcp add`. [The crew](docs/crew.md#rooms-planned) describes rooms, planned for 26.11.6 and not
  available yet. Disk use is in the index, and `skills.optional` is in Configuration.
- **The installer says Apple silicon, and stops early on an Intel Mac without Homebrew or in a Rosetta terminal.**
  Homebrew's own installer stops on Intel Macs since September 2026 (Homebrew/install PR #1140), and its `.pkg` is
  for Apple silicon only. A fresh Intel Mac failed at the installer's Homebrew step with Homebrew's message, and the
  advice to run the installer again, which failed the same way. Now the first step stops before it downloads or
  changes anything, and says that a new install needs Apple silicon and why. An Intel Mac that already has Homebrew
  (on its `PATH` or in `/usr/local`) still installs, with one warning line. A terminal that runs under Rosetta makes
  a Mac with Apple silicon report an `x86_64` processor; the first step tells it apart from an Intel Mac
  (`sysctl hw.optional.arm64`) and stops, asking for a native terminal, instead of installing with the Intel Homebrew
  in `/usr/local` or refusing as if the Mac were Intel. The installer's first line and `--help`, the README, and
  [Getting started](docs/getting-started.md#requirements) say Apple silicon, and
  [Troubleshooting](docs/troubleshooting.md#the-installer-stops-on-an-intel-mac-or-in-a-rosetta-terminal) says what
  to do when the installer stops.
- **`dev --help` lists what it missed:** the `update-check` job, `dev test`, `dev gc`, `dev session`, and
  `dev update --check`. `dev crew decisions --help` no longer says to reword the questions freely: an irreversible
  decision counts only in devkit's exact call.

### Fixed

- **Crew members no longer stay in Claude Code's agent list after they report.** Claude Code keeps a member alive
  while a command it put in the background still runs, so finished members stayed listed for hours (one for 16
  hours), the main session got "waiting on its own background work" notices, and the tech lead had to stop them by
  hand, while devkit had already closed their lanes. A new crew gate reads the member's transcript at SubagentStop:
  a background command counts as ended when its task notification arrived, `TaskStop` stopped it, or a read of its
  output showed it exited. A member with one still running is sent back once, naming each command and its task id,
  to keep working until it ends or stop it. A member let through with work still running is audited as `crew.gate` and named once
  in the tech lead's next context, with the agent id `TaskStop` takes. Every brief and agent file now tells members
  to end their background work before they report, and a reviewer's agent file says how to approve once instead of
  on every line, which keeps every agent file under 8,000 characters. Codex transcripts have no such launch, so the
  gate finds nothing there.
- **The tech lead hears when each crew member finishes.** Claude Code can keep listing a finished member as running
  (a Code reviewer stayed listed for 26 minutes after its report), and only `TaskStop` on its agent id removes it.
  When a member the tech lead launched finishes, the tech lead's next tool call or prompt now carries one line with
  its agent id and `TaskStop <agent id>`. devkit checks its own launch records, so a member's helpers, agents it has
  no launch record of, a member sent back, and the compaction summarizer get no line.
- **Absolute step scopes match again.** `dev progress assign --scope` and `dev crew delegate --scope` with a worktree's
  absolute or `~` path never matched a file in it, so the member was refused every edit. Both now rewrite such a glob
  to its repository-relative form and say so, and refuse one that spans more than one checkout or points into a
  worktree that was deleted.
- **`dev doctor` requires only the tools you chose.** The required-tools row listed 24 tools, the Java and PHP ones
  included, so the wizard's Recommended setup with Python and Node ended with `✗ required tools · 17/24 present`. The
  row now requires the base tools on every Mac, a stack's tools and language server only for the stacks in config
  `stacks`, and `claude` or `codex` only when that agent is on in config `agents`. Stacks not chosen and agents turned
  off show as information, and a missing tool's fix is the exact install command.
- **The banner and the setup wizard read on light terminals.** macOS Terminal sets no `COLORFGBG`, so devkit took its
  light profile for dark: the wizard drew the selected option, the chosen answer, the pointer, and the progress bar
  in an amber at 1.78:1 on white, and with 256 colors the wizard's one-line logo used the terminal's light cyan. When
  the theme is unknown or light, the wordmark, the logo's text, the focused option, and the chosen answer use the
  terminal's own text color, and the spark, the pointer, the progress bar, and the spinner a deep amber (4.71:1 on
  white with 256 colors, 5.0:1 with 24-bit color). On a light theme, the banner's tagline is 6.0:1 on white. Dark
  terminals look as before.
- **The dashboard's views row fits again when a web font lands late.** On a phone-width window the row could scroll
  sideways by a few pixels when one web font arrived while another was still loading, because nothing fitted the row
  again after the first fit. The row now fits again whenever its space or its views change size, and when any font
  finishes loading.
- **Plans and tasks keep every line when devkit writes them.** `dev plan new` and `dev plan revise` cut a plan at its
  first `## Changelog` line, even one in a code example (a 1,000-line spec kept 303 lines), and work items had the same
  flaw. devkit now takes only the record's own changelog at the end, keeps frontmatter lines it doesn't know, keeps
  another tool's frontmatter or a first `---` rule when `dev plan revise` adopts a plan, and reads a title such as
  `[API] Export invoices [v2]` as text. Every write refuses to drop a line it does not change and swaps in a complete
  file, and the sync's lock jobs report an item they can't write in the sync log and the audit log. See
  [Troubleshooting](docs/troubleshooting.md#devkit-refused-to-write-a-task-or-plan-file).

### Security

- **Audit records keep only the words of a command line that devkit knows to be safe.** A refused call
  (`guard.deny`, and the commands its refusal quotes), a call that got no result (`calls.unclosed`), every `dev`
  command, and an irreversible command's words now keep the program (`dev`, `git`, or `gh`, at command position) and
  its subcommands, the option names, the values that name something (a crew member, a branch, a path), the ids, and
  numbers of up to six digits. Every other word is recorded only as its length, such as
  `[text not recorded: 22 characters]`, and a line with another program keeps its operators, the program's name, and
  each other word's length. A program's name stays only when devkit's fixed list of known programs has it: devkit's
  own, the guard's read-only allowlist with its checks, runners, and wrappers, and common developer tools such as
  `python3`, `npm`, `make`, and `docker`, the same on every machine. Any other name, and a refusal's quote that
  starts with one, is recorded as its length, since it can be a client's name, a file, or a password; a program run
  by its path keeps only its last part, and only when the list has it. A refusal keeps devkit's own wording around
  the commands it quotes, such as `…` and `&&`, and the guard quotes each value as one Markdown code span, so a value
  with a backtick of its own cannot end the quote early. A delegated step (`crew.delegate`) keeps what the member
  should do only as its length, and a commit to the handoff repository (`handoff.*`) keeps only the item's id and the
  operation. Until now, a `dev crew ask` message, the text of `--why`, `--check`, `-m`, or `dev handoff --log`, a
  heredoc's body, and a task's title could reach these records, which go to the handoff repository for 13 months and
  can then be removed only by a git history purge; since 26.11.3 only `dev crew` arguments were masked. A name given
  as a value that names something, such as a step's name, still reaches a record. Records written earlier are masked
  when they are read. The guard decides as before, and an agent still reads the whole refusal.
  [What a record holds](docs/audit.md#what-a-record-holds-and-what-it-never-holds) lists what stays.
- **Crew notices name members only from devkit's own records.** The background-work notice took a helper's name from
  the launch description its member wrote, so a member could plant a line that read like devkit's in the tech lead's
  context. It now names a member only from devkit's launch records, a helper only as "a helper of <member>" (or not
  at all), and shows each command on one line of at most 80 characters, without backticks.
- **The guard refuses a call it crashes on, and no longer crashes on an `xargs` with no command.** In 26.11.4 an
  `xargs` with no command inside a program's code (`python3 -c "import os; os.system('echo a | xargs')"`) crashed
  the guard, and the crash let the whole call run unjudged, including a force push or `dev install` written after
  it. A crash while the guard judges a shell command, a file write or patch, or an MCP call now refuses that call
  (rule `guard-error` in the audit trail) instead of failing open; reads and subagent launches still fail open.
- **A command that xargs, parallel or find takes from its input is refused.** `xargs env`, `xargs nohup`, `xargs sudo`
  and `xargs timeout 5` ran what they read as the command, so `echo git push --force origin main | xargs env` passed
  every rule. The same holds for a placeholder where the command goes (`xargs -I{} {}`, `parallel env`,
  `find -exec {} \;`) and a shell line the input fills in (`xargs sh -c`). xargs's options are read as xargs reads
  them, so `xargs -tn 1 dev` is the `dev` call it runs. `xargs` with no command runs echo and stays allowed.
- **A file tool's path is read literally.** `$` and a backtick are ordinary characters in a Write, Edit, MultiEdit,
  NotebookEdit, `apply_patch` or MCP path, so `/private/tmp/$X/../../…/.config/devkit/config.json` is refused like the
  plain path.
- **A script too large for the guard to read is an unknown action.** A program or script past the read limit, or one
  that cannot be read, is refused while the irreversible gate enforces, instead of passing as empty.
- **Monitor's command is judged like Bash.** Claude Code's Monitor tool runs a shell command; the guard now sees it,
  applies the shell rules and the irreversible gate, and refuses it if the guard fails.
- **The handoff rules ignore case.** On macOS `~/development/.HANDOFF/projects/other/repo.MD` is another project's
  note, and is refused.
- **A guard failure never refuses a call that was already judged, and never records a refusal twice.** A crew
  member's routed `dev progress` call still reaches its lane, a refusal is recorded once under its own rule, and
  WebFetch fails closed.
- **GNU parallel's replacement strings count as the input's placeholder.** `-I`, `--replace`, `--er`, `--bnr`,
  `--dnr`, `--bner`, `--seqreplace`, `--slotreplace`, `--rpl` and any `{…}` in its command, so
  `parallel -I % % install` is refused.
- **A Bash or Monitor command that starts with `*** Begin Patch` is judged as a shell command,** and `apply_patch` is
  judged by its patch under `input`, `patch` or `command`.
- **A shell or interpreter whose program comes from a runner's input is refused:** its script, code or module filled
  in by xargs, find -exec or parallel, or no program at all (`xargs sh`, `xargs python3 -c`, `find … -exec sh {} \;`).
- **The irreversible-action gate reads a program from a redirect or process substitution** (`sh < f`,
  `sh <(cat f)`, `python3 < f`) as it does from a pipe, and a subcommand that a runner fills in for npm, cargo,
  docker, twine, terraform, gem, make or another publish or deploy tool, or a `git push` with words from the input,
  is an unknown action.
- **A program run by its path is read as the system runs it:** a python or node shebang as that interpreter's
  script, and an executable text file with no shebang as `sh`, with the same read limit; a path the system cannot
  encode counts as unreadable.
- **Paths with a leading `~` from `apply_patch` and MCP tools, and paths with a link followed by `..`, are judged both
  ways,** and `xargs rm` and `xargs unlink` are refused in temporary folders too.
- **The guard treats `csh` and `tcsh` as shells,** run by name, by path or from a `#!/bin/csh` shebang, so
  `tcsh -c 'git push --force origin main'` is a destructive push and `csh -c 'dev install'` is refused.
- **Outside the workspace, a shell script the guard cannot parse is an unknown action however it runs** (`sh y.sh`,
  `bash y.sh`, `. y.sh`, `source y.sh`, `sh < y.sh`, `cat y.sh | bash`), the same as `./y.sh`; a repository's own
  script that the guard cannot parse, such as one with `# it's a test` in a comment, is no longer refused.
- **The guard reads a shell tool's command from `cmd` as well as `command`** (Codex's `exec_command` may send either,
  as a string or a list) and refuses the call if either is refused.
- **A command nested deeper than the guard reads is refused,** such as five levels of `sh -c`, `bash -lc`, `eval`,
  `env` or `nohup`, and the irreversible-action gate counts it as an unknown action. Before, it passed every rule.
- **An `apply_patch` file path that holds a control character or a line separator is refused** (`\r`, `\x0b`,
  `\x1c`, `\x85`, U+2028), and patches are split into lines the way Codex splits them, so the guard judges the path
  Codex writes.

## [26.11.4] - 2026-11-07

This release adds `dev ext` to see, update, and add the third-party plugins, skills, and MCP servers devkit installs,
and `dev update --check` to see whether a newer devkit is out. It brings Tab completion for zsh and bash, opens the
dashboard on a new Now screen that answers whether anything needs you, and runs the impeccable design engine through
`dev impeccable` for frontend work. Your answers to irreversible decisions count only when given in devkit's own
question, and your latest answer is the one that counts. The guard refuses what agents type into terminal sessions
and any command it cannot read.

### Added

- **Tab completion generated from `dev` itself.** `dev completion zsh|bash` prints it, and `shell/completions/_dev`
  (zsh) and `shell/completions/dev.bash` (bash) are generated from the parser: every command, subcommand, option and
  choice, with its help as the description, so a new command or flag is offered as soon as `dev` has it. The
  hand-written file it replaces offered 68 of 75 commands (it missed `backup`, `free`, `gh`, `git`, `handoff-import`,
  `mcp`, and `session`) and 37 options; the generated one offers all of them and 252 options. `dev hook`, which only
  the agents' harness runs, stays out. A consistency check (D13) fails CI while the checked-in scripts
  differ from the parser.
- **Live values with descriptions:** project aliases, a project's worktrees, the work items of the project you are in,
  the plan steps of its live run, crew members by id with their role, kinds of work, plans, branches, initiatives, and
  pinned copies, wherever an argument takes one. A Tab waits at most 0.1 s for them when it has older values to show
  and 0.5 s for the first of a kind in a new shell (1 s in macOS's bash 3.2, which waits in whole seconds), and a
  second Tab within 10 s costs under a millisecond.
- **`dcd <project> <branch>` and `dev go <project> <branch>`** go to a project's worktree; `dcd` and `dwt` complete
  like `dev go` and `dev wt new`.
- **zsh helpers, with your yes (`dev setup shell`):** fzf pickers on <kbd>Ctrl</kbd>+<kbd>X</kbd> <kbd>i</kbd> (a work
  item), <kbd>p</kbd> (a project) and <kbd>b</kbd> (a branch), `dpick`, and `dcd` without a project. An agent's
  `--yes` is not consent, and keys you bound yourself keep your binding. `dev install` asks once.
- **The tech lead asks your decisions nicely, and together.** `dev crew decisions --ask` prints the pending decisions
  as question dialog calls ready to send: at most 4 questions per call, an irreversible decision alone in its call,
  each opening with `D<n> ·` and one line on who asks and what it blocks, with the recommended option first; `--json`
  prints the dialog's input. When decisions piled up while you were away, your next prompt tells the tech lead once
  to ask them together, in as few calls as that allows.
- **The impeccable engine is installed with the skill.** `dev install --only skills` fetches the engine binary for
  this Mac from the upstream release that the pinned skill names, checks its SHA-256 against the pinned skill's own
  `engine-checksums.txt`, and puts it beside the launcher, so `impeccable context` no longer downloads code inside an
  agent session (0.02 s once warm). A mismatch, a failed download, or a file error (a folder it cannot write)
  installs nothing, is audited, and does not stop the rest of the install: the other skills are still linked. Claude
  Code sessions set `IMPECCABLE_NO_UPDATE_CHECK=1` and `IMPECCABLE_NO_TELEMETRY=1`, so the engine neither checks the
  network for a newer version nor sends telemetry.
  See [Skills and plugins › impeccable and its engine](docs/skills-and-plugins.md#impeccable-and-its-engine).
- **`dev doctor` checks impeccable:** the skill linked for Claude Code, its engine present with the pinned digest, and
  the Codex plugin enabled, each with its fix.
- **`dev impeccable <verb>` runs the impeccable engine devkit installed.** It takes the engine from devkit's skills
  folder (never from the current folder, an argument, or the environment), checks its SHA-256 against the install
  record before every run, and runs it in the current folder with each word as one argument, without a shell. The
  engine gets the skill folder, `IMPECCABLE_NO_UPDATE_CHECK=1`, and `IMPECCABLE_NO_TELEMETRY=1`, but no other
  `IMPECCABLE_*` variable. A missing record, a digest mismatch, or an engine outside devkit's skills folder runs
  nothing and names the fix, `dev install --only skills`. The verbs that write the agents' settings, hooks, or skill
  folders (`hooks`, `install`, `link`, `update`, `pin`, `unpin`, and `doctor --fix`) run only in your terminal. See
  [Skills and plugins › impeccable and its engine](docs/skills-and-plugins.md#impeccable-and-its-engine).

- **`dev ext ls` lists every third-party plugin, skill, and MCP server devkit installs** for Claude Code and Codex:
  its source, what pins it (a commit, an exact version, or `⚠ observed` for a vendor marketplace plugin, with the
  version and commit installed), whether it is installed and enabled, its license, its layer, and why it is there
  (`-v`). `--json` prints every field. Agents may run it: it reads the agents' own files and starts no process.
- **`dev ext outdated` and `dev ext update`.** `outdated` shows what upstream has now against each pin, with the
  compare or release link, through your own `gh` and `npm`; a skill counts only changes in its own folder, and an
  upstream that cannot be reached is reported as could not be checked, never as up to date. `update <name> --why "…"` bumps a team
  pin in the devkit checkout, on a branch only, after printing the compare link, the commits, the files changed, and
  any license change. `update --apply` updates a vendor marketplace plugin on this Mac and accepts it; only you run
  it, in a terminal.
- **Your own extensions: `dev ext add`, `remove`, `enable`, and `disable`.** Add a plugin, a skill pinned by commit,
  or an MCP server pinned by exact version or `https` URL, or turn one of devkit's off, with `--why`. Your choices
  live in `ext` in your devkit configuration, and `dev install`, `dev config repair`, and the managed-settings lock
  keep them, so a plugin you turned off is no longer turned back on within six hours. `--project` turns a Claude Code
  plugin on or off for one repository; `--team` changes devkit's defaults in the checkout, on a branch. devkit itself
  and its security plugins cannot be removed or turned off. Only you run these, in a terminal.
- **`dev update --check` tells you whether a newer devkit release is out**, and what changes in it: the installed and
  newest releases, the CHANGELOG headings in between, and whether the checkout and the pinned copy are behind. It is
  read-only, so agents may run it. A daily `update-check` job records the answer at 09:15; the first session of the
  day and `dev status` then name a pending release, without reaching the network themselves.
- **The dashboard opens on Now, which replaces Home.** One sentence says whether anything needs you, and the line
  under it names the cause. The **Needs you** queue below it shows up to five rows in the order devkit ranks them,
  then **All N**; a decision shows its question, who asks, what it pauses, how long it has waited, the options with
  the recommended one, and the words to type in the session. Each live run has a landing strip of its plan's steps
  and a landing time that leaves out the time it waits for your answer, and two closing lines name the branches that
  exist only on this Mac and what finished since yesterday. `g n` and `g o` open Now, and links to `#/overview` and
  `#/actions` lead there. See [Dashboard › Now](docs/dashboard.md#now).

### Changed

- **Your answer counts even when the question is reworded, except for an irreversible action.** An answer to the
  question dialog is your evidence for a reversible decision when the question opens with `D<n> ·` (or its header is
  `D<n>`) and the label picks one of its options by letter or words; the rest may carry context. Text you type
  yourself is your answer but picks no option, and a dialog call that asks one decision twice counts for neither
  question. A decision that leads to an irreversible action counts only in devkit's exact call: one question, its
  own header, labels only. The call asks that one question and nothing else (`dev crew decisions --ask` gives each
  such decision a call of its own), the question and the labels are exactly as it prints them, the header is `D<n>`
  or empty, no option carries a description, a preview, or another field, and you click one of those labels
  without adding a note (a note can qualify the click, so answer again without one). Your latest answer counts, and
  devkit reads it from the session's transcript when the decision is recorded, so one the hooks could not record
  counts too: one that counts for nothing (an idle timeout, chat text, a follow-up request, or a title or metadata on
  the call among them), text of your own, an `approve D<n>` line, or an answer to any other question, the tech
  lead's or a crew member's, that asks the decision or names its target (with or without `D<n>`) ends an earlier
  yes, and `dev crew ask` refuses options too long for the audit to keep
  whole, where `dev audit verify` notes a decision it cannot rebuild instead of failing. The
  option that performs the action says what it runs (`A: yes (release v26.11.4)`). Anything else opens nothing and
  is audited as `crew.evidence-refused`, and `dev audit verify` reports earlier evidence whose call breaks the rule.
  See [The crew › How the tech lead asks you](docs/crew.md#how-the-tech-lead-asks-you).
- **The audit shows how your click became an option.** `crew.evidence` keeps `match` (`exact`, `letter`, `words`, or
  `free`), `asked` (`exact` or `reworded`), and the label you clicked when the dialog offered it (redacted, at most
  120 characters), but not your own text or the question. `dev audit verify` reruns the matcher on the
  question and label in the transcript and reports a record that says otherwise. See
  [The audit trail › What a record holds](docs/audit.md#what-a-record-holds-and-what-it-never-holds).
- **`dev crew ask --decision` takes 2 to 4 lettered options and a recommendation,** with a question under 300
  characters, and prints the corrected command otherwise. An irreversible action asked without options is
  `A: yes | B: no`, and its question names its target as a word of its own: `v26.11.40` does not name `v26.11.4`,
  and `D1` does not name PR `1`.
- **More words read as not doing it:** an option that starts with pass, stay, or leave never performs an
  irreversible action, so `--performs` refuses it.
- **Frontend work starts with impeccable.** The Frontend engineer, the UX designer, and the Mobile engineer load
  `frontend-design` and `impeccable` and run `dev impeccable context` once at the start of their work, on Claude Code
  and on Codex; `i18n` work now requires `impeccable` too.

### Fixed

- **Crew members can run impeccable, with `dev impeccable`.** The guard reads the skill's launcher as a script that
  runs a program named only at run time, and refuses it in every crew lane. It still does: the shell can reach another
  file than the one the guard reads by the same typed path (a symbolic link, `..` after `cd`, a quoted `~`, a glob, or
  a folder moved earlier in the same command), so no typed launcher path is trusted. Crew lanes run
  `dev impeccable <verb>` instead, from an allowlist: every lane runs `context` (with `--target` only), `detect`, and
  `doctor` without `--fix`, and write lanes and the main session also run `live`, and `generate`, `document`,
  `extract`, and `init` with no other words. Agents also run the skill's helpers in the forms it uses that stay inside
  the project or talk to the live server on `127.0.0.1` (the `live-…` helpers, `surface-brief`, `critique-storage`,
  `comp-spec`, and `build-phase start --direction`; read-only lanes only `surface-brief read` and
  `critique-storage slug` and `trend`), with every word that names a file of the project inside it (`--target`,
  `--file`, `--artifact`, `--build`, `--decision-comp`, `--comp`, `--regions`, and the helpers' targets and snapshot
  file, so a URL or a route as a target is yours), a name as an ID, a port number as the live server's port, and
  `detect` URLs only on `localhost` or `127.0.0.1`. No path, URL, or port may hold a character the shell expands
  (`$`, a backtick, `{`, `*`, `?`, or `[`). Read-only lanes keep to the reading flags and give `detect` only local
  path shapes (no URL, host, domain, address, `user@`, query, or fragment). The guard follows `cd`, `pushd`, and
  `env -C` and judges `--target` and `--file` as writes: a write lane may not point them outside the workspace or its
  step's scope, and the main session asks first, as for any write outside the workspace. `dev impeccable` checks
  again when it runs: an agent's call, a read verb's included, runs only from a git checkout below `~/Development`
  (not the handoff repository), with each of those paths, through its symbolic links, inside that checkout. Every
  other verb, including `concept-seed`, `generate-image`, the forms that skip the skill's gates,
  the engine's hidden ones, and any a newer engine adds, is the developer's: the guard refuses it to every agent, the
  main session's included, and `dev impeccable` runs it only in your terminal.
- **Desktop notifications show again.** Every devkit notification on macOS (a run that blocks or finishes, a long
  turn, a CI run devkit watched, a background job) failed without a word: devkit wrote the `·` in the title as a
  JSON escape, which AppleScript rejects. The text and title now reach `/usr/bin/osascript` as arguments, so they
  need no escaping and cannot run as script, and an `osascript` planted earlier on your `PATH` does not run.

### Security

- **A plugin that changes outside devkit is reported.** `dev install` records the version and commit of each vendor
  marketplace plugin it installs. When one changes on its own, the session start, `dev status`, `dev doctor`, and
  `dev ext ls` name the change, and the audit trail gets one `ext.drift` record for it. A skill or MCP server off its
  pin, a required security plugin that is off, and a plugin a repository enables outside devkit's catalog are
  reported the same way.
- **Agents cannot change your extensions through the vendor CLIs either.** A `claude` or `codex` call whose words
  include `plugin`, `plugins`, `mcp`, or `marketplace` anywhere, an option's value included, is refused unless the
  whole command is one of a few read-only forms (`claude plugin list|details <name>|validate <path>`,
  `claude plugin marketplace list`, `claude mcp list|get <name>`, `codex plugin list`,
  `codex plugin marketplace list`, `codex mcp list|get <name>`, or a group alone), with `-h`, `--help`, or `--json`
  at most. This allowlist fails closed: any other spelling, `--` or another option included, is refused even when
  it only reads. The guard finds the program in the forms it reads (a relative path from the command's folder, a
  link on the `PATH`, a package runner such as `npx`, `npm exec`, `bun x`, `yarn exec`, or `pnpm claude`, the CLI's
  script under `node`), refuses one it cannot know before it runs (a variable, a `PATH` the command sets, a copy the
  command makes), reads a `sh -c` line and a `bash -s` input with the words after them, and applies the rule to a
  program's code too. With `claude` or `codex`, a word the shell expands (`$P`, `"$@"`, `$'…'`, `$(…)`,
  `{plugin,install}`, `plugi?`) or a word `xargs` adds counts as a group word, so `claude -p "$PROMPT"` is refused
  as well. `dev ext update --apply` and `dev ext enable|disable --project` also check that you run them in a
  terminal, and `--team` after a `--` no longer passes the guard as a team edit.
- **The guard reads every level of a command for its git, gh, and file rules.** A `sh -c` or `eval` line, the
  command `find -exec` or `xargs` runs, and the command a runner runs (`uv run`, `npx`, `npm exec`, `bun x`,
  `yarn exec`, `timeout`) get the same rules as the command itself, so
  `find . -exec sh -c 'git push --force origin main' \;` and `npm exec -- git push --force origin main` are refused
  as `git push --force origin main` is.
- **Only your own `dev install` vouches for an extension.** `dev install` and `dev update` started from a program's
  code (`subprocess.run(['dev', 'install'])`, `os.system`, AppleScript's `do shell script`) are refused as the
  typed command is. A `dev install` that runs outside your terminal anyway neither accepts a change made outside
  devkit nor records what ships with the Codex app for the first time: it names them, and they stay as drift. The
  first record names each MCP server with the command and arguments it runs.
- **Every acceptance shows until you acknowledge it.** A process an agent starts in `screen`, `tmux`, or a Terminal
  window can look like your terminal, so each change `dev install` or `dev ext update --apply` accepts and each
  Codex app entry `dev install` records for the first time writes an `ext.accept` audit record (the entry, the
  terminal, the parent processes), sends a desktop notification, and stays listed at the session start and in
  `dev status` until you run the new `dev ext ack` in your terminal. The notification is a security notice:
  `DEVKIT_NO_NOTIFY=1` and `progress.notify: false`, which an agent can set, do not turn it off. Each listed entry is
  one short line without control, bidirectional, or zero-width characters, or other characters that render as
  nothing (variation selectors, Hangul fillers). In Claude Code, the session start shows
  that list to you as a message, and shows the last `dev ext ack` once with its time and terminal. An acceptance the
  list cannot take (busy, a file that does not parse, or one that cannot be written, such as on a full disk) is not
  made: the change stays as drift, and the refusal is audited.
  The guard now reads what `screen`, `tmux`, `expect -c`, and AppleScript's `do script` run, refuses `open` of a
  Terminal or iTerm window or a `.command` file and `xargs dev`, and skips a package manager's own options before
  its verb (`npm --silent exec`, `pnpm -C . exec`, `uv --quiet run`, `uv run --with x`). It refuses a command that
  holds a NUL character, and a file tool's or an MCP tool's path with one. Before, a NUL made the guard or the
  crew's scope check after it fail, and the call went through.
- **Agents cannot type into a terminal session; you can.** `screen` expands `$VAR` and `$:cap:` in what `-X stuff`
  types and `stuff -k` types a terminal key, so no reading of the keys held. The guard now refuses typing outright,
  as an allowlist that fails closed. It refuses `screen -X` and `-Q` (`stuff`, `exec`, and every other command sent
  to a session, after `-S`, `-p`, `-r`, or `-x` too) and tmux's `send-keys`, `send-prefix`, `paste-buffer`,
  `set-buffer`, `load-buffer`, `pipe-pane`, and `command-prompt`. It refuses a tmux command or option that carries a
  command (`run-shell`, `if-shell`, `set-hook`, `source-file`, `bind-key`, a hook, `default-command`,
  `default-shell`, `command-alias`, a `#(…)` format), and what can build a `#(…)` from pieces: `set-option` or
  `setw` with `-a` or `-F`, a format with the `E` or `T` modifier (`#{E:@x}`), and a `$` or a backtick anywhere in
  a tmux word, with spaces or without (`"$X(touch f)"` with `X='#'` is a `#(…)`), except in the shell command that
  `new`, `new-window`, `split-window`, `respawn-*`, or `display-popup` starts, which the guard reads as `sh -c`. It
  refuses a tmux command list (`\;`, `';'`, or a command tmux knows after a tmux call and a `;`): with `&&`, one
  tmux command per call works. A new line ends the tmux call, so `tmux new -d -s x` with `set -e` on the next line
  stays open. It refuses a configuration file (`screen -c`, `tmux -f`), a tmux command it does not know, and a
  `screen` or `tmux` word the shell or a runner fills in without spaces (`$O`, `{}`, a glob). It does so for a name
  tmux abbreviates (`send-k`), inside `sh -c`, `env`, `timeout`, `xargs`, `find -exec`, or `parallel`, and in a
  program's code. `screen -ls`, `screen -dm <command>`, `tmux ls`, and `tmux new -d '<command>'` stay open, and the
  guard still reads the command they start.
- **The guard refuses a command it cannot read.** A command line with a quote that is never closed was allowed
  unread, so `dev install # don't` ran `dev install` (bash ignores the apostrophe in the comment), and so did a
  command on the line before an unmatched quote. Once heredoc bodies are set aside, the guard now refuses such a
  line, also when the command hands it to a shell (`sh -c`, `eval`, a heredoc a shell reads); the message says to
  close the quote or drop the comment's apostrophe. In a program that starts a process, a string literal the guard
  cannot read is refused when it names `dev`, `devkit`, `claude`, `codex`, `tmux`, `screen`, `osascript`, or `open` as a whole
  word (`os.system("dev install # don't")`, `execSync`, a `python3 -` heredoc); any other literal, such as
  `print("don't")`, is data. A script file or a sourced file is read as before. `#` stays an ordinary character, so
  the words after one are read as more commands. A backslash outside single quotes escapes the next character, so
  `echo \'` opens no quote that hides the next line, and the guard reads each `-exec`, `-execdir`, `-ok`, and
  `-okdir` command of a `find`, also after `\;` and inside `\( … \)`. A command with a backslash-newline is also
  read with every pair removed, as bash joins the words (`dev \` with `install` on the next line is `dev install`),
  and with the backslash at the end of a comment dropped, as bash ends a comment at its newline; a refusal in any
  reading stands.
- **Drift covers what devkit does not manage.** A plugin, MCP server, or skill folder installed outside the catalog,
  for Claude Code and Codex, is reported as `not-in-catalog`. What ships with the Codex app is listed without drift
  only when its own files vouch for it (a bundled plugin whose cached files are all byte-equal to the app bundle's)
  or `dev install` recorded it (an MCP server that runs from the bundle, a runtime plugin, a bundled plugin the app
  rewrote), and `dev install` names each one the first time; a later change shows as `changed`. A server in
  `~/.codex/config.toml` written in a form devkit does not read (a dotted or quoted key, an inline table, a key at
  the root, a quoted name) is never the app's, and a line no server owns makes none of them the app's. A required plugin that is not installed, or that a project turns off in `.claude/settings.json` or
  `.claude/settings.local.json`, is reported as `required-off` with the file, and `dev doctor` points to
  `dev config lock`. The lock now keeps a digest of each vendor plugin's files, so a rewritten version or commit
  number no longer hides changed files, and a devkit skill whose folder is not devkit's copy shows as `changed`.
- **Pins bind what runs.** An MCP server runs only through `npx` or `uvx`, the first package they run carries the
  exact version, and variables that load other code or another registry (`NODE_OPTIONS`, `PYTHONPATH`, `DYLD_*`,
  `LD_*`, `NPM_CONFIG_*`, …) are refused. `dev ext update` moves a skill pin only to a commit on the repository's
  default branch, never to a fork's commit served under the same name, and changes nothing when the review cannot
  be read. `dev ext update --apply` accepts only the version it reviewed, and `dev install` names each change it
  accepts. An overlay copy of a devkit default keeps it required, and `dev ext add` refuses one, and a skill whose
  name a devkit default already uses, for either agent, or that devkit puts in the shared skills folder itself (a
  skill from its own tree, or `playwright-cli`): one name is one folder for both agents. Names are compared in any
  case, as the macOS file system compares them, so `Playwright-CLI` is refused too. A skill name is ASCII letters,
  digits, dot, dash, and underscore, and starts with a letter, digit, or underscore, so `.`, `..`, hidden names, and
  another Unicode spelling of a name (which macOS opens as the same folder) are refused. `dev install` skips a
  `skills.json` name that is not one folder name in the shared skills folder (`..`, `x/../other`), deleting nothing.

### Known limits

- Vendor marketplace plugins (`claude-plugins-official`, `openai-curated-remote`) are observed, not pinned: devkit
  records what got installed and reports changes, but cannot hold them at a commit yet.
- MCP servers started with `npx` are pinned at their top-level version only; their own dependencies are not.
- The guard reads commands as typed. A program name built at run time (`$(printf claude)`, an alias), a script piped
  into a shell, a command `tmux`, `screen`, `expect`, or a git alias starts later, and options that load a plugin
  for one session only get through; drift at the session start, in `dev status`, and in `dev doctor` is the
  backstop. [What the guard cannot see](https://github.com/fireflysoftwaresolutions/devkit/blob/v26.11.18/docs/guard.md#what-the-guard-cannot-see) lists them.
- `dev install`, `dev ext update --apply`, and `dev ext ack` take the process tree and the terminal as proof that
  you typed them, and a process an agent starts through a launcher can look the same: `screen` or `tmux`, `expect`,
  AppleScript's `do script`, `open` of a Terminal window or a `.command` file, or `launchctl`. Agents cannot type
  into a `screen` or `tmux` session at all; the guard reads the command each launcher starts in the forms it can
  read, but not a script file or a command built at run time. Quoting or brace expansion around the `dev`
  command word (`$'dev'`, `$"dev"`, `dev {ext,} ack`) is not read by the guard's `dev` rules until 26.11.5; devkit's
  own terminal check (`set_by_developer()`) still refuses those commands when an agent runs them directly. Two
  comment lines that each hold an apostrophe are read as one quoted word until 26.11.5, so a command between them
  (`ls # it's`, then `dev install # don't`) is not read. The
  notification, the session-start message, and the audit trail are the backstop until a kernel-level check lands in
  26.11.5. The notification shows
  only on macOS, and only while notifications are allowed for Script Editor, the app macOS lists `osascript`
  notifications under; an agent can change that setting, so the session-start message and the audit trail are the
  lasting record. See
  [Who changes extensions](docs/skills-and-plugins.md#who-changes-extensions-and-how-drift-shows).

### Removed

- **Context7 leaves both agents.** `dev install` uninstalls the Claude Code plugin and removes the Codex MCP server,
  drops its `enabledPlugins` key, and audits each removal as `ext.retire`. Library docs now come from the project's
  installed packages and framework MCP servers, then web search.

## [26.11.3] - 2026-11-06

This release installs devkit with one command, runs its
hooks from a pinned copy, gives you a live dashboard, puts the crew under one enforced RACI (who is Responsible,
Accountable, Consulted, and Informed for each kind of work), holds irreversible actions until you grant them, protects
devkit's own state from agents, carries a session's work through compaction, backs up branches that exist only on
this Mac when that starts no CI run, explains what fills your disk and frees it item by item, and makes the audit trail
verifiable and exportable.

### What changes for you

devkit refuses more in this release. Each refusal says why and names the command to use instead.

- **You run `dev install`, `dev update`, and `install.sh` yourself, in a terminal.** Agents are refused them.
  `dev install` refuses a checkout with uncommitted tracked changes or code that does not compile, and pins only a
  published release or a commit whose `bin/dev ci --run` passed; `--unverified --why "…"` overrides that, and the
  override is audited.
- **Agents cannot change devkit's state, configuration, or install.** Writes to `~/.local/state/devkit`,
  `~/.config/devkit/config.json`, and `~/.local/share/devkit`, `dev config set safeguards.*` or `audit.*`, and
  `dev config edit` are refused to every agent. You change safeguards in a terminal. A `DEVKIT_*` variable added to
  the `env` block of a Claude Code settings file (user, project, or local) is refused and removed.
- **devkit cannot be pointed elsewhere by an agent.** The guard refuses `HOME`, `DEVKIT_CONFIG`, `DEV_ROOT`, or
  `DEVKIT_SESSION` set for `dev`, and a swapped `dev` link or another `dev` earlier on the `PATH`. devkit reads a
  non-standard `DEVKIT_CONFIG` or `DEV_ROOT` only from a command you run in a terminal with no agent among its parent processes.
- **Four escape hatches moved.** `dev commit`, `dev push`, `dev pr create`, and `dev release` no longer read
  `DEVKIT_SKIP_SECRET_SCAN` or `DEVKIT_LOCAL_CI_PASSED` from their environment. Pass `--ci-passed` (recorded as
  attested), or let a real `dev ci --run` lift the push budget. `dev git` and `dev gh` no longer read
  `DEVKIT_FLAKY` or `DEVKIT_CROSS_PROJECT` from theirs; rerun a flaky CI run with
  `dev run rerun <id> --flaky "<reason>"`. In the main session, a hatch still works as a prefix of the command
  itself, such as `DEVKIT_SKIP_SECRET_SCAN=1 git commit`, where the guard sees it and records it as `guard.bypass`;
  the next prompt names it, and `DEVKIT_GUARD=off` is recorded once per session and shown when a session starts.
- **Irreversible actions wait for your grant.** In the main session, these need a line you type on its own,
  `grant <action> <target>`: merging a pull request (`grant merge 142`), releasing a version, also by pushing its tag
  (`grant release v26.11.3`), a force push or a push to the default branch, a comment, review, or edit on a pull
  request or an issue, publishing a package, a deploy, a write through an API, and an MCP tool that sends, creates,
  or deletes something outside this Mac. The refusal names the exact line. A grant is used once, holds only in the
  repository of the session you typed it in, and expires after 30 minutes. A push of another branch and a new pull
  request are recorded, not held. For its first week on a Mac the gate only records what it would refuse, then it enforces;
  `safeguards.irreversible_main` sets it.
- **Some actions are yours alone, in every setting.** Lifting an embargo (`dev branch embargo --lift`),
  `dev backup --public`, and a change to a project's backup policy wait for a line you type: `grant embargo <branch>`
  or `grant backup <project>` (`grant developer-only <target>` works too). The gate's first audit week does not let
  them through, and crew members never run them.
- **An agent's push or pull request of an embargoed branch needs your `grant embargo <branch>`.** A push or pull
  request from a folder the guard can only learn when it runs (`cd "$X" && git push`, `GIT_DIR=$G git push`) is
  refused while any project on this Mac has an embargo; the agent writes the folder out instead.
- **A decision is yours only in your own words.** It counts when you answer the question dialog, or type a line of
  your own: `approve D3`, `approve D3: B`, or `grant push feat/invoice-export`. Without that, an answer the tech lead
  records is marked unverified, and an irreversible decision stays pending. `dev crew mode auto --approve` takes one
  target per action (`push feat/*`) and never pre-approves publish, deploy, a developer-only action, or a command the
  guard cannot name.
- **Crew members are named by role.** devkit's output, briefs, and refusals write a member as _Backend engineer
  (Tank)_ and the main session as the tech lead. A final message or a member's report whose prose names a member
  without the role is sent back once; the role alone is fine, in any language (`canary.roles`).
- **`dev` options are read exactly.** Every `dev` command refuses an abbreviated option (`--sched` for
  `--scheduled`), and a word after `--` is an argument, as the guard reads it.
- **`dev pr ready` needs local CI evidence for HEAD,** because marking a draft ready starts its one CI run. When every
  check of a pull request was skipped, `dev pr checks` reports no checks yet (exit code 8) and `dev pr merge` waits for
  the real run.
- **Only the tech lead plans and decides.** `dev progress start`, `assign`, `begin`, `reopen`, `skip`, and `done`, and
  `dev crew decide` and `mode`, are refused from a crew member and from a script. A second `dev progress start` on a
  live run needs `--replace --why "…"`.
- **The RACI is enforced.** `dev progress assign` refuses a member who is not Responsible for the step's kind of work,
  and `dev progress done` refuses to end a run before each Accountable member approved; `--why "…"` overrides both
  and is recorded. `dev progress start` and `add` refuse unknown, ambiguous, or duplicate step names and dependency
  cycles, and no step starts before its dependencies are done.
- **Crew members are held tighter.** They are refused every escape hatch (`DEVKIT_*` variables, `env -i`,
  `--ci-passed`, `--no-verify`, `dev config set`, new secret-scan exceptions). A review or read-only member's shell
  runs only a read-only allowlist; add your project's own checks with `safeguards.readonly_commands`. Members never
  merge, release, tag, publish, deploy, write through an API, or force-push. A member pushes a branch, backs one up,
  or opens a pull request only in a step allowed it (`dev progress assign --allow push,pr`), and only with your grant
  for that action or a decision of yours that names it; the step keeps the target and the repository that evidence
  covers, and opens nothing else. When a review or read-only member's shell call writes files, the tech lead gets a
  message, which names the working member whose scope holds a file, and the member's step ends unverified until the
  tech lead checks the diff. In the session scratchpad, each member writes only in its own `scratchpad/<member>/`
  folder.
- **A member's step ends done only on evidence.** That is a Check ✓ in its report, or its own
  `dev progress step --check`. Otherwise the step shows as unverified, for the tech lead to close with evidence or
  reopen (`dev progress reopen <step> --why "…"`).
- **Approvals are explicit.** Each finished step owes a verdict from the Accountable member of its kind of work,
  given after the work, for example by the Check ✓ of a review step that follows it. Nobody approves their own work:
  when the approver did it, the Code reviewer (Seraph) approves code and configuration, and the tech lead the rest. An
  approval needs the ✓ itself, so "tests not run" approves nothing, and a step with no approver cannot be approved
  until its kind of work is declared (`dev progress assign … --activity <id>`).
  `dev progress step --approves "<steps>"` and `dev crew ask --decision --approves "<steps>"` name the work a Check or
  your answer approves.
- **Running a devkit hook by hand is refused** in every session, because a hook event typed through a shell could
  forge your prompt or answer.
- **Audit records are kept 13 months**, on this Mac and in the handoff copy; this Mac used to keep two years.
  `dev config validate` refuses an `audit.retention.floor_months` under 3.
- **`dev ls`, `dev du`, and `dev status` show what is on this Mac.** A footer counts the other projects of the
  portfolio, and `dev ls --all` lists them with the `dev clone` command for each.
- **`dev gc` is the old name of `dev free`.** Without arguments it prints the plan to free space instead of a
  cleanup dry run, and `dev gc 3` frees item 3 of that plan. `dev gc --apply` still runs the unattended cleanup.
- **`dev dashboard` starts a local server** and opens a one-time sign-in link instead of writing a file.
  `dev dashboard --export <file>` writes the static page.

### Added

#### Install and update

- **A one-line install:** `curl -fsSL https://raw.githubusercontent.com/fireflysoftwaresolutions/devkit/main/install.sh | bash`
  installs Homebrew, git, Python, and the GitHub CLI when they are missing, clones the newest devkit release into
  `~/Development/fireflysoftwaresolutions/devkit`, signs you in to GitHub, and starts the setup wizard. Its questions
  come from the terminal even through the pipe; without a terminal (CI), it runs without questions and says how to
  finish. It says first that devkit is for macOS (Apple Silicon and Intel) and stops on any other system. New:
  `--no-setup`, `--help`, and the `DEVKIT_HOME`, `DEVKIT_REPO`, and `DEVKIT_REF` variables. Each step says in one
  plain sentence what it does and why; a failed step is named, with the command to run again; and the run ends with
  what you have now and what to do first.
- **A first install for people who are not developers:** a step-by-step guide in Getting started, with what you
  see at each step. Pressing Return at every question gives a working setup: the GitHub sign-in uses HTTPS and the
  browser, so it asks no questions about protocols or tokens, and the wizard's first screen says what devkit and the
  handoff repository are.
- **A pinned, read-only copy runs the hooks and the guard.** `dev install` copies the checkout's commit to
  `~/.local/share/devkit/releases/<version>-<sha>`, read-only and with a SHA-256 manifest. The hooks, the status line,
  `~/.local/bin/dev`, the scheduled jobs, and the Desktop launcher run that copy, so an edit to the checkout, broken
  or malicious, no longer changes the guard of every session at once. `dev doctor` fails on a changed copy or a hook
  that runs elsewhere, `dev install --version <version>` rolls back, and the newest three copies and any in use are
  kept. `dev update` pins the new release.
- **First-task tutorials for every surface:** Claude Code (Terminal and the IDEs), Claude Desktop's Code tab, Codex
  CLI, and Codex in the ChatGPT app, plus a page on Claude Desktop chat and Cowork. Each shows what you see on the way:
  the status block, progress updates, approvals, the crew graph, and the dashboard. Where to use devkit compares the
  surfaces. Codex is not verified live yet.

#### The live dashboard

- **`dev dashboard` is a live, read-only app on this Mac.** It starts a local server (or reuses one of the same
  version), opens a one-time sign-in link, and pushes each change to the open page, which updates in place: the
  route, the filters, the scroll position, and an open drawer stay. `--no-open` prints the link, `--status` and
  `--stop` manage the server, and `--export <file>` and `--path` write the static page. The server stops after 30
  minutes with no open page (`dashboard.idle_minutes`). It answers only GET and HEAD on 127.0.0.1, with a token or a
  same-site cookie, under a content security policy that allows only its own scripts.
- **Background work:** decisions waiting for you first, every run with its steps and owners, CI results with the
  first error and the next action, and scheduled jobs with their failed, overdue, and not-scheduled states.
- **One drawer for every detail,** the connected task (who has it, what blocks it, what is next), the crew with
  role-first names, and a live indicator with reconnecting and offline banners. No data is never "on track," every
  count names its window, and a contradiction shows where it occurs, with its fix. The navigation never scrolls
  sideways, from 320 to 1,600 pixels wide.

#### The crew

- **A RACI for every kind of work, led by the tech lead.** Each of 34 kinds of work has one Responsible member, one
  Accountable member, and the members Consulted and Informed (`dev crew raci`). The tech lead (Morpheus) routes every
  development request by it. Nobody approves their own kind of work: the Security engineer approves CI/CD, the Code
  reviewer approves security code, the Product owner approves UX, the Security engineer approves compliance, and the
  tech lead approves incidents.
- **Roles first, everywhere.** The crew views, the progress update and its Crew line, messages, decisions,
  delegation, dispatch, scope and slot refusals, the continuity texts, and every brief's report header write a member
  as _Backend engineer (Tank)_. The guard's refusals call the main session the tech lead. Stored names and the ids in
  commands (`--to tank`) do not change. The end-of-turn role check holds the prose to it (see What changes for you).
- **A procedure for every member:** phases, the skills and devkit commands to use, a gate, and a proof that devkit
  checks. Each brief carries the knowledge of its kind of work (skills and devkit guides), the stack skills of its
  files, and the known pitfalls for the task.
- **Kinds of work in any language.** A step's kind of work comes from what you declare (`--activity` on
  `dev progress assign`, `[id]` in a plan spec), then from the member's role, then from its files. Words are only the
  last guess and never refuse work. Lessons work the same way: they carry anchors (files, commands, kinds of work,
  error signatures, stack), set with `dev lesson add --file`, `--command`, and `--error`, or `dev lesson anchor`.
- **The crew gates.** When a member stops, devkit reads its transcript and sends it back once for a missing proof, a
  skill it did not load, unfinished work, a test that cannot fail, or a missing lesson after repeated refusals.
  `crew.gates.enforce: false` only records them.
- **Lanes and helpers.** Each member's lane binds to its own launch, so members launched together never take each
  other's name or step, and a step binds to a working lane only when that lane's launch names it. A member may launch
  narrow helpers, which get its tools and files, take a slot, and stop at `progress.max_depth` (2).
- **Crew slots.** `progress.max_parallel` (4) sets how many members work at once, and your recorded usage lowers it:
  `progress.quota_steps` keeps a share of the slots from 50, 70, and 85 % usage, the 5-hour and the weekly windows
  both count and the lower limit wins, and one member works at a time from `progress.quota_percent` (90). A
  review-only or read-only member costs half a slot and the Lookup scout (Sparks) nothing (`progress.slot_weights`).
  `progress.reserve` (1) keeps a slot for what you ask while the crew works. `dev crew next` ranks the ready steps by
  critical path, then your latest request, then age, and records that order; a launch out of it needs
  `dev crew next --first <step> --why "…"`. The slots in use and why the limit is lower show in `dev crew`,
  `dev crew next`, and the status block's Crew line, and each change of the limit is audited (`crew.limit`). A member
  stopped with TaskStop frees its slot at once. A team's `policy/progress.json` can set a ceiling, and you change the
  keys with `dev config set`, in a terminal.
- **Who is calling.** A call ledger records which agent made each shell call, so a `dev` command knows whether the
  tech lead or a member ran it, and two sessions in one repository each update their own run.
- New commands: `dev crew graph` (the live session as one graph; `--mermaid`, `--json`), `dev crew rules` (every
  crew rule and the check that enforces it), `dev crew raci --set`, `dev crew set`, and `dev crew history` (the team's
  changes, kept in the handoff repository with who and why), `dev crew decisions --ask`, `dev task reopen --why`, and
  `dev agents rules [--section]`.
- The status block gains optional **Crew** and **You** bullets, and `dev status` shows each on its own rows.
- Claude Desktop chat and Cowork get the full global rules through the extension's new `devkit_rules` tool.

#### Continuity

- **A session keeps its work through compaction, resume, and `/clear`,** on Claude Code and Codex. Before a
  compaction, devkit writes a checkpoint: the run and its current step, the crew working now, the decisions and
  messages waiting, your last 5 requests, and git. In Claude Code's main session it also tells the summarizer what to
  keep. After the compaction or a resume, the session gets the continuity brief first (at most 4 KB), and in Claude
  Code the next hook names what the summary left out ("Not in the summary"). A member whose own context was compacted
  gets a reminder of its role, step, scope, and report format. After `/clear`, the new session hears of the old
  session's open run and gets `dev session carry`. See [Continuity](docs/continuity.md).
- **Your requests stay private to the session.** They are kept redacted, cut to 1,000 characters, only for turns of
  development work, for 7 days at most, and only the session's own provider sees their text. The summary itself is
  never stored. `dev session forget` deletes the records.
- **`devkit_resume`,** a read-only tool of the devkit extension, gives Claude Desktop chat and Cowork the same brief for
  a project's latest session, with your request text only when the app is that session's provider.
- The global instructions tell the agent that devkit's record wins over a summary, and what to keep when it writes
  one.

#### Branches, backups, and pull requests

- **The branch map:** one row per local branch with its upstream, how far it is ahead of and behind the upstream and
  the default branch, the commits that exist only on this Mac and the branch that carries them, its last backup, an
  embargo, its worktree, its pull request, its linked task, and whether its work is safe off this Mac, with the
  reason. `dev branch ls` prints it (`--json`), `dev status` has a Branches section, `dev overview` counts the
  branches not backed up and embargoed, the handoff note's generated block lists the branches, the session-start
  context names the branches only on this Mac, and the dashboard has a Branches tab on each project page.
- **`dev backup [<branch>…] [--all]`** copies the commits that exist only on this Mac to the remote, under the same
  branch name, when that push starts no CI run. It reads the CI configuration of the commit it sends (GitHub
  Actions, GitLab, Bitbucket, and Azure) to tell. It never pushes the default branch, a long-lived branch (`main`,
  `master`, `develop`, `trunk`, `gh-pages`), or a branch a workflow deploys from, never forces, and stops at a
  diverged remote branch with the commands to resolve it. Its WIP, embargo, security-fix, and secret checks read
  exactly the commits the push target lacks, also when another remote has them, and it reads visibility and pull
  requests on the repository the branch's remote names. `--accept-ci` pushes anyway and counts against the push
  budget. `dev sync` backs up the branches
  that need it every hour and at the end of a session, for commits older than `backup.after_minutes` (30);
  `backup.auto: false` turns that off.
- **A backup policy per project:** `dev backup policy on|off|ask --why "…"` records it in the project's handoff note,
  for every machine and the team. Without one, a private repository is on and a public one is ask: `dev backup`
  asks you once, in your own terminal, and records the answer. `dev sync` and agents are never asked and never
  publish.
- **Embargoes:** `dev branch embargo <branch> --why "…" [--until …]` holds the pushes of a branch, and of the commits
  it held after a merge, until you lift it (`--lift`): from its project, its git folders and worktrees, temporary
  clones, and folders that are no project (see Known limits). An embargo is kept in the handoff note's metadata, so every
  machine sees it, and a note devkit cannot read stops every backup. On a public repository, a branch whose commits
  read as a security fix is not backed up: devkit suggests an embargo, and `dev backup --public` pushes it anyway.
- **Draft pull requests early, CI once.** With `delivery.draft_pr` on, `dev pr create` opens a draft unless
  `--ready`, and a draft needs no local CI evidence where the workflows skip drafts. `dev pr ready` checks the
  evidence for HEAD, then marks the draft ready, which starts its one CI run. `dev ci audit` flags workflows that run
  every job on drafts or skip drafts without `ready_for_review`, and `--fix` and `dev ci init` write the draft gate.
- **The push budget counts only pushes that start CI.** devkit reads whether a push starts a run, and counts it on
  any doubt.
- `dev task start` links the task to the branch it runs on, in the private handoff, so task ids stay out of branch
  names.

#### Commit messages

- **One template for every commit:** `config/git/commit-template.txt`, with the header, why, what changed, and how it
  was verified, then the `Refs:` and `BREAKING CHANGE:` trailers. `dev commit --why "…" --verified "…"` writes it,
  `--body` (repeatable) adds what changed, `--refs` and `--breaking` add the trailers, and `Refs:` comes from the
  ticket of the task started on the branch. A message that names a devkit task id is refused.
- **The template in your editor:** `dev setup` asks whether new commit messages open with it, the git step of
  `dev install` sets `commit.template` in each repository that has none of its own, and `dev setup commit-template`
  asks again (`--remove` takes it out). See [Git and GitHub › Commits](docs/git-and-github.md#commits).

#### The terminal

- **Project aliases:** `dev alias <alias> [project]`, `dev alias rm <alias>`, and `dev alias` to list them, shared
  with the team through the handoff repository. Names match by exact id or alias, then repository name, then start,
  then any part; a tie lists every match with its command instead of guessing. `dev status`, `go`, `open`,
  `wt new --repo`, `claude`, and `codex` accept them, so `dev status devkit` works from any folder.
- **A new `dev status`:** it shows Needs you first, then Right now, the last update in full, details, and the footer. It wraps
  at 100 columns, fits 80, and reads the same with `NO_COLOR`; `--json` returns the same data.
- **`dev config` is a report:** each difference says whether it is new in this devkit version, changed outside
  devkit, or removed outside devkit, and names the fix. `dev config --check` prints one line and exits 1 on a
  difference.
- **A devkit helper in your shell prompt,** if you want it: `dev setup prompt` asks first, in your own terminal only
  (an agent's call changes nothing), and `dev install` asks once. Inside a devkit project it shows the project's
  alias, how many crew members are working, your branch's checks, and a question that waits for you; outside, nothing.
  Nothing runs when the prompt is drawn: the hooks (a tool call at most every 5 seconds; a prompt, the end of a turn,
  and a member that starts or stops at once), `dev status`, `dev alias`, `dev prompt refresh`, and CI watch results
  write its facts to a cache, which a zsh function reads (0.13 ms per prompt, measured). The function reads the cache
  only when it is a regular file of yours that nobody else can write, and takes only digits from it as numbers.
  Members count while their heartbeat is under 15 minutes old, the checks hide when you leave their branch, and after
  24 hours without a refresh only the alias stays. Starship gets a marked block in `starship.toml`, saved first; plain
  zsh gets devkit's own block, so `~/.zshrc` is not edited; oh-my-posh and Powerlevel10k get snippets.
  `dev setup prompt --remove` takes it out, and `dev prompt` shows what it shows here. See
  [The prompt helper](docs/getting-started.md#the-prompt-helper).
- **`dev config set <key> <value>`** changes one key in a terminal: it validates the value, writes the file
  atomically, prints the old and the new value, and records `dev.config.set` in the audit trail. Agents are refused.
- devkit keeps the whole status block of a final message (up to 8,000 characters), not its first 700.
- Shell completion covers every command and the verbs of `dev task`, `progress`, `crew`, and `agents`.
- `dev doctor` checks that the skills the crew names are installed for each agent. The setup wizard offers optional
  skill groups for the tools you pick, such as `iac` for Terraform.
- **`dev session`** shows and manages what devkit keeps of a session through compaction, `/clear`, and resume:
  `brief` prints it (`--latest` for the project's newest session with an open run), `carry` moves the run into this
  session after `/clear`, `compactions <transcript>` counts a Claude Code transcript's compactions, and `forget`
  deletes the records. `brief`, `carry`, and `forget` are the tech lead's. See Continuity for the hooks that fill
  these records.

#### Disk

- **`dev du` explains what fills your disk.** For each project on this Mac: the main checkout, managed worktrees,
  Claude Code and Codex worktrees, and copies outside the layout, each with its largest ignored folders. Then
  Colima's disk and the space macOS has not got back, agent data and caches with whether each is safe to clear, and a
  plan to free space, ranked by size, with each item's safety, risk, and command. It deletes nothing, and answers in
  under 2 seconds from its cache (`--refresh`, `--plan`, `--json`, or one project by name). See
  [Disk use](docs/disk.md).
- **`dev free <n>`** frees items of that plan by number, or every safe one with `--safe`. It lists what it deletes,
  asks once, checks again at that moment for changed files, unpushed commits, and programs working in the folder,
  and deletes nothing when a newer measurement changed the plan you saw. It keeps a build folder that holds files git
  tracks, never prunes Docker volumes, and records every deletion in the audit trail.
- **`dev docker trim`** gives Colima's free space back to macOS without deleting anything.

#### The audit trail

- **Schema v2:** every record has a sortable id, who acted (and the crew member, lane, and launch), the project,
  branch, run, and step, a category and severity, the reason for an override, and its evidence. Older records still
  read. See [The audit trail](docs/audit.md).
- **A hash chain:** each record is linked to the one before it, and `dev audit verify` reports the first edited,
  removed, or inserted record, using the published copy as the anchor.
- **Retention you set:** `audit.retention.local_months`, `team_months`, and `floor_months`, `audit.hold` for a legal
  hold, and `audit.level` (`security`, `changes`, or `all`). A team policy in the handoff repository can only raise
  them.
- **Queries and exports:** `dev audit show`, `stats`, and `config`, filters by date, project, member, category,
  severity, outcome, and text, `dev audit export` as JSONL, CSV, OCSF, or CEF, and `audit.forward` to a file or
  syslog.
- **Personal data:** the audit trail page says what is recorded and never recorded, who receives it, how long it is
  kept, and how the people recorded use their GDPR rights.

### Changed

- A first `dev setup` on a Mac with no projects asks which languages to set up, with Python and Node preselected,
  instead of installing Java, PHP, Node, and Python without asking.
- Claude Code: `attribution.sessionUrl` is `false`, so cloud and Remote Control sessions add no `Claude-Session`
  trailer either; the deprecated `includeCoAuthoredBy` key is removed; and `BASH_DEFAULT_TIMEOUT_MS` is 5 minutes,
  so a test suite or a build in the foreground is not cut off at 2.
- Codex: `analytics.enabled` is `false`. `dev doctor` also reads whether your Codex account adds commit and PR
  attribution (an account setting, not a `config.toml` key) from your newest session.
- `dev doctor` reads Claude Desktop's own switch for bypass mode in the Code tab (Settings → Code → Allow bypass
  permissions mode) and says whether it is allowed, off, or not offered for the signed-in account.
- `dev update` follows releases: a checkout at a release tag moves to the newest `vYY.MM.PATCH` tag (compared as
  numbers, so 26.11.10 is newer than 26.11.2) and then runs `dev install`; at the newest release already, it says so
  and changes nothing. A checkout on a branch still gets `git pull --ff-only`. It refuses, with nothing changed, while
  tracked files have local changes or when the checkout is at a commit that is neither a release nor a branch.
- The wizard's line prompts say so when no terminal can answer and every question takes its default. Without a
  GitHub sign-in, the wizard says why it needs one and prints the exact command.
- The PostToolUse hook shows the status block right after a call that usually ends a turn (a subagent launch, a
  monitor, a background command, or a closing `dev` command), with the project and branch filled in. A note
  written after the last tool call no longer lands before the block, so the Stop hook does not have to send
  the turn back.
- **Lessons are recalled by what a call does.** A session gets the catalog of kinds of work, skills, and lesson
  anchors at its start. A tool call is reminded of the lessons anchored on its command or file, and its output of
  those whose error signature it shows, each at most once an hour; every refusal names the lessons of the call it
  refuses. `dev sleep` merges lessons that share anchors, and with background AI on (`ai.*`, opt-in, with a daily
  budget), a small model also merges lessons written in different languages.
- Skill rules trigger on files, commands, and declared kinds of work, and a turn counts as development work from
  what it did, never from your words.
- The dashboard counts a run as working while the run or any of its crew lanes reported in the last 30 minutes,
  "of about" is the plan's current total (active time plus the time left), lists show a step's title without codes
  such as F4, and a member's step that stopped without evidence shows as unverified, for the tech lead to check, never
  under Needs you.
- **Fewer turns sent back.** Before the end of a turn, and after every commit, devkit lists the end-of-turn items
  still open (the handoff note, required skills, tests that cannot fail, untracked stubs), each once per turn, so the
  agent settles them before the Stop hook would. The handoff gate sends a turn back only at
  `handoff.block_after_commits` (5) commits newer than the note, when the oldest is `handoff.block_after_minutes` (60)
  old, or after a milestone: the end of a run, a work item closed, a push, a pull request, or a release. An
  intermediate step is not a milestone, a milestone counts only the commits made before it, and while crew members
  work the main session gets the reminder only. Each send-back is audited as `stop.block` and each item settled after
  a reminder as `stop.prevented`; `dev canary` opens with the turns sent back per day and rule. Codex gets the same
  reminder after a shell call, not verified live yet.
- **devkit's own test suite is hermetic.** Run it as a package, `python3 -m unittest discover -s tests -t .`:
  `tests/__init__.py` gives the run a temporary home and refuses, and records, any access to your real devkit state,
  configuration, install, handoff repository, or agent homes. CI, the contributing guide, and the docs use that
  command, and the consistency checks keep them on it.
- Estimates are rounded to 5 minutes, and to the minute under 10 minutes, on the dashboard and in `dev progress`:
  _of about 2h00m_, not _1h59m_. Measured times stay exact.
- Each hook reconciles its session's own run: a member that stopped without saying so, a lost launch, or a run whose
  session ended is marked as such, so the run, its slots, and the dashboard stay true.
- `dev doctor`'s fix for a full disk names `dev free`.

### Fixed

- The audit trail's copy in the handoff repository never grows past 45 MB in one file: a month that would pass it is
  held, with a warning in the trail and in `dev doctor`, instead of growing toward GitHub's 100 MB limit and stopping
  every handoff push. Daily, compressed audit files replace the monthly ones in 26.11.5.
- `dev install` no longer stops at the skills step on a fresh clone or a release archive: git keeps no empty folder, so
  devkit's own `agents/skills` folder is missing there, and the step now links the third-party skills without it.
- `install.sh` works on Intel Macs: it finds Homebrew in `/usr/local` as well as `/opt/homebrew`, and runs the wizard
  with Homebrew's Python from `brew --prefix` instead of a fixed `/opt/homebrew/bin/python3`. On Apple Silicon, it adds
  Homebrew to `~/.zprofile` when Homebrew was not on the `PATH`, so new terminals find `brew`, `gh`, and the toolchain.
  The shell profile and `dev setup` also find Java and Docker's CLI plugins under Homebrew's real prefix.
- Hooks and `dev` commands no longer lose each other's changes: one lock per session covers its session and run
  records, so of 8 crew questions asked at once, all 8 are kept (it was 1), and an ended session no longer comes back.
- Crew members launched together no longer swap names, lanes, or steps.
- A step assigned to a member who is already working waits for its dependencies instead of starting.
- The Stop hook waits while crew members are still working on a plan, instead of sending the tech lead back each
  turn.
- Crew message and decision ids stay unique past 200, so an answer no longer reaches the wrong member.
- A crew member working in a worktree of the same repository can edit the files of its scope.
- Read-only crew commands (`graph`, `show`, `raci`), commit messages, and heredocs that only mention a lane command
  are no longer refused to members.
- The prompt hook no longer logs an error on every prompt and loses the turn's class.
- A reply with no tool calls (a status question, "continue") counts as the previous turn's kind, so a missing status
  block there is scored.
- `dev doctor` informs, instead of failing, about a crew skill from an optional group you have not turned on.
- The `devkit_audit` tool shows who acted again, and `devkit_task_update` says that it changes tasks and that only
  the audit trail, not the guard, covers it.
- `dev status` shows a saved status block's Crew and You lines on their own rows and wraps long values.
- The irreversible-action gate's audit record failed on every write, so a crew member got the gate's error text
  instead of its refusal. Records are written now, and a record that fails cannot change the gate's decision.
- Review and read-only members can run `dev test prove`, which works in a temporary copy of the checkout.
- The Accountable or a Consulted member of a kind of work could take it without `--why` and then approve it. Only
  the Responsible member takes it now; the others need `--why`, which is recorded.
- `dev gc <n>` is recorded in the audit trail as a deletion, while listing aliases and printing the plan to free
  space are not recorded, because they only read.
- **Review readiness.** A review step waited forever behind a member's unverified step, which only that review could
  approve. A review step now starts on unverified work, and its Check ✓ ends done the steps it follows that its
  member approves; every other step still waits for done or skipped. One rule tells a review step everywhere: its
  kind of work is review, or its member works review-only.
- **Step binding.** A step assigned to a member whose lane was still running could close done when that lane ended,
  with none of its work. A lane's ending now closes only the steps its evidence is about: the step its launch names,
  a step its `dev progress step --step "<name>"` names, or one its report names. Its other steps go back to pending.
- A file that a working member changed during a review member's shell call no longer counts against the reviewer:
  it is flagged as possible, and the message names the member whose scope holds it.
- `grant unknown cmd-<hash>`, which a refusal of a command the guard cannot name asks for, recorded nothing, so the
  command could never run. The grant opens that one command, once.
- A decision's options reached no audit record, so every answer read as free text. Records now keep the option an
  answer names.
- `dev test`, `dev test prove`, and `dev ci --run --resume` run a test folder that is a Python package from the
  repository root, so its `__init__.py` setup runs.
- `dev stubs` needs the stub word and its time word in one clause, so a comment that says nothing is stubbed is not a
  finding.
- The status block that `dev progress step` prints rounds estimates like the dashboard.
- A member's `dev crew ask` or `dev progress step` whose message comes from a quoted heredoc reaches its lane
  instead of being refused.

### Security

- devkit trusts only its own Codex hooks. Before, it told Codex to trust every new hook in `~/.codex/hooks.json` at
  each session start and every 6 hours, so a hook an agent wrote there would later run outside the guard. Now a hook
  counts as devkit's only when it matches exactly what devkit renders (event, matcher, command, timeout); any other
  hook stays untrusted, and `dev doctor` lists it among the hooks devkit did not write.
- The guard sees what a command really runs: through wrapper flags that take a value (`nice -n 5`, `env -u X`,
  `sudo -u me`, `exec -a x`), interpreter flags (`python3 -u bin/dev`), arithmetic shifts that looked like heredocs,
  git and gh aliases, shell scripts run by their path, and `git push --repo=<url>`. `env -S` is refused, because the
  guard cannot see the command it runs.
- Writes with a relative path from devkit's state or configuration folder, or from a folder that holds them, are
  refused.
- A `WebFetch` URL that carries a secret is refused.
- **Your approvals cannot be forged.** devkit reads your answers and grants only from the session's own transcript,
  where Claude Code writes it; an event that names another file records nothing and is audited as
  `crew.evidence-refused`, and a prompt or answer replayed through a hook counts once. Agents cannot write, move,
  or delete Claude Code transcripts or Codex sessions. A program an agent runs that loads devkit's code to reach these
  functions or devkit's state is refused, also when it loads them through the agent's own files (three levels deep)
  or through code decoded at run time. On Codex, devkit reads no transcript yet, so a grant or an answer you type
  there opens nothing: run irreversible actions on Codex yourself, in a terminal.
- **A "no" never opens an irreversible action.** A decision that leads to a release, merge, push, or deploy opens it
  only when your answer chooses the option that performs it (`--performs`, else the one option that reads yes or
  approve, else the recommended one); before, any verified answer opened it, `approve D1: no` included. Any other
  answer opens nothing and is audited as `crew.grant-refused`, with the decision and the option, never your text.
  `dev crew ask` refuses a `--performs` that names an option reading as not doing it (`B: no`), and the question
  you are asked names the choice that runs the action and its target: `D1 · Release now? (choosing “A: release”
  runs release v26.11.4)`.
- The irreversible-action gate sees more: the repository that `gh -R`, `--repo`, or `GH_REPO` names (so a grant for
  one repository never covers another), commands run through `script`, `watch`, GNU `parallel`, `sem`, `arch`,
  `flock`, `unbuffer`, `chronic`, or `yarn workspace`, targets that `xargs` appends, `curl` methods inside short-flag
  clusters (`-sXPOST`), and `npm -w <pkg> publish`.
- A forged hook event can no longer end a working member's lane and free its slot.
- The audit redactor closes the 14 gaps a probe of 32 fake secrets found (among them names like
  `AWS_SECRET_ACCESS_KEY`, quoted values, `--password` flags, PGP private keys, and Stripe, GitLab, Hugging Face,
  Google OAuth, Docker, Slack, and Azure tokens), and also knows Bearer tokens, JWTs, npm and PyPI tokens, Google API
  keys, and URL credentials. It also redacts `curl -u`, `sshpass -p`, `mysql -p`, `docker login -p`,
  `gh secret set --body`, `Authorization: token`, `passphrase=`, `credentials:`, and a value piped by `echo` or
  `printf` into `--password-stdin` or `--with-token`. The redactor knows these shapes and no others: a secret in a
  shape it does not know can still reach a record, so keep secrets out of commands.
- Records hold less about people. Crew message text, decision questions, and the user name in home folders are left
  out; a decision's answer is kept only when it names one of the options (otherwise its length), and your approval
  lines only by their length. Records written before are cleaned the same way when read, and `dev audit verify` still
  checks them as stored.
- The dashboard server checks the `Host` header, sends `base-uri` and `form-action` rules in its content security
  policy, keeps its token out of process arguments, and reads files only inside the handoff repository. Search
  results and the command palette open a link only after the page's URL check, so a `javascript:` or `data:` link in
  the data cannot run, in the static export either.
- **The guard was hardened over three red-team rounds.** Each way around it that a round found is closed, and a test
  in `tests/test_red_team.py` or `tests/test_red_team_2.py` keeps it closed. The classes closed:
  - A command whose program or subcommand is known only when it runs is the `unknown` action: a crew member never
    runs it, and the main session runs it once with `grant unknown cmd-<hash>`, which the refusal names.
  - A command that git or gh hands to a pager is judged as the command it is, and agents may not write a pager or
    any other git setting that runs a command (in any scope, from the environment, or in a repository's own `.git`
    folder, whose config and hooks agents can no longer write).
  - A nested agent session that would run without devkit's hooks or sandbox is refused, also when a package runner
    or a program's own code starts it, and agents may not pass a Codex profile.
  - Running one of devkit's hooks by hand, and `dev config lock` and `unlock`, are refused from every tool call.
  - An MCP tool that merges, pushes, or approves counts as an external action, like one that creates or sends.
  - `dev` flags are read the way devkit's parser reads them, so an abbreviation or a word after `--` hides nothing.
  - A heredoc that macOS's bash ends earlier than zsh fails closed, and text inside an interpreter's string literals
    is no longer read as program names.
  - A backup is a push to the guard, granted per branch, and the push budget counts only pushes that start CI.
- **devkit runs isolated.** `bin/dev` runs `python3 -I -S`, and so does every devkit process it starts (hooks in
  the background, the MCP server's calls, scheduled jobs, the wizard, the CI watcher, the dashboard server, the
  Desktop launcher), so a `PYTHONPATH`, a planted module, a user site folder, or a `.pth` file cannot load code into
  it. The guard refuses Python's code-loading variables on a devkit call and on a nested agent session.
- **The gates fail closed.** When the irreversible-action gate itself fails while it enforces, a command that names an
  irreversible action is refused (`guard.irreversible` with a gate error), and so is an MCP call. A crew member's
  shell command that devkit cannot check against its lane is refused instead of run unchecked. Other handlers still
  fail open, with a `guard.failopen` record.
- A grant a step uses for a push or a pull request covers only its own target pattern in its own repository.
- The dashboard server reads a project's branch map at most every 5 seconds and two at once, answering more with
  429, so a client cannot start unbounded git reads.
- An agent's push from a folder that is no project (a temporary clone, a folder made in the same command, one a
  sourced file picks) is refused while any project has an embargo, and a push from inside a git folder, or through
  `env -C` or `sudo -D`, is judged as that folder's project, so its embargo holds.

### Known limits

- **The guard is a seatbelt, not a sandbox.** It catches an agent's mistakes and the common forms of prompt
  injection, but a determined program can still find a form it does not recognize. Keep your own review; see
  [Guard rules › What the guard is and is not](https://github.com/fireflysoftwaresolutions/devkit/blob/v26.11.18/docs/guard.md#what-the-guard-is-and-is-not).
- **Developer grants on Codex are not confirmed yet.** devkit reads no Codex transcript, so a grant or an answer you
  type in Codex opens nothing: run irreversible actions there yourself, in a terminal.
- **Agents use your credentials.** devkit works with the GitHub account you are signed in to with `gh` and your own
  tokens and keys; there is no separate identity for agents, by design. The guard and your grants hold the
  irreversible actions.
- **An embargo holds pushes from its own project only.** It holds pushes from the embargoed project, its git folders
  and worktrees, temporary clones, and unknown folders; a copy of its commits in another project's folder is not
  held yet (26.11.4).

### Removed

- The word lists: skill rules no longer match your prompt (15 patterns removed), the prompt hook no longer looks for
  corrections in it, and `dev lesson scan` no longer lists corrections.
- The static-file-only `dev dashboard`: the static page is `dev dashboard --export <file>`.

## [26.11.2] - 2026-11-06

### Added

- A security policy (`SECURITY.md`) with private vulnerability reporting on GitHub, and a contributing guide
  (`CONTRIBUTING.md`), now that the repository is public.

### Changed

- The release process in Developing devkit uses `dev pr merge`, `dev release`, and a check of the published archive.

### Fixed

- `dev agents test` reads the hooks log from the byte offset it recorded, so the guard check no longer reports
  "no guard decision logged" when earlier lines hold multi-byte characters.
- `dev ci --run --resume` reruns the steps that read every file (secret, filesystem, and docs scans) after a
  docs-only change: a document can leak a key too. Builds and code linters still keep the docs shortcut.
- The Stop hook asks for `dev plan revise` only for the plans of the project the session works in. With two sessions
  open, it no longer sends one back over a plan the other changed in another project.
- `dev doctor` compares the installed instructions (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`) and the Codex crew
  roles with what this devkit writes, so an outdated install shows as out of date instead of passing because the
  files exist.
- The installed-plugin check compares the newest copy by version number, so 26.11.10 counts as newer than 26.11.2.

## [26.11.1] - 2026-11-06

devkit is open source under the Apache License 2.0.

### Added

#### Testing

- **`dev test`** runs the tests that failed last time first, then only the tests your changes can affect (the blast
  radius), with pytest, unittest, Jest, Vitest, Maven, Gradle, Go, PHPUnit, or Pest. `dev test run` takes paths,
  `--failed`, `--affected`, or `--all`; `dev test plan` shows what would run and why; `-p <project>` works from
  anywhere. A selection that runs no test exits with `2` instead of passing.
- **Tests that can fail.** `dev test audit` finds tests that cannot fail for a real bug (no or trivial assertions,
  empty bodies, swallowed failures, skips without a reason, sleeps, mock-only and smoke-only tests) in Python,
  JavaScript and TypeScript, Java and Kotlin, Go, and PHP. `dev test prove` checks that each new test fails without
  your change and passes five times with it. The Stop hook sends back a development turn whose new or changed tests
  cannot fail.
- **`dev ci --run --resume`** repeats only the failed steps, the steps that never ran, and what the fix affects. Its
  evidence combines the full run with the affected tests, and the pull request says so.
- The `testing` skill: a test strategy per kind of code, TDD, flaky tests, mutation testing and diff coverage, and
  diagnosing an existing suite. Required whenever a turn writes or runs tests.

#### CI/CD

- **`dev ci audit`** diagnoses the pipelines of GitHub Actions, GitLab CI, Bitbucket Pipelines, and Azure Pipelines:
  security, reliability, speed, quality gates, and delivery, each finding with a severity and its fix, merged with
  actionlint, zizmor, and `glab ci lint`. `--fix` applies the safe GitHub fixes (permissions, auto-cancel, job
  timeouts, actions pinned by SHA) and prints the snippets for the other hosts; `--strict` fails on medium findings.
- **`dev ci init`** writes a pinned pipeline for the detected stack and host: lint, tests with a JUnit report,
  security scans, and on release tags an SBOM, signing or attestation, and a check of what was published. On GitHub
  it writes `ci.yml`, a cache-free `release.yml`, and `dependabot.yml`; GitLab signs keyless, Bitbucket and Azure with
  a cosign key.
- **`dev ci watch`** starts after every push and pull request, follows the runs to the end, reads the first error of
  a failure, sorts it into a class, and gives one next action. The main session gets it as a crew message and hands
  fixes that are not trivial to Link.
- The delivery-policy field `job_timeout_minutes` (default 30) sets the job timeout that `dev ci audit` suggests,
  `--fix` writes, and `dev ci init` generates; a generated test job runs the policy's test gate.
- The `cicd` skill: fast, reliable, DevSecOps pipelines on any host. Required whenever a turn changes a pipeline.
- devkit's own CI runs a security job (gitleaks, semgrep, osv-scanner, trivy, zizmor), and `actionlint` joins the
  security tools.

#### The crew

- **25 specialist agents** named after The Matrix and led by the main session as Morpheus, from one roster
  (`config/crew.json`) for Claude Code, Claude Desktop, Codex (as roles), and the ChatGPT app. Each member has its own
  lane and time, the files it is assigned (the guard keeps its edits inside them), and a status block it must end its
  report with, which the SubagentStop hook checks (the crew canary). At most four members work at once.
- **`dev crew`**: the roster and who works now (`show`), briefs with the launch line (`brief`), routing (`route`),
  delegation (`delegate`, `decline`), the dispatcher (`next`), messages (`ask`, `answer`, `inbox`), decisions (`mode`,
  `decide`, `decisions`), and `sync` for the generated agents.
- **Guided or automatic.** In guided mode, decisions that are yours wait for you; in auto mode, the crew takes the
  recommended option and records it for review. Irreversible actions wait in both unless you pre-approved them.
- The `crew` skill: who to send for each kind of work, parallel or in sequence, briefs, and reports.

#### Progress

- **Time you can trust.** Active time (turns and subagents, never the wait for the developer), per-step estimates,
  dependencies (`after`), a critical-path ETA shown as a range, and a pace that one odd step cannot swing.
- **A plan that stays true.** Closing a step needs its evidence (`--check`) and a description that matches it;
  `dev progress add`, `reopen`, `skip`, `history`, and `assign --scope`; every change is recorded and audited.

#### Unfinished work

- **Build it for real.** `dev stubs` finds unfinished work in a change or a repository: `TODO` and `FIXME` markers,
  "not implemented" code, placeholders, and empty Python bodies. The Stop hook sends back a development turn that leaves
  untracked ones, and the guard refuses a commit that would include them. Planned work names its task (`TODO(T-…)`) or
  issue.
- The global rules: every test must be able to fail for a real bug; after a failure, re-run only the failed tests and
  what the fix affects; the full suite once, before the push; no stubs or placeholders in delivered work.

#### Surfaces

- Codex gets the plugin's slash commands as skills of the same name.
- New slash commands: `/devkit:progress`, `/devkit:crew-status`, `/devkit:test`, and `/devkit:stubs`.
- The Claude Desktop extension has 18 tools, among them `devkit_crew`, `devkit_stubs`, `devkit_test_plan`, and
  `devkit_ci_audit`.
- The dashboard's run card shows active time, the ETA range, the steps, and the crew's lanes.

### Changed

- **The handoff note stays current.** After every development turn with new commits, the Stop hook asks for a note
  and task update when your commits are newer than the note's last real change (task and session lines written by
  devkit do not count). It also works for sessions that started outside the repository, such as Claude Desktop's.
- The scout is now Sparks, a member of the crew; `scout` remains an alias in Claude Code and Codex.
- The UI skills are required for design work only: "open the dashboard" no longer asks for them.

### Fixed

- `dev sec scan` kept the leading dot of hidden paths in zizmor results: `./.github/workflows/ci.yml` no longer
  becomes `github/workflows/ci.yml`.
- The crew canary counts only subagents someone launched. Claude Code's own helpers, such as the compaction
  summary, are no longer counted as crew misses or sent back, and a report corrected after the reminder is
  recorded as corrected.
- `dev progress note` sends an update while a step is still running, so no update has to close a step; the
  silence reminder and the global rules now ask for a note, not a step, until the step is finished.
- `dev test prove <file>` proves only the file's new or changed tests, so tests that already existed are no
  longer reported as not testing your change.

## [26.11.0] - 2026-11-05

The first release.

### Added

#### Workspace and setup

- **Workspace layout** for any git host, with GitHub repositories in `~/Development/<owner>/<repo>`, other hosts in
  `~/Development/<host>/<group>/<repo>`, projects without a remote in `_local/`, managed worktrees in `.worktrees/`,
  and scratch files in `.tmp/`. `dev clone`, `dev new`, and `dev adopt` keep repositories in place.
- **Setup wizard** (`dev setup`, started by `install.sh`): it detects the Mac and both agents; asks for the workspace,
  the handoff repository (yours or a shared one), the agents and their permission modes, your stacks, your git hosts
  and clouds (preselected from what the Mac already shows), the Docker VM, automation, and the settings lock; shows
  the plan; installs only the packages you need; applies the configuration; offers the sign-ins; and runs
  `dev doctor`. In a terminal it is a full-screen wizard driven with the arrow keys, with **Recommended setup** (what
  it detected, straight to the review) or **Customize**, a review with the packages per group and **Change a section**,
  and an apply step with live progress and the fix for each failure. A second run starts from the saved choices and
  marks what would change. Pipes, `TERM=dumb`, and `--yes` keep the line prompts; `--yes` accepts every default.
- **The `dev` home and banner:** the hand-drawn devkit wordmark with the amber spark as the dot of its `i`, and the
  tagline "Every repo in its place. Every agent on the same page." (also in the README hero and the plugin
  descriptions). The home shows the current project in three lines, the workspace in one, and the items that need
  attention, grouped, each with its command. Headings are a bold title with a rule.
- **Git hosts and clouds:** the configuration keys `hosts` (GitHub, GitLab, Bitbucket, Azure DevOps) and `clouds`
  (AWS, Azure, Google Cloud, DigitalOcean, Kubernetes, and OpenTofu or Terraform) choose which CLIs devkit installs, from
  Brewfile groups of the same names, and `dev doctor` checks that each is installed and signed in, with local checks
  only.
- **`dev install`**, safe to run again, in steps: `config`, `tools`, `cli`, `git`, `handoff`, `instructions`,
  `skills`, `claude`, `codex`, `docker`, `docs`, and `launchd`. The `tools` step installs only the packages that are
  missing for your stacks, git hosts, and clouds (`packages.auto`). `dev update` pulls devkit and applies it again.
- **`dev doctor`** checks the toolchain, GitHub sign-in and git identity, the workspace and handoff repository, the
  instructions and skills, Claude Code and Codex (settings, hooks, hook trust, plugins, MCP servers, profile models),
  sign-in and quota, the devkit plugin and whether each agent's copy is current, required skills, project settings
  that switch devkit off, sessions that ran with devkit, Docker, automation, the status-block canary and free disk.
  Its Claude Desktop and ChatGPT app checks prove that the apps' bundled agents use the same configuration and
  plugins as the terminal.
- **`dev agents`** reports installation, sign-in, plan, and quota for both agents, and `dev agents test` runs a real
  session and checks the hooks, the guard, the status block, the global instructions, and the devkit skills from
  recorded evidence.
- **Scheduled jobs** (`dev jobs`): `sync` (hourly), `sleep` (03:30), `gc` (04:00), `repair` (every 6 hours), `audit`
  (05:00), `doctor` (Mondays 09:00), and `lessons` (Fridays 16:00) as launchd agents `com.devkit.job.<name>`, generated
  from the `jobs` configuration key. `dev jobs show|run|logs|journal|set --every/--at/--weekly|enable|disable|install`.
  Each run has a timeout, a log, a journal entry, and an audit record, and a failure sends a notification. Custom jobs
  run any `dev` command. `dev doctor` checks that every enabled job is loaded and its last run passed. The jobs replace
  the single `com.devkit.sync` agent, which `dev install` removes.
- **Audit trail** (`dev audit`): every changing `dev` command, guard refusal, blocked settings change, missed status
  block, handoff write and push, settings repair, cleanup, and job run, with secrets redacted, in
  `~/.local/state/devkit/audit/YYYY-MM.jsonl`. The `audit` job publishes it daily to `audit/<user>@<host>/` in the
  handoff repository (`audit.publish`); `dev audit --team` reads every machine's. Filters: `--days`, `--action`,
  `--actor`, `--json`.
- **Docker on Colima** (vz, Rosetta, virtiofs) with Compose, Buildx, and Testcontainers settings; `dev docker`.
- **Git** identity and credentials from the GitHub CLI, shared defaults, and a global ignore file for agent and
  security-tool output.

#### Handoff, initiatives, and teams

- **Handoff repository** (default `<github-user>/handoff`, private, or shared by a team): `PROJECTS.md`, `TASKS.md`,
  `ACTIVITY.md`, `registry.json`, one note per project with frontmatter (status, priority, milestone, due date, tags,
  progress), generated auto and task blocks, plans, and an operations log.
- **Near-real-time sync:** every commit, push, merge, tag, rebase, PR, and release (by an agent or a `dev` command),
  every task, plan, lesson, and policy change, and every session start queue a background sync; events within about
  15 seconds share one run of about 3 seconds. The Stop hook writes the session line, renews locks, and publishes
  presence every 2 minutes, and the `sync` job runs hourly. A rejected push is rebased and retried once; a failure is
  audited and shown under Needs attention until a push succeeds.
- **The hierarchy** portfolio → initiatives → projects → tasks, plans, and sessions, used by every command, the session
  context, the dashboard, and the reports.
- **Initiatives** (`dev initiative new|add|rm|ls|show`): cross-project goals with workstreams, cross-project tasks,
  decisions, risks, and progress that counts the initiative's items and linked member tasks. `dev handoff-import`
  adopts an older handoff repository from a staging folder; five were adopted this way during the rollout.
- **Work items** in `items/<scope>/<ID>.md`: one versioned file per task, feature, bug, or spike, with a changelog line
  and a commit for every change. `dev task add` (with `--type`, `--now`, `--later`, `--priority`, `--due`, `--why`,
  `--done`, `--claim`), `start` or `claim`, `release`, `done`, `block --why`, `unblock`, `cancel`, `move`, `edit`,
  `link --to <initiative>`, `show`, `history`, and `delegate --to`. `-p` and `-i` work before or after the verb.
- **Locks across machines:** `dev task start` takes an 8-hour lock and pushes it at once; other sessions are told
  not to work on the task; locks renew while a session works and expire when nobody renews them. Changes of scope need
  `--why`.
- **Delegation:** `dev task delegate` assigns a task to a teammate and writes the message to send, copied to the
  clipboard.
- **Versioned plans** (`dev plan new --kind plan|spec|spike|bugfix|adr`, `revise --why`, `approve`, `supersede`,
  `ls`): every change records a version, who, and why. The Stop hook asks for a revision when a plan changed without
  one.
- **Session logs** in `sessions/<scope>/YYYY-MM.md` (append-only), **presence** in `presence/<user>@<host>.json`, and
  merge rules in `.gitattributes`, so machines and developers do not conflict. `dev team` shows who is working on
  what. `dev handoff --log` adds a line.
- **`dev overview`**, **`dev standup`** and **`dev note set`** for the portfolio, the last days, and project metadata.

#### Progress, time, and communication

- **`dev progress start|step|block|done`**: live progress of agent work, with named steps, an ETA from the real pace,
  estimates calibrated from this project's history, updates published to the team, and desktop notifications when a
  run blocks or finishes or a long turn ends.
- **`dev time`**: turn lengths, estimate accuracy, subagent durations, and the slowest commands.
- **`dev report`**: a Markdown status report for the team or management, with health rules you can explain.
- **Hooks that keep you informed.** UserPromptSubmit answers "how is it going?" from real records, CI/CD pipelines
  included, and ignores background notifications. PostToolUse times slow commands and reminds a quiet agent after
  about 8 minutes. SubagentStart and SubagentStop track subagents.
- **The `communicating` skill** with templates for kickoff, progress, status, decisions, explanations, final and
  failure reports, pull request descriptions, squash-merge messages, review comments, delegation, and the structured
  formats of every record. Agents write in plain American English.

#### Status block

- Every final message starts with the **`[Firefly> DevKit]` status block**: a bold header with project, branch and
  task, then Done, Check (✓, ⚠, ✗ or –, with the evidence), Progress while a run is active, and Next.
- The rule applies to **every turn, without exception**: short answers, questions, status updates, replies during
  background work, and any language. The first turn stays a clean test of the instructions; a session that missed the
  block once gets a reminder in every later prompt, and replies corrected after a reminder are counted apart
  ("N corrected after a reminder" in `dev doctor`, `dev overview`, and `PROJECTS.md`).
- **Nothing comes before the block:** no verdict, correction, greeting, or comment on the last command before it;
  "lead with the point" applies below it, and a reply that waits for background work starts with it too. Every
  `communicating` template that can end a turn (kickoff, progress, status answer, decision, failure) starts with the
  block. `dev progress step` prints the block itself (Done, Check, Progress, Next, then the checklist), and its new
  `--check "<evidence>"` fills Check. The Stop hook says whether the block is missing or which line came before it.
- **Results per surface:** every session and status-block result records where it ran (terminal, Claude Desktop,
  the ChatGPT app, an IDE), and `dev doctor`, `dev overview`, and `PROJECTS.md` break the rate down by surface.
- devkit checks the marker after every turn, **scores the format**, stores a compact line as the project's latest
  status, and shows it in `dev status` (as a block with brand pills), `dev overview`, the dashboard, the session log
  and the next session's context. `ui.powerline` adds Nerd Font arrows between the pills. Older one-line forms and the
  legacy `DevKit ·` marker still count as present. `dev canary` reports the history.

#### Agents, models, and tokens

- **Global instructions** for both agents from one source, `agents/AGENTS.md`: the status block, method, plain
  writing, progress and time, token use, files and disk, worktrees, branches, Conventional Commits, CalVer, local-first
  delivery, backend practice, documentation, required skills, the team protocol, and handoff.
- **The devkit plugin** for Claude Code and Codex (`firefly-devkit` marketplace), with the devkit icon, display
  name, and the Firefly amber as Codex's brand color, and the skills `using-devkit`, `handoff`, `communicating`,
  `working-efficiently`, `workspace`, `delivery`, `release-policy`, `learning-loop`, `backend`, `devsecops`, `docs`, and
  `diagrams`; the slash commands `/devkit:status`, `overview`, `task`, `handoff`, `standup`, `ship`, `ci`, `dashboard`
  and `doctor`; and the read-only **`scout`** agent. `dev plugin validate` checks it with both agents' parsers.
- **Hooks** for both agents (SessionStart, UserPromptSubmit, PreToolUse (the guard), PostToolUse, SubagentStart,
  SubagentStop, Stop, and SessionEnd; Claude Code also ConfigChange and InstructionsLoaded.
- **Models and tokens:** the `working-efficiently` skill (routing, briefing templates, escalation, context hygiene),
  the `scout` role for Codex in `~/.codex/agents/scout.toml`, the Codex profiles `fast`, `deep`, and `review` in
  `~/.codex/<name>.config.toml`, at most 4 Codex subagent threads, and Claude's fast mode chosen per session. devkit
  never sets the main model. Codex's `review_model` makes `/review` use the strongest model, and
  `project_doc_max_bytes` = 131072 lets it read a project's AGENTS.md whole instead of stopping at 32 KiB. New keys:
  `claude.subagent_model`, `claude.subagent_effort`, `claude.fast_mode_per_session`, `codex.max_subagent_threads`,
  `codex.profiles`, `codex.subagent_model` and `codex.subagent_effort`.
- **Required skills:** `config/skill-rules.json` maps kinds of work to skills (UI, Angular, React, Spring, Java tests,
  APIs, databases, workflows, security, docs, diagrams, delivery, communication, lessons). The prompt hook names the skills a
  request needs, Claude subagent briefs get them appended, and the Stop hook sends a turn back once when it changed
  matching files without them. Configure with `skills.enforce` and `skills.rules`.
- **devkit always on:** a session that missed SessionStart gets the context at its first prompt; the guard refuses
  settings that turn off hooks or the plugin; `dev doctor` reports project overrides, sessions that ran with devkit,
  and stale plugin copies, which `dev install` reinstalls.
- **Configuration policy:** `dev config diff` previews drift, `repair` restores it (at session start and every 6 hours),
  `lock` installs a Claude Code managed-settings file, and ConfigChange refuses edits to managed keys.

#### Skills, plugins, and security

- **Curated skills** pinned to upstream commits for architecture (ADRs, system design, C4, domain modeling),
  Angular, React, Spring (including security and observability), testing, documentation, incident response,
  GitHub Actions hardening, Dependabot, threat modeling, Trail of Bits security skills, and OpenTelemetry. The Trail of
  Bits skills (CC-BY-SA-4.0) are credited in `NOTICE`.
- **Optional skill groups** in `skills.groups`: `security-deep`, `postgres`, and `observability` (on by default), and
  `codeql`, `iac`, `load-testing`, `contract-testing`, and `skill-review`.
- **Plugins.** Superpowers, context7, frontend-design, commit-commands, security-guidance (tuned),
  claude-md-management, claude-security, and the TypeScript, Python, Java, and PHP language servers for Claude Code;
  Superpowers, impeccable, and codex-security for Codex. Chrome DevTools and Angular CLI MCP servers, pinned.
- **Both design skills for both agents:** devkit links `impeccable` for Claude Code and `frontend-design` for Codex,
  pinned, where the agent's plugin does not already bring them, and the UI rule requires both.
- **`dev sec scan`:** secrets (gitleaks), dependencies (osv-scanner), code (Semgrep), filesystem and IaC (Trivy) and
  GitHub Actions workflows (zizmor), with scanner telemetry, and update checks off.

#### Delivery, docs, and diagrams

- **Delivery:** `dev ci` shows what CI runs so you run it locally and push once; `dev calver` prints the current and
  next CalVer version.
- **Delivery policy:** `dev delivery` detects how a project versions, tests, releases, and ships (tags, version files,
  release tools, changelog, CI, the test gate, branch model, what it publishes and deploys), recommends a policy that
  keeps what works (SemVer for libraries, CalVer for apps and services), and lists the gaps. `dev delivery apply
  --why` records it in `policies/<scope>.json` in the handoff repository, versioned with its history, and `--tasks`
  opens a work item per gap. Sessions see the policy, the guard refuses tags that break it, and release work requires
  the new `release-policy` skill. Initiatives can record a release train. devkit's own policy is recorded.
- **CI/CD status on any host:** `dev ci status [--watch]` shows the runs of the branch on GitHub Actions, GitLab CI,
  Bitbucket Pipelines, and Azure Pipelines, with jobs, the current step, elapsed time, and an ETA from recent
  successful runs. `dev status` shows the latest run, and status answers include the pipelines. GitHub is verified
  live; the other three are verified against recorded API responses.
- **devkit's own CI:** a pinned macOS workflow that runs the suite on Python 3.9 and 3.13, the devkit pull request
  template, and grouped weekly Dependabot updates for the actions.
- **Templates** for plans, specs, spikes, bug fixes and ADRs (`templates/plans/`), typed tasks (`templates/tasks/`),
  pull requests (`templates/github/pull_request.md`, and `pull_request.es.md` in Spanish) and the handoff repository README (`templates/handoff/`).
- **Docs tooling:** `dev docs check` (markdownlint, lychee links and anchors, Vale with Google and write-good, SVG
  checks), the `docs` skill, and the `documentation-writer` and `doc-coauthoring` skills.
- **Diagrams:** `dev diagram render|check|new` renders validated SVG diagrams (flow, architecture, sequence, state,
  C4, ER, timeline) in the Firefly palette, dark and light, and the `diagrams` skill.

#### Git and GitHub

- **`dev branch new|rename|ls|clean`:** branches from an up-to-date `origin/<default>`, with names normalized to the
  standard (`feat/PROJ-142-invoice-export`), harness names renamed before the first push, and merged or gone branches
  cleaned after a dry run.
- **`dev commit`** makes Conventional Commits (known type, imperative mood, no final period, at most 72
  characters), never on the default branch, AI attribution removed, the secret scan applied; `--wip` and `--unwip`
  replace the shared stash.
- **`dev rebase`** on `origin/<default>` with a conflict report.
- **`dev ci --run`** runs the workflows' `run:` steps locally and records evidence for the exact files tested;
  `--mark-passed --note` records a suite you ran yourself; `--evidence` shows it.
- **`dev push`:** one push after the checks: branch name, fresh fetch, no WIP commits, not behind on a first push,
  local CI evidence, the push budget, and `--force-with-lease` that never drops someone else's commits.
- **`dev pr create|view|ls|checks|merge|ready|comment|review|diff`** opens PRs from the repository's template, or
  devkit's in English or Spanish (`templates/github/pull_request.es.md`, chosen by `language`), pre-filled with the
  commits, the local CI result, and the links; empty required sections are refused unless `--draft`. `dev pr checks --watch` waits
  and shows the failing jobs' trimmed logs. `dev pr merge` merges only when the checks and reviews allow it, with the
  repository's method and a clean squash message, then tidies the branches.
- **`dev run ls|view --failed|rerun --flaky`**, **`dev release`** (tag, push, and GitHub release by the delivery policy,
  with the CHANGELOG section as notes), and **`dev issue ls|view|create`**.
- **`dev git …` and `dev gh …`** run any git or gh command with the same checks.
- New configuration keys `commits.types` and `gitx.github_hosts`.

#### Lessons

- **`dev lesson add|ls|show|recur|prevent|retire|restore|scan|review`:** blameless lessons (what happened, root cause,
  fix, prevention, detection, evidence) per project, initiative, or globally, in `lessons/` in the handoff repository,
  versioned with their history. Sessions start with the known pitfalls that apply; the Stop hook asks once for a
  lesson after a fix or revert commit; `dev lesson scan` finds reverts, fixes, repeated guard refusals, missed status
  blocks, bouncing tasks, and developer corrections.
- **Use and decay:** every lesson's use is counted per machine and summed for the team; strength halves every 45 days
  without use. **`dev sleep`** (nightly) merges near-duplicates, archives retired, long-prevented, and faded lessons
  into `lessons/archive/` (`dev lesson restore` brings them back), keeps at most 25 active lessons per scope, proposes
  global lessons, and trims devkit's own old records, caches, and logs.
- **The `learning-loop` skill**, required for work about lessons, prefers prevention by test, lint, guard, skill, or
  CI over prose.

#### Files

- **Token-light file commands:** `dev files` (a compact tree), `dev find` (names), `dev grep` (contents, structural
  search with ast-grep), and `dev diff` (changed files first, short hunks, generated files folded) keep their output
  compact and capped. Homebrew adds fd, ast-grep, and difftastic.
- **Safe file operations:** `dev rm` moves paths to the Trash with a manifest and `dev rm --undo`, stages tracked
  deletions like `git rm`, and refuses open files, unsaved or untracked work, repositories, worktrees, and workspace
  and system folders unless the exact flag is given. `dev mv` and `dev cp` never overwrite silently, use `git mv` for
  tracked files, and refuse layout breaks, backup names, and heavy copies.

#### Dashboard and disk

- **Dashboard:** a self-contained, branded HTML command center with a clear information hierarchy: a summary Home
  (what needs you, team now, initiatives, since yesterday) and Initiatives, Projects, Team, Tasks, Activity, Explorer,
  and Health views, initiative and project pages, a task drawer with lock state, commands and
  history, live runs and time, search, a command palette and shareable URLs; regenerated on every sync. Visual first:
  rings, status bars, member waffles, sparklines, a calendar heatmap, CI strips, session bars, and lock countdowns,
  with details in accessible quick-look dialogs that have their own links.
- **Disk:** safe cleanup of merged worktrees, idle build output, stale temp files and the Docker build cache, checked
  again before every removal; copy-on-write `node_modules` for new worktrees; `dev gc` and `dev du`.
- **Identity:** the devkit wordmark outlined from Manrope with the amber spark as the dot of its letter, banners in
  the brand's light-trail system, the plugin icon, and the wordmark drawn by hand for the terminal.

- **Development work only.** devkit's process (the status block, required skills, reminders) applies to
  development turns; a recipe or consulting work with the Firefly consulting kit gets a normal answer. Each turn is
  judged by its request and by what it did (`lib/devkit/scope.py`); `DEVKIT_SCOPE=all` checks every turn.
- **Claude's quota.** A devkit status line (installed only when you have none) shows project, branch, model, context
  and the 5-hour and 7-day usage, and records the windows, so `dev doctor`, the self-test and the dashboard report
  Claude's quota like Codex's.
- **Status block first, always.** The communicating templates and `dev progress step` (new `--check`) now produce the
  block itself; the Stop hook says whether the block is missing or what came before it.
- `dev canary` shows results per surface and corrected misses; `dev help` lists `dev run`, `dev issue`, `dev git` and
  `dev gh`; `dev pr create --dry-run` prints the body alone on stdout; the wizard's sync interval sets the sync job.
- The guard protects the handoff repository's `audit/` folder.

- **Claude Desktop extension.** devkit ships an MCPB extension (`dev install --only desktop`, `dev desktop
  pack|status`) with its name and icon: 14 tools (overview, project status, tasks, standup, report, CI, lessons,
  delivery policy, team, doctor, audit, jobs, task add and update) for Desktop chat and Cowork, served by `dev mcp`
  from your checkout. `dev doctor` checks it next to the Code tab and the ChatGPT app's Codex.

### Security

- **The guard**, a pre-tool hook for both agents, enforces the workspace layout, managed worktrees, and canonical
  clones; blocks backup copies, writes outside the workspace and destructive commands (`rm -r` of protected paths,
  `git clean -x`, `git reset --hard` with changes); blocks plain force pushes, a third push of the same branch within
  an hour, blind CI re-runs, non-conforming branch names and AI attribution; keeps the handoff repository's work
  items, logs, presence, policies, and generated files out of direct edits; keeps each project session to its own
  records; steers `rm`, `unlink`, `find -delete`, `xargs rm`, `git clean -f`, and overwriting `cp` and `mv` to the
  recoverable `dev` commands; refuses tags that break the delivery policy; refuses a bare `git stash` (use
  `dev commit --wip`), raw `gh pr merge` and `gh release create` (use `dev pr merge` and `dev release`, or prefix
  `DEVKIT_RAW_GH=1`), and always `gh pr merge --admin`; refuses a commit, push, or tag chained after a pipe without
  `pipefail`; recognizes Copilot, Gemini, and Cursor co-author lines as attribution; and keeps `lessons/` out of
  direct edits.
  `dev guard check` simulates any decision.
- **No secrets in commits:** the guard runs gitleaks on what a `git commit` is about to record, including a `git add`
  earlier in the same command, and refuses the commit when it finds a secret.
