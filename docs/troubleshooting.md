# Troubleshooting

This page lists where devkit keeps its logs and state, the problems people run into most, and how to reset. Start
with `dev doctor`: every failed check prints the command that fixes it. When a problem started after a Claude Code,
Claude Desktop, or Codex update, compare your versions with [Where to use devkit › Host versions](surfaces.md#host-versions).

## Logs and state

| Path | Content |
| --- | --- |
| `~/.local/state/devkit/logs/hooks.log` | Hook errors (with tracebacks), skill reminders, sessions registered at their first prompt, the work a hook's time budget skipped, member bindings a busy hook dropped and a later one made, and the records a hook found busy or could not write |
| `~/.local/state/devkit/launches/`, `stops/`, `scope-writes/` | Crew launches, member stops, and the files read-only members wrote that met a busy hook, one folder per session, until the session's next hook applies them |
| `~/.local/state/devkit/logs/sync.log` | Background syncs (the `sync` job, the session hooks, and the queued near-real-time syncs); rotated at 2 MB |
| `~/.local/state/devkit/logs/jobs/<job>.log` | Each scheduled job's output; `<job>.launchd.log` holds launchd's own messages |
| `~/.local/state/devkit/jobs/journal.jsonl` | Every job run: start, end, exit code, duration, last line (`dev jobs journal`) |
| `~/.local/state/devkit/audit/YYYY-MM.jsonl` | The audit trail of this machine, kept two years (`dev audit`) |
| `~/.local/state/devkit/ci/` | Local CI evidence per repository and commit (30 days) and, in `logs/`, the step logs of `dev ci --run` |
| `~/.local/state/devkit/flaky.jsonl` | CI re-runs with `dev run rerun --flaky` and their reasons |
| `~/.local/state/devkit/handoff-push-failed.json` | Present while the handoff repository cannot be pushed |
| `~/.local/state/devkit/lessons-usage.json` | How each lesson was used on this machine |
| `~/.local/state/devkit/logs/config.log` | Settings restored by `dev config repair` (`repaired <target> <key>: <old> -> <new>`, only for a repair that wrote), a repair that waited 120 s for another and changed nothing (`left everything unrepaired: …`), the lock turned on or off, an unlock that left the managed-settings drop-in in place (`unlock left the managed-settings drop-in: …`), and changes refused by ConfigChange |
| `~/.local/state/devkit/canary.jsonl` | Status block results per reply: marker, format score, excerpt of misses (90 days) |
| `~/.local/state/devkit/status/` | The latest status block per project, stored as one line |
| `~/.local/state/devkit/sessions/` | Session records (expire after 7 days) |
| `~/.local/state/devkit/runs/` | `dev progress` runs, one file per session |
| `~/.local/state/devkit/messaging-v2/settled/` | Crew messages settled for a day (closed, answered, or read by their recipient), moved out of the live run, one folder per run. `dev crew read`, `dev crew inbox --all`, and the dashboard still show them; once the run has ended, `dev gc` removes each file older than 30 days |
| `devkit-calls-<uid>-<hash>/` in the temporary folder macOS gives your account (`getconf DARWIN_USER_TEMP_DIR`) | The call pins: one folder per session, one file per open shell call, which holds the process ID of the call's shell. No environment variable moves this folder. A hook removes a pin whose process is gone once it is 10 minutes old |
| `~/.local/state/devkit/timing/` | Turns, slow commands, subagents, and finished runs, one file per month (`dev time`) |
| `~/.local/state/devkit/timing/hooks/` | How long each hook run took, with its session and what its time budget skipped, one file per day, kept 92 days (`dev time`) |
| `~/.local/state/devkit/binds/` | Crew members' bindings that a busy hook dropped, one folder per session, until the session's next hook makes them (at most a day). A file there that does not parse, or a link, is renamed `<name>.unreadable` and kept for you to look at: devkit never reads it again and never removes it |
| `~/.local/state/devkit/trash.jsonl` | Every `dev rm` (and replaced file of `dev mv` and `dev cp`): what went to the Trash, from where, and why |
| `~/.local/state/devkit/cache/ci/` | Recent CI/CD runs and typical durations for `dev ci status` |
| `~/.local/state/devkit/cache/tools/` | The third-party tools devkit runs in projects, one folder per tool and version (`<name>@<version>`), installed at first use from `config/tools.json`; `.locks/` keeps one install at a time ([Pinned tools](#pinned-tools)) |
| `~/.local/state/devkit/backups/` | Copies of every file devkit rewrote |
| `~/.local/state/devkit/cache/` | GitHub user and organizations, sizes; `prs/` holds PR lists |
| `~/.local/state/devkit/cache/git/` | The git answers of `dev ls` and `dev overview` that depend only on refs (branches, last commits, commits to push, merged branches), one file per repository, kept until a ref, a HEAD, or the git configuration changes |

```bash
dev jobs                                                  # every scheduled job: loaded, last run, next run
dev jobs show sync                                        # the recent runs of one job
launchctl print gui/$UID/com.devkit.job.sync | head -30  # what launchd knows about it
tail -50 ~/.local/state/devkit/logs/sync.log
dev sync                                                  # run a sync in the foreground
```

## Exit codes

A `dev` command's exit code tells a refusal from devkit's own bug, so a script or an agent knows whether to change
the command, run it again, or work around a bug.

| Code | Meaning | What to do |
| --- | --- | --- |
| `0` | The command did its work | Nothing |
| `1` | The command ran and found problems, or could not finish a step and says why: `dev stubs` found unfinished work, `dev docs check` found errors, `dev test` had failing tests | Read the output: it names each problem. Fix them, or wait as it says, and run the command again |
| `2` | devkit refused on purpose. stderr says `dev <command>: <the reason>`, and a `fix:` line says what to run instead, such as `cd into an existing folder and run it again` for a command run from a folder that was removed | Do what the reason or the `fix:` line says. No bug report is filed |
| `75` | Busy: another devkit process held the record the command needs, or its disk is read-only or full, and the message names it | Run the command again; for a read-only folder or a full disk, fix that first (see [A record is busy or cannot be written](#a-record-is-busy-or-cannot-be-written)) |
| `70` | devkit's own bug. stderr shows `devkit bug <fingerprint>`, the known detour when there is one, and the `devkit-bug:` marker | Follow the detour, or get the same result another way. The traceback stays in `~/.local/state/devkit/crashes/`, and the safe report is delivered automatically (see [the bug registry](bug-registry.md)) |
| `130` | You stopped the command with `Ctrl-C` | Run it again when you want |
| `141` | The program reading the output closed it first, as `head` does in `dev audit --json \| head` | Nothing: devkit did not fail |

`dev session` also exits `3` when another session holds the claim and `4` when no live session matches the target.

## Installing and updating

### The installer stopped at a step

A step that did not finish shows its number and name, such as `✗ Step 2 of 5 did not finish: Install the developer
tools` (`✗ The installer did not finish.` before the first step), then:

- `Reason:` what did not install or download, and the failing command's own error line, such as Homebrew's or git's.
- `Fix:` run the installer again; finished steps are not repeated. Before devkit is downloaded, run the same command
  you started with; after it, the line below gives the command, `~/Development/fireflysoftwaresolutions/devkit/install.sh`
  with the options you passed.
- `Full output: ~/.local/state/devkit/logs/install.log`: everything git and Homebrew printed. If the step fails the
  same way again, send that file to your devkit contact.

`Ctrl-C` at the installer's welcome stops it with nothing changed (exit code `1`). During a step, it shows
`! Stopped during step 3 of 5, Download devkit. Nothing is broken.` and the command that goes on (exit code `130`).
Once the setup wizard runs, `Ctrl-C` belongs to the wizard.

Two stops name their own fix:

| The message says | Cause | Fix |
| --- | --- | --- |
| `Python is not linked: Homebrew installed Python, but /opt/homebrew/bin/python3 is missing. Run brew link python, then run the installer again.` | Homebrew installed Python but did not link `python3`, for example because another formula owns the link | Run `brew link python`, then the installer again |
| `✗ dev install would refuse this checkout, so the setup stops here.` | The checkout has local changes, or is at a commit that is neither a release nor tested on this Mac. The installer checks this (`dev install --check-pin`) before the GitHub sign-in, so nothing else changed | Do what the `Reason:` line says (see [`dev install` refuses to pin devkit](#dev-install-refuses-to-pin-devkit)), then run the installer again |

### The GitHub sign-in did not finish

`✗ You are not signed in to GitHub.` comes with its reason: you stopped the sign-in, the browser page was not finished
within 10 minutes, or `GitHub said: <the GitHub CLI's error line>`. Press Return to try again, or type `q` and Return
to quit (exit code `2`): devkit cannot go on without GitHub. To continue later, run
`~/Development/fireflysoftwaresolutions/devkit/install.sh`.

The installer asks the GitHub CLI only about github.com's active account (`gh auth status --hostname github.com
--active`), so an expired token for another host, such as GitHub Enterprise, or an older second account no longer
sends it back to the sign-in. devkit 26.12.1 and earlier asked about every host and looped on the sign-in then.

### A setup step failed

The wizard shows the failed step with three lines:

| Line | What it says |
| --- | --- |
| `Reason:` | The error line the command wrote. For a devkit bug, `devkit hit a bug while <what it was doing>: <the error>`, followed by `Bug report saved:` with its file in `~/.local/state/devkit/crashes/` (the full traceback, kept on your Mac). `<command> stopped with exit code <n> and gave no reason.` when it wrote nothing. |
| `This means:` | What you cannot do yet, such as "Docker is not running; projects that use containers wait until it is." |
| `Fix:` | The one command that fixes or repeats the step, such as `dev docker up` or `dev setup --resume` |

The other steps still run; a step that needs the failed one shows `waits for <step>`. The summary repeats each item
with its command, and its **What now?** menu offers to try the failed step again. When the failed step is one devkit
needs (saving your choices, setting up devkit, or installing a chosen agent), the summary opens with
`✗ devkit is not ready yet.` and lists the step under **Needs attention**, and the setup exits with code `1`. To
continue another time, with the answers you gave:

```bash
dev setup --resume
```

The installer, run again, opens the same **Pick up where you left off?** screen. The whole output of the run is in
`~/.local/state/devkit/logs/setup.log`, which keeps every run: each starts under a line such as
`──── dev setup · 2026-11-09 10:42:07 ────`, and the newest is at the end.

### A sign-in to Claude Code or Codex did not finish

The agent's panel comes back as `<Agent> is not signed in yet`, with the reason and **Try again**, the other way to
sign in, and **Skip for now**:

| Reason | What happened, and what to do |
| --- | --- |
| `you stopped the sign-in.` | You pressed `Ctrl-C`. Choose **Try again**, or the other way. |
| `the sign-in page was not finished within 10 minutes.` | The browser page was left open (15 minutes for a code). Try again, or sign in with a code when the browser is not in front of you. |
| `Codex stopped with an error: <its error>` | The agent's own error, such as a port in use. The other way often works. |
| `Codex finished, but it still reports that you are not signed in.` | The command ended without an error, but the agent's own status still says signed out. Try again. |

**Skip for now** leaves devkit set up; the agent works once you sign in. Sign in from the summary's **What now?** menu,
or later in a new terminal with `claude auth login` or `codex login` (`codex login --device-auth` for a code).

### Claude Code's sign-in fails with `EINVAL: invalid argument, kqueue`

Claude Code watches its input with kqueue, which macOS refuses on `/dev/tty`. Installers before 26.11.9 gave the setup
wizard `/dev/tty` when they ran through `curl … | bash`, and the sign-in crashed on it. The installer and the wizard
now hand a sign-in the terminal by its own device (such as `/dev/ttys003`). To sign in now, open a new terminal and run
`claude auth login`.

### The installer stops on an Intel Mac or in a Rosetta terminal

The first step of the installer (**This Mac**) stops before it downloads or changes anything in two cases. The message
says which one it is.

- **"This terminal runs under Rosetta"**: your Mac has Apple silicon, but the terminal runs as an Intel program, so it
  reports an `x86_64` processor and would use the Intel Homebrew in `/usr/local`, or none. A new window of a terminal
  app that still runs stays under Rosetta, so quit the app first. Open a native terminal and run the installer again:
  1. Quit Terminal (Command-Q). In Finder, open **Applications** > **Utilities**, select **Terminal**, choose
     **File** > **Get Info**, and clear **Open using Rosetta**. Other terminal apps, such as iTerm2, have the same
     checkbox in their Get Info window: quit the app the same way before you clear it.
  2. If you started the shell with `arch -x86_64`, type `exit` to leave it.
  3. Open Terminal again, check that `uname -m` prints `arm64`, and run the installer command again.
- **"devkit needs a Mac with Apple silicon for a new install"**: the Mac has an Intel processor and no Homebrew.
  Homebrew's installer no longer runs on Intel Macs, so running devkit's installer again fails the same way. An Intel
  Mac that already has Homebrew (on its `PATH` or in `/usr/local`) can run it, with one warning line. Otherwise,
  install devkit on a Mac with Apple silicon.

### The installer says there is no terminal

When the installer runs from CI, a provisioning script, or another program with no terminal, nothing can answer
questions. It then installs Homebrew with `NONINTERACTIVE=1`, which needs passwordless `sudo`, and gives the setup
wizard `--yes`. It cannot sign you in to GitHub: unless the GitHub CLI is signed in already, it downloads devkit, skips
the sign-in and the wizard, and exits with code `2`. To finish, set `GH_TOKEN` to a GitHub token for that script, or
open a terminal and run:

```bash
gh auth login -h github.com -p https -w -s repo,read:org,workflow,gist
~/Development/fireflysoftwaresolutions/devkit/install.sh
```

Without a terminal, `--yes` is what makes the run yours: `dev setup --yes` and `dev install --yes` run as the
developer's own provisioning when no coding agent starts them (no agent's variables in their environment and no agent
among their parent processes). An agent's run of either needs its main session in automatic mode; otherwise the
command changes nothing, says `Setup unchanged` or `installation unchanged`, and exits with code `2`. `dev install`
exits with code `3` when only an optional part (packages, Docker, the docs tools, the background jobs) failed: devkit
works, and `dev doctor` names what is left.

In a terminal, `curl … | bash` is interactive: the installer reads the answers from the terminal (by its own device,
such as `/dev/ttys003`), not from the pipe, and every other command reads `/dev/null`, never the rest of the script.
Homebrew installs with `HOMEBREW_NO_ASK=1`, so it never stops to ask "Do you want to proceed with the installation?";
its output goes to `~/.local/state/devkit/logs/install.log` (the installer) or `~/.local/state/devkit/logs/setup.log`
(the wizard, which adds each run at the end), and the screen shows a line from it only when a step fails.

### Setup took every default in Ghostty or iTerm2

In Ghostty or iTerm2, devkit 26.12.0 and 26.12.1 took your own terminal for a coding agent. `dev setup` and the
installer then asked nothing and took every default, and each action only you may take, from your own terminal, was
refused as if an agent had asked for it. devkit 26.12.2 fixes this: update with `dev update`, then run `dev setup`
again to make the choices it skipped. Should devkit take your terminal for an agent's again, `dev setup` now says so
and counts down 10 seconds first: press Enter to answer the questions there.

The cause: these terminals start your shell through `/usr/bin/login`, a program owned by root whose arguments macOS
does not show to your account. devkit counts a parent process it cannot read as a possible agent, to be safe. It now
reads that parent as a system program when macOS gives its executable and that executable is in a folder of the
read-only system volume (`/usr/bin/`, `/bin/`, `/System/Library/`, and the like). Any other parent it cannot read
still counts as an agent.

### `brew` is not found in a new terminal

Homebrew lives in `/opt/homebrew` on Apple silicon, and in `/usr/local` on an Intel Mac that already has it. The
installer finds either one. `/usr/local/bin` is on the default `PATH` of macOS, so an Intel Mac needs nothing more. On
Apple silicon, the installer adds `eval "$(/opt/homebrew/bin/brew shellenv)"` to `~/.zprofile` when Homebrew was not on
your `PATH`; if you keep your `PATH` in another file, add that line there, then open a new terminal. In a terminal that
runs under Rosetta, the installer stops instead: see
[The installer stops on an Intel Mac or in a Rosetta terminal](#the-installer-stops-on-an-intel-mac-or-in-a-rosetta-terminal).

### The installer left an existing checkout as it is

The installer moves an existing checkout only when it is at a release tag. It leaves it as it is when it is on a
branch, has local changes, or is at another commit, and says which. One with local changes, or whose commit is
neither a release nor tested on this Mac (a branch's included), then stops the installer before the GitHub sign-in,
because `dev install` would refuse to pin it (see [The installer stopped at a step](#the-installer-stopped-at-a-step)). A branch checkout
is updated with `dev update`, which pulls the branch. To follow releases instead, check out the newest release, for
example:

```bash
git -C ~/Development/fireflysoftwaresolutions/devkit fetch --tags
git -C ~/Development/fireflysoftwaresolutions/devkit checkout v26.11.2   # the newest vYY.MM.PATCH tag
```

When the folder exists but is not a git checkout, the installer stops without touching it: move the folder away, or
install somewhere else with `DEVKIT_HOME`.

### `dev update` refuses to update

It refuses while tracked files in the devkit checkout have local changes (`git -C <checkout> status` lists them), and
when the checkout is at a commit that is neither a release tag nor a branch. Commit or discard the changes, or check out
a release or a branch, then run `dev update` again.

### `dev install` refuses to pin devkit

`dev install` pins a read-only copy of the checkout for the hooks (see
[Getting started › The pinned copy](getting-started.md#the-pinned-copy)), and it says why when it refuses:

| The message says | Cause | Fix |
| --- | --- | --- |
| `… is not verified: it is not the release v…, and no dev ci --run passed for this tree` | The checkout is on a commit that is neither a release on GitHub nor tested on this Mac | On a release checkout, `dev update`. On a branch, run `bin/dev ci --run` in the checkout, then `dev install`. To pin it anyway, `dev install --unverified --why "<reason>"`; the reason is audited |
| `… has uncommitted changes to N tracked file(s)` | The copy is made from git, so it would not match what is on disk | Commit the changes (then `bin/dev ci --run`) or discard them. `dev install --version <installed version>` re-applies the installed copy meanwhile |
| `… does not compile, and the hooks would fail open on it` | A Python file in the commit has a syntax error | Fix it, commit, and run `dev install` again |
| `devkit is not pinned yet: run dev install (every step) first` | `--only` re-applies steps from the installed copy, and there is none yet | Run `dev install` without `--only` once |
| `--version and --unverified choose the copy every step runs, so they go without --only` | `--version` or `--unverified` was combined with `--only` | Run them without `--only` |

Every refusal is also written to the audit trail (`dev audit --action install`).

### `dev doctor` requires a component you did not choose

Run `dev config show` and check `agents`, `stacks`, `frameworks`, `hosts`, `clouds`, and `skills.groups`. These choices govern
installation and diagnostics. The presence of an app, CLI, or old config folder does not make its integration
required. Change your choices with `dev setup` in your own terminal, then review and apply the plan.

| What the check names | What it means |
| --- | --- |
| An unselected agent, its plugins, MCP servers, or Desktop extension | Its ordinary health checks should be skipped. Check the saved agent flags and the installed devkit version; follow [Updating](getting-started.md#updating) if a newer release fixes the check |
| Remaining devkit files for an agent you turned off | Cleanup is still pending. Run the terminal command the check prints; your own agent settings are preserved |
| A selected tool or optional skill group | Its requirements still apply. Turning off automatic package installation or using one-run `--skip-packages` does not remove them |
| A selected npm CLI such as `ng`, `pyright`, or `typescript-language-server` | Run `dev install --only tools` in your terminal with `packages.auto` enabled; the repair checks npm tools even when Homebrew is complete |
| Kubernetes or Helm | They belong to the `kubernetes` entry in `clouds`; neither is required when that entry is absent |
| A framework you did not select | An absent `frameworks` key keeps legacy defaults. Customize Frameworks in setup to select specific frameworks or none; global tools already installed are not removed |
| A runtime absent from `stacks` | Angular, React, Next.js, and NestJS require Node; Spring requires Java; Laravel and Symfony require PHP |
| Invalid framework configuration | Use an array of supported IDs. `[]` is valid; `null`, unknown IDs and non-array values are rejected before installation or update changes |
| Docker, GitHub, or another base tool | These are part of every installation. Docker's autostart choice controls the VM, not its required packages |
| A skill requested by a work rule | The task can need a framework or optional skill group outside the installation choices. Select and install that capability before continuing |

Restart existing agent sessions after an update so they load the new hooks. A passing installation check does not
prove a live session loaded them; see [Where to use devkit](surfaces.md).

### `dev doctor` says the pinned copy changed or is not used

| Check that fails | Cause | Fix |
| --- | --- | --- |
| `pinned copy matches its manifest` | A file in the read-only copy changed after it was pinned, or was added or removed | `dev install` rebuilds the copy from git |
| `hooks run the pinned copy` | A hook, the status line, or `~/.local/bin/dev` runs another copy or the checkout | `dev install --only cli,claude,codex` |
| `dev` on PATH | `~/.local/bin/dev` is missing or broken, or another `dev` comes earlier on your PATH, so `dev` in a terminal runs something other than what the hooks run | `dev install --only cli`, then open a new terminal |
| `pinned copy is the installed version` | `install.json` and the copy disagree on the version or commit | `dev install` |
| `hooks run a pinned copy` | devkit was never pinned on this Mac, or the copy was deleted | `dev install` |
| `the last install finished` | The last `dev install` stopped before its last step, so some settings can still be the version before's | `dev install` |
| `the checkout's release is installed` | The installer or `dev update` moved the checkout to a newer release, and the `dev install` that pins it did not run (you quit the setup, or it failed), so the agents still run the version before | `~/Development/fireflysoftwaresolutions/devkit/bin/dev install` |

When the installer moved the checkout to a newer release and the setup then stopped or failed, the installer's last
words, and the setup's quit and failure messages, say so too: `devkit 26.12.2 is downloaded, but your agents still
run devkit 26.12.1.`, with the `bin/dev install` that finishes the update.

### A session says it runs an older devkit

```text
devkit 26.11.5 runs in this session, but devkit 26.11.6 is installed, so this session's devkit changes no devkit-managed setting (the installed release keeps them). Restart the session to load devkit 26.11.6's hooks.
```

A session keeps the hooks of the release it started with. After `dev install` or `dev update` pinned a newer one,
the older session leaves the agents' settings and hooks, `CLAUDE.md`, `AGENTS.md`, and the global git config as the
new release wrote them, and records each skipped change as `config.repair-skipped`. Restart the session. A `dev`
command run from an older copy says the same and names the installed `dev` to run instead.

Copies from 26.11.5 and earlier have no such check, so `dev install` retires them: it turns the `bin/dev` of every
other pinned copy into a link to the installed release's `bin/dev`, and keeps the copy's own `bin/dev` beside it
(`bin/.dev.retired`). A session that started before the install then runs the installed release from its next hook,
and its repair writes nothing older back. `dev config repair` retires a copy that an install missed. Each
retirement is in the audit trail (`dev audit --action install.retire`). Run `dev` from the PATH, never from another
release folder.

`dev doctor` shows two rows for this in its Pinned install group:

| Check that fails | Cause | Fix |
| --- | --- | --- |
| `agents run the pinned release` | A hook, the status line, `~/.claude/CLAUDE.md`, or `~/.codex/AGENTS.md` belongs to an older copy, which the row names with its version | `dev config repair`, then restart the sessions that started before `dev install` |
| `older copies retired` | Another pinned copy's `bin/dev` still runs its own code, so a session that started before the install can write its hooks and instructions back | `dev config repair`: the installed release retires it |

When `dev doctor` reports `out of date: an older devkit wrote it` for `~/.claude/CLAUDE.md` or `~/.codex/AGENTS.md`,
the file holds the rules of an older release, for example one that a session on 26.11.5 or earlier rewrote after the
update. Run the command it prints, `dev install --only instructions`.

### Go back to an earlier devkit

devkit keeps the newest three pinned copies, and any copy still in use. To switch the hooks back to an earlier one:

```bash
ls ~/.local/share/devkit/releases     # the copies kept: <version>-<commit>
dev install --version 26.11.2         # or the full name, 26.11.2-<commit>
```

It checks the copy against its checksums before it uses it. A copy that a newer install retired gets its own
`bin/dev` back first, and only when that file matches the copy's manifest. The checkout stays where it is;
`dev update` later moves it to the newest release again. Use the supported install command from your terminal or
an authenticated main session under the effective mode. Crew members cannot install, and direct writes to release
copies remain refused. Restart running sessions to load the selected version.

## Sessions and agents

### Claude Code or Codex does not show the devkit context

Restart the session: instructions and hooks are read at session start. A session that missed SessionStart gets the
context at its first prompt, and `hooks.log` records it. If neither happens, check that `~/.claude/settings.json`
contains devkit's hooks (`dev doctor`, Claude section), that Codex trusts them (next problem), and look for errors in
`hooks.log`. `dev doctor` also reports project settings that switch devkit off.

### Codex hooks are not running

`dev doctor` shows `devkit hooks trusted` failing. Codex skips user hooks until they are trusted, and trust is tied to
the hook's definition.

```bash
dev install --only codex      # trusts the devkit hooks again through the Codex API
```

Or review them in Codex with `/hooks` (CLI) or Settings → Hooks (app). Restart open Codex sessions.

### A devkit skill or a crew agent is missing

Both agents install a snapshot of the devkit plugin. `dev doctor` reports "devkit plugin copy is current" for each;
when it fails, run `dev install --only claude` or `dev install --only codex`, which reinstalls the plugin from the
installed [pinned copy](getting-started.md#the-pinned-copy), then restart the agent. `--only` never reads the
checkout: when the checkout has a newer plugin, run `dev install`, which pins the checkout's commit first (a release,
or a commit whose `bin/dev ci --run` passed) and reinstalls the plugin from that copy. Codex reads the crew's roles from `~/.codex/agents/`, which
`dev install --only codex` writes. `dev crew sync --check` reports Claude agents that are out of date with
`config/crew.json`.

### The status block is missing or scored as malformed

`dev canary` lists replies that did not start with the `[Firefly> DevKit]` marker; `dev` and `dev overview` show the
format score.

- Many misses from one agent: check that its instruction file exists and is generated (`~/.claude/CLAUDE.md` or
  `~/.codex/AGENTS.md`), then run `dev install --only instructions` and restart its sessions.
- A low format score: the agent writes an older one-line form, or leaves out a bullet. Sessions that loaded
  instructions from before 26.11.0 do this until they restart.
- A repository with a long AGENTS.md can crowd out the global instructions in Codex; keep repository files
  focused.

Only sessions that started after devkit was installed are tracked.

A miss never sends the turn back, because you have already read the reply. devkit records it, and your next prompt
carries a short reminder for the agent: what went wrong and the form to use, to follow when that turn is development
work. A background notification or a message you type while the agent works gets no reminder, and the reminder comes
again until a development turn ends after it. The same holds for a crew member named without the role, a missing or
wrong Progress line, a reply in another language than yours, and a **You** bullet that asks you to approve or decide
while the work is in auto mode and no decision waits for you: the reminder tells the agent to take the recommended
option, record it with `dev crew ask --decision`, and keep in **You** only an action on your machine or account or a
decision that approves a step. `dev canary` lists them per rule and day on its
`reminded, not sent back` line; a miss in a turn that went back for other work joins that send-back instead and shows
on the `added to a send-back` line. If the agent rewrites or repeats its earlier reply after a reminder, the session
runs instructions from an older release: restart it.

### The agent keeps being sent back at the end of a turn

The Stop hook asks for one more pass, never in a loop, when the turn needs more work. The agent does that work, then
ends with a short final message that says only what is new since its last reply: it never repeats that reply. The
status block, names without roles, the Progress line, the reply language, and the **You** bullet never send a turn
back (see
[The status block is missing or scored as malformed](#the-status-block-is-missing-or-scored-as-malformed)); when the
turn goes back for another reason, their reminder joins that message.

| Reason in the message | Fix |
| --- | --- |
| A plan changed without a recorded reason | `dev plan revise <file> --why "…"` for each plan it names |
| Files changed without a required skill | The agent loads the skill and reviews the change. `skills.enforce: false` turns this off |
| Commits without a handoff update | The agent updates the note with the `handoff` skill. `handoff.enforce: false` turns this off |
| Work sent to `origin` with nothing that wakes the agent when its CI run ends | The agent arms `dev watch --wait`, or `dev ci watch --wait` on that commit: in a Monitor or a background command on Claude Code, in the foreground on Codex. The message names each run and the exact command; see [CI/CD pipelines › The end-of-turn check](ci-cd.md#the-end-of-turn-check) |
| Crew members still work, a launch is pending, or a step waits for a slot, and nothing wakes the agent | The agent arms `dev watch --wait`: with Bash `run_in_background` on Claude Code, or `--timeout 10` in the foreground on Codex, where it may instead end the turn saying when it checks again; see [Progress and communication › Waiting and waking](progress-and-communication.md#waiting-and-waking) |
| Unfinished work without a task | Build it for real, or record the task and name it on the line; see [A commit gets a warning for unfinished work](#a-commit-gets-a-warning-for-unfinished-work) |
| New or changed tests that cannot fail | Fix each test that `dev test audit` names, or delete it; a meaningless assertion is not a fix |

A crew member's report gets the same check at SubagentStop: without its own status block
(`**[Firefly> DevKit · Tank]**`), the member is sent back once.

### A crew member gets advice that a file is outside its scope

A member assigned a scope (`dev progress assign <step> --to <member> --scope "<globs>"`) edits only those files, so
parallel members never write the same file. An edit outside it runs, and the pre-tool hook adds advice that names the
file and the scope:

```text
<file> is outside <member>'s scope (<globs>): another crew member may own it. Ask the tech lead to widen it:
dev crew ask "may I change <file>? why: …"
```

The member stops editing that file and asks, and the tech lead widens the scope or gives the file to its owner; when
the edit was a mistake, the member reverts it. Review-only and read-only members (the Code reviewer, the Red team
tester, the Performance analyst, the Compliance reviewer, the Business analyst, the Product owner, and the Lookup
scout) never edit: they report the change with `file:line` and the fix. The main session gets the same advice when it
edits a file that a working member owns; it asks the member (`dev crew ask --to "<member>" "…"`) or waits. A member's
own scratch files outside the repository get no advice.

### `dev progress step` is refused

A step closes only with its evidence, and only the step that evidence is about. The message says which rule applies:

| Message | Fix |
| --- | --- |
| `"…" does not describe step "<name>"` | Name the right step with `--step "<name>"` (the message suggests one when it can), or add the work first with `dev progress add "<name>=<estimate>"` |
| `step "<name>" waits for <steps>, not done yet` | Close those steps first; use `--force` only when the order really changed |
| `step "<name>" belongs to <member>, still working on it` | It closes when the member finishes; use `--force` only when it is really done |
| `step "<name>" is already done` | `dev progress reopen "<name>" --why "…"` |
| `only the tech lead …` | A crew member asked to `assign`, `begin`, `reopen`, `skip`, or `confirm`: ask the tech lead with `dev crew ask` |
| `your lane runs several steps (…): say which with --step` | A crew member's record without `--step` while its lane runs two or more steps: name the step with `--step "<name>"` |
| `⚠ … recorded in your lane; it closes no step` | Not a refusal: the member's lane runs no step, so the evidence closed nothing. Ask the tech lead to assign the step (`dev crew ask`) |

Every change, including a forced one, is in `dev progress history`.

### `dev progress done` is refused

A run ends only when it matches what happened (see [Work states › Runs](work-states.md#runs)):

| Message | Fix |
| --- | --- |
| `crew members still work on steps of this run: …` | Wait for each member's report, or skip a step on purpose: `dev progress skip "<step>" --why "…"`. Neither `--force` nor `--why` passes this |
| `not finished: "<step>" (pending), …` | Close each step with its evidence, or skip it with a reason |
| An approval is owed, or `To recheck: "<step>" used "<step>", reopened since` | Get the approval, or reopen and redo the flagged step, or confirm that its work still holds: `dev progress confirm "<step>" --why "…"`. `dev progress done "<outcome>" --why "…"` ends the run anyway and records the reason |
| `decisions still waiting for the developer: D<n> (…)` | Ask them, or withdraw one that no longer applies: `dev crew withdraw <id> --why "…"`. A moot decision never blocks the end, and every decision still pending closes with the run |

### A `dev` command says devkit could not verify its caller

devkit names who runs a command that changes state by the call token the pre-tool hook puts in front of the call
(see [The crew › Who is calling](crew.md#who-is-calling)). When the token cannot name the caller, devkit refuses the
change instead of taking it as the tech lead's, and records why:

| Message | Fix |
| --- | --- |
| `devkit could not verify this call's identity (it carries no call token): run it again as a command of its own` | The command ran without the token, such as inside a program that gives its processes an environment of its own. Run it again, alone, in the foreground |
| `this call's identity has ended (its call closed, or ran past its time limit); a background command's identity ends when it starts: run it in the foreground` | Run the command in the foreground, not with `&`, `nohup`, or as a background call |
| `this call's token belongs to another session or agent, so it names nobody here: run it again in your own call` | A nested agent (`codex exec`, `claude -p`) or another session inherited the token. Run the command in that agent's own call |
| `this call's token is in use by another shell, so it names nobody: run it again in your own call` | Another shell than the one the agent ran the call in used the token. Run the command in your own call |
| `devkit could not verify which Codex thread runs this: run it as one plain dev command (no pipeline, script or other command around it)` | Codex asks before it runs commands, so the compound command carried no token. Run the `dev` command alone |
| `this call's token and its lane variable or thread name different callers` | The command sets `DEVKIT_FROM_AGENT` or `CODEX_THREAD_ID` to another caller. Run it without setting them |
| `devkit could not tell which agent process runs this call, so its token names nobody for a state change: run it again as a command of its own` | devkit found no agent process among the call's parent processes. Run the command again, alone. If every state change is refused this way in Claude Desktop's Code tab (`dev progress start`, `dev progress step`, `dev crew ask --decision`), the session runs a devkit older than 26.12.0, which could not read the app's path to Claude Code: update with `dev update`, then start a new session |

Reads and waits, such as `dev crew read` and `dev watch --wait`, are not refused. `dev audit --action caller` lists
the records ([The audit trail › Caller identity records](audit.md#caller-identity-records)). Outside Claude Code's
bypass mode, or with a Codex approval policy other than `never`, a call of one plain `dev` command in sh, bash, or zsh
goes out as written and its own shell names its caller ([The crew › Who is calling](crew.md#who-is-calling)): do not add an allow rule for
`export` to get a token on every call, since it would allow any command that starts with an export.

### Progress and gates stop after an agent update

When Claude Code, Claude Desktop, or Codex updates itself while a session runs, that session can stop working with
devkit: the tech lead's `dev progress` and `dev crew decide` commands are refused, crew messages stop arriving,
and the end-of-turn checks and crew gates no longer run. The update deleted the program file of the agent that
still runs the session, and macOS keeps no executable path for a process whose file is gone. devkit then cannot
confirm that the session's hooks run below an agent, so rather than guess, it lets each of them act as no session.
The agent's own tool calls still run.

| What you see | Fix |
| --- | --- |
| `hooks.log` lines such as `<event> <agent>: acts as no session: no agent process runs above it: a host starts its hooks below its agent`, each with a `caller.hook-refused` record in the audit trail | Restart the session. A new session runs the updated program, and its hooks work again |

To check for these lines:

```bash
grep "acts as no session" ~/.local/state/devkit/logs/hooks.log | tail -5
dev audit --action caller.hook-refused
```

A line with another reason, such as `it runs inside a tool call`, means a tool call ran a devkit hook itself, which
an agent never does: see [The audit trail › Caller identity records](audit.md#caller-identity-records).

### A hook skipped work or ran out of time

Each hook run has a time budget a little under the limit its agent gives it (see
[Agent setup › The hook time budget](agent-setup.md#the-hook-time-budget)). `hooks.log` says when the budget changed
what a hook did:

| Line in `hooks.log` | What it means |
| --- | --- |
| `<event> <agent>: time budget: half of 8.0 s spent, so it skipped continuity, messages (the next hook does them); ended after 6.1 s` | The hook spent half its budget on the work that must run, so it left bookkeeping (here, the continuity checkpoint and message delivery) to the next hook. Nothing is lost |
| `<event> <agent>: the binding of <agent id> waited for the session's record and dropped (…); the session's next hook binds it` | A crew member's link to its lane and step found the session record busy for the whole wait. The audit trail records `crew.bind-dropped`, and a file in `~/.local/state/devkit/binds/` keeps it for the next hook |
| `bind retry <agent>: <agent id>, dropped at <event>, is bound now` | The session's next hook made the binding that was dropped |

A dropped binding that no hook makes within a day is let go. To see which hooks come close to their limit, run
`dev time`: its Hooks section shows each event's median, P95 (the time 95 percent of runs stay under), and longest run beside the limit. A run the
agent still stopped at its limit is recorded as a `hook` failure for the [bug registry](bug-registry.md), with its
session, and `dev bug ls` shows whether the registry already knows it.

### A record is busy or cannot be written

A busy lock, a read-only folder, and a full disk are not devkit bugs: devkit files no bug report for them, and a hook
goes on without the record (it fails open). The audit trail records each one, as `state.busy` (another devkit process
held the record for the whole wait) or `state.unwritable` (the disk is read-only or full, or the folder is not yours
to write).

| What you see | What it means | What to do |
| --- | --- | --- |
| `hooks.log`: `<component>: <record> is busy: another devkit process held it for <n> s; try again` | A hook waited for a session record that another devkit process held. A crew launch, a member's start, and the files a read-only member wrote are kept and applied at the session's next hook (`crew.launch-deferred`, `crew.scope-write-deferred` in the audit trail) | Nothing |
| `hooks.log`: `<component>: <record> cannot be locked: <reason> in <folder>; free space on that disk or make the folder writable, then try again` | The hook could not open the record's lock file there | Free space on that disk, or make the folder writable |
| `dev <command>: <record> is busy: …` or `dev <command>: <record> cannot be locked: …`, exit code `75` | The command could not take the record it needs, and changed nothing | When it is busy, run the command again. When the disk is full or the folder is read-only, fix that first |
| `dev <command>: devkit cannot open its lock file ~/.local/state/devkit/locks/<name>.lock: <reason>`, exit code `2` | The state folder is read-only, the disk is full, or the lock file belongs to another user, often after a `sudo dev …` run | Do what its `fix:` line says. After a `sudo dev` run: `sudo chown -R "$USER" ~/.local/state/devkit` |
| `dev sync`: `handoff repository: 2 file(s) could not be written (TASKS.md and 1 more: Read-only file system), so they keep their last version.` | The sync wrote every other file, then committed and pushed what it had | Make `~/Development/.handoff` and `~/.local/state/devkit` writable and free space on their disk; the next `dev sync` writes them |
| `devkit bug: … No report or traceback could be stored on this Mac` | devkit hit a bug, and the state folder could not store its report either. The line names the error and the file | Make `~/.local/state/devkit` writable and free space on its disk, then run the command again |

To find them:

```bash
grep -E "is busy|cannot be locked" ~/.local/state/devkit/logs/hooks.log | tail -5
dev audit --action state
```

### Codex profile models are not available

`dev install` writes, for `review_model` and each profile, the first model of `model_fallbacks` your account lists
when it lacks devkit's preferred one, and says so (see
[Models and tokens › Codex profiles](models-and-tokens.md#codex-profiles)). `dev doctor` then reports:

| Row | Says | Fix |
| --- | --- | --- |
| `review model available` or `profile models available` | Neither the preferred model nor any of its fallbacks is on this account | List the models with `codex debug models`; set `codex.profiles` in `~/.config/devkit/config.json` (see [Models and tokens](models-and-tokens.md#configuration-keys)), and run `dev install --only codex`. For `review_model`, tell the devkit team which model `/review` should use |
| The same rows, as a warning | `not checked: the account's model list could not be read` | Run `codex debug models`, then `dev doctor` |
| `model you chose`, as a warning | Your own `model` is not on this account | Pick one with `/model` in Codex |

### `dev doctor` cannot read Codex's plugins

The Codex `plugins` row reads `codex plugin list --json`. It warns, instead of failing, when the list could not be
read (could not read `codex plugin list`: the reason) or Codex answered without OpenAI's remote catalog
(`not checked: remote catalog unreachable`). A cold read of the catalog can take about two minutes, so the first
doctor run of the day waits once, for up to 180 s. Run `codex plugin list --json` to see the reason, then `dev doctor`
again; offline, run it again once you are online. A plugin `withdrawn from OpenAI's catalog` is not missing: remove
it from your set with the `dev ext remove` command the row prints. See
[Skills and plugins › Codex plugins](skills-and-plugins.md#codex-plugins).

### No desktop notifications

Check `progress.notify` and `DEVKIT_NO_NOTIFY` for routine progress alerts. Install the native helper with
`dev install --only cli`, then allow **System Settings → Notifications → DevKit**. The first alert
requests permission; denied permission, a missing app, or timeout leaves durable messages pending. Recover the
body through `dev crew read REF` or main-session `dev session read S-ID`, then acknowledge it explicitly after
all pages. A successful helper check is not proof that macOS displayed an alert or kept permission. See
[Notifications](progress-and-communication.md#notifications).

## Tasks and the handoff repository

### A task is claimed by someone who stopped working

The session context and `dev team` show who holds it and until when. Ask them first. A lock is renewed only while
one of the holder's sessions is on the item's branch. A lock that is not renewed expires after `work.lock_hours` (8),
and the hourly sync on any machine releases it and sends the item back to todo; after that anyone can claim it. A
lock that has not expired cannot be released by someone else.

When your own item went back to todo while you were still working on it, your session was on another branch. Run
`dev task start <id>` on the item's branch: it takes the lock again and links the branch, so the lock is renewed from
then on.

### `dev doctor` reports the work state as stale

The `work state` check looks at the project you are in, and the dashboard's Health view shows the same rows for each
project with open work. Each row names what is stale and the command that fixes it ([Work states](work-states.md)
explains why each record drifts):

| Row | Why | Fix |
| --- | --- | --- |
| _doing without a lock_ | The item is in progress, but no live session holds its lock | `dev task -p <project> reconcile --apply` sends it back to todo |
| _open, but its branch is merged_ | The item's branch was merged into the default branch, as origin had it at the last fetch | The same command marks it done, with the merge commit as evidence |
| _Same title_ | Two items share a title | Review them, then `dev task -p <project> cancel <id> --why "duplicate of <id>"` |
| _Run … no step change for N h_ | An open run has not moved for longer than `work.lock_hours` (8) | In that run's session, `dev progress done "<outcome>"` when it is over, or `dev progress step` when a step finished |
| _Run … began before vX_ | An open run started before the project's latest release tag | The same: end it, or record where it stands |

Neither `dev doctor` nor the dashboard changes anything: run the fix yourself. `dev task reconcile` without `--apply`
shows the items first.

A **handoff note** row of its own warns when the project's handoff note is longer than the handoff skill allows
(about 150 lines), with its length. Rewrite Current state as it stands now and move history and long material into
the project's `plans/` folder (the `handoff` skill, `/devkit:handoff`); the next session reads less and finds the
current state first.

### `dev task start` says the task was claimed on another machine first

Two machines claimed the same item within seconds; the first push won. Pick another task, or talk to the holder.

### A change is refused with "give the reason with --why"

`edit`, `move`, and `cancel` change the scope or the plan, so devkit records why. Add `--why "…"`.

### devkit refused to write a task or plan file

The message starts with `refused to write <file>: it would drop N line(s) of the record that this change does not
edit` and quotes the first of those lines. devkit checks each write of a work item or a plan against the file on
disk, and stops when the new text would lose lines that the command does not change. Nothing was written.

1. If the file changed after the command read it (you edited it, or a sync pulled a teammate's change), run the
   command again. It reads the current file.
2. If the quoted line is the task's `#` heading, the heading was edited by hand. devkit writes the heading from the
   `title` field, so set the title to that heading, then run your command again:

   ```bash
   dev task edit <id> --title "<that heading>" --why "the heading was edited by hand"
   ```

3. If it still refuses, devkit misread the file. Leave the file as it is, and report the bug, as the message's
   `fix:` line says:

   ```bash
   dev bug report --title "a write of a work item or plan would drop lines it does not edit"
   ```

The sync's lock jobs, which renew your locks and release expired ones, skip an item they can't write for the same
reason and leave it as it is. They say so in `~/.local/state/devkit/logs/sync.log` (`dev jobs logs sync` for the
hourly run), in a line that starts with `lock renewal: left <file> as it is` or `expired-lock release: left <file> as
it is`, and in the audit log: `dev audit --action handoff.record-skipped` lists each one. Fix the file with the steps
in the preceding list, and the next sync renews or releases its lock.

### The handoff repository does not push

`dev` and `dev status` show "the handoff repository could not be pushed since …" under Needs attention or Needs
you, a `dev sync` you run ends with a warning line and exits with `1`, and `dev audit --action
handoff.push` lists the failed attempts. devkit already rebased on the remote and tried once more, so the cause is
one of these:

```bash
cd ~/Development/.handoff && git status && git log --oneline -3 && git push
gh auth status
```

Check that `handoff_repo` in `~/.config/devkit/config.json` matches the `origin` remote, and that `gh auth setup-git`
has run (`dev install --only git`). A conflict no longer stops the push: devkit keeps the remote's version and saves
this Mac's aside with the command that brings it back (see
[Teams and machines › The handoff repository stopped syncing](teams.md#the-handoff-repository-stopped-syncing)). If
`git status` shows a conflict that a rebase or merge run by hand left, finish it or end it, then run `dev sync`. If `.gitattributes` lacks the
devkit merge rules, run `dev install --only handoff`. The warning disappears with the next push that succeeds.

When the message is `the handoff repository's changes could not be committed since …`, git could not write
its index (a full disk, or another git's `.git/index.lock`). The changes stay on this Mac, and `dev audit --action
handoff.commit` lists each attempt. devkit removes an index lock that a stopped git left once nothing uses it (see
[Teams and machines › The handoff repository stopped syncing](teams.md#the-handoff-repository-stopped-syncing)); free
space on the disk when it is full, then run `dev sync`. When some files of the repository cannot be written, the
sync names them, still pushes the rest, and the next sync writes them (see
[A record is busy or cannot be written](#a-record-is-busy-or-cannot-be-written)).

### A scheduled job fails or does not run

`dev doctor` reports `job <name>` as failing, or you got a notification. Look at the job, then run it in the
foreground:

```bash
dev jobs show gc        # schedule, loaded or not, recent runs with their last line
dev jobs logs gc        # the end of its log
dev jobs run gc         # run it now, with the output in the log
```

`not loaded` means launchd does not have the job: run `dev jobs install`. Exit code `124` means the job ran out of
time; give it more with `"jobs": {"gc": {"timeout": 60}}` and `dev jobs install`. A run recorded as skipped found the
previous run still going; it has no exit code, so it leaves an earlier failure in place: the job stays failed until a
run succeeds. A job that should not run on this Mac can be turned off with `dev jobs disable <name>`.

## Configuration

### `dev config validate` reports an invalid configuration

The saved configuration does not pass the schema, often because it holds a key devkit does not read: one an older
version allowed, or one written by hand. A retired key such as `safeguards` is not one of them: it is ignored, and
the next configuration change removes it. Find the other keys and remove them:

```bash
dev config validate   # lists each problem, such as "unknown key legacy_root: devkit does not read it"
dev config edit       # remove the key, save, and close the editor
```

`dev install`, `dev update`, and `dev doctor` name unknown keys too and go on with their other steps. A wrong value of a known key,
such as `work.mode: banana`, is fixed the same way. See [Configuration](configuration.md).

### `dev doctor` reports a git host or cloud as not signed in

The Hosts and Clouds checks cover the hosts and clouds you chose in `dev setup` (`hosts` and `clouds` in the
configuration). They are local checks, and each failure prints the sign-in command: `glab auth login`, `az login`,
`aws configure sso`, `gcloud auth login`, `doctl auth init`, or the token to export for Bitbucket
(`BITBUCKET_TOKEN`) and Azure DevOps (`AZURE_DEVOPS_EXT_PAT`). A missing CLI is installed by
`dev install --only tools`.

### Extensions accepted by an agent stay at every session start

An agent that installs or updates an extension accepts the change outside a terminal, and its own `dev ext ack`
leaves that acceptance listed: the command exits with `1`, says which acceptances stay, and records the attempt in
the audit trail. Only you acknowledge what an agent accepted:

```bash
dev audit --action ext.accept   # which process accepted each change, from which terminal
dev ext ack                     # in a terminal window, not through an agent
```

If you did not expect an entry, do not acknowledge it: remove what it accepted first. See
[Skills and plugins](skills-and-plugins.md).

## Files

### `dev rm` refused to delete something

The refusal names the reason and the flag that overrides it, for example `tracked by git … → retry with --tracked`,
and nothing in the batch was deleted. Check that you really mean it, then retry with that flag. When the line says
`no override; ask the user`, there is no flag: the path is a repository, a worktree, a workspace root, or a system
folder, and the message says what to use instead (`dev wt rm`, `dev adopt`, or asking the developer). See
[Commands › dev rm](commands.md#dev-rm-paths-flags--dev-rm---undo-n--dev-rm---list).

### Something was deleted by mistake

```bash
dev rm --list        # recent deletions, newest first
dev rm --undo        # restore the last run; --undo 3 restores the last three
```

A restored file that was tracked by git is unstaged again. A path that exists again is not overwritten; the message
names the copy in the Trash. Files you emptied from the Trash cannot be restored.

## Pinned tools

devkit runs third-party tools in projects (the Angular CLI, Redocly, pnpm, oasdiff, squawk, osv-scanner) only at the
versions `config/tools.json` pins, installed into `~/.local/state/devkit/cache/tools/` at first use. When a tool
cannot run as pinned, the command that needed it exits 2 with the reason and the fix; it never reports a pass.
[Developing devkit › Pinned tools](development.md#pinned-tools) explains the rules.

### A command says npm is not on PATH

npm tools install with the npm of your `PATH`. Install the Node.js version the message names, which ships an npm
recent enough for the install settings devkit uses, then run the command again:

```bash
brew install node@24        # or: nvm install 24.24.0
node --version && npm --version
```

### A tool's SHA-256 differs from its pin

devkit deleted the file, so nothing that differs from the pin can run. Run the command again: devkit downloads the
file afresh and checks it. If it differs a second time, the file published at that URL changed after devkit pinned
it. Do not use it, and report it to the devkit maintainers with the message.

### devkit refuses a tool's archive

The pinned archive holds an absolute path, a `..` part, a link, or a special file, so devkit refused all of it and
deleted it, and wrote nothing outside the tool's cache folder. Do not extract the archive by hand; report it to the
devkit maintainers with the message.

### `npm ci` could not install a tool, or did not finish

The message ends with npm's own error. Check the network connection and the registry npm uses
(`npm config get registry`), then run the command again. A failed or stopped install leaves nothing in the cache, so
the next run starts clean. Install scripts stay off, and the cutoff in `npm_config_before` stays, whatever your npm
configuration says.

### The pinned pnpm reports another version

pnpm's program runs the platform build it finds, so devkit asks it for its version after each install and keeps the
install only when the answer is the pinned version. When it is not, devkit removes the install and runs no step with
it. Run the command again; if pnpm reports the other version a second time, report it to the devkit maintainers with
the message.

### A tool has no pinned build for this machine

The message lists the platforms the pin covers. Run the tool on one of them, or let CI run it.

### Start a tool's install over

devkit installs a tool again by itself when its lockfile changes, and deletes a binary that changed. To start one
over anyway, move its folder to the Trash; the next command that needs the tool installs it again:

```bash
dev rm -r --outside ~/.local/state/devkit/cache/tools/@angular-cli@22.3.2
```

## Delivery

### `dev release` refuses the tag by the delivery policy

The project's recorded policy says how its tags look, and the message gives the version to use (`dev calver --next`
for CalVer). Release with that, or change the policy with `dev delivery apply --set versioning=… --why "…"`.

### `dev ci status` cannot read the pipelines

It prints the reason instead of the runs:

| Host | Fix |
| --- | --- |
| GitHub Actions | `gh auth status`; `dev install --only git` signs `gh` in to git |
| GitLab CI | Install `glab` and run `glab auth login`, or export `GITLAB_TOKEN` |
| Bitbucket Pipelines | Export `BITBUCKET_TOKEN` (an access token with `pipeline:read`), or `BITBUCKET_USERNAME` and `BITBUCKET_APP_PASSWORD` |
| Azure Pipelines | Export `AZURE_DEVOPS_EXT_PAT` (a token with the Build read scope) |

The message `no CI provider for this remote` means the `origin` remote is on a host that `dev ci status` does not read. The
GitLab, Bitbucket, and Azure readers are tested against recorded API responses; report a host that answers
differently.

### `dev ci watch` reports no run or a timeout

| Result | What it means | Fix |
| --- | --- | --- |
| `none` (exit `4`): no run verified this commit | No run appeared within 5 minutes (the branch has no CI for this event, or the host was unreachable, which the message adds), or every run was `skipped`, `neutral`, or `stale` | Check the triggers with `dev ci` or `dev ci audit`, and the sign-in with `dev ci status` |
| `timeout` (exit `3`): still running after the watch limit | The run takes longer than the watch's limit: the longest chain of jobs that need each other, at their `timeout-minutes` (GitHub's 360 when a job has none, a local reusable workflow counted by its own chain), plus 30 minutes for the queue; at least 90, at most 360. It holds for devkit's background watch, `dev ci watch` and `dev ci watch --wait`, unless `--timeout` gives minutes of its own | Follow it with `dev ci status --watch`; if it hangs, `dev ci audit` reports jobs without a timeout |
| `timeout` that names a job waiting for a runner | No runner has taken the job for 30 minutes: a `runs-on` label no runner has, a self-hosted runner offline, or every slot of the account busy. A job waiting for its concurrency group is not counted | Compare its `runs-on` labels with the repository's runners (`dev ci audit`), start the runner, or cancel the run with `gh run cancel <id>` |

A job that never started has no log. `dev run view --failed`, `dev pr checks`, and the watch name it with its check
run's annotation and its class: `not_started`, with the subclass `budget` for an account limit that no push fixes,
or `workflow_invalid` for a run GitHub could not start. Each class's next action is in
[CI/CD pipelines › Watch every run](ci-cd.md#watch-every-run).

The automatic watcher runs only for main sessions, once per repository, branch, and commit, and not for temporary
folders. It watches only what reached `origin`: a branch that was never pushed gets no watch. Its log is
`~/.local/state/devkit/logs/ci-watch.log`; `DEVKIT_NO_CI_WATCH=1` turns it off.

### An agent said it would report CI, and nothing came

devkit's background watch reports at the session's next hook, and an idle session runs no hook, so a result can
wait there unseen. Ask the agent for the status, or run `dev ci watches`: it lists the live watches and the ones that
stopped before their runs ended, each with the command to arm it again. `dev ci status` shows the runs themselves.

An agent that promises a report arms a wait that wakes it, `dev watch --wait` or `dev ci watch --wait`, and the Stop
hook sends back a turn that pushed without one (see
[CI/CD pipelines › Wait on a run](ci-cd.md#wait-on-a-run-a-watch-that-wakes-the-agent)). Each result is reported
once: when you saw it already, in this session or another one, it does not come again.

### A crew member waited, and the tech lead never answered

The tech lead's session was idle with nothing armed, so no hook ran to deliver the question. Run `dev watches`: it
lists the waits of each session, live, expired, or superseded, and what can still arrive. Ask the agent to arm
`dev watch --wait` again, or write to it, and it gets the waiting question at once. A question whose member has
ended and holds no open step is moot and needs no answer; `dev watch` shows it as moot with the reason. See
[Progress and communication › Waiting and waking](progress-and-communication.md#waiting-and-waking).

### `dev push` says there is no local CI evidence

`dev push`, `dev pr create`, and `dev release` accept a commit only when the files it contains passed the local
suite. The message says when the last run was and which files changed since; run `dev ci --run` again and commit
exactly what it tested. When a check cannot run on your Mac, `dev ci --run` says so: run it yourself and record it with
`dev ci --mark-passed --note "<command>: <result>"`. If the suite passed in this session in another way, pass
`--ci-passed`.

### `dev pr create` says a section is empty

"What and why" and "How to verify" need text you wrote. Write the pre-filled body to a file with
`dev pr create --dry-run | sed '1,/^---$/d' > body.md`, fill those sections, and run
`dev pr create --body-file body.md`; or fill them in your editor with `dev pr create --edit`; or open a draft with
`--draft`.

## Tests and unfinished work

### A commit gets a warning for unfinished work

The pre-tool hook checks what a `git commit` or `dev commit` would take (the staged changes, plus what a `git add` or
`-a` in the same command would stage) and adds a warning to the call when a line leaves unfinished work: a `TODO`,
`FIXME`, `XXX`, or `HACK` without a task, "not implemented" code, a placeholder, or a Python function whose body is
only `...`. The commit runs; the warning lists each line as `file:line rule: text`, and the Stop hook sends the turn
back for the same lines.

1. Build the code for real.
2. If deferring it is part of the plan, record the task (`dev task add "…" --why "…"`) and name it on the line:
   `TODO(T-fwk6abc123): …`. An issue number (`#123`) or `devkit: allow-stub <reason>` works too.
3. Check again with `dev stubs --staged`, and amend the commit if it already took the lines.

A WIP commit (`dev commit --wip`) is not checked.

### `dev test` exits with 2: a selection ran 0 tests

A selection that runs no test is a problem, never a pass:

```text
✗ selection problem: <runner> ran 0 tests for <what> (a selector that matches nothing is not a pass)
  → selector: <selector> · changed: <files> · check the names, or see dev test plan
```

Check the path or test name for a typo, and run `dev test plan` to see what the changed files select and which runner
owns each test. Exit `2` also means that no runner fits a path (`no test runner for: …`) or that `--runner` names one
devkit does not know.

## Workspace

### A crew member's progress landed on the main plan

A member's `dev progress` or `dev crew` call that devkit cannot place in its lane, such as one inside `$(…)`, a loop,
or a pipeline into a file, still acts as the member when its call carries the call token, and a state change without
the token is refused (see [The crew › Who is calling](crew.md#who-is-calling)). A state change devkit cannot
place is refused, never made as the main session's; the hook adds advice to run it alone. When such a call closed or noted the wrong step, repair it with
`dev progress reopen <step> --why "…"`, and have the member run the call again as a command of its own.

### An agent ran something devkit used to refuse

devkit no longer refuses tool calls: agents act with the permissions of their own settings (see
[Concepts › Agents act with your permissions](concepts.md#agents-act-with-your-permissions)). To stop an agent from
running something, change its permission mode (`claude.default_mode`, `codex.mode`) or add a deny rule in its own
settings, and protect branches on your Git host. Record what happened as a lesson so it is recalled before the same
work (`dev lesson add`).

### `dev adopt` refuses to move a repository

It refuses while any process works inside the repository or its worktrees, and lists them. Close those Claude Code,
Claude Desktop, Codex, terminal, and editor sessions, then run it again.

### Claude Desktop or Codex app conversations after `dev adopt`

Conversations opened at the old path do not resume there. Start new ones from the new path. In the terminal,
`claude --resume` works from the new path because devkit moved the history folder.

### An LSP plugin does nothing

The Claude Code LSP plugins need their language servers: `typescript-language-server` and `typescript`, `pyright`,
`jdtls` (which needs a Java 25 runtime) and `intelephense`. `dev doctor` checks the ones for the stacks you chose
(config `stacks`), and `dev setup` installs them.

TypeScript 7 (the native port) ships no `tsserver.js`; `typescript-language-server` then falls back to another
TypeScript install, so diagnostics may not match a TypeScript 7 project.

### Docker commands fail

```bash
dev docker status          # is the VM running?
dev docker up
docker context ls          # colima should be current
echo $DOCKER_HOST          # unix://…/.colima/default/docker.sock (open a new terminal after install)
```

## Resetting

- Apply everything again: `dev install` (idempotent), or `dev setup` to change your choices.
- Restore one file: copy it back from `~/.local/state/devkit/backups/<name>.<timestamp>`.
- Fetch skills again: delete `~/.local/share/devkit/` and run `dev install --only skills`.
- Clear caches: delete `~/.local/state/devkit/cache/`. devkit rebuilds each one when it next needs it. To make
  `dev ls` and `dev overview` read git again without clearing the rest, delete `~/.local/state/devkit/cache/git/`;
  the hourly `dev sync` and `dev gc` read everything from git again anyway.
- Stop a scheduled job: `dev jobs disable <job>` (or `launchctl bootout gui/$UID/com.devkit.job.<job>` until the next
  `dev install`).

See also [Getting started › What devkit touches](getting-started.md#what-devkit-touches-and-how-to-undo-it),
[Agent setup](agent-setup.md), and [Teams and machines](teams.md).
