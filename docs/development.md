# Developing devkit

This guide is for people who change devkit itself: the code layout, the design principles, the tests, and how a
release is made.

Maintained by Andrés Contreras Guillén. © 2026 Firefly Software Solutions Inc. Licensed under the Apache License 2.0;
see [LICENSE](../LICENSE).

## Code layout

```text
bin/dev                 entry point (adds lib/ to sys.path, calls devkit.cli.main)
lib/devkit/
  cli.py                argument parsing and command implementations
  core.py               paths, validated configuration I/O, shell and git helpers, remote parsing, project ids
  configschema.py       pure configuration schema, defaults, strict JSON, key and value validation
  refusal.py            Refusal and Busy: what a command refuses on purpose (exit 2 or 75); core re-exports both
  ui.py                 terminal colors, the wordmark banner and tagline, headings, tables, status pills, status block
  tui.py                the terminal UI of the setup wizard: select, multiselect, confirm, text, spinner
  registry.py           project discovery and inspection (at once, with the ref-only git reads cached in
                        ~/.local/state/devkit/cache/git/), PROJECTS.md, TASKS.md, ACTIVITY.md, registry.json, notes
  notes.py              handoff and initiative notes: structure, frontmatter, sections, summaries
  work.py               work items, locks, versions, changelog, session logs, presence, the queued near-real-time sync
  plans.py              versioned plans and specs
  progress.py           dev progress runs, ETA, calibration, timing, notifications, progress hooks
  approvals.py          step endings, approvals, and the reconciler
  coord.py              the crew's coordination rules, as pure functions over a run record
  report.py             dev report and its health rules
  migrate.py            dev handoff-import
  hooks.py              hook entry points for every event
  budget.py             a hook run's time budget: lock waits end by its deadline, bookkeeping gives way to it
  watch.py              dev watch --wait: one wait for every devkit event, and the mail the hooks deliver
  continuity.py         what a session keeps through compaction, resume, and /clear; dev session brief
  peers.py · peerscli.py   sessions on one Mac: directory, mailboxes, claims, escalations; dev session
  messaging.py          message values and bounded display
  notifications.py      branded macOS alerts
  language.py           the developer's language: what the agents reply in, and how devkit tells
  welcome.py            the welcome a session reads at start: dev status in at most five lines
  shellparse.py         reads shell command text as a POSIX shell splits it; decides nothing
  readonly.py           whether a command can write files, for the crew gates' write attribution
  laneroute.py          routes a crew member's dev calls to its lane
  lanescope.py          where a lane's file scope lands
  gitrules.py           devkit's own branch-name, attribution, and commit-message rules
  skillguard.py         required-skill rules: prompt reminders, subagent briefs, the Stop check
  canary.py             status block parsing, format score and canary reports
  policy.py             managed settings: diff, repair, the Claude Code lock, project overrides
  security.py           dev sec scan and the pre-commit secret check
  toolrun.py            the third-party tools devkit runs in projects, at the pins of config/tools.json
  ci.py                 GitHub Actions workflow reader for dev ci
  cistatus.py           dev ci status: CI/CD runs on GitHub, GitLab, Bitbucket, and Azure, with an ETA
  ciwatch.py            dev ci watch: follow a run to its end and say why it failed and what to do
  pipelines.py          dev ci audit and dev ci init on the four CI/CD hosts
  crew.py               dev crew: the roster from config/crew.json, briefs, the session graph, team changes
  codexlaunch.py        Codex crew launches: the launch record, slots, depth, step binding, skills
  identity.py           who is speaking: the main session or one crew member's lane
  raci.py               the crew's RACI: who does, approves, is consulted on, and is informed about each kind of work
  dispatch.py           routing work to a crew member, delegation between members, dispatch of ready work
  gates.py              what a crew member owes before it stops (SubagentStop)
  proofrun.py           what a proof command records of its own run, for the gates
  selfcheck.py          the consistency checks: the parts of devkit that describe each other, compared
  completion.py         dev completion: zsh and bash completion generated from the parser, and its live values
  state.py              serialized, atomic writes of the session and run records
  scope.py              whether a turn is development work
  stubs.py              dev stubs: unfinished work in delivered code
  dead.py · deadread.py     dev dead: dead and copied code, and its gates; what each language defines and uses
  deadconfig.py         .devkit/dead-code.json: what is left out and accepted, validated with the line of each error
  testx.py · testaudit.py   dev test: failed first, then the blast radius, dev test prove; dev test audit
  delivery.py           dev delivery: detect, recommend, and record a delivery policy; the tag check
  fs.py                 dev files, find, grep, diff, rm, mv, and cp: token-light and recoverable
  gitx.py               dev branch, commit, rebase, push, pr, run, release, issue, git, gh; local CI evidence
  backup.py             dev backup: copy commits only this Mac has to the remote when no CI run starts
  branches.py           the branch map: where each local branch of a repository lives
  changes.py            change fragments: each branch's CHANGELOG lines, written in on release
  lessons.py            dev lesson: record, recall, recur, prevent, signals, usage, strength, consolidation
  lessonevents.py       local lesson observations and deferred recurrence evidence
  lessonlint.py         what a lesson must look like, what holds it from recall, if its prevention exists
  lessonrules.py        lesson rules: warnings made from a lesson that keeps repeating
  bugs.py               dev bug: devkit's own failures, the public registry, and safe reports
  sleep.py              dev sleep: consolidate and forget lessons, trim devkit's own old records
  jobs.py               dev jobs: the scheduled launchd jobs, their journal, and notifications
  audit.py              dev audit: the audit trail, redaction, publishing to the handoff repository
  art/                  the Firefly logo, embedded in the dashboard
  gc.py                 safe disk reclamation
  disk.py               dev du and dev free: disk use on this Mac and the plan to free it
  docs.py               dev docs check
  visual/               dev visual: captures, records and the local store, product maps, checks, reports
  diagram.py            dev diagram: layout, routing, rendering and validation
  dashboard.py          the HTML command center
  dashnow.py            the data of the dashboard's Now view
  web/                  the dashboard page: brand themes, styles, markup, script, and one file per rebuilt section
  dashserver.py         the dashboard as a local, live, read-only server
  desktop.py · mcp.py   the Claude Desktop extension and the MCP server (dev mcp) it runs
  providers.py          Claude Code and Codex status, quota and self-tests
  setup.py              dev install (the pinned copy, then the steps) and dev doctor
  ext.py                dev ext: the third-party plugins, skills, and MCP servers devkit installs
  impeccable.py         dev impeccable: run the installed impeccable engine without a shell
  profiles.py           saved language and framework choices for setup, extensions, and diagnostics
  updatecheck.py        dev update --check: is a newer release out, and what changes in it
  ai.py                 opt-in background AI: jobs ask the installed agent, headless
  prompt.py             the devkit segment in the shell prompt
  wizard.py             dev setup
  toolchain.py          git hosts and clouds: their CLIs, sign-in checks and Homebrew groups
  codexrpc.py           JSON-RPC client for codex app-server
agents/AGENTS.md        global instructions rendered for Claude Code and Codex
plugin/                 the devkit plugin: skills, slash commands, the crew's agents (generated), icon
desktop/                the Claude Desktop extension: manifest and launcher
changes/                change fragments: each unreleased branch's CHANGELOG lines (see changes/README.md)
config/                 Claude Code, Codex, git, docs, skill and skill-rule configuration applied by dev install
                        tools.json and tools/: the pinned tools and their committed lockfiles (Pinned tools)
templates/              plan, task, pull request and handoff templates
shell/                  zsh integration and completion
scripts/                security_corpus.py: qualifies the generated security corpus
.claude-plugin/         marketplace.json: the marketplace Claude Code installs the devkit plugin from
.agents/plugins/        marketplace.json: the marketplace Codex installs the devkit plugin from
tools/brand/            renders the icon, the plugin logo and the hero banners
tools/dashboard_shots.py  dashboard screenshots from neutral fixtures at a true viewport (--live, --page, --help)
tools/bug_registry_action.py  the bug registry's GitHub workflow: folds payloads, writes each issue's text
docs/                   these guides, diagram specs (docs/diagrams) and images
tests/                  unit tests
install.sh · Brewfile   bootstrap and toolchain
.github/                devkit's own CI (Python 3.9 and 3.13 on macOS), PR template and Dependabot
```

[Architecture](architecture.md) groups these modules by responsibility and explains how they work together. Put a new
module in one of its groups: `tests/test_architecture_doc.py` fails until you do.

## Design principles

- **Standard library only, Python 3.9 compatible.** `dev` runs with Homebrew Python or the macOS system
  `/usr/bin/python3`, with no virtualenv, or dependencies.
- **Hooks fail open and return fast.** Every hook handler catches all errors, logs them and exits 0, except the one that
  guards the settings devkit manages (`hooks.config_change`): it refuses a change it cannot check. Slow work is spawned
  detached. A devkit bug must never block or break an agent session. Each hook run keeps to a time budget
  (`budget.py`): what keeps devkit correct runs first and never asks `budget.allows()`, every lock wait ends by the
  deadline (`budget.wait()`), and only bookkeeping the next hook does again asks `allows()` before it starts.
- **Start in a tenth of a second.** Every tool call runs a hook, so a session pays a command's start-up hundreds of
  times. `dev` builds only the parser of the command it runs (`build_parser(only=…)`), a command finds its project
  in the projects map the last `dev sync` cached (`registry.lookup`) instead of inspecting every project again, and
  only a command that shows which checkouts are in use scans every process's working folder (`core.active_cwds`,
  about 0.6 s on a busy Mac). `tests/test_startup.py` counts the git and `lsof` calls a command makes.
- **Re-check before anything destructive.** Plans are recomputed right before acting: live processes, uncommitted and
  unpushed work, a fresh PR state. Removal uses `git worktree remove`, never `rm -rf`.
- **Configure tools through their own interfaces.** Codex is configured through `codex app-server`
  (`config/batchWrite`, `hooks/list`); Claude Code settings are merged key by key; every rewritten file is backed
  up first.
- **Idempotent installs.** `dev install` can run any number of times and only changes what differs.
- **Advise, never block a tool call.** Agents act with the developer's permissions: hooks record, route, and add
  advice. A `dev` command that refuses its own work tells the agent the right way to do the thing.
- **No secrets** in the code, the configuration, or the handoff repository.

## Running the tests

```bash
cd ~/Development/fireflysoftwaresolutions/devkit
python3 -m unittest discover -s tests -t . -v
/usr/bin/python3 -m unittest discover -s tests -t . -v     # Python 3.9 compatibility
python3 -m py_compile lib/devkit/*.py && /usr/bin/python3 -m py_compile lib/devkit/*.py
```

The tests cover the shell reader and lane routing, remote parsing and project ids for different hosts, `git status` parsing, the CI
workflow reader, the status block parser and format score, transcript reading, work items (locks, versions, reasons,
delegation), plans, progress, and timing, status reports, required skills, the file commands (refusals, the Trash
and undo, capped output), CI/CD status for every host (against recorded API responses), delivery policies, git
hosts and clouds, the diagram engine and the docs diagrams (stale renders and the width budget), and the dashboard's
decisions and escaping. Tests that need state use a
temporary state folder. GitHub CI runs the same suite on Python 3.9 and 3.13, each in two parts that together run
every test file once (`tests (Python 3.13, part 1 of 2)`); `dev ci --run` runs the whole suite in one step. Run it
locally first.

`tests/test_installer_e2e.py` runs the real installer and setup wizard end to end, as a person meets them, in a
temporary Mac: a temporary home folder under macOS's `sandbox-exec`, with no network and stand-ins for `brew`, `gh`,
`claude`, and `codex`. Its `dev update` cases need a clone with git history, because the older releases they install
are this checkout's tags; an exported tree skips them. The suite takes about 8 minutes:

```bash
python3 -m unittest tests.test_installer_e2e
```

`install.sh` reads three test hooks, which are no supported settings: `DEVKIT_TEST_BREW_PATHS`
(`<Apple silicon brew>:<Intel brew>`, so the tests never reach this Mac's Homebrew), `DEVKIT_TEST_GH_LIMIT` (the
GitHub sign-in's time limit in seconds, instead of 10 minutes), and `DEVKIT_TEST_SUDO` (a stand-in for
`/usr/bin/sudo`, used only when it is an absolute path; see
[Security policy › What the installer does with administrator rights](../SECURITY.md#what-the-installer-does-with-administrator-rights-and-pinned-releases)).

### Consistency checks

Parts of devkit describe each other: the crew's rules and the functions that enforce them, the parser and
[Commands](commands.md), the registered hooks and [Agent setup › Hooks](agent-setup.md#hooks), the configuration the code reads
and [Configuration](configuration.md), and the roster and its RACI. `lib/devkit/selfcheck.py` compares them, from
file reads and imports only, in about a second:

| Check | Fails when |
| --- | --- |
| D1 | An enforced or advised rule of `dev crew rules` names a function that does not import, or that no test names |
| D2 | A planned rule names no open work item or plan step (this Mac's state) |
| D3 | A public function of the crew's modules has no caller outside its own definition and the tests |
| D4 | A command or option is missing from [Commands](commands.md) or a top-level command from the `using-devkit` skill's table, or a `dev …` command in the instructions, skills, docs, or roster does not parse |
| D5 | The registered hook events differ from the hooks table or the counts on [Surfaces](surfaces.md) |
| D6 | A configuration key the code reads is missing from [Configuration](configuration.md) |
| D7 | A kind of work breaks RACI hygiene: its approver also consulted or informed, a member both consulted and informed, an approver of its own work without a recorded reason, a knowledge doc that does not exist, or no knowledge skill |
| D8 | A skill the crew names is not installed for its agent (this Mac's state) |
| D9 | A procedure phase's proof, or a command its gate names, is not in the phase's `devkit` list |
| D10 | A kind of work has no file anchor and does not say why, or an open lesson has no anchors (this Mac's state) |
| D11 | A row of the guardrail table in [The crew](crew.md#guardrails) cites no rule id, or states a planned rule as fact |
| D12 | `tests/__init__.py` does not activate `tests/_hermetic.py` (the run's temporary home), or a documented `unittest discover -s tests` lacks `-t .`, which unittest needs to import `tests/__init__.py` |
| D13 | `shell/completions/_dev` or `dev.bash` differs from what the parser generates (`bin/dev completion zsh\|bash`), or a completion rule in `lib/devkit/completion.py` names an argument the parser no longer has |
| D14 | A skill that the crew, a skill rule, the `using-devkit` table, or section 9 of `agents/AGENTS.md` names comes from no source devkit installs; the crew, a rule, or the table asks a model to load a skill only the developer can run (`user_only` in `config/skills.json`) or one a devkit skill replaces (`superseded`); or the rules table in [Skills and plugins](skills-and-plugins.md#the-rules) differs from `config/skill-rules.json` |

`tests/test_consistency.py` runs the checks that read only the repository, and tests the others on small fixtures.
Drift that exists today is listed in its `KNOWN` allowlist, each item with its review finding, owner, and the task
or plan step that removes it. A new finding fails the test, and so does a listed one that is gone: when you fix one,
take it out of `KNOWN` in the same commit.

```bash
python3 -m unittest tests.test_consistency
python3 -I -c "import sys; sys.path.insert(0,'lib'); from devkit import selfcheck; [print(f) for f in selfcheck.run()]"
```

The second command lists every finding today, including the checks of this Mac's state. Each finding names its
evidence and the fix.

## Trying a change in your own sessions

Your sessions' hooks run the [pinned copy](getting-started.md#the-pinned-copy) in
`~/.local/share/devkit/releases/`, and so does `dev` in your shell. An edit in the checkout changes nothing for them
until you pin it, so a half-written `hooks.py` never breaks the hooks of your running sessions. Run the checkout's
own code with `bin/dev` from the checkout.

To use a change in your sessions:

1. Commit it on your branch.
2. Run `bin/dev ci --run` in the checkout. It runs what CI runs and records the evidence for that commit's tree.
3. Run `bin/dev install`. It pins the tested commit and re-applies the configuration from the new copy.
4. Start new agent sessions; running sessions keep the copy they started with until they restart.

`dev install --version <previous version>` switches back. `dev install --unverified --why "<reason>"` pins an untested
commit when you must, and records the reason in the audit trail.

## Adding a command

1. Write `cmd_<name>(a)` in `lib/devkit/cli.py`; return an exit code. To refuse, raise `core.Refusal("why",
   fix="what to run instead")`, or a domain error that inherits it (`class XError(core.Refusal, ValueError)`;
   `core.Busy` when running the command again can work): `cli.main` prints it and exits 2 or 75. Anything else that
   escapes the command is reported as devkit's bug (exit 70), so never raise a refusal for a defect.
2. Register it in `build_parser()` with its options. A command that another module adds keeps that module's import
   inside `if wanted(<its commands>):`, and a module that adds more than one through its own `register(add)` lists them in
   `_COMMANDS_OF`, so `dev` imports the module only for its own commands. `tests/test_startup.py` builds each command
   alone and fails until it matches the full parser. To find the project, call `_resolve(None, query)`, which reads
   the cached projects map; pass a built map (`_reg()`) when the command shows more of the project than its id and
   folders.
3. Add it to `COMMANDS` (grouped help), then regenerate the shell completion from the parser:
   `bin/dev completion zsh > shell/completions/_dev` and `bin/dev completion bash > shell/completions/dev.bash`. When
   an argument takes something devkit knows (a project, a task, a branch), add a rule to `RULES` in
   `lib/devkit/completion.py`. CI fails while the checked-in scripts differ from the parser (D13).
4. Document it in [Commands](commands.md) and, when agents use it, in the `using-devkit` or `workspace` skill.

## Change a devkit skill, agent, command, or AGENTS.md

The skills, the crew's agents, the slash commands, and `agents/AGENTS.md` tell every agent how to use devkit. When a
feature changes what agents should do, change them in the same branch, or agents keep doing the old thing.

1. Load the `docs` skill. These files are documentation, written to the same standard, and devkit requires the
   skill for them: skills (`plugin/skills/**`, any `SKILL.md`), agent files, slash commands, and `agents/AGENTS.md`.
2. Change every place that teaches the behavior:

   | When the feature changes | Change |
   | --- | --- |
   | A working rule every session follows | `agents/AGENTS.md`, keeping its sections and their numbers, and its row in [Agent setup › Global instructions](agent-setup.md#global-instructions) |
   | How a job is done | The skill in `plugin/skills/<name>/SKILL.md` that teaches the job (the `using-devkit` table names it), and the guide in `docs/` |
   | A `dev` command | [Commands](commands.md), the `using-devkit` table for a top-level command, and every skill or doc that shows its old form |
   | A crew member, procedure, or kind of work | `config/crew.json`, then `bin/dev crew sync`, which writes `plugin/agents/*.md` (`dev install` writes the Codex roles from the same roster); never edit a generated agent file. Then [The crew](crew.md) |
   | Which skills a kind of work or a file requires | `config/skill-rules.json` and the rules table in [Skills and plugins › Required skills](skills-and-plugins.md#required-skills) |
   | A slash command | `plugin/commands/<name>.md` with a `description`, under a name no skill uses (Codex gets each command as a skill of the same name), and the slash command list in [Skills and plugins](skills-and-plugins.md) |

3. Run the checks:

   ```bash
   bin/dev crew sync --check                                     # the agent files match config/crew.json
   python3 -m unittest tests.test_consistency tests.test_codex_plugin
   dev docs check
   ```

   The consistency test fails when a `dev …` command in the instructions, skills, docs, or roster does not parse,
   when a top-level command is missing from the `using-devkit` table, when a skill you name comes from no source
   devkit installs or only the developer can run it, and on the other drift in [Consistency checks](#consistency-checks).
4. Try the change in your own sessions (see [Trying a change in your own sessions](#trying-a-change-in-your-own-sessions)):
   your agents read the pinned copy, and `agents/AGENTS.md` reaches `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md`
   only through `bin/dev install`.

## Pinned tools

devkit runs third-party tools in projects (the Angular CLI, Redocly, pnpm, oasdiff, squawk, osv-scanner, skeema) only
at the exact versions `config/tools.json` pins, through `lib/devkit/toolrun.py`. Code that needs a tool calls
`toolrun.run(tool, args, cwd)` and gets its exit code and output, or a `ToolUnavailable` refusal (exit 2) whose fix
says what to do. Never start one of these tools with `npx`, `npm exec`, or a Homebrew copy.

| Kind | The pin holds | How the runner uses it |
| --- | --- | --- |
| `npm` | `version`, `bin`, the package's sha512 `integrity`, and `lockfile`, the tool's committed `config/tools/<name>/package-lock.json` | `npm ci --ignore-scripts` from that lockfile into `<cache>/<name>@<version>`, with `npm_config_before` set to the cutoff, then runs `node_modules/.bin/<bin>`. The lockfile's entry for the tool must carry the pin's integrity, and every package in it a sha512 integrity from registry.npmjs.org. A changed lockfile installs again. A pnpm install counts only when `pnpm --version` reports the pin |
| `npm` with `"project": true` | `version` and `integrity` | Not run by the runner: the project installs it as a devDependency at that exact version |
| `binary` | `version` and one asset per platform (`darwin-arm64`, `darwin-amd64`, `linux-amd64`, `linux-arm64`, or `darwin-all`): an HTTPS `url`, its `sha256`, and for a tar archive the `member` to extract | Downloads over HTTPS only and checks the SHA-256 on the first download and on every run: a file that differs is deleted and refused. From an archive it writes only the named member, and refuses an archive with an absolute path, a `..` part, a link, or a special file |
| `image` | `ref`, `digest`, `engine` (an engine id of the data model), `version` | Read by the checks that start containers, by digest |
| `git` | `repo`, `commit` (40 hex characters), `tag` | Read by the commands that clone it |

Every tool and every install starts without the credentials of your environment: no variable whose name contains
`TOKEN`, `SECRET`, `KEY`, `PASSWORD`, `PASSWD`, or `CREDENTIAL`, or starts with `AWS_`, `GH_`, `GITHUB_`, or
`NPM_CONFIG__AUTH`. The one exception is `NODE_AUTH_TOKEN`, which a caller hands to pnpm explicitly for the step that
installs a team's package scope; handing a credential to any other tool is a `ValueError`.

The installed tools live in `~/.local/state/devkit/cache/tools/` (a folder for each tool and version). The runner repairs
what it can on its own: a file whose checksum differs is deleted and downloaded again on the next run, and a failed or
interrupted install leaves nothing behind. [Troubleshooting › Pinned tools](troubleshooting.md#pinned-tools) covers
each refusal.

`tests/test_toolrun.py` checks the pins file on every run of the suite: every `published` is a UTC date on or before
`cutoff`, and `cutoff` is at least 7 days before `recorded`; every pin is an exact version with its integrity,
lockfile, SHA-256, archive member, digest and engine, or commit and tag; `node` is exact and `node_npm`, the npm it
bundles, is 11.10 or newer; and every license is in the allowed list in `toolrun.py`.

### Bump a pin

Review the pins at each devkit release, as you review skill refs.

1. Set `recorded` to today and `cutoff` to at least 7 days earlier. For each tool, take the newest release published
   on or before the cutoff:

   ```bash
   npm view @angular/cli time --json                       # npm: each version's publish time, in UTC
   gh api repos/oasdiff/oasdiff/releases --jq '.[] | .tag_name + " " + .published_at'
   ```

2. For an npm tool, make its lockfile in an empty scratch folder, resolved before the cutoff with scripts off, and
   scan it:

   ```bash
   printf '{"name": "devkit-tool-angular-cli", "version": "0.0.0", "private": true,
     "dependencies": {"@angular/cli": "22.3.2"}}\n' > package.json
   npm install --package-lock-only --ignore-scripts --before=2026-12-21
   osv-scanner scan source --lockfile package-lock.json
   npm view @angular/cli@22.3.2 dist.integrity
   ```

   Copy `package-lock.json` to `config/tools/<name with / as ->/package-lock.json` (`config/tools/@angular-cli/`), and
   set `version`, `integrity`, and `published` (the UTC date of the version's `time`).
3. For a binary, take each asset's SHA-256 from the vendor's checksums file and compare it with the digest GitHub
   records. If the vendor publishes no checksums file, hash the downloaded asset yourself. List an archive to
   find its member:

   ```bash
   gh api repos/oasdiff/oasdiff/releases/tags/v1.46.0 --jq '.assets[] | .name + " " + .digest'
   shasum -a 256 squawk-darwin-arm64
   tar -tzf oasdiff_1.46.0_darwin_all.tar.gz
   ```

   Set `published` to the UTC date of the release's `published_at`.
4. For an image, check that the digest exists on the registry for the tag it pins.
5. Run `python3 -m unittest tests.test_toolrun` and `/usr/bin/python3 -m unittest tests.test_toolrun`: the pins file
   test names each invariant a pin breaks.
6. Run each changed tool once for real through the runner, with a cache in a scratch folder, so a tool that cannot
   start as installed shows up before the release:

   ```bash
   python3 -I -c 'import sys; sys.path.insert(0, "lib"); from pathlib import Path; from devkit import toolrun
   toolrun.CACHE = Path(sys.argv[1]); r = toolrun.run(sys.argv[2], ["--version"], Path.cwd()); print(r.code, r.stdout)' \
     ~/Development/.tmp/tool-cache pnpm
   ```

## Release process

devkit follows its own delivery method: integrate locally, run the full suite, push once.

1. Follow devkit's recorded delivery policy (`dev delivery`): update `VERSION` with the next CalVer version
   (`dev calver --next`). Do not edit `CHANGELOG.md`: each branch adds its lines as a fragment in `changes/` (see
   [changes/README.md](../changes/README.md)), and `dev release` on the release branch writes them into the new
   version's section and removes them. On the default branch, `dev release` refuses while a fragment is left.
2. Run the tests on both Pythons (see [Running the tests](#running-the-tests)), `dev docs check` and
   `dev diagram check docs/diagrams`.
3. Commit, then run what CI runs (`bin/dev ci --run`). It records the evidence that `dev install` and `dev push`
   check. Run `bin/dev install` to pin this tested commit for your hooks, then `dev doctor`
   and `dev agents test`; every check must pass.
4. Push the release branch once (`dev push`), open one PR (`dev pr create`), and watch its CI
   (`dev ci watch --wait --pr <n>`; an agent arms it as a Monitor or background command and names its task id).
5. Merge with `dev pr merge`, wait for the CI run on `main` (`dev ci watch --wait --pr <n>` follows the merge
   commit), and publish with `dev release`. It tags `vYY.MM.PATCH` on `main` and creates the GitHub release with the CHANGELOG section as its
   notes. Never a raw `gh pr merge` or `gh release create`, which skip those checks.
6. Verify what was published: download the source archive into an empty folder
   (`gh release download vYY.MM.PATCH --archive tar.gz -D <folder>`), compare it with the tag, and run its tests.
7. Developers update with `dev update`, which checks out the new release and pins it.

## Conventions

- Every source file starts with the copyright and license header (`//` comments in JavaScript):

  ```python
  # Copyright (c) 2026 Firefly Software Solutions Inc.
  # SPDX-License-Identifier: Apache-2.0
  ```

- Module docstrings explain purpose and safety rules; user-facing messages are short and actionable.
- Commit messages explain why, in the imperative; no AI attribution.

See also [Agent setup](agent-setup.md), [the security policy](../SECURITY.md), and [the CHANGELOG](../CHANGELOG.md).

## Qualify the generated security corpus

Run `python3 scripts/security_corpus.py --output <new external evidence directory>` with the workflow's
digest-pinned Semgrep 1.182.0 image. The scan lists its sources with git, so in a worktree, whose `.git` file points
into the main checkout's git directory, mount that shared directory too, read-only and at its own path, as the
workflow does (`git rev-parse --path-format=absolute --git-common-dir` prints it). The corpus generates 60 pipeline
files from all 49 templates and assembles the dashboard in source order. `--render-only` generates artifacts without
claiming scan coverage.

Before it scans, the corpus downloads the `p/default` rule pack from the Semgrep registry into the evidence folder as
`rules.yml`, and the manifest records where it came from, its SHA-256, and its rule ids; a pack with no rule fails
the run. The raw and the qualified scan both use that file, so the evidence names the exact rules that ran.
`--rules <kept rules.yml>` replays a scan with the rules an earlier run kept instead of the pack the registry serves
now.

The corpus runs the same Semgrep command as `dev sec scan`: serially (`--jobs 1`), with no per-rule time limit,
because Semgrep's taint analysis budget reads CPU time that parallel workers share. A scan may take up to 45
minutes, and the CI security job allows 60. The command keeps each rule id as the pack wrote it
(`--no-rewrite-rule-ids`), because Semgrep otherwise prefixes the ids it reads from a file with the file's folders,
and no disposition or left-out rule would match them. The manifest records the framework rules a scan left out
because no file imports their packages.

The manifest records source and artifact SHA-256 values, replacements, source order, scanner image and version,
the rules, commands, diagnostics, and the qualified verdict. Keep `manifest.json`, `rules.yml`, `raw.json`,
`raw.log`, `qualified.json`, `qualified.log`, and any `rescan-<n>` files; CI archives them as
`qualified-security-evidence` for 14 days.

Semgrep gives each function a fixed time for its taint analysis, with no option to change it, so on a busy machine a
scan stops in other functions each time. The corpus repeats the rules that ran out, on their files, in up to 20 more
scans. When the scanner names only the first of several rules, it runs the other taint rules to find the rest. A
function that one scan finished for a rule is analyzed for it; one that no scan finished fails the qualification. A finding of any scan counts, and the manifest lists every
rescan with its files, its rules (`rescan-<n>.yml`), and its report (`rescan-<n>.json`).

Qualification fails for missing inventory or replacements, any timeout that no rescan settles, unexpected scanner
errors, unreviewed findings, missing scan coverage for executable source/tests or generated artifacts, or source
addition, deletion, or content drift. Unexplained nonzero scanner exits fail too; raw exit codes 2 or 3 require
matching mapped syntax diagnostics.

Each accepted finding has a disposition bound to its exact rule, path, span, expression, context SHA-256, and
reason. Reviewed cases are the two dashboard highlight `RegExp` spans and `os.fchmod(..., 0o700)` on validated
private directory descriptors. The Python case binds to its exact function context, and permits no global rule
suppression.
A separate disposition covers the messaging test's intentional `os.chmod(outside, 0o755)` permission fixture,
bound to its exact rule, expression, method, class, and import context. It does not permit that mode in production.
A render-only result or incomplete scan is never a security pass.

The macOS job separately analyzes `templates/macos/DevKit.m` with Apple's Clang static analyzer. Run
`python3 scripts/security_corpus.py --native-output <external evidence directory>/native.json` on macOS to produce
the native receipt. It records the source and workflow hashes, compiler version, command, diagnostics, and exit
status. Analyzer warnings fail the check. The Linux corpus records this complementary gate; that declaration
does not prove the native analysis passed. Both required jobs must pass for the same release commit.
