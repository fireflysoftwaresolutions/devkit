# Architecture

This page explains how devkit is built, for a developer who has never seen it: what surrounds it, what runs, how the
code is grouped, how four typical flows work, the rules that hold the design, and what each big decision costs. It
follows the [C4 model](https://c4model.com/), which draws a system at three zoom levels: context, containers, and
components.

If you want to know what devkit does for you, read [Concepts](concepts.md) first. If you want to change it, continue
with [Developing devkit](development.md).

**How to read the evidence.** A name such as `hooks.run` is a function in `lib/devkit/hooks.py`; a test checks that
each one exists. The claims come from reading the code. Text marked **Not confirmed** is something the code alone does
not prove. What Claude Code and Codex do with a hook's answer is also theirs to decide: this page takes it from
devkit's own notes, not from a test of the agents.

## Context

devkit is a command, `dev`, and a set of rules and hooks for AI coding agents. It runs on a developer's Mac, with no
central server.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/architecture-context-dark.svg">
  <img src="images/diagrams/architecture-context-light.svg" alt="System context of devkit: the developer asks an agent for work and runs dev in a terminal; Claude Code, Codex, and Claude Desktop's chat call devkit through hooks, commands, and tools; devkit pushes, opens pull requests, and reads CI on the git hosts, where a teammate reviews; it keeps the state of the work in the handoff repository, a private git repository that the other Macs share." width="100%">
</picture>

| Around devkit | What passes between them | More |
| --- | --- | --- |
| Developer | Asks an agent for work, answers decisions, and runs `dev` in a terminal | [Getting started](getting-started.md) |
| Teammates | Review pull requests, and share tasks, plans, and lessons through the handoff repository | [Teams and machines](teams.md) |
| Claude Code: terminal, Claude Desktop's Code tab, IDEs | devkit installs its rules, plugin, and hooks there; Claude Code runs the hooks at each event, and the agent runs `dev` | [Where to use devkit](surfaces.md) |
| Codex: command line, IDEs, ChatGPT app | The same, with fewer hook events | [Agent setup › Hooks](agent-setup.md#hooks) |
| Claude Desktop's chat and Cowork | No hooks. They ask devkit through tools, and can change only tasks | [The devkit extension](agent-setup.md#the-devkit-extension) |
| Git hosts and their CI (continuous integration) | Branches, pull requests, pipeline runs, and releases. Support differs by host | [What works where](git-and-github.md#what-works-where) |
| Handoff repository | A private git repository that holds the shared state of all work | [The handoff repository](concepts.md#the-handoff-repository) |
| Other Macs | Each runs its own devkit. They meet only in the handoff repository, never directly | [Merge rules](teams.md#merge-rules) |

## Containers

A container is something that runs, or something that stores data. On one Mac, everything devkit runs comes from one
place, the **pinned copy**: a read-only copy of one tested version.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/architecture-containers-dark.svg">
  <img src="images/diagrams/architecture-containers-light.svg" alt="Containers of devkit on one Mac: the agents call the hooks, the developer runs the dev command, and Claude Desktop's chat calls the MCP server; these, the plugin and rules, the launchd jobs, and the dashboard come from one pinned copy, which keeps this Mac's state in the state folder, shares work through the handoff repository, and reads its settings from the configuration." width="100%">
</picture>

| Container | Technology | What it does | Files |
| --- | --- | --- | --- |
| `dev` command | Python 3.9 or later, standard library only | Every command. A command is one short process | `bin/dev`, `lib/devkit/`; `~/.local/bin/dev` links to the pinned copy |
| Hooks | The same program, run as `dev hook <event>` | Give a session its context, record calls, add advice, and check replies and reports | `config/claude/settings.json`, `config/codex/hooks.json`, `lib/devkit/hooks.py` |
| Plugin and rules | Markdown | What the agents read: the global instructions, skills, slash commands, and crew agents | `agents/AGENTS.md`, `plugin/`; the crew's agents are generated from `config/crew.json`. `dev install` puts them in the agents' own folders |
| MCP server and desktop extension | The Model Context Protocol (MCP) over standard input and output | Each tool runs one `dev` command for Claude Desktop's chat | `lib/devkit/mcp.py`, `desktop/` |
| Dashboard | An HTTP server on `127.0.0.1`, and one HTML page | Shows projects, runs, and what needs you. It answers only `GET` and `HEAD` | `lib/devkit/dashserver.py`, `lib/devkit/web/` |
| Background jobs | launchd, the macOS scheduler | Run `dev` commands on a schedule: sync, cleanup, repair, audit | `~/Library/LaunchAgents/com.devkit.job.<name>.plist` |
| Pinned copies | Files exported from git, read-only, with SHA-256 checksums | The code that the containers listed so far run. The newest three stay for a rollback | `~/.local/share/devkit/releases/<version>-<commit>/`, `~/.local/share/devkit/install.json` |
| State folder | JSON and JSON Lines files, with lock files | What this Mac knows now: sessions, runs, calls, messages, CI evidence, the audit trail, logs | `~/.local/state/devkit/` |
| Handoff repository | git, Markdown, and JSON | What everybody shares: notes, tasks, plans, lessons, policies | `~/Development/.handoff/` |
| Configuration | JSON, checked against a schema | Your choices. devkit's own defaults ship in `config/` | `~/.config/devkit/config.json` |

The state folder and the handoff repository divide by one question: does another Mac need it? What only this Mac needs
stays in the state folder. [Work states](work-states.md) describes the records, [Dashboard](dashboard.md) the page,
[Scheduled jobs and the audit trail](jobs-and-audit.md) the jobs, and [Configuration](configuration.md) every key.

## Components of `dev` and its hooks

`dev` and the hooks are one Python package, `lib/devkit`. Its modules fall into fourteen groups by responsibility.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/architecture-components-dark.svg">
  <img src="images/diagrams/architecture-components-light.svg" alt="Components of lib/devkit: the entry points (command line, hooks, MCP server) call twelve feature groups, where crew and progress asks identity who calls and sends messages, delivery asks security for a secret scan, lessons are handoff records, views read the handoff records, and setup installs the jobs; every group stands on the foundation of paths, settings, and locked writes." width="100%">
</picture>

| Group | Responsible for | Modules |
| --- | --- | --- |
| **Entry points** | Receives a command, a hook event, or a tool call, and gives a hook its time budget | `cli` `completion` `hooks` `budget` `mcp` `desktop` |
| **Identity and shell** | Tells who is calling (the main session or a crew member), and reads shell commands to know what they do | `identity` `shellparse` `readonly` `laneroute` |
| **Crew and progress** | The run and its steps, the crew and who may do what, file scopes, approvals, the checks on a member's report, and the size and stages of a change | `progress` `approvals` `coord` `crew` `raci` `dispatch` `gates` `proofrun` `codexlaunch` `lanescope` `flow` `topics` |
| **Sessions and turns** | What a session is told at its start, keeps through a compaction, and must show in a reply; messages, waits, and other sessions | `scope` `canary` `language` `skillguard` `welcome` `continuity` `watch` `messaging` `notifications` `peers` `peerscli` |
| **Tests** | Picks the tests a change can break, proves that tests can fail, and finds unfinished and dead code | `testx` `testaudit` `redrun` `mutants` `stubs` `dead` `deadconfig` `deadread` |
| **Delivery and CI** | Branches, commits, pushes, pull requests, releases, the delivery policy, and CI on every host | `gitx` `gitrules` `branches` `backup` `changes` `delivery` `ci` `cistatus` `ciwatch` `pipelines` |
| **Security and audit** | Scans for secrets and vulnerable code, runs third-party tools only at their checked pins, and records what devkit changed or decided | `security` `audit` `toolrun` |
| **Lessons and bugs** | Mistakes recorded once and recalled later, their nightly review, and devkit's own failures | `lessons` `lessonevents` `lessonlint` `lessonrules` `sleep` `ai` `bugs` |
| **Handoff and work items** | The map of projects, notes, tasks with their locks, plans, the documents of a change, and the git sync | `registry` `notes` `work` `plans` `flowdocs` `asfound` `migrate` |
| **Views and reports** | Shows recorded state: the dashboard, the shell prompt, and the status report | `dashboard` `dashnow` `dashserver` `prompt` `report` |
| **Docs and visual checks** | Checks Markdown, draws diagrams, and reviews screens and documents; `visual` is a package | `docs` `diagram` `visual` |
| **Setup and extensions** | Installs, updates, and verifies devkit and what it manages in the agents; third-party extensions | `setup` `wizard` `tui` `ext` `policy` `codexrpc` `providers` `profiles` `toolchain` `impeccable` `updatecheck` `selfcheck` |
| **Jobs, files, and disk** | Scheduled jobs, safe file commands, and freeing disk space | `jobs` `fs` `gc` `disk` |
| **Foundation** | Paths, settings and their schema, refusals, locks, atomic writes, and terminal output | `core` `configschema` `refusal` `state` `ui` |

The groups are responsibilities, not strict layers. Modules import each other across groups, often inside a function,
so that a command loads only what it needs. [Developing devkit › Code layout](development.md#code-layout) has one line
per module.

## How it works

### A session starts

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/architecture-session-start-dark.svg">
  <img src="images/diagrams/architecture-session-start-light.svg" alt="A session starts: the agent runs the SessionStart hook, which registers the session, starts a repair and a sync in the background, reads the project from the handoff clone and the run from the state folder, and returns the context and a welcome; the background sync commits, pulls, and pushes later." width="100%">
</picture>

1. The agent runs `dev hook session-start`. The hook registers the session in the state folder
   (`hooks.session_start`).
2. It starts two detached processes and does not wait for them: a repair of the settings devkit manages, and a sync
   of the handoff repository (`work.request_sync`).
3. It reads the project's note, tasks, lessons, and policy from the local handoff clone (`hooks.context_for`), and
   the open run from the state folder.
4. It returns the context to the agent, and a welcome of at most five lines to you.

The context is what the clone held at that moment, because the sync ends later. The sync itself can wait: a
background sync commits, pulls, and pushes only when `sync.push_interval` (300 seconds by default) has passed since
this Mac's last push (`cli.commit_push`).

[Concepts › What happens in a turn](concepts.md#what-happens-in-a-turn) follows the rest of the session.

### A crew member works

The main session is the tech lead. It can give steps of its plan to specialist agents, the
[crew](crew.md). Each works in its own **lane**: its step, its files, and its time.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/architecture-crew-member-dark.svg">
  <img src="images/diagrams/architecture-crew-member-light.svg" alt="A crew member works: the tech lead assigns a step and launches a member; the hooks record the launch, add skills to the brief, and open the lane; each tool call passes the hooks, which add the lane and advice; the member records its step with evidence; when it stops, the hooks send it back once if a check fails, close the lane, and leave a notice for the tech lead." width="80%">
</picture>

1. **Assign.** `dev progress assign` refuses a member who is not responsible for that kind of work, unless `--why`
   gives a reason (`progress.assign`).
2. **Launch.** The pre-tool hook records the launch (`progress.note_agent_launch`) and adds the required skills and
   known lessons to the brief (`skillguard.on_agent_brief`). Codex sends no such event for a launch, so there the
   work happens when the agent starts (`codexlaunch.record`).
3. **Start.** The SubagentStart hook opens the lane (`progress.on_subagent`), and the lane is bound to that one
   launch (`progress.bind`).
4. **Work.** Before each call, the hook marks the member's `dev progress` and `dev crew` commands with its lane
   (`laneroute.route`), and adds advice, for example on a write outside its files.
5. **Report.** The SubagentStop hook checks the report and its proofs (`hooks.subagent_stop`, `gates.check`). A
   member with something missing is sent back once; after that it passes, with the findings kept for the tech lead.
6. **Close.** The lane closes, and the tech lead hears of it at its next hook or in its wait (`watch.mail`).

### A change goes from a branch to a release

The [delivery diagram](delivery.md) shows the path. Behind it:

1. `dev branch new` starts a branch from the current default branch, and refuses a name outside the convention.
2. `dev commit` checks the message, and scans the staged files for secrets (`gitrules.commit_problem`).
3. `dev ci --run` runs what CI would run. It records the git tree it tested as **evidence** in the state folder
   (`gitx.record_evidence`). A commit with the same tree keeps the evidence; any other change loses it, except a few
   CI host settings (`gitx.evidence`).
4. `dev push` refuses to push without that evidence, or to the default branch (`gitx.push_branch`). `dev pr create`
   opens the pull request, and CI runs once.
5. `dev pr merge` waits for green checks and reviews (`gitx.merge_gate`), then closes the tasks of the branch.
6. On the release branch, `dev release` writes the change fragments into the changelog (`changes.prepare_release`).
   On the default branch it checks the version, the evidence, the CI result, and open tasks, then tags and publishes
   (`gitx.cmd_release`).

[Git and GitHub](git-and-github.md) and [Delivery](delivery.md) have the commands and their rules.

### devkit is installed and updated

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/architecture-install-dark.svg">
  <img src="images/diagrams/architecture-install-light.svg" alt="devkit is updated and installed: dev update moves the checkout to the newest release; dev install asks the git host whether the commit is that release, exports it into a read-only pinned copy with checksums, and starts again from the copy, which retires older copies and writes the settings, hooks, and jobs." width="100%">
</picture>

1. `dev update` moves the devkit checkout to the newest release tag, then runs `dev install`
   (`cli.update_checkout`). On a new Mac, `install.sh` gets the checkout first and starts the setup wizard.
2. `dev install` accepts a commit only when the git host has the release tag on it, or when `dev ci --run` passed
   for it on this Mac. `--unverified --why` overrides this and is recorded (`setup.pin`).
3. It exports the commit from git into a new read-only folder, and writes a checksum of every file.
4. It starts itself again from that copy, so every path it writes names the copy (`setup.run_install`).
5. It **retires** the older copies: their `bin/dev` becomes a link to the new one (`core.retire_other_pins`). A
   session that was already open therefore runs the new code from its next hook, but keeps the hook list and the
   instructions it loaded at its start until you restart it.
6. It writes the agents' settings, hooks, and instructions, the plugin, and the launchd jobs. Each settings file is
   backed up first.

[Getting started › The pinned copy](getting-started.md#the-pinned-copy) covers a rollback.

## The rules that hold the design

### What each part may never do

| Part | Rule | Where |
| --- | --- | --- |
| Pre-tool hook | Never refuses a tool call and never asks you about one. It records, routes, and advises | `hooks.pre_tool` |
| Every hook | Fails open: it logs its own error, and the session goes on. The settings hook is the exception, below | `hooks.run` |
| Every hook | Ends before the agent's time limit: lock waits stop at a deadline, and work that can wait is skipped | `budget.Budget`, `hooks.HOOK_MARGIN` |
| Settings hook (Claude Code) | Does refuse a change to a setting devkit manages, and restores it. When its own check fails, it refuses the change too | `hooks.config_change` |
| A run of size product | Starts no step that builds product code before its architecture gate opens, whoever starts it, unless a reason is recorded | `flow.waits`, `coord.deps_open` |
| Stop hooks | Send a turn or a report back for missing work, never for its presentation in the main session | `hooks.stop`, `gates.check` |
| `dev` command | Refuses only its own work, and says what to run instead. A raw `git` or `gh` command skips its checks | `refusal.Refusal`, `cli.main` |
| All Python code | Imports only the standard library, and runs on Python 3.9. External tools run as separate processes | `bin/dev` starts Python with `-I -S`, so no other package loads |
| Installed devkit | Never runs the live checkout. Hooks, jobs, and `dev` in your shell run the pinned copy | `core.runtime_home` |
| An older copy | Never writes managed settings over those of a newer one | `core.older_copy` |
| MCP server | Never runs a shell, and changes nothing but tasks | `lib/devkit/mcp.py` |
| Dashboard server | Never writes your work, and listens only on this Mac | `lib/devkit/dashserver.py` |

devkit is not a security boundary: these rules prevent accidents, not an agent that sets out to get around them. The
[security policy](../SECURITY.md#devkit-is-not-a-security-boundary) says which controls do.

**What is private stays private.** Notes, tasks, plans, and lessons go only to the handoff repository, which
`dev install` creates as private on GitHub (`setup.setup_handoff`). About its own failures, devkit sends reports to a
public bug registry. It builds them from checked fields, never from your paths, project names, or code (see
[What is sent, and what never is](bug-registry.md#what-is-sent-and-what-never-is)). **Not confirmed:** the install
clones a handoff repository that already exists, and the code shows no check that it is private.

### Where state lives and who writes it

| State | Lives in | Written by |
| --- | --- | --- |
| Sessions, runs, and continuity checkpoints | State folder: `sessions/`, `runs/`, `continuity/` | Hooks and `dev`, only through `state.update`, `state.patch`, or `state.replace` |
| Open calls, who made them, and the result of a proof that ran in one | State folder: `calls/` | The hooks around each tool call; the `dev` command that is the proof |
| Messages and claims between sessions | State folder: `messaging-v2/`, `peers/` | `dev crew`, `dev session` |
| CI evidence and watches | State folder: `ci/` | `dev ci` |
| The pinned tools devkit runs in projects | State folder: `cache/tools/` (a folder for each tool and version) | `toolrun.run`, at a tool's first use, from `config/tools.json` |
| The audit trail | State folder: `audit/`; a daily copy in the handoff repository | `audit.record`, append only, each record linked to the one before by a hash |
| Tasks, plans, lessons, policies | Handoff repository | The `dev` command that owns each kind, one git commit per change |
| Project notes | Handoff repository: `projects/` | The sessions of that project; `dev sync` for the generated blocks |
| Who works where | Handoff repository: `presence/`, one file per Mac | Only that Mac (`work.write_presence`) |
| `PROJECTS.md`, `TASKS.md`, `ACTIVITY.md` | Handoff repository | Generated by `dev sync`, never by hand |
| Your settings | `~/.config/devkit/config.json` | You, `dev setup`, and `dev config` |

[Teams and machines › Writing the handoff repository](teams.md#writing-the-handoff-repository) lists the command for
each record.

### When two sessions write at once

Both sessions are on one Mac, so locks decide. No devkit process coordinates the others: each takes a file lock from
the operating system, which frees it if the process dies.

- **Session records.** A writer takes the session's lock, reads the record again, changes it, and swaps the file in
  whole (`state.update`). A `dev` command waits up to 10 seconds, and a hook up to 2, or longer when it links a member
  to its step. A write that gets no turn is dropped whole and recorded, never half done; a later hook applies a
  member's start or stop.
- **Handoff records.** A task, a lesson, or a session log has its own lock (`work.record_lock`), and a write that would
  lose lines it did not mean to change is refused (`work.write_record`). Pulls, commits, and pushes run one at a time
  (`work._repo_lock`).
- **Shared resources,** such as the release of a project: a session can claim one for a while, and the others see who
  holds it (`peers.claim`; see [Sessions on one Mac](sessions.md)).

### When two Macs write at once

Git decides, and devkit settles the conflicts.

- **Few conflicts by design.** Each task is its own file, each Mac has its own presence file, and logs keep the lines
  of both sides.
- **A lock on a task is pushed at once.** `dev task start` succeeds only when the lock is on the remote; the Mac that
  comes second is refused with the holder's name (`work.claim`).
- **The rest is merged.** devkit replays this Mac's commits on the remote's in a private checkout, so nobody reads a
  half-merged file. It merges tasks and lessons field by field (`work._settle`).
- **What cannot be merged is kept.** The remote's version wins, and this Mac's is saved in the state folder with the
  command that brings it back (`work._set_aside`).

[Teams and machines › Merge rules](teams.md#merge-rules) has the rule for each kind of file.

## Decisions and their price

The docs give reasons for the first three ([Design principles](development.md#design-principles) and
[The pinned copy](getting-started.md#the-pinned-copy)) and the last one ([Delivery](delivery.md)). **Not confirmed:**
the repository keeps no decision records, so the option not taken is this page's reading, except for the guard, whose
removal is in the changelog.

| Decision | Option not taken | What it buys | What it costs |
| --- | --- | --- | --- |
| Hooks advise and never refuse a tool call | A guard that blocks commands. devkit had one until 26.11.19 | No false refusals. The agent's own permissions stay the one control | An agent can ignore advice, and raw `git` or `gh` skips the checks |
| Standard library only, Python 3.9 | Packages in a virtual environment | Nothing to install, nothing to break, a small supply chain | devkit maintains its own workflow reader, terminal UI, diagram engine, and MCP server |
| Hooks run a pinned, tested copy | Run the checkout directly | A half-written edit never breaks a live session, and a rollback is one command | A change to devkit takes a test run and an install before you can use it |
| A new process per hook, and locked files | A background service, or a database | Nothing to keep alive, and state you can read with any editor | Every tool call pays a start-up, so modules load late and hooks watch the clock |
| Shared state in a git repository | A hosted service with an API | Works offline, with history and access control from the git host | Other Macs see most changes minutes later, and devkit carries its own merge code |
| Local tests as evidence, one push, one CI run | Push often and let CI find the failures | Fewer CI runs and faster answers | You trust a run on your Mac. CI still confirms it, and what cannot run on macOS shows up only there |

See also [Concepts](concepts.md), [The crew](crew.md), [Sessions on one Mac](sessions.md), [Delivery](delivery.md),
[Scheduled jobs and the audit trail](jobs-and-audit.md), and [Developing devkit](development.md).
