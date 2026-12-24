# devkit documentation

devkit gives you, Claude Code, and Codex one predictable workspace on macOS: every repository in a known place, shared
rules and skills for both agents, `dev` commands that check their own work, local-first delivery, and a
handoff repository that keeps the state of every initiative, project, and task current for every developer and
machine.

## Start here

| Guide | What it covers |
| --- | --- |
| [Getting started](getting-started.md) | Your first install step by step, even without a terminal habit; the setup wizard, the pinned copy, Tab completion and the zsh helpers (`dev setup shell`), onboarding another developer, the first-day checklist, updating and `dev update --check`, what devkit touches |
| [Where to use devkit](surfaces.md) | The six surfaces compared: hooks, crew, routing, skills in briefs, and status block checks on each, which tutorial to follow, and the host versions this release was checked with |
| [Concepts](concepts.md) | How devkit fits together (its parts, what happens in a turn, who checks what), workspace layout, project ids, how work is organized, from plan to operate, the handoff repository and notes, worktrees, agents' permissions and what devkit still checks, the status block, the session-start welcome, and background sync and scheduled jobs |

## Tutorials: your first task

Each tutorial opens a project, gives the crew a first task, and explains everything you see on the way: the status
block, progress updates, approvals, the crew graph, and the dashboard.

| Tutorial | Where you work |
| --- | --- |
| [Claude Code](tutorials/claude-code.md) | Claude Code in Terminal, VS Code, or a JetBrains IDE |
| [Claude Desktop's Code tab](tutorials/claude-desktop.md) | The Code tab of Claude Desktop, where development happens in the app |
| [Codex CLI](tutorials/codex-cli.md) | Codex in Terminal (partly verified live; see [the evidence](surfaces.md#evidence-matrix)) |
| [Codex in the ChatGPT app](tutorials/chatgpt-codex.md) | Codex in the ChatGPT desktop app (partly verified live; see [the evidence](surfaces.md#evidence-matrix)) |
| [Claude Desktop chat and Cowork](tutorials/desktop-chat-and-cowork.md) | Status, plans, and reports through the devkit extension; code changes go to the Code tab |

Then follow one request the whole way:

| Tutorial | What you learn |
| --- | --- |
| [A request from start to release](tutorials/request-to-release.md) | How the tech lead plans by kinds of work and routes each step by the RACI, how members work in their own files and report, how reviews approve, and how the change ships with one push and one CI run |

## Work with devkit

| Guide | What it covers |
| --- | --- |
| [Teams and machines](teams.md) | Sharing a handoff repository: work items, locks, reasons, and history, shipped and stale items and `dev task reconcile`, delegation, versioned plans, session logs, presence, merge rules, a handoff repository that stopped syncing |
| [Sessions on one Mac](sessions.md) | Two or more agent sessions on this Mac: see who else works here, talk to another session, claim a shared resource, and escalate a disagreement to you (`dev session ls`, `tell`, `ask`, `claim`, `escalate`) |
| [Work states](work-states.md) | The states of work items and locks, runs, steps, and crew lanes, decisions and crew messages, waits and CI watches, the pinned install, and branches after a merge: what moves each, where you see it, and how to repair drift |
| [Initiatives](initiatives.md) | Cross-project initiatives: creating them, who may write what, progress, adopting an older handoff repository |
| [The crew](crew.md) | devkit's 25 specialist agents and the tech lead (Morpheus): who does what, parallel or in sequence, slots, lanes, scopes, messages, delegation, guided or automatic decisions, moot and withdrawn decisions, how the tech lead asks you, the crew canary, and rooms (planned, not available yet) |
| [Progress and communication](progress-and-communication.md) | `dev progress`, when a run may end and `dev progress confirm`, ETA and calibrated estimates, notifications, what the hooks add, waiting and waking (`dev watch --wait`, the one wait for every devkit event), `dev time`, the message templates, status reports |
| [Continuity](continuity.md) | What devkit keeps of a session through compaction, resume, and `/clear`, the continuity brief, `dev session`, and `devkit_resume` in chat |
| [Dashboard](dashboard.md) | The live command center: `dev dashboard` and its server, Now (the view it opens on: does anything need you), the views, Background work, the crew, drawers, live and honest states, search, shortcuts, routes |
| [Git and GitHub](git-and-github.md) | `dev branch`, `commit`, `rebase`, `push`, `pr`, `run`, `release`, and `issue`: local CI evidence, the PR template, safe merges, releases by the policy |
| [Run CI on your Mac](local-ci.md) | `dev ci --run`: run what GitHub CI runs before the one push, read what is skipped and why, resume after a failure, and record a suite on other hosts |
| [Choose an architecture style](architecture-styles.md) | From a script to microservices: when to choose each, when not to, and what the record of the decision holds |
| [Testing](testing.md) | `dev test`: failed first, then the blast radius of your changes; `dev test red`, `dev test audit`, `dev test prove`, and `dev test mutants`: tests that come first and can fail; `dev ci --run --resume` |
| [Dead and duplicated code](dead-code.md) | `dev dead`: what your change adds that nothing uses, how sure devkit is, reasons the team shares, a baseline for an old project |
| [Visual diagnosis](visual-diagnosis.md) | `dev visual`: reviewing a screen, a flow, a product, a deck, or a PDF with captures that keep their recipe, the product map, structure and screen passes in a fixed order, findings verified on the same recipe, the checks, and what is never stored |
| [CI/CD pipelines](ci-cd.md) | `dev ci audit` and `dev ci init` on GitHub Actions, GitLab, Bitbucket, and Azure; `dev ci watch`: every run followed to the end, each result reported once, failures diagnosed; `dev ci watch --wait` and `dev ci watches`: a wait that wakes the agent |
| [Delivery](delivery.md) | The delivery policy, local-first GitOps (one integration branch, one push, one CI run), following CI with `dev ci status`, releases |
| [Lessons](lessons.md) | Learning from mistakes: recording, recall before the work, exposure and observed repeats, held lessons, counting repeats, lesson rules and other automated prevention, and `dev sleep` |
| [The bug registry](bug-registry.md) | When devkit itself fails: known detours, automatic safe reports, held rich payloads, trust, `dev bug`, hotfix rankings, and the registry workflow for maintainers |
| [Scheduled jobs and the audit trail](jobs-and-audit.md) | `dev jobs`: the background jobs, their schedules, logs, and journal; `dev audit`: everything devkit changed or decided |
| [The audit trail](audit.md) | What each record holds (schema v2), levels, the hash chain and `dev audit verify`, queries and exports (JSONL, CSV, OCSF, CEF), retention, and the GDPR rights of the people recorded |
| [Diagrams](diagrams.md) | `dev diagram`: specs, validation, design rules, devkit's own diagrams |
| [Disk use](disk.md) | `dev du`: what fills your disk and what is safe to delete; Colima's disk and `dev docker trim`; `dev free` |
| [Disk and cleanup](disk-and-cleanup.md) | `dev gc` safety rules, automatic cleanup, `dev du`, agent data retention |
| [Docker](docker.md) | Colima, Compose, and Buildx, Testcontainers, amd64 images |

## Reference

| Guide | What it covers |
| --- | --- |
| [Commands](commands.md) | Every `dev` command and option: git and GitHub, `dev progress` and `dev crew`, lessons, `dev bug`, jobs and audit, the file commands, `dev test`, `dev stubs`, and `dev dead`, `dev ci status`, `watch`, `audit`, and `init`, `dev delivery`, `dev ext`, `dev impeccable`, `dev update --check`, the `dcd` and `dwt` shell functions, and `dev completion` |
| [Configuration](configuration.md) | Every key of `~/.config/devkit/config.json`, personal agent rules, environment variables, the files that apply to everyone |
| [Agent setup](agent-setup.md) | What devkit configures in Claude Code and Codex, the crew's agents and Codex roles, the global instructions, every hook, how devkit stays on |
| [Skills and plugins](skills-and-plugins.md) | The devkit plugin, required skills, the curated catalog and optional groups, impeccable and `dev impeccable`, who changes extensions with `dev ext` and how drift shows, and what was left out |
| [Models and tokens](models-and-tokens.md) | Models, effort, and subagents; the Lookup scout (Sparks); Codex profiles; the routing rules |
| [Templates](templates.md) | Plan, spec, spike, bug-fix, and ADR templates; task templates; the pull request template |
| [Troubleshooting](troubleshooting.md) | Logs, common problems (among them pin refusals and rollback, a session that runs an older devkit, stale work in `dev doctor`, a CI result that never came, and a crew call that landed on the main plan), and how to reset |

## Maintain devkit

| Guide | What it covers |
| --- | --- |
| [Architecture](architecture.md) | How devkit is built, for a developer who has never seen it: what surrounds it, what runs and what is stored, the modules by responsibility, four flows step by step, the rules that hold the design, what happens when two sessions or two Macs write at once, and what each decision costs |
| [Developing devkit](development.md) | Code layout, design principles, tests, trying a change through the pinned copy, the release process |

## Quick reference

```bash
dev                 # your workspace at a glance
dev help            # all commands
dev doctor          # verify the setup
dev <command> -h    # options of one command
```

See also [the project README](../README.md) and [the CHANGELOG](../CHANGELOG.md).
