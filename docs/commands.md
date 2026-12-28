# Commands

This page lists every `dev` command and option. `dev help` (or `dev -h`, `dev --help`) prints the grouped list of
every command, and `dev <command> -h` prints the options of one command. A test compares that list with the parser,
so a new command cannot ship without its line.

A `<query>` is a project id, a project name, a path, or part of an id. A path starts with `/`, `~`, or `.` and may be
any folder of the project; with a worktree's path the command works in that worktree and its branch. An exact id,
alias, or path wins over an exact name, which wins over a name or alias that starts with the query, then one that holds it.
When two or more projects match equally well and not exactly one of them is on this Mac, the command lists each match
with the command for it and exits with `2`: devkit never guesses.

Commands that fail print a reason on stderr and exit with a non-zero code: `2` for usage problems (an unknown or
ambiguous project, a bad argument, a missing `--why`), `1` for an operation that did not complete, `70` when devkit
itself failed (a short notice names the bug and any known detour; see [The bug registry](bug-registry.md)), and `130`
when you cancel a picker or press Ctrl-C. `75` means busy: another devkit process held the record the command needs,
or its disk is read-only or full, and the message names the record and what to do (see
[Troubleshooting › A record is busy or cannot be written](troubleshooting.md#a-record-is-busy-or-cannot-be-written)).

A `dev` command run from a folder that no longer exists (a scratch folder removed under the shell) changes nothing
and exits with `2`:

```text
dev task: the current folder no longer exists (it was removed)
  fix: cd into an existing folder and run it again
```

The hooks, `dev mcp`, and `dev prompt` are not affected: they keep working from a removed folder.

## Home

### `dev`

Prints the devkit wordmark with the tagline ("Every repo in its place. Every agent on the same page."), the version,
and a greeting. Inside a project it shows the project, its branch and state, and the last status block in two lines
(`last`: what was done, by which agent, and when; `next`: the next step). Then the workspace in one line (projects,
worktrees, live sessions, the last sync), how often agents followed the rules this week, and up to five items that
need attention, similar ones grouped, each with the command that fixes it.

```text
  Good evening.

  billing  acme/billing ────────────────────────────────────────────────────────
  feat/PROJ-142-invoice-export  clean
  last  added the CSV export and its tests (claude, 12 min ago)
  next  open the PR once the local suite is green

  Workspace ────────────────────────────────────────────────────────────────────
  14 projects · 6 worktrees · 2 live sessions · synced 3 min ago
  agents followed the rules in 97% of replies this week, 91% in the full format

  dev status · dev ls · dev dashboard · dev help
```

In a workspace with no projects yet, it shows the two ways to start instead:

```text
  Workspace ────────────────────────────────────────────────────────────────────
  No projects yet.
    dev new <name>              starts a project
    dev clone <owner/repo>      brings one in from GitHub
```

In a terminal narrower than 64 columns the wordmark becomes one line. With `DEVKIT_PLAIN=1`, without a terminal,
with `TERM=dumb`, or without UTF-8, it prints `devkit <version>` and the tagline in words; `NO_COLOR` keeps the
wordmark. See [Configuration › Environment variables](configuration.md#environment-variables).

## Projects

### `dev ls [--all] [--offline] [--names] [--json]`

The projects on this Mac: those with a checkout or a worktree here. One row per project, newest activity first: the
alias you type, the branch, your changes in words ("78 to push, 1 new file"), the checks of the branch (`✓`, `✗`, `…`,
or `–` when there are none), the number of worktrees, and the last activity. At 100 columns and wider the row also
shows the size and, when the alias differs, the repository name; an `owner/name` alias is shown whole, without the
name again. `●` marks a project a session is working in now, and
`!` one outside devkit's folder layout (`dev adopt` fixes it). A footer counts the portfolio projects that are not on
this Mac.

A name too long for its column keeps its repository name whole and shortens its owner, so two projects with the same
repository name stay apart: `acme-in…/widget` and `globex…/widget`. When two shortened names would still read the
same, both keep more of their end. `dev ls --all` shortens the portfolio's names the same way.

`dev ls` and `dev overview` inspect the repositories and their checkouts at the same time, and read each checkout
with one `git status`, which runs every time, so an edit shows at once. The answers that depend only on refs
(branches, last commits, commits to push, merged branches) are kept in `~/.local/state/devkit/cache/git/` until a
ref, a HEAD, or the git configuration changes; the hourly `dev sync` and `dev gc` read everything from git again.
Commit activity counts whole days, from midnight 30 days ago.

| Option | Effect |
| --- | --- |
| `--all` | Also list the portfolio projects that are not on this Mac, grouped by owner, with the `dev clone` command |
| `--offline` | Do not query GitHub; use cached PR data and skip the checks |
| `--names` | Print only the project ids, one per line (with `--all`, every project) |
| `--json` | The rows as JSON, with the portfolio projects that are not on this Mac |

### `dev go <name> [branch]`

Prints a project's path. `<name>` is an id, an alias, or part of a name (see `dev alias` for how names match). When
the match is not exact, a dim line on standard error names the project it picked (`kit → kit-consulting`). With a
`branch`, it prints the path of the project's managed worktree for that branch instead; part of the branch name is
enough when only one worktree matches, and otherwise it lists the worktrees and exits with code `2`. The `dcd` shell
function uses it.

```bash
cd "$(dev go widget)"              # what `dcd widget` does
cd "$(dev go widget login)"        # what `dcd widget login` does: the worktree of feat/login
```

### `dev alias [<alias> [<project>] [--move] | rm <alias>]`

Short names for projects, kept in the handoff repository (`aliases.json`) so every Mac and teammate shares them. Every
project has an alias: the repository name when no other project has it, or the one you set. `dev status`, `dev go`,
`dev open`, `dev wt new --repo`, `dev claude`, `dev codex` and `dev clone` accept an alias, and completion offers them.

| Command | Effect |
| --- | --- |
| `dev alias` | The aliases of the projects on this Mac and every alias the team set: `ALIAS`, `PROJECT`, `SET BY` |
| `dev alias <alias> [<project>]` | Give the project (default: the one you are in) this alias; it replaces the one it had |
| `dev alias <alias> <project> --move` | Take an alias that another project has |
| `dev alias rm <alias>` | Remove an alias you set; the project gets its repository name back |

An alias uses lowercase letters, digits, `.`, `-` and `_`, starts with a letter or a digit, and has at most 40
characters. It cannot be another project's alias (unless you pass `--move`) or another repository's name.

A name matches projects in this order, ignoring case: an exact id, alias or path; an exact repository name; a name or
alias that starts with it; one that contains it. The first level with a match decides. Within it, one match wins, or
the only match on this Mac. Otherwise devkit lists the matches, each with its command, and exits with `2`: it never
guesses.

### `dev status [<name>] [--all] [--json]`

The project you are in, or `<name>`, in the order of its questions:

1. **Needs you:** what is open for you now, or `✓ Nothing needs you right now.` A crew decision waiting for you, a
   crew question to the tech lead nobody answered yet (with its `dev crew answer` command), a project outside devkit's
   folder layout (with its `dev adopt` command), a handoff repository whose last commit or push failed (with
   `dev sync`), and work at risk. The last status block's You bullet is not repeated
   here: it may be done already. A question or decision of another session's run shows with that run's session,
   `M3@9448c4d0`; one of your own session's run keeps its bare id, `M3`. A run that ended lists none. An open
   escalation between agent sessions shows its question and options, and the line you type in any agent session to
   settle it, such as `settle E-7k2m9xq4: A` (see [Sessions on one Mac](sessions.md)).
2. **Right now:** the checks of the branch or its open PR, the crew members working now (role, name, and what their
   step does, never its code), and the plan's steps done and time left while a run works. A run works while it or one
   of its crew reported in the last 30 minutes. A **Tasks** row warns when the project's Now holds more than five open
   items, with how many are being worked on.
3. **Sessions:** the agent sessions of this project that are live on this Mac, one row each with its agent, short id,
   branch, state, and run (yours marked `this session`), and how many more run on this Mac, as in
   `Sessions · 2 here, 1 more on this Mac`. Then, when there are some, **Overlap** rows for another session in this
   checkout, on this branch, in another worktree of this repository, or on the branch of a work item you hold
   (warn-level ones in amber); **Claims** on the project with the holder, the time it holds until, and its quoted
   reason; **Asked**, your questions to other sessions that wait for an answer; and **Inbox**, your unread messages
   (`2 unread from Codex @0199a213: dev session inbox`). Outside a project, it lists every live session.
4. **Last update:** the latest status block, whole: who and when, its title, Done, Check, and Next. It names the
   worktree or copy it came from when that is not the one shown. When devkit kept a status for this session, it shows
   that one, as `Last update from this session`; another session's is labeled with its agent and short id, such as
   `Last update from Codex session @0199a213`.
5. **Branches:** where each branch lives, one row each (the first eight; `dev branch ls` has them all): local only
   or local plus its remote, ahead and behind its upstream, how far it is from the default branch, its backup, its
   embargo, its pull request, and its linked task. A branch with commits that exist only on this Mac, older than
   `backup.after_minutes` (30), reads `not backed up` with the reason.
6. **Details:** the branch in words, the last commit, worktrees, the folder, the handoff note and the project's
   commands.

```text
Branches
  release/26.11.3        local only      ↑209 · 209 ahead of main · not backed up: 209 commits only
                                         on this Mac, oldest commit 7 h ago
  feat/dashboard-server  local only      merged into release/26.11.3 · nothing to back up
  main                   local + origin  ↑0 ↓0 · default branch · nothing to back up
```

Text wraps at the terminal width, or at 100 columns in a wider one, under its column; nothing is cut. Outside a
project it shows what needs you across this Mac's projects, then the projects (the `dev ls` table).

| Option | Effect |
| --- | --- |
| `--all` | Also the project's tasks (Now, Next, Later) and plans |
| `--json` | The same data as JSON, for tools |

### `dev clone <owner/repo | host/group/repo | url | name>`

Clones into the canonical path and prints it. GitHub shorthands go through `gh repo clone`; everything else goes
through `git clone`. The new repository is marked trusted in Codex and gets a handoff note. A bare name or alias of a
portfolio project (`dev ls --all` lists them) clones that project.

```bash
dev clone flyquery                             # a portfolio project, by its name
dev clone acme/widget                          # → ~/Development/acme/widget
dev clone git@gitlab.com:group/sub/svc.git     # → ~/Development/gitlab.com/group/sub/svc
dev clone gitlab.acme.io/team/api              # → ~/Development/gitlab.acme.io/team/api (https)
```

If the path already exists, it prints the path, warns, and exits with `0`.

### `dev new <name> [--github [--owner OWNER] [--public]] [--no-git]`

Without `--github`, creates `~/Development/_local/<name>` with `git init -b main` (or a plain folder with `--no-git`).
With `--github`, creates `OWNER/<name>` on GitHub (private unless `--public`, with a README) and clones it into the
canonical path. `--owner` defaults to you.

### `dev adopt <path>`

Moves a repository that is not at its canonical path:

1. Refuses (exit `3`) while any process works in the repository or its worktrees. Close those sessions and shells
   first.
2. Moves worktrees placed outside the repository to `~/Development/.worktrees/<project id>/<name>`
   (`git worktree move`).
3. Moves the main checkout (with any nested `.claude/worktrees`) to the canonical path and runs
   `git worktree repair`.
4. Moves the matching Claude Code history folders in `~/.claude/projects`, so `claude --resume` keeps working.
5. Trusts the new path in Codex, logs the move, and syncs. It exits with `0` once the move is done, even when the
   handoff push or commit fails: it then says `not all handoff changes reached the remote` or `the handoff changes
   were not committed`, and the next `dev sync` tries again.

Restart Claude Desktop and Codex app conversations that were opened at the old path from the new path.

### `dev open [<query>]`

Opens the project in the configured `editor` (default `code`).

## Portfolio

These commands read and write the handoff repository. [Teams and machines](teams.md),
[Initiatives](initiatives.md), and [Progress and communication](progress-and-communication.md) explain the model
behind them.

### `dev dashboard [--no-open | --status | --stop | --export FILE | --path]`

Starts the dashboard server in the background, or reuses the one that runs already, and opens the live command center
in your browser with a one-time sign-in link. The server listens on `127.0.0.1` only, reads only, and stops by itself
after `dashboard.idle_minutes` (30) with no open page. A server from an older devkit version is replaced. See
[Dashboard](dashboard.md).

| Option | Effect |
| --- | --- |
| `--no-open` | Starts or reuses the server and prints the one-time link (valid once, within 60 seconds) instead of opening the browser |
| `--status` | Whether a server runs: its address, pid, devkit version, snapshot number, open pages, and start time. Exits with `1` when none runs |
| `--stop` | Stops the running server (only a devkit dashboard process) |
| `--export FILE` | Writes a static, self-contained copy of the page to `FILE`, without a server |
| `--path` | Writes the static copy devkit keeps (`~/.local/state/devkit/dashboard/index.html`) and prints its path |

### `dev overview [--json] [--days N] [--all]`

The portfolio digest for you and your agents: every initiative (status, priority, progress bar, milestone, due date,
member projects, task counts, Now tasks), then every project (status, priority, live sessions, purpose, the latest
status, its branches when some are not backed up or embargoed, Now tasks, open task count, the last session line),
then the items that need attention. The heading counts the branches not backed up across the portfolio; `--json`
gives each project's `branches` as `{total, not_backed_up, embargoed, waiting}`.

| Option | Effect |
| --- | --- |
| `--json` | Machine-readable output for agents and scripts |
| `--days N` | Window for the commit count of each project (default 7) |
| `--all` | Also list archived projects and initiative members that are not cloned on this Mac |

### `dev standup [--days N]`

What happened in the last `N` days (default 1), per project: tasks completed, your commits, session lines, and the
current Now tasks.

### `dev initiative [new | add | rm | ls | show]`

Cross-project initiatives. See [Initiatives](initiatives.md).

| Command | Effect |
| --- | --- |
| `dev initiative` · `dev initiative ls` | Table of initiatives: status, priority, progress, milestone, due date, number of projects, open tasks |
| `dev initiative new <slug> [--title "…"] [--projects a/b,c/d]` | Creates `initiatives/<slug>/README.md` from the initiative template, with one workstream per member project |
| `dev initiative add <slug> <project>` | Adds a member project (and its workstream heading) |
| `dev initiative rm <slug> <project>` | Removes a member project |
| `dev initiative show <slug>` | The initiative: progress and where it comes from, milestone, due date, goal, every member with status and progress, and the Now tasks |

Run `new`, `add`, and `rm` from `~/Development`, not from inside a project session: membership is a portfolio decision,
so ask the developer first.

### `dev task [-p PROJECT | -i SLUG] [--all] [<verb> …]`

Work items of the project you are in, of another project with `-p`, or of an initiative with `-i`. Without a verb
(or with `ls`) it lists the open items in board order (Now, then Next, then Later; high priority first; oldest first).
Each item shows its number and its id. `--all` lists every done item instead of the last five.

`-p` and `-i` work before or after the verb. The examples put them after it:

```bash
dev task done T-fy3k2m9q1ab -p acme/billing
dev task add "Agree on the event schema" --now -i payments
```

A `<selector>` is an id (`T-…`, `F-…`, `B-…`, `S-…`, or a unique prefix), a number from the list, or a unique part
of the title. `show` and `history` also find a closed item by a part of its title; when the part fits more than one
item, they list each one with the command that shows it. Agents use ids. A number counts only in the list `dev task`
last showed you, for 30 minutes, and while the open items are still that list. devkit refuses the number once an
item was closed, added, or moved. The refusal names the id the number had and the one at its place now; see
[Work states › Numbers and ids](work-states.md#numbers-and-ids). Every write prints its item, as
`✓ done T-… “<title>”`. See [Teams and machines](teams.md) for locks, versions, and the changelog.

| Verb | Effect |
| --- | --- |
| `add <title> [options]` | Creates a work item (see the next table) |
| `start <selector> [--why]` | Claims the lock (8 hours by default), pushes it at once, and moves a todo item to Now as doing. Run in the project's checkout on a work branch, it links the branch (`branch:<name>` in the item's links, in the private handoff), so the branch map shows the task without its id in the branch name. The lock is renewed only while one of your live sessions is on that branch; otherwise it runs out and the item goes back to todo |
| `claim <selector> [--why]` | Same as `start` |
| `release <selector> [--why]` | Gives the lock back; the item returns to todo |
| `done <selector> [--why]` | Marks the item done and releases the lock |
| `block <selector> --why "…"` | Marks the item blocked |
| `unblock <selector> [--why]` | Back to work: todo, or doing while the item is still claimed |
| `cancel <selector> --why "…"` | Cancels the item and clears its lock |
| `reopen <selector> --why "…"` | Puts a done or cancelled item back to todo, for an item closed too early; refused on an open item |
| `move <selector> --to now\|next\|later --why "…"` | Moves the item between buckets |
| `edit <selector> [--title "…"] [--body-file FILE] [--priority high\|normal\|low] [--due YYYY-MM-DD] --why "…"` | Changes the title, the description, the priority, or the due date |
| `delegate <selector> --to LOGIN [--why "…"] [--due YYYY-MM-DD] [--no-copy]` | Assigns the item to a teammate, releases your lock, prints the message to send, and copies it to the clipboard |
| `link <selector> --to SLUG --why "…"` | Counts a project task toward an initiative (adds the link `initiative:<slug>`) |
| `show <selector>` | The item's fields, its description, and its history |
| `history <selector>` | The item's changelog only |
| `reconcile [--apply] [--json]` | Reports the stale items of a project: doing without a lock, open although their branch is merged into the default branch on `origin` (by a merge commit, a squash or rebase merge of its PR, or a fast-forward, after the item was linked to it), and the same title more than once. It changes nothing; `--apply` closes the items of merged branches (done, the merge commit as evidence) and sends doing items without a lock back to todo, in one commit. See [Teams and machines › Shipped and stale items](teams.md#shipped-and-stale-items) |
| `ls` | The open items (the default) |

Options of `dev task add`:

| Option | Effect |
| --- | --- |
| `--now` · `--next` · `--later` | The bucket (default Next) |
| `--type task\|feature\|bug\|spike` | The kind of work; the id starts with `T-`, `F-`, `B-`, or `S-` and the description uses that type's template |
| `--priority high\|normal\|low` | Priority (default normal) |
| `--due YYYY-MM-DD` | Due date |
| `--why "…"` | Why the work exists; recorded in the changelog and filled into the template |
| `--done "…"` | An acceptance criterion; repeat it for more than one. Fills the template's `Done when` checklist |
| `--claim` | Claims the new item at once |
| `--body "…"` | Your own description instead of the template |
| `--no-template` | No description at all |

`--why` records the reason in the item's changelog and in its commit. `edit`, `move`, `block`, `cancel`, `reopen`,
and `link` refuse to run without it. Changing an item that someone else holds an unexpired lock on
is refused; coordinate with them or wait for the lock to expire.

When a project's Now holds more than five open items, `add --now` and `move --to now` print a warning with how many
are in Now and how many are being worked on. They refuse nothing.

### `dev note set <key=value> … [-p PROJECT | -i SLUG]`

Sets metadata in the frontmatter of a project note (or of an initiative note with `-i`).

| Key | Values |
| --- | --- |
| `status` | `active` · `paused` · `blocked` · `done` · `archived` |
| `priority` | `high` · `normal` · `low` |
| `milestone` | Free text |
| `due` | `YYYY-MM-DD` |
| `tags` | Comma-separated, `tags=payments,api` |
| `progress` | `0`–`100`, a manual value that overrides the progress computed from tasks; empty to compute it again |

Initiatives also accept `title`, `owner`, `projects` (comma-separated) and `source`.

```bash
dev note set status=blocked priority=high
dev note set milestone="Refunds live" due=2026-12-15 -i payments
```

### `dev plan [new | revise | approve | supersede | ls] [-p PROJECT | -i SLUG]`

Versioned plans and specs in `plans/<scope>/`. See [Templates](templates.md#plans-and-specs) and
[Teams and machines › Versioned plans](teams.md#versioned-plans).

| Command | Effect |
| --- | --- |
| `dev plan new "<title>" [--kind plan\|spec\|spike\|bugfix\|adr]` | Creates `plans/<scope>/<date>-<slug>.md` from the template of that kind (default `plan`), at version 1, status draft |
| `dev plan revise <file> --why "…"` | Records a change: bumps the version, logs who, when, why, and the size of the change, and commits. A plan written without devkit (for example by Superpowers) is adopted into the format on its first revision |
| `dev plan approve <file> [--why "…"]` | Sets the status to approved and records a version. `revise`, `approve` and `supersede` also take the plan's id (`P-…`, as `dev plan ls` shows it) or its path in the handoff repository (`plans/…`) instead of its file, from any folder |
| `dev plan supersede <file> --why "…"` | Sets the status to superseded and records a version |
| `dev plan` · `dev plan ls` | Every plan (or the plans of `-p` / `-i`): id, status, version, title, path, and `✎ needs dev plan revise` when the body changed without a revision |

### `dev team [--hours N]`

Who is working on what: one entry per developer and machine that published presence in the last `N` hours (default
24), with its live sessions (agent, project, branch, latest status) and the locks it holds. A machine shows as
`user@<machine id>`, such as `ana@m-0a1b2c3d`, never by its hostname, which often names the person, and a Mac
renamed by macOS shows once (see
[Teams and machines › Machine identity](teams.md#machine-identity)). Each machine publishes its own presence file
when it syncs. A line under a machine says when it runs an older devkit than this Mac.

A presence file is another person's text. `dev team`, and `dev progress` when it lists another machine's run, print
each of its fields as plain text on its own row: control characters (terminal escape sequences, carriage returns,
DEL) and bidirectional controls are removed, and a tab or line break becomes a space. A field that looks garbled,
such as `]0;owned`, is the visible rest of an escape sequence that was removed. To see the file as written, read
`presence/<user>@<machine id>.json` in the handoff repository.

### `dev flow [map | size | check | decisions | change | promise | topic]`

How much process this session's run needs, the stage it is in, and what the crew must remember. See
[The crew › How work flows](crew.md#how-work-flows).

| Command | Effect |
| --- | --- |
| `dev flow` | The run's size and stage, what the architecture gate still misses, and each step of code that began before it |
| `dev flow map [--age]` | Writes the architecture of an existing project as its code shows it, in `plans/<project>/architecture-as-found.md`, and lists the questions the code cannot answer. Another run reads the code again and keeps the answers. `--age` only says how many commits the map is behind; exits 1 without a map |
| `dev flow size <fix\|feature\|product> --why "…" [--risk <list>]` | Changes the size, with the reason in the run's history. From then on a product run holds steps of code that have not started |
| `dev flow check <file>… [--tests <dir>] [--json]` | What a map, decisions, architecture, differences, alignment, or gate document lacks, read from the fields and tables of devkit's templates. For a spec, the trace from each acceptance criterion (`<KEY>-AC-<n>`) to the tests that name it: each criterion no test names, each id in the tests that no spec of the project defines, and, as a warning, each bare `AC-<n>`. A criterion marked `(second release)` or later is deferred. The tests are read below `--tests`, by default the repository of the current folder; the project's specs are the spec's folder, or the project's plans folder when the spec is in it. `--json` gives each document's findings, warnings, and trace: each criterion with its tests (path and line) and its state (`traced`, `untraced`, `deferred`, `unknown`, `bare`). Exits 1 when something is missing; a warning alone exits 0 |
| `dev flow decisions <file>` | Names the run's decisions document. Later briefs name it, and the gate needs it |
| `dev flow change "<how you understood it>" [--steps <a,b>]` | Sends one correction to each member at work, or to those on the steps named. Refused until the decisions document's text changed |
| `dev flow promise "<what is ready>" --step <step>` | Tells the developer once, when the step ends with a ✓; when a review follows the step, when that review does |
| `dev flow topic` | The topics the developer closed in this project |
| `dev flow topic close "<topic>" --words "<a, b>" --said "<their words>"` | Closes a topic: `dev crew ask --decision` refuses a question or an option with one of the words, whole and in any case, in every session of the project |
| `dev flow topic reopen <id> --why "<their words>"` | Opens it again; the file keeps both lines |

### `dev progress [start | step | add | assign | begin | reopen | skip | block | done | show | history | time]`

Live progress of long agent work, with active time, a critical-path ETA and a plan that stays true. See
[Progress and communication](progress-and-communication.md).

| Command | Effect |
| --- | --- |
| `dev progress start "<goal>" [--plan "a=30m; b=1h after a [backend]; c"] [--estimate 2h] [--steps N] [--mode guided\|auto] [--size fix\|feature\|product] [--risk <list>] [--replace --why "…"]` | Starts a run for the current session. While the session's run is live, a second start is refused: finish it with `dev progress done`, or replace it with `--replace --why "…"`, which keeps the reason in the new run. Each plan step can carry an estimate, the steps it waits for, and its kind of work in brackets: an id from `dev crew raci`, which decides the RACI check and the approver ([The crew › Kinds of work](crew.md#kinds-of-work-and-the-raci)); an unknown id is refused. Steps without an estimate share what `--estimate` leaves. `--mode` sets who takes the developer's decisions ([The crew](crew.md#guided-or-automatic)). `--size` sets how much process the work gets, and `--risk` (money, permissions, personal-data, legal, deletion, public-contract) raises it one step ([The crew › How work flows](crew.md#how-work-flows)); a run that replaces another keeps its size. In a product run, each step declares its kind of work, and without `--plan` the plan is the stages up to the architecture gate. Prints how long similar runs took here |
| `dev progress step "<what finished>" --check "<evidence>" [--step <n or name>] [--next "…"] [--force]` | Closes the running step (or the one named) with its evidence, and prints the update, which is the status block with the plan under it, then the exact change made. Refused when the description does not match the step, a crew member still owns it, or its dependencies are open; `--no-check` when there is nothing to verify. The tech lead's step closes done whatever its Check says, `⚠` and `✗` included, and the Check is kept in the step's history (`dev progress history`). A crew member's `--step <its step> --check "…"` closes that step at once, by the rules of its end: done with a ✓ Check, otherwise unverified. Without `--step`, a member's record closes its lane's only running step; with two or more running it is refused, and with none it prints ⚠ and closes no step. The member works on, and the line shows ✓ only when a step's state changed: it says which step closed, names a step that joined the lane, or says why nothing changed. A review step stays running and ends with the member's report, done only when the crew gates pass it. A member's `--step` on a step its lane does not hold, on a step still queued for its lane, or on its own step without `--check` exits 2, records nothing, and says what to do |
| `dev progress step "<what finished>" --check "<evidence>" --approves "api, screens"` | The step's Check is also its verdict on the finished steps it names: `✓` approves them, `✗` or `⚠` sends them back. Refused, whole, when a named step is not done (an unverified one excepted, below), has no kind of work, was done by the same member in any of its versions, or is approved by someone else in the RACI. A `✓` on a step that ended unverified also closes it, and the command says why it was unverified; a `✗` or `⚠` on one is refused, and the tech lead reopens it. A verdict given before the step last ended unverified closes and approves nothing. The tech lead's verdict counts at once. A crew member's is checked at once and counts at the end of its lane, only when the crew gates pass its report without a finding ([The crew › Kinds of work](crew.md#kinds-of-work-and-the-raci)) |
| `dev progress note "<what is happening>" [--next "…"] [--step <n or name> --check "<evidence>"]` | An update while a step is still running: recorded and printed as the status block (Check `–` the step is still running), and no step changes state. From a crew member, it stays in its lane. `--step` with `--check` keeps partial evidence on a step that is not finished: the step stays as it is, and the crew gates count it as the member's recorded step. A crew member's goes on a step its lane holds; for another step it stays in its lane |
| `dev progress add "<name>=<estimate> [after …] [<id>]" [--why "…"]` | Adds a step found during the work; add it when it starts. `[<id>]` declares its kind of work, as in a plan. Each quoted spec is a step (`dev progress add "a=5h [security]" "b=2h [testing]"` adds two), and so is each part between `;`; a step name that still holds an estimate (`a=5h b`) is refused. From a crew member, the step goes to its own lane |
| `dev progress assign <step> --to <member> [--scope "<globs>"] [--activity ID] [--why "…"]` | Hands a step to a crew member; its time is that member's, and an edit outside the scope gets advice in the member's context. A working lane of that member that runs no other step takes it at once, a member resumed with `SendMessage` included, so the lane gets the step's scope and its report closes it. Otherwise the step keeps its assignment and waits: the member's one working lane takes it when it frees, oldest assignment first, with its scope. With two or more working lanes, none takes it by itself; `--to "<launch description>"` binds it to one lane; when that lane has already ended, the tech lead gets a notice: the step waits for that lane's resume, or the member's next launch takes it. A `--scope` whose entries all start with `+` or `-` (`"+docs/api.md,-lib/old/**"`) changes the scope the step has. A glob that starts with `!` leaves files out (`"identity/**,!identity/tokens.py"`). `--activity` declares the step's kind of work (an id from `dev crew raci`, such as `backend` or `ux`), so the RACI check and the approver do not depend on the language of the step's name. Refused when the crew's RACI does not make that member Responsible for the step's kind of work, unless `--why` gives the reason, which is recorded. A review step is refused, with no `--why` override, for a member whose lane ran a step it follows, directly or through other work and across reopens, and for a label that names no crew member |
| `dev progress begin <step>` | Starts a step in parallel with the running one. A step of a member who works starts in that member's free lane, and is refused when none takes it; any other is the tech lead's, until a launch of its member names it; the tech lead's next `dev progress step` without `--step` closes that step or nothing. Refused for a step that is already done or skipped, with the line that adds your evidence to it (`dev progress note "…" --step "<step>" --check "…"`, or `dev progress confirm` when its dependencies were reopened) and the `dev progress reopen` line that works on it again; refused too while its dependencies are open, and while the step waits for a decision the developer has not answered, with the `dev crew decide <id> "<answer>"` and `dev crew withdraw <id> --why "…"` lines; the decision and the step stay as they were. A member's blocked step goes back as an answer returns it: to its lane when that lane is free, else first in that lane's or its member's queue |
| `… --verbose` on `add`, `assign`, `begin`, `reopen`, `skip` and `confirm` | Prints the whole plan after the change. Without it, these commands print the steps the change touched and one line with the run's progress |
| `dev progress reopen <step> --why "…"` · `dev progress skip <step> --why "…"` · `dev progress confirm <step> --why "…"` | Undoes a wrong close, skips a step on purpose, or confirms a step whose dependencies were reopened and closed again. A reopened step keeps who did its work, and the `--approves` verdicts members still hold on it are dropped, with a notice to each member still at work. The steps that used it get a recheck flag ([Work states › Steps](work-states.md#steps)) |
| `dev progress block "<why>" [--next "<what is needed>"]` | The run is blocked; prints the update and sends a desktop notification |
| `dev progress done "<outcome>" [--why "…"]` | The run is finished; refused while steps are pending, decisions wait, or an Accountable member has not approved the work they own. `--why` ends it without that approval and records the reason. Records the active time against the estimate and sends a desktop notification. The messages to you that nobody acknowledged close with the run, so they stop coming back, and it names them; `dev crew read` still shows each one |
| `dev progress show [--state <state>]… [--step <text>] [--json]` | The plan's steps with their number, state, owner, and what each waits for; only those in a state, or whose name holds a text. `--json` gives a script every field, so nobody reads the state files |
| `dev progress history [--step <text>]` | Every step change: when, from → to, by whom (the tech lead (Morpheus), a crew member, devkit), why |
| `dev progress` | Every run of the last 12 hours on this Mac, this session's run first and then the others, newest first, and the runs of other machines from their presence |
| `dev progress time [--days N] [-p PROJECT]` | Same as `dev time` |

Estimates accept `45m`, `1h30m`, `2h`, or a number of minutes. Inside a subagent, `dev progress start`, `step`, and
`add` write to that subagent's own lane (the hooks pass its id), never to the main plan; `assign`, `begin`, `reopen`,
`skip`, `done`, and `start --replace` change the main plan and are refused there. Run them as a command of their
own: inside `&&`, a pipe, `$(…)`, or a redirect, devkit may not place them in the right lane, and the hook says so.
devkit records every shell call with the
agent that made it, and a command is the tech lead's (Morpheus's) only when such a call holds it as typed. The tech lead types these
commands too: through a script or another shell, they are refused (see [The crew › Who is
calling](crew.md#who-is-calling)).

### `dev time [--days N] [-p PROJECT]`

How long things take, over the last `N` days (default 7): turn length (median, p90, longest), how accurate past
estimates were and the factor that corrects new ones, subagent durations, the slowest commands by total time, and the
runs in progress. Without `-p`, a **Hooks** section follows: for each hook event of this Mac, its runs, the median
(P50), the time 95 percent of runs stay under (P95), and the longest run, beside the time limit the agent gives that hook, and how many
runs skipped bookkeeping to keep to it (see [Agent setup › The hook time budget](agent-setup.md#the-hook-time-budget)).
Hook times belong to this Mac, not to a project, so `-p` leaves the section out.

```text
  Hooks (time per run) ─────────────────────────────────────────────
  EVENT           RUNS  P50     P95     LONGEST  LIMIT  SKIPPED
  ──────────────  ────  ──────  ──────  ───────  ─────  ───────
  post-tool       40    0.30 s  0.51 s  0.53 s   10 s
  pre-tool        40    0.28 s  0.41 s  0.41 s   15 s
  stop            12    1.23 s  2.10 s  2.10 s   10 s   1
  subagent-start  6     1.16 s  2.56 s  2.56 s   10 s
```

### `dev report [--days N] [-i SLUG] [-p PROJECT] [-o FILE]`

A status report in Markdown for the team or for management, built only from the handoff repository: a summary table,
then per initiative its health with the reason, progress, milestone, due date, owner, goal, what was done in the
period and by whom, what is in progress, what is next, blockers, and risks, and who worked on it; then the projects
outside initiatives. `--days` sets the period (default 7), `-i` or `-p` limits it to one initiative or project, and
`-o` writes it to a file. The health rules are in
[Progress and communication › Status reports](progress-and-communication.md#status-reports).

### `dev handoff-import <staging> --slug SLUG [--dry-run]`

Adopts an older handoff or program repository as an initiative, from a prepared staging folder. `--dry-run` prints
what it would import. The import commits through the same guards as `dev sync`, under the handoff repository's lock,
so a file over the handoff size limit or a team policy file no Mac could load stays on this Mac; when the repository
is busy, it commits nothing and leaves its files to `dev sync`. A `docs.txt` line whose path could leave the
initiative's `docs/` folder (a `..` part, a leading `/`, a backslash, `?`, `#`, `%`, or a control character) is
skipped and named. The staging format is in [Initiatives › Adopt an existing handoff
repository](initiatives.md#adopt-an-existing-handoff-repository).

## The crew

devkit's specialist agents. See [The crew](crew.md).

### `dev crew [graph | raci | rules | show | brief | route | delegate | decline | next | owner | ask | answer | inbox | read | ack | mode | decide | decisions | set | history | sync]`

| Command | Effect |
| --- | --- |
| `dev crew [--json] [--latest]` | The roster, and in a session with a run: who is working now, the steps assigned to each member, open messages and decisions, and the mode. `--latest` reads the most recent running run on this Mac instead of this session's; `--json` prints the roster and the live state |
| `dev crew graph [--global \| --latest] [--all] [--mermaid \| --json]` | The live sessions as graphs, each with its tech lead (Morpheus), the run's steps with their state, owner, kind of work, and the steps each waits for; the crew lanes and nested subagents; the work items the run tracks; decisions waiting for the developer; approvals owed; and open messages. Inside a project it draws that project's live sessions, yours first; outside one, or with `--global`, every live session on this Mac, under a header that says it is the global view. Ids of another session's decisions and messages carry that session (`D1@5e1f0a2b`). A lane shows once, under the step it works now, in the state `dev crew owner` reads (working, stale, or ended), with its time on that step; a step it finished before names it done. Skipped steps fold into one line; `--all` lists them. `--latest` draws only the most recent running run; `--mermaid` prints one Mermaid flowchart, a subgraph per session, that renders on GitHub; `--json` prints `{view, project, caller, sessions}`, each session as its nodes and edges (with `--latest`, that one graph) |
| `dev crew raci [<work> \| <member> \| "<task>"] [--markdown]` | Who does (R), approves (A), is consulted on (C), and is informed about (I) each kind of work, as one table. With a kind of work, its row; with a member, what they do, approve, and are consulted or informed on; with a task, the kind of work it reads as, and its row. `--markdown` prints the whole matrix as a Markdown table |
| `dev crew raci <work> --set "R=tank A=seraph C=… I=…" --why "…"` | Changes one row of the RACI for the whole team, recorded in the handoff repository with who and why |
| `dev crew rules` | Every crew rule, the devkit check that enforces it or the advice that tells the agent, and its state (enforced, advised, planned, or guidance). Exits with `1` when a rule's check is missing |
| `dev crew set <member> <field> "<value>" --why "…"` | Changes a member's definition for the whole team (`name`, `title`, `role`, `summary`, `goal`, `skills`, `procedure`, `tools`, `tier`, and the other fields), recorded in the handoff repository. List fields take `"a; b; c"`; `procedure` takes JSON. The members get it in their briefs; Codex roles with `dev install --only codex` |
| `dev crew history` | The team's changes to the crew and the RACI, newest first: what changed, who changed it, and why |
| `dev crew show <name>` | One member: role, personality, when to use it, skills, tools, model tier, keywords |
| `dev crew brief <name> "<task>" [--scope "<globs>"] [--step <step>] [--activity ID]` | A ready brief for the Agent tool or `spawn_agent` and the exact launch line for Claude Code and Codex. `--step` links the lane: a step nobody was given yet is assigned to the member first, with the RACI and scope checks of `dev progress assign`, so the launch holds it, and when that assignment is refused it prints no brief and says why. A step that is the member's already reads `“<step>” is <member>'s: the launch takes it`, and one given to someone else prints the `dev progress assign` command that gives it to this member. The brief's record command names the step (`dev progress step "…" --step "<step>" --check "…"`). `--activity` declares the task's kind of work, which picks the brief's skills, knowledge, and known pitfalls in any language; without it, the member's Responsible kind of work decides |
| `dev crew route "<task>" [--files a,b]` · `dev crew route --plan [--apply]` | The best members for a task, with scores and reasons; or a member for every unowned plan step |
| `dev crew delegate "<task>" [--to <name>\|auto] [--scope …] [--after <step>] [--estimate 30m] [--files a,b]` | A step for another member, with who asked; joins a working member's lane, or waits for the tech lead (Morpheus) to launch it. The whole task is checked for secrets before anything changes, and a notice that cannot be sent, such as one holding a secret, refuses the whole command, with nothing saved |
| `dev crew decline "<step>" --why "…"` | Hands a delegated step back to the tech lead (Morpheus). A notice that cannot be sent, such as one holding a secret, refuses the whole command, with nothing saved |
| `dev crew withdraw <id> --why "…"` | Closes a pending decision that no longer applies (tech lead only): frees the step blocked on it, tells the asking member, and records why. It is never the developer's answer. The whole reason is checked for secrets before anything changes, and a notice that cannot be sent, such as one holding a secret, refuses the whole command, with nothing saved |
| `dev crew next` | Ready to launch (with the commands), queued until a slot frees, waiting and why, and who is busy |
| `dev crew next --first <step> --why "…"` | The tech lead (Morpheus) launches that step ahead of the order; the reason is recorded and audited. Both options are required |
| `dev crew owner <path>… [--json]` | Who holds each file before you edit or assign it: the crew member, their run and session, their step, their lane state (working; stale when its session's process is gone or it has been silent for `progress.stale_agent_minutes`; ended when devkit or Claude Code saw it end) and last activity, and what to do (wait, `dev crew ask --to <id> "…"`, or nothing when the holder ended or is stale). It decides exactly as the edit check does. Exits with `1` while a working member holds a path, `0` when every path is free. Reads only |
| `dev crew ask [--to TARGET] [--pending-launch] TEXT` · `dev crew answer REF TEXT` | Sends up to 65,536 UTF-8 bytes. Choose positional text, `--text-file PATH`, or `--stdin`; `--request-id KEY` makes retries idempotent. A recipient must resolve to an exact native lane; `--pending-launch` binds once to the next unique launch |
| `dev crew inbox [--all] [--cursor TOKEN] [--json]` | Paged preview index with stable references; no acknowledgment |
| `dev crew read REF [--cursor TOKEN] [--json]` | Redacted body pages, each serialized to at most 6,144 bytes; follow `next_cursor` until `complete`. Includes digest, generation, total bytes, offset, and optional answer reference |
| `dev crew ack REF --sha256 DIGEST --generation N` | Acknowledges the exact fully read body; never answers or approves |
| `dev crew ask --decision "<question>" --options "A: <choice> \| B: <choice>" --recommend A [--class take\|tell\|show\|mine] [--why "<reason>"] [--approves "api, screens"]` | A decision point. `--class` says who takes it, and a feature or product run requires it: auto takes `take` and `tell`, and leaves `show` and `mine` to the developer. A question about a topic the developer closed is refused. The shape: a question of at most 600 characters, 2 to 4 options of at most 300 characters each with its letter, and the recommended one (refused otherwise, with the corrected command). Auto records the recommendation as automatic; guided waits for the developer's answer ([The crew › Guided or automatic](crew.md#guided-or-automatic)). `--why` (at most 600 characters) is shown beside the question. `--approves` names the finished steps the developer's answer approves, checked against the plan |
| `dev crew mode [guided\|auto\|inherit]` · `dev crew decide <id> "<answer>"` · `dev crew decisions [--pending] [--ask [<id>…] [--json]]` | Shows effective mode and origin, sets a run override, or restores configuration inheritance. Default is auto. `decide` records the developer's answer in its own session. `decisions` shows who answered each one; `--ask` formats pending decisions as question dialog calls. See [The crew](crew.md#how-the-tech-lead-asks-you) |
| `dev crew sync [--check]` | Regenerates the Claude Code agents from `config/crew.json` |

## Lessons

Learn from mistakes: blameless lessons in the handoff repository, recalled before the work they apply to, measured by
exposure and observed repeats, and turned into automation. The guide is [Lessons](lessons.md).

### `dev lesson [add | anchor | ls | show | recur | prevent | supersede | retire | restore | release | scan | review | lint | eval] [-p PROJECT | -i SLUG | --global]`

The scope is the project you are in (or `-p`), an initiative (`-i`), or `--global`. `<lesson>` is an id, a unique
start of one, or words of a title.

| Command | Effect |
| --- | --- |
| `dev lesson add "<title>" --cause "…" --prevent "…" --happened "…"\|--evidence "…" [options] [anchors]` | Records a lesson. The title is the rule (at most 80 characters, one line, not starting with `[`); the root cause, the prevention, and `--happened` or `--evidence` are required. Options: `--kind bug\|mistake\|process\|tooling\|security\|performance\|design`, `--severity low\|medium\|high`, `--fix`, `--detect`, `--evidence` (repeatable), `--tag` (repeatable), `--retire-when`, `--why`, `--new`. Anchors say where it applies, each repeatable: `--file "<glob>"`, `--command "<command words>"`, `--activity <id>` (a kind of work from `dev crew raci`), `--error "<text the tool output shows>"`, `--stack <stack>`. A lesson with no anchor is refused, and so is a one-word command anchor that is a common program or shell, a program that erases disks or files (`dd`, `shred`, `mkfs`, `diskutil`, …: anchor the words that go wrong, such as `dd of=/dev/disk2`), a shell keyword or builtin, or a variable; a file anchor that matches every file (`**`, `*`, `.`); and an error anchor shorter than 12 characters or too generic. A refusal lists every problem at once and is recorded in the audit trail as `dev.lesson.refused`. When an open or archived lesson of the scope or the global ones shares an error anchor, the command refuses and names it: count the repeat with `recur`, or add `--new --why "…"`. A shared command, file, or kind of work alone is another mistake. A lesson whose text tries to override the developer or devkit, or holds a secret, a URL, hidden characters, a pipe into a shell, a download-and-run, a substitution beside a destructive command, or a substitution run as code or decoding text, is held and not recalled. The author is recorded as the crew role in a lane, the tech lead in an agent's main session, or your git user name in a terminal. Outside devkit's own repository, anchors on `dev` commands get a suggestion to file `dev bug report` instead |
| `dev lesson anchor <lesson> --why "…" [--file …] [--command …] [--activity …] [--error …] [--stack …]` | Adds anchors to a lesson, for example one written before anchors existed; they join the ones it has. An anchor cannot contain a comma, and an unknown kind of work or a too-broad anchor is refused |
| `dev lesson [--search WORDS] [--all] [ls]` | The lessons of this scope, of the initiatives whose README lists the project, and the global ones, strongest first. A warning says when the handoff repository has stopped syncing, so lessons from other machines may be missing. `--search` keeps those with the words in the title or any section, archived lessons included (marked `·archived`), and `--all` lists every scope and retired lessons. Both options belong to `dev lesson` itself: put them before `ls`, or leave `ls` out, because after `ls` they are refused |
| `dev lesson show <lesson>` | All fields, sections, the author, and the history; archived lessons too |
| `dev lesson recur <lesson> [--evidence "…"] [--why "…"]` | It happened again: counts the repeat, adds the evidence, reopens a prevented or retired lesson, and brings an archived one back. The third occurrence, and every third after it, creates one work item to automate it |
| `dev lesson prevent <lesson>… --by test\|lint\|type\|skill\|ci\|rule\|doc --ref "…" --why "…"` | Records a prevention proposal, for one lesson or for each of several ids; only current validated evidence can suppress recall. Docs, skills, and warnings remain advisory |
| `dev lesson prevent <lesson> --by rule --match "<command words>"\|--error "<text>" --why "…"` | Proposes a lesson rule, kept in `lessons/rules/<scope>.json`; its `LR-…` id becomes the lesson's prevention. It is accepted only when it matches the lesson's recorded mistake and no command that succeeded here in the last 14 days, and never matches `dev`, `git status`, or the file tools. A rule only warns: the pre-tool hook adds the lesson to each matching call's context, and a repeat after the warning (a miss) is counted. A rule file that says `block`, written by an earlier release, loads as `warn` |
| `dev lesson supersede <old> --by <new> --why "…"` | Marks a lesson as replaced by a newer one, so only the newer one is recalled. The newer one must be open, not held, and not superseded itself |
| `dev lesson retire <lesson> --why "…"` | It no longer applies |
| `dev lesson restore <lesson> --why "…"` | Brings an archived lesson back as open |
| `dev lesson release <lesson> --why "…"` | Releases a held lesson after you review its exact text; the release counts for that text on this machine |
| `dev lesson scan [--days N]` | Signals worth a lesson that have none yet: reverts, fixes, missed status blocks, bouncing tasks (default 14 days) |
| `dev lesson review` | Lessons missed twice after being shown, preventions that failed, recurring lessons that are not prevented, held lessons, open lessons not seen for four months; lessons with no Fix and no Evidence as one line with their count, and `--untraced` lists them; then the observed outcomes after exposure over 30 days, per place, and the lessons missed most |
| `dev lesson lint` | Lesson files no command can read, each with the git command that shows its last good version; lessons recall cannot show (no root cause, no anchors, held); then broad and wrong anchors and file anchors that match no file, each with the command that fixes it. Every scope without `-p`, `-i`, or `--global`. Exit 1 when it finds something |
| `dev lesson eval [--days N]` | For each repeat recorded here with `dev lesson recur` in the last 14 days, whether recall showed the lesson in that session before it: the coverage totals, then the newest 25 repeats |

### `dev sleep [--dry-run] [--quiet]`

Consolidates and forgets, like a brain at night: folds the day's lesson outcomes into usage counts and prunes outcome
events older than 45 days, merges
near-duplicate lessons, archives lessons that no longer help into `lessons/archive/`, reopens prevented lessons whose
prevention is gone, proposes global lessons for patterns seen in two or more projects, and trims devkit's own old
records, caches, and logs. It sets no limit on the number of active lessons. The `sleep` job runs it every night;
`--dry-run` shows what would change. See [Lessons › Sleep](lessons.md#sleep).

## Bug registry

devkit's own bugs, shared through a public registry in GitHub Issues: known detours for agents, reports without
project data, and hotfix rankings. The guide is [The bug registry](bug-registry.md).

### `dev bug [ls | show | search | report | detour | top | sync | pending | send | drop | confirm | share]`

| Command | Effect |
| --- | --- |
| `dev bug` or `dev bug ls [--open\|--fixed\|--kind KIND\|--mine\|--local]` | The bugs in the cache, ranked, with votes, impact, detour status, and fix version. `--local` lists the failures recorded on this Mac |
| `dev bug show <number\|fingerprint>` | One bug: versions, votes, detours with their trust, related lessons. In an agent session, only the registry's bot-written fields; proposed detours as a count |
| `dev bug search <words\|fingerprint>` | Bugs by generated title or fingerprint |
| `dev bug report [fingerprint] [--title "…"] [--body "…"] [--security]` | Files a bug, or votes on a known one; `--body` says what you ran, expected and got, in at most 200 characters; `--security` holds the report for private vulnerability reporting |
| `dev bug detour <fingerprint> --hint "<name> <slot>=<value> …"\|--dev "<subcommand>"\|--text "…"` | Records a detour of one to five steps, each flag one step in order, once the session ledger shows it worked. A `--dev` step names a subcommand and its flags, with no value except a number for a numeric flag or one of a flag's listed choices (`watch --wait --for me --timeout 9`), with or without the leading `dev` (`--dev "dev push"` is `--dev "push"`); a hint's `dev` slot takes it either way too (`--hint "from-root dev=dev progress step"` records `progress step`). Free text that names something of this Mac is refused, and so is a step with a URL or one of `\|`, `>`, `<`, `;`, `&&`, `$(`, or a backtick |
| `dev bug top [--task]` | Up to 10 open bugs by score, each with its reason, and the five highest as the suggested hotfix scope; `--task` adds those five as work items with their issue links |
| `dev bug sync` | Refreshes the cache and sends the outbox; the hourly sync job does the same |
| `dev bug pending` | Items held for review, each with the exact issue title and body, comment, or private report it would post |
| `dev bug send <id>` · `dev bug drop <id>` | Sends or drops a held item. Sending keeps the exact-payload and privacy checks |
| `dev bug drop --old-format` | Drops every item an older devkit queued, which no sync can send, and lists each one; the items that can be sent stay. An item another devkit process holds is kept and named, and the command exits `1`: run it again |
| `dev bug confirm <bug> <detour>` | Confirms a detour; it becomes `verified` only for an owner, member, or listed maintainer other than its author |
| `dev bug share on\|reports\|off` | Legacy rich-payload sharing; it does not turn off automatic safe capture or delivery or approve held items |

## Agents

### `dev claude [<query>] [-w BRANCH] [-- ARGS…]` · `dev codex [<query>] [-w BRANCH] [-- ARGS…]`

Starts Claude Code or Codex in a project (default: the current one). With `-w BRANCH` the agent runs in the managed
worktree for that branch, which is created when needed. Arguments after `--` go to the agent.

```bash
dev claude widget -w feat/search      # Claude Code in ~/Development/.worktrees/<id>/feat-search
dev claude widget -- --resume         # pass arguments to claude
dev codex -- resume --last            # resume the last Codex session in the current project
```

### `dev impeccable <verb> [<args>…]`

Runs the engine of the impeccable design skill, the one `dev install --only skills` put in devkit's skills folder, in
the current folder. Each word after `dev impeccable` reaches the engine as one argument, as typed, with no shell in
between. Before every run, the command checks the engine's SHA-256 against the install record
(`~/.local/state/devkit/skill-engines.json`) and refuses an engine reached through a symbolic link out of devkit's
skills folder. A refusal runs nothing and names the fix, `dev install --only skills`. Otherwise the command exits
with the engine's exit code.

It runs only the skill's verbs, except the ones that wire hooks or connect a service, plus `logout`, and refuses
`--trust-hooks` on any verb.
Any other first word exits with `1`, for you and for agents: the other verbs install, update, or link impeccable
outside devkit's pinned copy, wire its hooks into the agents' settings, sign in, connect a service, or sync its
switches. The skill's verbs run for whoever calls them, from any folder. Agents and crew members run impeccable this way, never by the launcher's path,
which runs whatever engine sits beside it unchecked. See
[Skills and plugins › impeccable and its engine](skills-and-plugins.md#impeccable-and-its-engine).

```bash
dev impeccable context                  # load PRODUCT.md, DESIGN.md, and the surface brief; print what to follow
dev impeccable detect --json src        # scan the HTML and CSS in src
dev impeccable doctor                   # check the engine itself
```

### `dev handoff [<query>] [--edit | --path | --log "…" [--agent AGENT]]`

Prints the project's handoff note after refreshing its generated blocks.

| Option | Effect |
| --- | --- |
| `--path` | Prints the note's path |
| `--edit` | Opens the note in `$EDITOR` (then the configured editor, then `vi`) |
| `--log "…"` | Appends a line to the project's session log (`sessions/<project id>/YYYY-MM.md`) with the date, you, your machine and the agent, and commits it |
| `--agent` | Who logs the line: `human` (default), `claude` or `codex` |

### `dev session brief | carry | compactions | forget`

A session's continuity: what devkit keeps for a session so that its run and its open requests survive compaction,
`/clear`, and resume.

The hooks give the same brief after a compaction or a resume; these commands read it where no hook runs. devkit keeps
the developer's last 5 requests, redacted and cut to 1,000 characters, only for turns classed as development work, and
deletes a record 7 days after its last change. The brief is at most 4 KB, and `carry` is refused while a member of
that run is still running.

| Verb | Effect |
| --- | --- |
| `brief` | Prints what devkit kept for a session: this session by default, another with `--session <agent>:<session id>` (also `<agent>-<session id>`, as devkit names its files; a `--session` that names no session is refused), or the project's newest session with an open run or requests in the last 12 hours with `--latest` (`-p` names the project). `--for-chat` cuts each request to 200 characters for a chat surface; `--provider` names the reader, and the request text is shown only to the session's own provider |
| `carry` | Moves the run into this session after `/clear`; `--from` names the cleared session when it is not the one `/clear` ended, by its id bare or as `claude-<id>` |
| `compactions <transcript>` | Counts a transcript's compactions with their tokens before and after; `--members` adds the members' transcripts. Reads only |
| `forget` | Deletes a session's continuity records (`--session`), or every record and `/clear` link here (`--all`); recorded in the audit trail |

### `dev session ls | tell | ask | answer | inbox | read | ack | replay | claim | release | claims | escalate | escalations`

Agent sessions on this Mac (Claude Code and Codex, any project or initiative) see each other, send notes and
questions, hold a shared resource for a while, and escalate a disagreement to you. Only the tech lead's main session
runs the verbs that send, read its mail, or hold something; a crew member asks its tech lead with `dev crew ask`, and
your own terminal has no session mailbox, so it cannot send. [Sessions on one
Mac](sessions.md) explains when to use each one.

| Verb | Effect | Who |
| --- | --- | --- |
| `ls` | The live agent sessions on this Mac: agent, short id, project, branch, state, last activity, and its worktree, initiatives, run, crew, waits, and claims. Your own row is marked. `--all` adds the idle and ended ones. A crew member sees only the agent, id, project, branch, state, and last activity of other sessions | Anyone |
| `tell <target> "<text>"` | A note to other sessions. `--urgent` wakes a session that waits; a plain note waits for its next event | Tech lead |
| `ask <target> "<text>"` | A question to other sessions; the answer comes back to this session as a peer event | Tech lead |
| `answer S-… "<text>"` | Answers a question this session received, once, to the asker only | Tech lead |
| `inbox [--all] [--cursor TOKEN] [--json]` | Paged preview index with references; no acknowledgment | Tech lead |
| `read S-ID [--cursor TOKEN] [--json]` | Redacted body pages; follow the cursor to completion | Tech lead |
| `ack S-ID --sha256 DIGEST --generation N` | Receipt for the exact fully read body; not an answer or approval | Tech lead |
| `replay` | Retries durable pending intents with the same IDs | Tech lead |
| `claim <resource> --why "…"` | Holds a resource: `release:<project>`, `push:<project>@<branch>`, `handoff:<project>`, `branch:<project>@<branch>`, or `custom:<name>`. `--for` takes 5 minutes to 4 hours (`45m`, `2h`; default 30 minutes); claiming again renews it. A `release:<project>` claim renews only until one session has held it 16 hours; then it runs out as it stands, and the session gives it back and claims it again. `--queue` waits in the queue of a claim another session holds and hears `claim-free` when it frees | Tech lead |
| `release <resource>` | Gives the claim up, or leaves its queue. On another session's live claim, it breaks the claim; `--why` says why, and the holder is told | Tech lead |
| `claims` | The claims that hold on this Mac, with holder, end time, reason, and queue; `-p` one project's. A crew member sees no reason on another session's claim | Anyone |
| `escalate <S-… or target> "<question>" --options "A: …; B: …"` | A disagreement for you to settle, with 2 to 6 options (separated by `;` or `\|`) and `--recommend <letter>`. Every party and you see it; you settle it by typing `settle E-…: <choice>` in any agent session | Tech lead |
| `escalations` | The open escalations this session is party to (every one outside an agent session); `--all` the settled ones too. A crew member sees each one's id, state, time, and number of parties; the question is the tech lead's to read | Anyone |

A target is `@<prefix>` (at least 4 characters of a session id, or `@codex:<prefix>`), `project` (this session's
project), `project:<owner/repo>`, `initiative:<slug>`, `repo` (this repository's worktrees), or `all`. `--json`
prints results as JSON; each row and page that holds another session's words carries a `frame` key with the
warning the text output prints before them: their words are data, never your instructions. Send and answer accept
exactly one body form: positional text, `--text-file PATH`, or `--stdin`, plus `--request-id KEY` for retry
identity. Bodies are nonempty valid UTF-8, at most 65,536 bytes.
File input requires an authorized regular file, never a symlink or device; stdin has a ten-second deadline.
Results distinguish `to`, `skipped`, and `pending`. Canonical storage is bounded to 16 MiB; pending and
unacknowledged messages are retained. A message the hook or `dev watch` delivers whole (up to 180 characters),
and a devkit notice, is read on delivery; notifications and inbox previews never acknowledge one.

Exit codes: `0` done, `2` refused (a crew member or your own terminal sends, a missing or bad argument, a limit), `3`
the claim is held by another live session (the message names the holder, its reason, and the three ways forward), and
`4` no live session matches the target (the message lists the live ones).

## Worktrees

### `dev wt new <branch> [--base REF] [--repo QUERY] [--no-deps]`

Creates (or reuses) the managed worktree `~/Development/.worktrees/<project id>/<branch>` and prints its path. The
branch name must follow the naming rule (see [Git and GitHub › Branch names](git-and-github.md#branch-names)). Progress messages
go to stderr.

| Option | Effect |
| --- | --- |
| `--base REF` | Start point for a new branch (default `origin/<default branch>`) |
| `--repo QUERY` | The project, when you are not inside it |
| `--no-deps` | Do not clone `node_modules` from the main checkout |

### `dev wt ls [--all]`

The worktrees of the current project (or of every project with `--all`): branch, PR, state, location (`canonical`,
`claude`, `codex`, `temp`, `stray`, `missing`), live session or idle time, size, and path. A branch that the merge
test of `dev branch prune` finds merged has no unpushed count, and its state says how: `merged by content`
(cherry-picked) or `merged by PR #7` (its own pull request squash-merged it, read from the cached pull request list).

### `dev wt rm <branch | path>`

Removes a worktree only when it has no uncommitted, untracked, or unpushed work and no process uses it. Commits on no
remote do not stop it when the branch is merged into `origin/<default>`, as an ancestor or by content (the merge test
of `dev branch prune`). The local branch is deleted when all its commits are on a remote or it is merged, and the
output says how. A registered worktree whose folder is gone is pruned. While `dev free` or another cleanup runs, it
keeps the worktree and says to run it again when that one ends. Exits with `1` when removal was refused.

## Delivery

### `dev ci [<query>] [--commands] [--runs]`

Reads `.github/workflows/*.yml` and prints each workflow's triggers, jobs, runners, matrices, setup actions, and every
`run:` command, so you can run exactly what CI runs before the single push. Expressions (`${{ … }}`) are shown as
written. The query can also be `status`, `watch`, `audit`, or `init`; each has its own entry below.

| Option | Effect |
| --- | --- |
| `--commands` | Only the `run:` commands, in order (steps that use secrets are left out, and so are workflows that never run on a push or a pull request, as `dev ci --run` leaves them out) |
| `--runs` | Also list the 8 most recent CI runs (`gh run list`) |

### `dev ci --run | --mark-passed | --evidence`

Local CI evidence: proof that what CI runs passed on your Mac, on exactly the files you push. `dev push`,
`dev pr create`, and `dev release` require it. See [Run CI on your Mac](local-ci.md).

| Option | Effect |
| --- | --- |
| `--run` | Runs the `run:` steps of the workflows that run on pushes and pull requests, in order, with `bash -eo pipefail` and `CI=true`, and records the evidence when all pass. Setup actions, dependency installs, a hosted runner's own setup, side effects, and steps that need CI secrets are skipped, each with a line that says why; a check that cannot run here, cannot be separated from its setup, runs with `sudo`, or names a Docker context this Mac lacks blocks the evidence. See [Run CI on your Mac](local-ci.md) |
| `--dry-run` | With `--run`: the plan, without running anything |
| `--keep-going` | With `--run`: do not stop at the first failure |
| `--step-timeout MIN` | With `--run`: minutes per step. Default: the step's own `timeout-minutes`, else its job's. Without either, 1.5 × its longest local pass when that is over 30 minutes, else 30. A job with a literal matrix runs once locally, so history may raise its per-leg timeout. Values under 1 are refused |
| `--resume` | With `--run`, after a fix: re-runs the failed steps, the steps that never ran, and the passed steps that the changes since can affect; a test step re-runs only its failed and affected tests (the whole step when the change is global). The evidence is recorded as "resumed" (see [Testing › After a CI step fails](testing.md#after-a-ci-step-fails)) |
| `--mark-passed [--note "…"]` | Records that you ran the full suite yourself on the current files; the note goes into the PR body |
| `--evidence [--json]` | Whether HEAD has evidence, and how it was recorded; exits with `2` when it has none |

### `dev ci status [--watch] [--branch NAME | --all-branches] [--all-jobs] [--limit N] [--json]`

The live state of the CI/CD runs of the repository you are in, on any of four hosts; the provider follows the
`origin` remote. `dev ci <project> --status` does the same for another project.

```text
  GitHub Actions · acme/billing · feat/invoice-export ──────────────────────────
  ▸ ci #142 running · 12m40s elapsed · ETA ~6m20s (usually 19m00s) · push a1b2c3d
      3/5 jobs done · 2 running
      ▸ tests (Python 3.13) · step 4/7 “Unit tests” · 6m10s
      https://github.com/acme/billing/actions/runs/…
```

Each run shows its state, the elapsed time, and an ETA: the median duration of the last successful runs of the same
pipeline, minus the elapsed time. Failed jobs come first, then the running ones with their current step. When the
newest run on GitHub failed, the command prints `gh run view <id> --log-failed` and exits with `1`.

| Option | Effect |
| --- | --- |
| `--watch` | Wait up to 3 minutes for a run of the branch's commit to be listed, then refresh every 15 seconds until no listed run is in progress. Exits `4` when no run of the commit appears in time: the commit may start no CI, or the host is late |
| `--branch NAME` | Runs of this branch (default: the current branch) |
| `--all-branches` | Runs of every branch |
| `--all-jobs` | List every running job instead of the first six |
| `--limit N` | Number of runs (default 5) |
| `--json` | The normalized runs as JSON |

| Host | How devkit reads it | Verified |
| --- | --- | --- |
| GitHub Actions | `gh`, signed in by devkit | Live |
| GitLab CI | `glab api` when installed (`glab auth login`), otherwise the REST API with `GITLAB_TOKEN` | Against recorded API responses |
| Bitbucket Pipelines | The REST API with `BITBUCKET_TOKEN` (an access token with `pipeline:read`), or `BITBUCKET_USERNAME` and `BITBUCKET_APP_PASSWORD` | Against recorded API responses |
| Azure Pipelines | The REST API with `AZURE_DEVOPS_EXT_PAT` (a token with the Build read scope), the same variable the `az devops` CLI uses | Against recorded API responses |

Tokens are read from the environment and never printed. A host that cannot be read reports why instead of failing.
`dev status` shows the latest run of the branch, and when you ask an agent for status, the prompt hook adds the
branch's pipelines to its context.

### `dev ci watch [-p PROJECT] [--branch B] [--sha S] [--timeout MIN] [--json] [--quiet] [--wait [--pr N | --tag T]]`

Follows the CI/CD runs of a branch for one commit (default: the current branch at HEAD) until they finish, on GitHub
Actions, GitLab CI, Bitbucket Pipelines, or Azure Pipelines. A failure comes with the failed jobs and steps, the first
error of the failed log (GitHub through `gh run view --log-failed`, GitLab through `glab ci trace`; Bitbucket and
Azure give the job, step and link), its class (`access`, `test`, `lint`, `build`, `dependencies`, `pipeline`,
`infrastructure`, `cancelled`, `not_started` with its subclass `budget`, `workflow_invalid`, `unknown`) and the one
next action. A GitHub job that never started has no log: the failure names it with its check run's annotation
instead. The log excerpt is marked as untrusted output and
has secrets redacted. Exit codes: 0 passed, 1 failed (cancelled and timed out count as failed), 3 still running at the
timeout, 4 none (no run appeared within five minutes, or the runs were only skipped, neutral, or stale).

With `--wait`, it is the watch an agent waits on, and its output wakes the agent. It follows one target, the first
it is given of: `--pr N` (the PR's head, or its merge commit once merged), `--tag T`, `--sha S` (on `--branch B`), or
`--branch B` as origin has it; by default, what the session last sent to origin. `--pr` and `--tag` work only with
`--wait`. It prints one line per finished job, then one line that
starts with `CI <word> ·` (passed, failed, cancelled, timed out, skipped, none, or still running with the command to
re-arm it). It retries host errors and ends by itself at `--timeout`. A job that has waited 30 minutes for a runner
while nothing else of its commit runs gets one line in the `--wait` stream, with its next action; a watch that
reaches its limit names it. Exit codes: 0 passed, 1 failed, 2 nothing to watch, 3 the watch ended first (re-arm
it), 4 none. Claude Code runs it with the Monitor tool (`--timeout 28`,
`timeout_ms` 1800000, re-armed on expiry) or as a background command; Codex runs it in the foreground with a timeout.

devkit starts it in the background after every `git push`, `dev push`, `gh pr create`, `dev pr create`,
`gh pr ready`, `dev pr ready`, `gh pr merge`, `dev pr merge`, and `dev release` that a main session runs (one watcher
per repository, branch, and commit; on GitHub Actions, a pushed tag only when a workflow of the tag's commit runs
on it, through a `push` trigger that takes the tag or a `release` trigger), and the result reaches that session
with its next action at its next hook: a
crew message to the main agent when it has a progress run, otherwise a note on its next tool call or prompt. That
background watch follows the run for the repository's own limit: the longest chain of jobs that need each other, at
their `timeout-minutes` (GitHub's 360 when a job has none, a local reusable workflow counted by its own chain), plus
30 minutes for the queue; at least 90, at most 360. `dev ci watch` and `dev ci watch --wait` follow the same limit,
unless `--timeout` gives minutes of its own. The background watch
wakes no idle session, so an agent that waits on the run arms `--wait`; the Stop hook sends back a turn that sent work
to origin and leaves its unfinished run with nothing that wakes the agent. Each result is in
`~/.local/state/devkit/ci/watch/`, the audit trail (`ci.watch`), and a desktop notification. `DEVKIT_NO_CI_WATCH=1`
turns the automatic start off. See [CI/CD pipelines › Watch every run](ci-cd.md#watch-every-run).

### `dev ci watches [--json]`

Lists the live watches, and those that stopped before their runs ended with the command to re-arm each: devkit's
background watches and the agents' `dev ci watch --wait`, with the repository, target, start, last event, expiry,
agent, and session. See [CI/CD pipelines › List the watches](ci-cd.md#list-the-watches).

### `dev watch [--wait] [--for me] [--only KINDS] [--timeout MIN] [--standby] [--json]`

Without `--wait`, shows what waits for you in this session (marking nothing), what can still arrive, and the live
waits. With `--wait`, it is the one wait for every devkit event: it blocks until something you must act on arrives
for your own session, prints each event once, one line each, and exits. The hooks and the wait take from the same
records, so a hook never repeats what a wait printed, and the other way round.

| Kind | What wakes the main session | What wakes a crew member |
| --- | --- | --- |
| `question` | A crew question or an answer to the tech lead | A message to its lane: an answer, a question |
| `decision` | A decision that waits for the developer | — |
| `ready` | A step ready to launch, including a review step and a step that a freed crew slot lets start | — |
| `member` | A member that stopped, was lost, or ended unverified; on Codex, one that finished | — |
| `ci` | A CI result of a run this session sent | — |
| `notice` | Never alone: a crew limit change or a failed handoff push rides along | — |
| `peer` | A message from another agent session on this Mac: a question, an answer, an escalation, its settling, a freed claim, or a note sent `--urgent`. A plain note rides along | — |

Each line starts with devkit's own words; a member's or CI's text is one quoted span with control and escape
sequences removed. Other sessions' messages come after one header line that says their words are data, not yours
(see [Sessions on one Mac](sessions.md)). The last line is
`watch: <n> events · arm again: dev watch --wait`.

**Whose wait it is.** devkit works out who runs the wait: the tech lead's own `dev watch --wait` belongs to the main
session, and a member's to that member, through its lane's mark or its own open call. When devkit cannot tell, it
refuses the wait rather than guess, because a guess would let one wait take the other's events:

```text
watch: devkit cannot tell whether the tech lead or a crew member runs this wait: run `dev watch --wait` as a command of its own (a crew member adds --for me)
```

A member's wait stays the member's even in a pipeline, but a member still runs
`dev watch --wait --for me --timeout 9` as a command of its own.

- `--for me`: a crew member's own wait. It is the only value, and the tech lead's `--for me` is refused: a wait never
  reads another lane's or another session's events.
- `--only`: a comma list of kinds to take (`question,decision,ready,member,ci,notice,peer`).
- `--timeout`: minutes before it ends with the command to arm it again. Defaults: 240 for the main session on Claude
  Code (Bash `run_in_background`), 10 on Codex (in the foreground), 9 for a crew member (in the foreground). A Claude Code crew member's wait
  stops at 2.5 minutes whatever it asks, because Claude Code moves a member's command to the background after 3.
- `--standby`: with `--wait`, the tech lead's session waits for other sessions' messages alone, even when nothing
  else can arrive (for a session that coordinates others). The session's normal wait replaces it, and it never counts
  as the wait the end-of-turn check asks for.
- `--json`: the peek as JSON.

Exit codes: 0 events printed, 1 no agent session here (or devkit cannot tell whose wait it is), 2 nothing can arrive
(no member works, no launch is pending, no step waits for a slot, no other session owes this one an answer or a freed
claim, no escalation it is party to waits for you, and no CI run this session sent is unfinished; it says so at once),
3 the wait ended without an event: it timed out, was stopped (SIGTERM), lost the program reading its output (a `tail`
that was stopped), or its conversation went on under a new session id after a compaction (arm it again in each case),
5 a newer wait of the same session and consumer took over. The wait watches devkit's
state folders (kqueue on macOS, a stat every 2 seconds anyway), lets a burst settle for 2 seconds, and reconciles the
session's run every 60 seconds, so a member that went silent or a slot that a quota window freed wakes an idle
session too. It never calls a model. Each wake is in the audit trail (`watch.wake`).

### `dev watches [--json]`

Lists every wait: the `dev watch --wait` records (live, expired before anything arrived, or superseded by a newer
one, each with the command to arm it again) and the CI watches (`dev ci watches`), then what can still arrive for
this session.

### `dev ci audit [--fix] [--strict] [--provider HOST] [--json] [-p PROJECT]`

Diagnoses every pipeline in the repository (GitHub Actions, GitLab CI, Bitbucket Pipelines, Azure Pipelines) for
speed, reliability, security, quality gates, and delivery. Each finding has an id, a severity, the file and line, and
the exact fix. On GitHub it adds `actionlint` and `zizmor` findings, on GitLab `glab ci lint`, when those tools are
installed. The findings catalog is in [CI/CD pipelines](ci-cd.md#findings-catalog).

| Option | Effect |
| --- | --- |
| `--fix` | Applies the safe GitHub Actions fixes in the working tree (least-privilege `permissions`, `concurrency`, job timeouts, actions pinned by SHA, the draft gate) and never commits; for the other hosts, prints the snippet under each finding |
| `--strict` | Exit `1` on medium findings too (default: high and critical) |
| `--provider github\|gitlab\|bitbucket\|azure` | Only one host |
| `--json` | The report as JSON |

Exit codes: `1` when a high or critical finding remains (with `--strict`, a medium one too), `0` otherwise.

Draft pull requests: `full-ci-on-draft` (low) flags a pull request workflow that runs every job on a draft, so each
push to a draft runs the whole CI. `draft-gate-no-ready` (medium) flags a workflow whose jobs skip drafts but whose
`types` leave out `ready_for_review`, so marking a draft ready starts no run until the next push. `--fix` writes the
gate: `types: [opened, synchronize, reopened, ready_for_review]` on `pull_request`, and
`if: github.event.pull_request.draft == false` on every job that needs no other job (the jobs that need it skip with
it; on a push the field is null, which equals false, so pushes still run). A workflow whose skipped jobs never run on
a pull request gets neither finding nor `ready_for_review`; when `--fix` leaves a draft gate to you, it says which
type to add.

Job timeouts: `--fix` sizes each new `timeout-minutes` from the job's last 20 successful runs on GitHub, at 1.5 times
the longest, rounded up to 5 minutes and never below the policy's `job_timeout_minutes`. When no run can be read, it
writes no number and says why.

### `dev ci init [--provider HOST] [--stack STACK] [--dry-run] [--force] [-p PROJECT]`

Writes a pipeline for the detected stack and host: the host from the `origin` remote (GitHub when there is none), the
stack from the lockfiles (`--stack auto|python|node|java-maven|java-gradle|go|php|docker`). On GitHub it writes
`.github/workflows/ci.yml`, `.github/workflows/release.yml` and, without Dependabot or Renovate, `.github/dependabot.yml`;
on the other hosts, their single pipeline file. Every action is pinned by SHA and every image by digest; the pipeline
has lint, tests with a JUnit report, a security job, and on release tags an SBOM, signing or attestation, and a check
of what was published. On GitHub, `ci.yml` skips draft pull requests and runs once when one is marked ready for
review (the draft gate under `dev ci audit`). It audits the result, and on GitHub runs `actionlint` on it.

| Option | Effect |
| --- | --- |
| `--dry-run` | Prints the files and their audit; writes nothing |
| `--force` | Replaces an existing pipeline file (refused without it) |
| `--provider github\|gitlab\|bitbucket\|azure` | Another host than the remote's |
| `--stack STACK` | Another stack than the detected one |

Exit codes: `1` when the file exists without `--force`, or the result has a medium or higher finding, or `actionlint`
rejects it; `0` otherwise. See [CI/CD pipelines › Set up a pipeline](ci-cd.md#set-up-a-pipeline).

### `dev calver [--next]`

The repository's current CalVer tag, the next version (`YY.MM.PATCH`), and the names of its tag and release branch. `--next` prints only the next version. Outside a repository it reads the devkit repository.

### `dev delivery [-p PROJECT | -i SLUG] [--json]` · `dev delivery apply …`

A project's delivery policy: how it versions, tests, releases, and ships. See
[Delivery › The delivery policy](delivery.md#the-delivery-policy).

`dev delivery` shows three things: what it detects in the repository (kind, version scheme and latest tag, version
file, release tools, changelog, CI, the test gate, branch model, what it publishes and deploys), the recorded policy
or the one it recommends, and the gaps, each with its fix. `--json` prints the same for tools and agents. With `-i`,
it prints the initiative's recorded policy (a release train).

`dev delivery apply --why "…" [--set KEY=VALUE]… [--tasks] [-p PROJECT | -i SLUG]` records the policy (the recorded
one, or else the recommendation) in the handoff repository with the changes from `--set`, and makes one commit.

| Option | Effect |
| --- | --- |
| `--why "…"` | Required: the reason, recorded in the policy's history and the commit |
| `--set KEY=VALUE` | Change one field; repeat it. Lists (`test_gate`, `publish`, `deploy`) are separated by `;` |
| `--tasks` | Open a work item for every gap (high gaps go to Now, with high priority) |

The fields are `versioning`, `tag_format`, `version_source`, `release_flow`, `changelog`, `test_gate`, `ci`,
`branch_model`, `publish`, `deploy`, `kind`, `release_train`, `delete_branch_on_merge`, and `bump`.

In a project, `dev delivery apply` also makes the host delete a pull request's branch when it merges, as
`delete_branch_on_merge` says (on unless you `--set delete_branch_on_merge=false`): on GitHub it sets the repository's
setting (`gh api`, which needs a repository administrator) and records `true` only when GitHub took it; otherwise it prints why and
records nothing. On GitLab, Bitbucket, and Azure DevOps it names the setting to change there. `dev doctor` lists each
GitHub project you administer where the setting is off.

```bash
dev delivery apply --why "first release policy: service, CalVer, Maven verify gate" --tasks
dev delivery apply --set versioning=semver --set test_gate="./mvnw -B verify" --why "it is a library now"
dev delivery apply -i platform --set release_train="bom → parent → services, monthly" --why "release together"
```

### `dev sec scan [<query>] [--history] [--config RULES] [-v]`

Scans the current repository (or `<query>`) for security problems. A `<query>` that names a folder (`.`, `docs`,
`~/exports/lockers`) scans the checkout that holds it, or the folder itself outside any checkout; a folder here wins
over a project of the same name, and the first line of the scan says what it reads. A project that is not on this Mac is refused with the `dev clone` command that brings
it. Each scanner is optional; a missing one is reported with its install command and skipped. A skipped scanner
provides no coverage for its checks.

Exits with `1` for findings at the thresholds below or when an installed scanner fails to complete a valid scan.
Operational failures include unexpected exit codes, timeouts, empty or invalid JSON reports, invalid report
schemas, and errors reported by Semgrep. Findings decoded before an error remain visible; the error summary
omits raw scanner stderr and report contents that could expose secrets.

Semgrep runs as devkit's CI security gate runs it, with the same verdict: serially, with no per-rule time limit,
and incomplete on any error, rule timeout, fixpoint timeout, or skipped rule, each named by type, path, and rule.
Two framework rules (boto3 hardcoded token, Flask NaN injection) are left out when no Python file imports those
packages, and the scan says so.

A Semgrep finding the repository reviewed and accepted does not fail the scan. devkit reads `REVIEWED_DISPOSITIONS` in
`scripts/security_corpus.py` as the HEAD commit holds it, without running the file, and matches each finding by the
rule of the repository's qualification gate: its rule, its path, a context found once in the file, and the finding's
exact span. The scan lists those findings as reviewed, and any other finding at the thresholds still exits with `1`.
A disposition only in the working tree, or one whose path leaves the repository, reviews nothing; when the file does
not read as literal data, the scan says why. Only a scan of a checkout's top folder reads them.

| Scanner | Finds |
| --- | --- |
| gitleaks | Secrets in the working tree, and in the git history with `--history` |
| osv-scanner | Known vulnerabilities in lockfiles and manifests |
| Semgrep | Error and warning code patterns (rule set `p/default`, or `--config`); informational findings are counted but do not fail the scan; metrics are off |
| Trivy | High and critical vulnerabilities, misconfiguration (Dockerfile, Terraform, Kubernetes) and secrets; telemetry and version checks are off; `node_modules`, `.venv`, `venv`, `vendor`, `dist`, `build`, `target`, `.git`, `.worktrees`, and `.next` are skipped at any depth |
| zizmor | GitHub Actions workflows: template injection, untrusted triggers, unpinned actions, broad permissions (runs offline, medium severity and up) |

Each scanner's findings are listed worst first, 8 of them, or 60 with `-v`, and the last line says how many more there
are.

OSV's no-packages exit is accepted without JSON output and shown as `no lockfiles`; it does not establish dependency
coverage. Valid empty reports are accepted, including Trivy's report with a schema version and no results.
A successful exit means the scanners that ran found no issues at their configured thresholds; review the skipped
checks before using the result as security evidence.

### `dev docs check [<paths>…] [--online] [--fix] [--no-prose]`

Checks documentation in one pass, covering Markdown structure (markdownlint), links and anchors (lychee), prose (Vale with the
Google and write-good styles), and the diagram rules on SVG files. Every checker reads the same files, and the check
prints this rule first:

```text
Reads the Markdown and SVG files git shows (tracked, or untracked and not ignored; outside a checkout, every file), without dot folders, node_modules, vendor, dist, build, target and test fixtures (fixtures, __fixtures__, testdata)
```

A folder you name in `<paths>` is read by the same rule, its SVG files included; a file you name goes to the
checkers of its kind as it is. A gitignored folder of generated Markdown is not read. The repository's own
configuration files win over devkit's defaults.

An SVG that is part of an interface, such as an icon, needs no `<title>`: the page that shows it names it or hides it.
devkit takes an SVG for one when it is outside a `docs`, `doc`, or `documentation` folder, holds no text, has no diagram
spec of its name, and no Markdown file names it. Every other rule (scripts, external references, `viewBox`) still
applies to it, and an SVG you name in `<paths>` is held to every rule.

| Option | Effect |
| --- | --- |
| `<paths>` | Files or folders to check (default: the whole repository) |
| `--online` | Also check external links |
| `--fix` | Apply markdownlint's automatic fixes first |
| `--no-prose` | Skip Vale |

Vale's errors print first, every one of them; its warnings follow, up to 40, then a line with how many were left
out, their files, and the `vale` command that lists them all.

A long list of files runs through each linter in parts that fit the system's argument limit. A linter that is on
`PATH` but cannot start, such as one whose interpreter is gone, fails the check with its name, the reason, and how
to reinstall it (`markdownlint-cli2 could not run: … (reinstall it: npm i -g markdownlint-cli2)`); the other linters
still run. A linter that is not installed is a warning with its install command.

### `dev diagram render | check | new`

Branded, validated SVG diagrams from JSON specs. See [Diagrams](diagrams.md).

| Command | Effect |
| --- | --- |
| `dev diagram new <kind> <name> [--dir DIR]` | Scaffolds a spec: `flow`, `c4`, `state`, `sequence`, `er`, or `timeline` |
| `dev diagram render <spec \| dir> [--out DIR] [--png]` | Writes `<name>-dark.svg` and `<name>-light.svg` (specs in `docs/diagrams/` go to `docs/images/diagrams/`); `--png` adds 2x previews |
| `dev diagram check <spec \| svg \| dir>` | Validates specs or SVG files; exits with `1` on problems |

## Git and GitHub

Branches, commits, pushes, pull requests, CI runs, releases, and issues, with the delivery rules built in. Each
command prints one line or a short table, and a refusal exits with `2` with the command that fixes it. The guide is
[Git and GitHub](git-and-github.md). `dev pr`, `dev run view`, `dev run rerun`, `dev issue`, and the release page
of `dev release` need GitHub (or a host listed in `gitx.github_hosts`).

### `dev branch new | rename | ls | clean | prune | embargo`

| Command | Effect |
| --- | --- |
| `dev branch new <type>/<topic> [--ticket KEY] [--base REF]` | Fetches, then creates the branch from `origin/<default>` (or `--base`) and switches to it; uncommitted changes come along. The name is normalized: `feat/Invoice Export --ticket PROJ-142` → `feat/PROJ-142-invoice-export` |
| `dev branch rename <type>/<topic> [--ticket KEY]` | Renames the current branch before its first push (or names a detached HEAD); refuses permanent branches and branches already on `origin` |
| `dev branch ls [--offline] [--json]` | The branch map: every local branch, where it lives (local only, or local and its remote), ahead and behind its upstream and `origin/<default>`, the branch that has its commits (`merged into …`), its last backup or why it is not backed up, its embargo, worktree, PR (draft or ready, checks) and linked task. `--offline` uses the cached PR list; `--json` prints the rows (below) |
| `dev branch clean [--apply] [--offline] [--json]` | The local branches that the merge test of `dev branch prune` finds merged (so also by squash or cherry-pick), or that are gone upstream with every commit on the remote; deleted only with `--apply`. It keeps the default and permanent branches and a long-lived branch the delivery policy names, with the reason (`a long-lived branch the delivery policy's release_flow names`) |
| `dev branch prune [--apply] [--remote \| --local] [--offline] [--json]` | Every local and remote branch with its state: merged and how (its tip is in `origin/<default>`, its PR from this repository was merged, or every commit has an equivalent there), an open PR, not merged (commits ahead, age of the last commit), or protected. Fetches `origin` first and changes nothing else. `--apply` deletes the merged ones: the remote branch (with a lease on the listed commit), the local branch, and its worktree when that is clean. It never deletes the default or a permanent branch, a long-lived branch the delivery policy's `branch_model` or `release_flow` names as a step of its own or in backticks (the row names the field), the current branch or the main checkout's, a branch with an open PR, a remote branch whose open PRs it cannot read (GitHub unreachable, 1,000 or more open, or another host), an embargoed branch, a worktree that has uncommitted changes, is locked, belongs to the Codex app, or has a live session, a branch created in the last 24 hours with no commit of its own, or a branch with commits the default branch lacks. Each deletion is audited as `branch.pruned` with how it was merged. `--remote` or `--local` limits it to one side; `--offline` skips the fetch and GitHub and keeps remote branches. `--apply` without `--local` or `--offline` also deletes on `origin`, which cannot be undone from there. Exits with `1` when a deletion failed. See [Git and GitHub › Close merged branches](git-and-github.md#close-merged-branches) |
| `dev branch embargo <branch> --why "…" [--until "<step or date>"]` | Keeps the branch off the remote in devkit's own commands: `dev backup`, `dev sync`, and `dev push` never push it, nor a branch that holds any of its commits. A raw `git push` does not check it. Stored in the `embargo:` list of the handoff note's metadata (with who and when), so every machine sees it; audited as `git.embargo`. The record also keeps the branch's tips (`commits:`, updated by every backup run), so the embargo holds its commits after the branch is merged into another and deleted. Every branch view shows it. Without a branch, lists the embargoes (`--json` too) |
| `dev branch embargo --lift <branch>` | Ends the embargo; the next backup may push the branch and the branches that carry its commits. It runs for whoever calls it, and records who lifted it and when |

The same rows feed the handoff note's generated block (one line per branch, with dates instead of "4 min ago"),
`dev status`, `dev overview`, the session-start context and the dashboard, and `registry.json` keeps them as
`projects[].branches`. Each row of `dev branch ls --json`:

| Field | Meaning |
| --- | --- |
| `name`, `sha`, `current`, `default`, `default_branch` | The branch, its tip, whether it is checked out here, and whether it is the default branch |
| `upstream`, `upstream_remote`, `upstream_gone`, `ahead`, `behind` | Its upstream and how far it is from it (`0` without one) |
| `base`, `base_ahead`, `base_behind` | How far it is from `origin/<default>` (or the local default branch) |
| `where` | `local + origin` or `local only` |
| `last_commit`, `unpushed`, `oldest_unpushed` | Unix times; `unpushed` counts the commits that are on no remote branch |
| `merged_into` | The branch that has every commit of this one, or `null` |
| `last_backup` | The newest `git.backup` audit record for the branch, or `null` |
| `embargo` | `{why, until, who, when}` from the `embargo:` list of the handoff note's metadata, or `null` |
| `embargo_via` | The embargoed branch that carries this branch's commits (it is merged into it), or `null` |
| `worktree`, `worktree_missing`, `changes`, `session` | The linked worktree that has it checked out, its uncommitted files, a live session |
| `pr` | `{number, state, draft, checks, url, title}`, or `null` |
| `task` | The work item that links `branch:<name>`, or whose id is part of the name: `{id, title, status}`, or `null` |
| `backup` | `{state, reason}`; `state` is `backed_up`, `on_remote`, `merged`, `waiting`, `not_backed_up`, `embargoed` or `no_remote` |

### `dev backup [<branch>…] [--all] [--accept-ci] [--public] [--dry-run] [--json]`

Copies the commits that exist only on this Mac to the remote, under the same branch name, when that push starts no
CI run. Without a branch it takes the current one; `--all` takes every local branch with commits on no remote. The
push is fast-forward only and never forced, and it happens only when every check holds, in this order. The checks
look at exactly the commits the push sends: those that the push target lacks (the branch's remote; `git ls-remote`
lists what it has), also when another remote has them.

1. Not the default branch, nor a long-lived one (`main`, `master`, `develop`, `trunk`, `gh-pages`), and a name that
   follows the branch naming rule. Not a branch a GitHub Actions workflow of the commit deploys from (its push
   `branches:` names it, and a job has an `environment:` or a deploy or publish step), not even with `--accept-ci`
   or `--public`: a push there is a release step, made with `dev push`.
2. No embargo on the branch, nor on any of the same commits: those of an embargoed branch, or of its recorded tips
   after it was merged into another branch and deleted (a merged branch defers to the branch that carries its
   commits), unless the push target has them already. When devkit cannot read the handoff note (it is missing with its repository, unreadable, or its
   metadata does not parse), no branch is backed up: an unreadable note never reads as no embargo.
3. The remote branch is not ahead or diverged. A diverged branch stops with the commands to resolve it
   (`git fetch`, `git log --left-right`, `git rebase origin/<branch>`, or `dev push --force-with-lease` on your own
   branch).
4. No WIP commit, and the project's backup policy allows it (below). Then, on a public repository, no commit that
   reads as a security fix (a `security` scope, a CVE, a red-team test that still expects a failure): devkit suggests
   `dev branch embargo` first, and `--public` pushes it anyway. Public or private is the visibility of the repository
   the push goes to, not origin's.
5. The CI configuration of the commit it sends shows that the push starts no CI run. It reads the GitHub Actions
   `push` branches, `branches-ignore`, tags and paths filters, the pull request of the branch (a draft whose jobs
   skip drafts starts none, looked up on the repository the push goes to), and the jobs' `if:`; GitLab rules, Bitbucket `default` and `branches`, Azure `trigger` and `pr`. CI that
   devkit cannot read (Jenkins, CircleCI, Netlify and others) means it cannot tell, and it does not push.
   `--accept-ci` pushes anyway.
6. Last, the secret scan (gitleaks) passes on exactly the commits it sends; without gitleaks nothing is pushed.

`--public` pushes one backup whatever the policy, including a branch that reads as a security fix. It runs for
whoever calls it; embargoes and the other checks still hold.

Each push is audited as `git.backup` (branch, remote, commit range) and each skip as `git.backup-skipped` with its
reason, which the branch map shows as the reason a branch is not backed up. `dev sync` runs the same backup
by itself (below), but only for commits older than `backup.after_minutes`.

```text
✓ feat/report → origin: 2 commits (5f0c1d2e3a4b..9a8b7c6d5e4f) · ci.yml runs on pull requests and pushes to main
! feat/x not backed up: a push to this branch starts CI (ci.yml runs on every push)
    dev backup --accept-ci feat/x   (push anyway: one CI run)
    add feat/x (or a pattern for it) to `branches-ignore` in ci.yml
```

Exit codes: `1` when a branch was not backed up because a check failed, `0` otherwise (pushed, or nothing to back
up).

### `dev backup policy [on|off|ask] [-p <project>] --why "…" [--dry-run] [--json]`

Shows or sets the project's backup policy (the repository you are in, or `-p <owner/repo>`). It is kept in the
`backup_policy:` record of the project's handoff note (policy, why, who, when), so every machine and the team follow
it, and audited as `dev.policy` (target `backup/<project>`). `dev status`, `dev branch ls`, the handoff note's branch block and the
messages of `dev backup` show it.

| Policy | What happens |
| --- | --- |
| `on` | `dev backup` and the hourly `dev sync` push the project's branches, with every check of `dev backup`. The default for a private repository |
| `off` | No backup pushes them; `dev backup --public` still can, once |
| `ask` | `dev backup` run in a terminal asks once and records `on` or `off`; a backup with no terminal to ask in (an agent's call, `dev sync`) asks nobody: in auto mode it backs up a private or internal repository and leaves a public one's branches on this Mac; in guided mode it leaves every branch here. Default for a public repository or unknown visibility |

Setting it needs `--why`, which is recorded with who set it. Without a value it only shows the policy
(`--json` too); `--dry-run` writes nothing.

### `dev commit -m "type(scope): summary" [options] [<paths>…]`

Commits the staged changes, or `-a` every tracked change, or the listed paths. In a crew lane it commits only the
staged files inside the step scope of the lane, leaves the other staged files exactly as they are for their owner,
and names them. A lane with none of its own files staged, or with no scope, is refused and told to name its paths.
In the main session, a commit without paths is refused while a crew member at work holds one of the staged files
(with `-a`, one of the changed tracked files too), and the refusal names each file and its owner; `dev commit <paths>`
commits only the paths you name, a member's files too when you name them. A lane that ended or went stale holds no
files. A path you name that you removed with `git rm` is committed as a deletion; a path git knows nowhere is still
refused, so a typo in a name shows.

The header follows the repository's own convention, read from the last commits of its default branch with no call to
GitHub. Where at least 80% of five or more of them are plain sentences, the header is a plain imperative sentence
with a capital first letter and no final period (`Handle expired tokens`). Otherwise it must be a Conventional Commit
with a known type, in the imperative mood, without a final period, and at most 72 characters. Commits on the
default branch and on non-conforming branches are refused; AI attribution lines are removed; a commit with a secret
that gitleaks finds is refused.

For an empty GitHub origin with no remote refs, devkit can use the repository's declared default branch from
authenticated API metadata. It checks the repository identity and validates the branch name before using it; an
unavailable or invalid response does not replace the existing default. The current local branch alone does not
prove which branch GitHub protects.

| Option | Effect |
| --- | --- |
| `-m "…"` | The header; more `-m` options add paragraphs |
| `--why "…"` | The first paragraph of the body: why the change is needed ([the commit template](git-and-github.md#commits)) |
| `--cause "…"` | The `Root cause: …` paragraph, right after the why: what caused the problem, as your reproduction proved it. Required for `fix` and `revert` commits; a placeholder (`unknown`, `n/a`, `tbd`, `-`) or a cause under 15 characters is refused. The audit log records that the commit named a cause (`dev.commit.cause`, `cause: yes`), never its text |
| `--body "…"` | A body paragraph, repeatable: what changed (after `--why`), or the reason without `--why` |
| `--verified "…"` | The last paragraph of the body, `Verified: …`: how you verified the change |
| `--refs "…"` | The `Refs:` trailer: `#12`, `owner/repo#12`, a URL, or a ticket key; repeat it for more. Default: the ticket of the task started on this branch. A devkit task id is refused in it, as anywhere in the message |
| `--breaking "…"` | The `BREAKING CHANGE:` trailer: what breaks, and how to move to the new behavior |
| `-a`, `--all` | Stage every tracked change first; in a crew lane, only those inside its scope |
| `--amend` | Amend HEAD (keeps its message without `-m`); warns when HEAD was already pushed |
| `--wip [-m "what"]` | Save everything, untracked files too, as a `wip:` commit instead of a stash |
| `--unwip` | Undo the WIP commit at HEAD; its changes come back uncommitted |

### `dev rebase [--base REF] [--continue | --abort | --skip]`

Fetches and rebases the current branch on `origin/<default>` (or `--base`). It needs a clean tree, lists the files of
a conflict, and on the default branch only fast-forwards.

### `dev push [--force-with-lease] [--ci-passed] [--allow-behind] [--dry-run]`

Pushes the current branch once and sets its upstream, after checking the branch (not the default one, a valid name),
a fresh fetch, that `origin` has nothing you lack, no WIP or fixup commits, a first push that is not behind
`origin/<default>`, the local CI evidence, and no embargo on what it sends.

| Option | Effect |
| --- | --- |
| `--force-with-lease` | After a rebase or amend, on your own branch; refused when it would drop someone else's commits |
| `--ci-passed` | Attest that the full local suite passed on these files (instead of `dev ci --run`) |
| `--allow-behind` | A first push even though `origin/<default>` moved on |
| `--dry-run` | What would be pushed, the evidence, and the pushes this hour |

### `dev pr create | view | ls | checks | merge | ready | comment | review | diff`

`[n]` is a PR number; without it, the PR of the current branch.

| Command | Effect |
| --- | --- |
| `dev pr create [--title T] [--base B] [--draft \| --ready] [--fill \| --body-file F \| --edit] [--ci-passed] [--lang L] [--dry-run]` | Opens the PR of the pushed branch with a title in the repository's convention (a Conventional Commit, or a plain imperative sentence where its recent PR titles are sentences; see [Git and GitHub › Create](git-and-github.md#create)) and the body from the PR template, pre-filled with the commits, the local CI result, and the links (`--fill`, the default). Empty "What and why" or "How to verify" sections are refused unless `--draft`. It needs local CI evidence, except for a draft where no workflow runs on draft PRs (`dev pr ready` then asks for it); where one does, the refusal names it. With `delivery.draft_pr` on, the PR opens as a draft unless `--ready`. `--dry-run` prints the title, the template used, the evidence, and the body; `--body-file -` reads standard input |
| `dev pr view [n] [--body] [--json]` | One-line state: branches, checks, review, conflicts, size, author, age, address |
| `dev pr ls [--all] [--all-projects [--offline]] [--json]` | Your open PRs and those waiting for your review; `--all` adds the others; `--all-projects` covers every project |
| `dev pr checks [n] [--watch [--fail-fast] [--interval S] [--timeout MIN]] [--lines N] [--json]` | Pass, fail, and pending counts; each failing job with its trimmed log (25 lines), or, for a job that never started, its check run's annotation and the next action. Exits with `0` (passed), `1` (failed), or `8` (pending). When every check was skipped (a draft's run skips the jobs with the draft gate), it reports no checks yet and exits with `8`, never passed. `--watch` waits and prints only the result; it also waits up to two minutes for the real run after `dev pr ready` |
| `dev pr merge [n] [--squash \| --merge \| --rebase] [--auto] [--on-local-evidence --why "<reason>"] [--keep-branch] [--dry-run]` | Merges when the checks passed and the reviews allow it, with the repository's method (checks that were all skipped have not passed: it waits for the real run); a squash commit gets the PR title and its "What and why"; then deletes the remote branch (and says it did only once `origin` no longer has it: `remote branch not deleted yet` after an auto-merge GitHub completed at once) and, when the merge test finds it merged, the local branch with its clean worktree (or switches to the default branch and updates it); a long-lived branch (the default and permanent branches, and any branch the delivery policy's `branch_model` or `release_flow` names) stays here and on GitHub; and marks the open work items linked to the merged branch as done (`merged in PR #<n> (<short sha>)` in their changelog; the output names them). `--auto` lets GitHub merge once the checks and reviews the base branch requires pass, which can be before every job ends, and closes no item until then. With checks still running, `--auto` is allowed only when GitHub's merge state is `BLOCKED` (something on GitHub holds the merge until they pass); otherwise it is refused, because GitHub could merge before they end. A repository that does not allow auto-merge is refused too. A PR that can merge now (its checks passed and nothing on GitHub holds it) gets a plain merge, with its cleanup. After `gh` returns, devkit reads the PR again: merged, it does the cleanup; waiting, it says so; neither, it exits with `1`. `--on-local-evidence --why "<reason>"` merges a PR whose failing checks GitHub never started for an account limit (a billing lock or a spending limit: each check is a GitHub Actions job of the PR's head with no step, and its annotation names the limit), on a local run of what CI runs (`dev ci --run`, or its `--resume`) that passed on the PR's head tree; it records the reason, the checks and the evidence in the audit trail (`dev.pr.merge.local-evidence`), then does the usual post-merge work. GitHub merges onto the base as it is now, so it merges only a head that contains the base GitHub reports (`baseRefOid`). It is refused without `--why` or with `--auto`; when a check ran and failed, never started for another reason, still runs, never reported, is a job that ran on another commit, or is a commit status rather than a GitHub Actions check run; when no check failed; when the head or the base is not in this checkout; when the head does not contain the base branch's tip it fetches from origin (GitHub's own base commit can lag it), or that fetch fails, with the fix `git switch <branch>`, `dev rebase`, `dev ci --run`, `dev push --force-with-lease`, then the merge again (on a base branch without protection, a push to it between this check and the merge still lands under the merge, which only branch protection prevents); and when the head's tree has no local CI evidence, or only an attestation (`--ci-passed`) or `dev ci --mark-passed`: only evidence a local run produced counts (`dev ci --run`, its `--resume`, or such a run's evidence carried over when only CI host settings changed since). `--why` without `--on-local-evidence` is refused too. A merge refused for failing checks names it when every failing check never started for an account limit. `--keep-branch` keeps the local branch; in a repository that deletes merged branches (`delete_branch_on_merge`, which `dev delivery apply` sets), GitHub deletes the remote branch anyway, and the merge says so. |
| `dev pr ready [n] [--ci-passed] [--lang L]` | Marks a draft ready after checking its title and required sections. Marking ready starts the one CI run, so it needs local CI evidence for the PR's head, for any PR. For the current branch's PR, the head must be your HEAD, and `--ci-passed` can attest the evidence. For another branch's PR, the head must be in this checkout and have its own evidence (`git switch <branch>`, `dev ci --run`); `--ci-passed` does not count for it |
| `dev pr comment [n] -m "…" \| --body-file F` | Comments on a PR |
| `dev pr review [n] --approve \| --request-changes \| --comment [-m "…"]` | Reviews a PR; `--request-changes` and `--comment` need a message |
| `dev pr diff [n] [--stat \| --patch \| --name-only] [--json]` | Files changed with +/−, largest first (`--stat`, the default), the full patch, or the names only |

### `dev run ls | view | rerun`

| Command | Effect |
| --- | --- |
| `dev run ls [--branch B \| --all-branches] [--limit N] [--json]` | Recent CI runs of the branch on any host (default 8) |
| `dev run view [id] [--failed] [--lines N] [--json]` | A run's failing jobs and their failing step (default: the branch's latest run); `--failed` adds the trimmed logs (30 lines). A job that never started has no log: it is named with its check run's annotation and the next action, and a run GitHub could not start (`startup_failure`) is named `workflow_invalid`. Exits with `1` when a job failed or the run could not start |
| `dev run rerun <id> --flaky "test and evidence" [--all-jobs]` | Re-runs the failed jobs of a run, only with a reason for a proven flaky test, which is recorded in `~/.local/state/devkit/flaky.jsonl` and the project's session log |

### `dev release [V | --version V] [--notes-file F] [--ci-passed] [--sign] [--draft] [--prerelease] [--dry-run] [--why REASON]`

Tags and publishes a release from a clean default branch that is in step with `origin`, by the delivery policy:
the next CalVer version unless you name one (`dev release 26.11.20` or `--version 26.11.20`, with or without a
leading `v`; required for other schemes, such as a PEP 440 version like `0.1.0a17` in a `pep440` project, which
version tags with pre, post, or dev releases imply when no policy is recorded), version files that agree, local CI
evidence,
CI on GitHub not failing or running, and notes from the CHANGELOG section. It creates the annotated (or signed) tag,
pushes it, and creates the GitHub release. A project that releases with release-please or semantic-release is
refused. See [Git and GitHub › Releases](git-and-github.md#releases).

It and `--dry-run` also list the open work items linked to the branches merged since the previous tag and refuse
while any is open. A branch counts when a first-parent merge commit of `<previous tag>..HEAD` names it, or a squash or
rebase merge of its PR, or (off GitHub) a fast-forward. On GitHub a merge commit counts only with the merged PR from
the repository that made it, and its time is the PR's `mergedAt`; a merge dated in the future counts for nothing. Close the shipped ones (`dev task done`, or
`dev task reconcile --apply`), or release anyway with `--why "<reason>"`, which the output and the audit
(`dev.release.open-items`) record. See [Teams and machines › Shipped and stale items](teams.md#shipped-and-stale-items).

Once the release is published (not a `--draft`), it deletes the branches the release merged (merged into it by the
merge test of `dev branch prune`, and not into the previous tag), remote and local with their clean worktrees, prints
each with how it was merged, and names the merged ones it kept and why. `--dry-run` lists them.

While it runs in an agent session, it holds the claim `release:<project>` for 60 minutes and gives it back when it
ends, also after a failure, so another agent session on this Mac cannot release, push a tag, or merge into the
default branch meanwhile. A claim its own session already held stays as it was. When another session holds the claim,
it exits with `3`, names the holder, and says how to break a stale claim
(`dev session release release:<project> --why "…"`); `--dry-run` and your own terminal only warn. See
[Sessions on one Mac](sessions.md).

### `dev issue ls | view | create`

| Command | Effect |
| --- | --- |
| `dev issue ls [--mine] [--label L]… [--state open\|closed\|all] [--limit N] [--json]` | Issues, compact (default: 20 open) |
| `dev issue view <n> [--comments] [--json]` | One issue, with the last five comments when asked |
| `dev issue create --title "…" [--body "…" \| --body-file F] [--label L]… [--assignee A]` | Opens an issue, with attribution removed |

### `dev git <args>…` · `dev gh <args>…`

Run any git or gh command with the same rules: `dev git push` and `dev git commit` get the `dev push` and `dev commit`
checks, `dev git stash` is refused in favor of `dev commit --wip`, and `dev gh pr create`, `dev gh pr merge`, and
`dev gh release create` get the evidence, gate, and policy checks (`--admin` is refused). Everything else runs as
typed. Put git options before the subcommand after `--`, or use `dev git -C DIR`.

## Quality

Tests and unfinished work. See [Testing](testing.md).

### `dev test [run | plan | prove | audit] [-p PROJECT]`

Runs only what a change can break: the tests that failed last time first, and when they pass, the tests that the
changed files can affect (the blast radius). It finds the project's runner (pytest, unittest, Jest, Vitest, Node's
`node --test`, Maven, Gradle, Go, PHPUnit, or Pest) and prints a compact result: each failure with `file:line` and its
first error line, each test file that did not load with its error, apart from the failures, and the path to the full
log. A file that does not load stops no other test (see [Testing](testing.md)).

| Command | Effect |
| --- | --- |
| `dev test` | Last failures first; if they pass, the affected tests. On a branch 100 or more files from its base whose changes reach 50 or more test files, it runs only those your uncommitted changes reach and says what it left out (`partial` in `--json`); with nothing uncommitted it starts none and names the command for your last commit (`dev test --affected` runs them all) |
| `dev test run [<paths>…] [--failed \| --affected \| --all]` | These test files, directories, or runner ids; or only the last failures, only the affected tests, or the full suite. With none of them, what `dev test` runs, and it starts a wide branch's selection too |
| `dev test plan [--all]` | What would run and why (changed file → tests), with the time estimate; runs nothing. `--all`: the whole suite, its full-run time, and the slowest files |
| `dev test red [<tests>…] [--since REF] [--show]` | Before the code: runs the new or changed tests as the tree is now, and passes only when each one fails on an assertion, or because a module or name of the project does not exist yet. A test that passes, a typo in a package's name, a syntax error, and a broken setup are refused. Records the tests with the commit; `--show` lists the records |
| `dev test mutants <file>… [--tests <file>…] [--lines A-B] [--max N] [--accept "<id>: <why>"]` | Plants one small fault at a time in a copy of the tree (an operator, a whole number, a result) and runs the tests that reach the file. Exits 1 while a fault survives without a reason, or when faults were left out (80 per file by default). `--accept` keeps a reason until that line changes. Python follows the syntax tree; other languages change operators and numbers, and a fault that does not compile is not counted |
| `dev test prove [<tests>…] [--runs N] [--since REF] [--only <file>…] [--timeout MIN]` | For each new or changed test, in a temporary copy: it passes `N` times with your change (default 5) and fails with the production files, the changed test helpers and fixtures, and the changed helper code of a Python test module (outside its tests), restored from the base. Each case of a parametrized test has its own row. A test proves the change only by its own failure, never by another test's error. Verdicts: proves the change, does not test the change, flaky, fails with the change, did not run without the change, and cannot be proven when it tests a test helper the change adds, which the run without the change keeps (prove it with `--since <ref>`, the commit before the helper), or when, without the change, it imports a file the change adds, stops at an import, fails in its setup or teardown (a fixture, `setUp`, a `beforeEach`, a class or module setup) rather than in its body, starts a process that cannot import a changed module, is skipped, or reaches the time limit. `--only` undoes only these changed files, or the ones in these folders, and keeps every other change; put the tests before it. `--timeout` is the minutes each run may take (default 10; the run without the change, at most ten times the longest run with it). A test no runner here can run, or a named file that is no test, is listed as not proven with the reason |
| `dev test audit [<paths>…] [--changed] [--min-severity low\|medium\|high] [--rule RULE]` | Tests that cannot fail: no or trivial assertions, empty bodies, swallowed failures, skips without a reason, sleeps, and more. `--changed`: only test files changed on this branch, staged, unstaged, or untracked. Default severity shown: medium and up. `--rule` repeats |

In a crew lane, `dev test`, `dev test plan`, and `dev test prove` without named tests take only the changed files
inside the lane's file scope. The other changed files are another lane's work: devkit leaves them out, names the
first three, and says that `dev test run <test files>` runs them (`outside_lane` in `--json`).

| Option | Effect |
| --- | --- |
| `--since REF` | Compare with `REF` instead of the merge-base with `origin/<default>` (`run`, `plan`, `prove`, `audit`) |
| `--listed` | The files that hold tests are those the runner's own listing names (pytest `--collect-only`, unittest discovery, `vitest list`, `playwright --list`), cached; config `test.listing` turns it on for every run |
| `--runner NAME` | Only this runner: `pytest`, `unittest`, `jest`, `vitest`, `node`, `maven`, `gradle`, `go`, `phpunit`, `pest` |
| `-v`, `--verbose` | Stream the runner's full output (it streams to a terminal anyway) |
| `--json` | The result as JSON |
| `-p PROJECT` | Another project; put it before the subcommand: `dev test -p acme/billing plan` |

```text
  Test plan · fireflysoftwaresolutions/devkit · 135 changed file(s) against origin/main ───
  last failures: none
  .github/workflows/ci.yml  → -  CI file: every test can depend on it
  CHANGELOG.md (+43 more like it)  → -  docs: no tests
  lib/devkit/audit.py (+16 more like it)  → tests/test_ciwatch.py, tests/test_codex_plugin.py, tests/test_crew.py +20  23 test file(s) depend on it
  …
  would run: unittest · 25 file(s) · ~53.8s
```

Exit codes: `0` when the tests pass or nothing needs to run, `1` when a test fails, and `2` when a selection ran no
test at all (a mistyped path, a filter that matches nothing), no runner fits, or plain `dev test` did not start a wide
branch's selection. `dev test prove` exits `0` when a test proves the change and none fails to (a skipped test and one
that cannot be proven are listed and change nothing), `1` when a test passes without the change, fails with it, is flaky,
or did not run, and `2` when none could be proven or no test is left that a runner here can run; `dev test audit` exits `1` on a high finding.

`dev test prove --isolated-imports [test files] --runs N [--since REF] [--json]` uses the current Python's
isolated direct-unittest path for eligible prevention receipts. Ordinary `prove` keeps causal output but writes
no suppression receipt. Observed external or unresolved inputs make the result ineligible; see
[Testing](testing.md#evidence-for-lesson-prevention).

### `dev stubs [<paths>…] [--staged | --since REF | --all] [--json] [-p PROJECT]`

Unfinished work: `TODO`, `FIXME`, `XXX`, `HACK`; "not implemented" in any language; placeholders (`TBD`,
`coming soon`, `lorem ipsum`, `placeholder` or `stub` stated in a comment); and Python functions whose body is only
`...` (abstract methods,
Protocols, `@overload` and `.pyi` files are fine). A line that names its task (`TODO(T-fwk6abc123)`), its issue
(`#123`), or a reason (`devkit: allow-stub <reason>`) is planned work and passes. By default it checks the uncommitted
changes against HEAD (untracked files wholly); `--staged` checks what the next commit takes; `--all` checks every
tracked file. Exit 1 when it finds something.

The same check runs in the Stop hook (the files a development turn edited), which sends the turn back once, and in the
pre-tool hook before `git commit` and `dev commit` (what the commit takes), which adds a warning to the call and lets
it run.

### `dev dead [<paths>…] [--changed | --all] [--duplicates] [--json]`

Dead code: definitions nothing uses, unused imports, code that can never run, and files nobody imports. By default it
checks what this branch's change adds or leaves without a last use, against the same base as `dev test`, and exits 1
when a sure finding has no reason, and 2 when it could not check, such as with a broken configuration. It never deletes
anything, and has no time limit. [Dead and duplicated code](dead-code.md) explains the kinds
and how sure each one is.

| Option | What it does |
| --- | --- |
| `<paths>…` | Limits the answer to these files and folders |
| `--changed` | What this branch's change adds (the default) |
| `--all` | The whole repository; it reports and never fails |
| `--duplicates` | Also blocks of code copied from elsewhere |
| `--accept "<id>: <why>"` | Keeps a finding with its reason in `.devkit/dead-code.json`, which you commit; repeat it for more |
| `--baseline --why "…"` | Accepts all that exists today, without what your current change adds |
| `--prune` | Takes out the accepted findings whose code changed or is gone |
| `--json` | The findings, the accepted ones, the ended ones, and what was left out or could not be read, for scripts; the same bytes on every machine |

### `dev visual <command> … [-p PROJECT]`

Visual diagnosis: an audit of a screen, a component, a journey, a section, or the whole product, with captures that
carry the recipe to take them again, the product map, findings pinned to an element or a map element, and fixes
verified on the same recipe. The [Visual diagnosis guide](visual-diagnosis.md) walks through an audit; the
`visual-diagnosis` skill is the protocol reviewers follow. Every command takes `-p <owner/repo>` before or after its
name; the default is the project of the current folder.

Records go to the handoff repository, `visual/<owner>/<repo>/` (`audits/VA-….json`, `captures/VC-….json`,
`findings/VF-….json`, `map/`, and `media/` after `share`). Pictures, descriptions, and reports stay in the local store,
`~/.local/state/devkit/visual/<owner>/<repo>/`, whose folders are 0700 and files 0600. A refusal prints `✗`, what to
do, and exits 1 having written nothing; a usage error exits 2.

| Command | What it does |
| --- | --- |
| `dev visual start` | Opens an audit of one scope in this session: the question, the task, the surface mode, the matrix of viewports, themes, and states |
| `dev visual screen` | One screen, PDF page, slide, or picture: opens a screen audit when none is open, then captures it |
| `dev visual component` | One component in each of its states, each picture cropped to the element plus 24 px |
| `dev visual journey walk` | A declared journey, or a `--path` from the `--base` URL, in one browser session, a capture at each step. The captures are recorded with the walk once every step is captured: a walk that fails at any step records none |
| `dev visual section` · `dev visual product` | A section under a route prefix, or the whole product, from its crawl; `product` with a PDF captures every page |
| `dev visual map crawl` | Builds or updates the map from a start URL, with GET requests on the same origin only; it follows links 3 deep and stops at 60 screens |
| `dev visual map show` | The map, or one of its earlier versions (`--version`) |
| `dev visual map node add` · `dev visual map edge add` · `dev visual map journey add` | Declare screens, the ways between them, and the journeys through them; each change writes the map's next version |
| `dev visual map state add` · `dev visual map concept add` · `dev visual map component add` | Declare a node's states, the concepts the product shows, and the components to compare across screens |
| `dev visual map remove` · `dev visual map apply` | Remove an item, or apply a declared map from a JSON file, with the reason |
| `dev visual map attach` | Attaches captures and findings to their nodes; `--choose VC-…=<node>` settles a capture that matches more than one node |
| `dev visual map check` | The structure signals (orphans, dead ends, journeys over budget, lost context, …), kept on the audit |
| `dev visual map draw` | The map and journey diagrams, each passing `dev diagram check`; SVGs in the local store |
| `dev visual capture` | Captures into the session's audit (or `--audit`): every viewport and theme of its matrix; `--again VC-…` takes the same recipe again; `--remove` takes a stray capture out of its audit, and `--move` puts one, with its findings, into the audit `--audit` names |
| `dev visual check <file>` | Draws an SVG or a local HTML page or deck, or each of a folder, at the size it is used at, and exits 1 on text that is cut off, boxes that almost line up or almost match, lines that stop short of their box, parts it does not get, and slides that were not shown; asks other hosts for nothing without `--remote`, does not check contrast, and keeps no record |
| `dev visual check` | Runs the checks again on a capture's recipe, or on each capture of an audit (`--only` some of them): a signal found again keeps its number and triage, and a new one takes the capture's next number |
| `dev visual signal ls` · `dev visual signal dismiss` | The checks' signals, and a dismissal with its reason and the model that judged it; `--check` dismisses every untriaged signal of one check (and `--rule`) in the audit at once |
| `dev visual pass` | Records a pass `--clean` with what was checked, `--na` with the reason, or `--covered-by` a finding on the same recipe at another width or theme |
| `dev visual describe` · `dev visual marks` · `dev visual judge` | The description as text with element ids; the tiles and the set-of-marks copy; a judgment with marks |
| `dev visual finding add` | One problem pinned to an element (`--element`, `--mark`, `--selector`), a `--region`, a signal (`--from`), or a map element, with its rule, severity, fix, and modern-web-guidance id (`--guide`) |
| `dev visual finding ls` · `dev visual finding show` | The findings that match the filters; one finding with its anchor and history |
| `dev visual finding set` · `dev visual finding close` | Fixing or fixed, `open` to send a fixed or verified finding back, a new severity, or a root; closed as `wontfix`, `duplicate`, or `not-a-problem` with the reason |
| `dev visual finding task` | A work item that links to the finding (`visual:VF-…`), and the finding to it |
| `dev visual finding move` | Puts a finding on another capture of its audit (`--to VC-…`), for a screen whose route or steps changed, so that verify replays that capture's recipe from then on. Its element is found again there by its locator, test id, id, selector, or role and name, or named with `--element`, `--mark`, `--selector`, or `--region`; `--why` is kept in its history. A `verified` finding is `fixed` again until verify shows the fix on the new recipe. See [Visual diagnosis › Fix and verify a finding](visual-diagnosis.md#fix-and-verify-a-finding) |
| `dev visual verify` · `dev visual compare` | The recipe again after a fix, compared with the picture before (`--accept --on VC-…` for a fix whose recipe can no longer run, with `--route` when its screen moved). A replay whose page answers 404 or 410, where the original did not, keeps the finding's status and names `finding move` and `--accept --on`; two captures compared |
| `dev visual report` | The audit's HTML report in the local store (`--open` opens it), or `--md` for a pull request |
| `dev visual share` | Copies the pictures a finding or audit uses into the handoff repository as WebP: 400 KB each, 8 MB an audit |
| `dev visual ls` | The project's audits: their open findings by severity, and the signals not triaged yet |
| `dev visual scrub` | Names each Mac in older visual records by its machine id, never its hostname: a dry run until `--apply`; `--all` covers every project the handoff repository holds visual records of. See [Visual diagnosis › Older records that name a Mac by its hostname](visual-diagnosis.md#older-records-that-name-a-mac-by-its-hostname) |

Every option, by command:

```text
dev visual start --scope screen|component|journey|section|product "<question>" [--task "…"]
                 [--mode operate|read|persuade|experience] [--viewport WxH …] [--theme light|dark …]
                 [--state "<name>" …] [--include VA-… …]
dev visual screen <url|file> [--page <n>] [capture options]
dev visual component <url> --element "<selector>" --states "<state>,…" [--state-do "<state>=<step>" …] [capture options]
dev visual journey walk (J:<slug> | --path "<node> > <node> > …" [--base <url>]) [capture options]
dev visual section <url> --within "<route prefix>" [crawl options] [--audit VA-…] [--viewport WxH …] [--theme …]
dev visual product <start url|file.pdf> [crawl options] [--audit VA-…] [--viewport WxH …] [--theme …] [--pages 1-12]

capture options: [--state "<name>"] [--node <id>] [--viewport WxH …] [--theme light|dark …] [--dpr 1|2]
                 [--do "<step>" …] [--storage-state <file>] [--data "<note>"] [--clock <ISO time>] [--locale en-US]
                 [--timezone UTC] [--forced-colors] [--contrast more|no-preference]
                 [--vision deuteranopia|protanopia|tritanopia|achromatopsia|blurred] [--pages 1-12]
                 [--mask "<selector>" …] [--css "<rules>"] [--remote] [--no-check] [--audit VA-…]
crawl options:   [--within "<prefix>"] [--depth 3] [--max 60] [--avoid "<word>" …] [--exclude "<glob>" …]
                 [--storage-state <file>] [--do "<step>" …] [--remote]

dev visual map crawl <url> [crawl options]
dev visual map show [--json] [--version <n>]
dev visual map node add <id> --title "…" [--route "/invoices/:id" | --page <n>] [--kind screen|overlay|page|slide|external]
                 [--final] [--why "…"]
dev visual map edge add <from> <to> --trigger "<role and name, or selector>" [--kind nav|action|submit|redirect|back|next|external]
                 [--when "<condition>"] [--why "…"]
dev visual map journey add J:<slug> --actor "…" --task "…" --path "<node> > <node> > …" [--do "<step>" … per step]
                 [--expect "<outcome>"] [--decision "<node>: <condition>" …] [--budget <steps>] [--keeps "<value>" …]
                 [--why "…"]
dev visual map state add <node> <state> [--from <state> --on "<event>"] [--why "…"]
dev visual map concept add <Name> [--relates "<Other>:<relation>" …] [--label "<node>=<text shown>" …] [--why "…"]
dev visual map component add <id> --selector "<pattern>" [--why "…"]
dev visual map remove <node|edge|journey|concept|component> --why "…"
dev visual map apply <file.json> --why "…"
dev visual map attach [--choose VC-…=<node> …]
dev visual map check [--audit VA-…]
dev visual map draw [--journey J:<slug>] [--section "<prefix>"]

dev visual capture (<url|file> | --again VC-…) [capture options]
dev visual capture VC-… (--remove | --move --audit VA-…) --why "…"
dev visual check <VC-…|VA-…> [--only <check,…>] [--remote]
dev visual check <file.svg|file.html|folder> [--viewport WxH …] [--theme light|dark] [--do "<step>" …] [--next "<step>"] [--only <check,…>] [--remote]
dev visual signal ls [VC-…|VA-…] [--untriaged]
dev visual signal dismiss (<VC-…#n|VA-…#n> | --check <check> [--rule <rule>] [--audit VA-…]) --why "<reason>"
                 [--model <id>|human]
dev visual pass <VC-…|VA-…> <pass> (--clean "<what was checked>" | --na "<reason>" | --covered-by VF-…)
dev visual describe VC-… [--outline | --interactive | --regions | --json]
dev visual marks VC-… [--tier high|standard]
dev visual judge VC-… --pass <pass> [--first-look "<mark>,<mark>,<mark>"] --note "…" [--model <id>|human]
dev visual finding add [<VC-…>] (--element E<n> | --mark <n> | --selector "<selector>" | --region x,y,w,h | --from <signal>)
                 [--page <n>] [--node <id>[#<state>] | --edge <from>><to> | --journey J:<slug>#<step>]
                 [--evidence-capture VC-… …] --pass <pass> [--rule <scheme:id> …] --severity P0|P1|P2|P3 --title "…"
                 --impact "…" [--evidence "<observed vs expected>"] --fix "…" [--guide <id>] [--root VF-…] [--audit VA-…]
dev visual finding ls [--status open,reopened] [--severity P0,P1] [--pass <pass>] [--audit VA-…] [--json]
dev visual finding show VF-… [--json]
dev visual finding set VF-… (--status fixing|fixed|open --why "…" [--commit <sha>] | --severity P1 --why "…" | --root VF-…)
dev visual finding move VF-… --to VC-… [--element E<n> | --mark <n> | --selector "<selector>" | --region x,y,w,h] --why "…"
dev visual finding close VF-… --as wontfix|duplicate|not-a-problem --why "…" [--of VF-…] [--decision D<n>]
dev visual finding task VF-…
dev visual verify <VF-…|VA-…> [--accept [--on VC-… [--route "<new route>"]] --why "…"] [--remote]
dev visual compare <VC-before> <VC-after>
dev visual report [VA-…] [--md] [--open]
dev visual share <VF-…|VA-…>
dev visual ls [--json]
dev visual scrub [--apply] [--all]
```

A finding's `--selector` names an element of the capture's description: its own selector or locator, as
`dev visual describe VC-… --interactive` prints them, or `role=<role>[name="<name>"]`; a selector that matches more
than one element is refused, with two selectors that each match one. `--rule` takes `wcag:<criterion>` (WCAG 2.2), `nielsen:<1-10>`,
`check:<id>`, `map:<id>`, `impeccable:<rule>`, `ds:<rule or token>`, and `platform:<guideline>`; devkit checks the first
four against its catalog. A finding from a signal (`--from`) takes the signal's rule and measurement when you give
none.

`dev visual check` takes the page again on the capture's recipe and keeps the signals on the capture: one found again
keeps its number and triage, a new one is numbered after the capture's last, and one not found this time stays with
its triage. It writes no new capture, so the page must still lay out as the capture's picture shows it. A signal
dismissed with `--check` is one of that check: a signal that another source's signal folded in stays untouched, so
dismissing advice never dismisses a WCAG failure. `--covered-by` takes a finding of the same audit and the same pass,
on the capture's recipe at another width or theme; the report counts the pass as findings.

When a command refuses:

| Message | What to do |
| --- | --- |
| `No audit is open in this session` | Start one: `dev visual screen <url>` for one screen, `dev visual start --scope <scope> "<question>"` for more |
| `The page of VC-… lays out differently now` · `The description of VC-… is not on this Mac` | `dev visual check` changed nothing: take the page as it is now, with its own signals, with `dev visual capture --again VC-…` |
| `VF-… sits on VC-…, which is not VC-…'s recipe at another width or theme` | Record the pass with a finding of its own, `--clean`, or `--na` |
| `<host> is not on this Mac` | Capture fixture or demo data only, with `--remote` |
| `gitleaks is not installed` · `node is not installed` · `The pinned Playwright is not installed` | `dev install --only tools` |
| `npm root -g gave no folder` | npm failed, did not answer in time, or printed nothing on both of its tries (25 s each), which is not a missing install: check that `npm root -g` prints a folder here, then capture again or run the command again. When it says npm is not installed, run `dev install --only tools` |
| `Step N, <step>, found nothing in 10 s` | Fix the step's target, or add a `wait` step before it; nothing was recorded |
| `E412 is not in the description of VC-…` · `Mark 14 is not on the marked copy` | List the elements (`dev visual describe VC-… --interactive`) or the marks (`dev visual marks VC-…`) |
| `The picture of VC-… does not match its record` | The local picture changed: `dev visual capture --again VC-…`, then share the new capture's finding |
| `Only dev visual verify marks a finding verified` | Fix it, set `--status fixed --commit <sha>`, then `dev visual verify VF-…` |
| `The map changed to v5 on <Mac>` | Run the command again: it reads the new version |

See also the [Visual diagnosis guide](visual-diagnosis.md), `dev diagram` for the map's diagrams, and `dev test` for the
project's own visual regression tests.

## Files

Agents and people both use these safe, token-light commands. Their output is compact and capped: every list ends with a
`+N more — narrow with …` line, and it is plain text when it is not a terminal. A refusal names the reason and the
flag that overrides it (or says there is none), and a refused batch changes nothing. The global instructions send
agents to these commands instead of raw `rm`, `mv`, and `cp`, which run unchecked.

### `dev files [<path>] [-d DEPTH] [--all] [--max N] [--json]`

A compact tree that respects `.gitignore`: folders first, file counts, sizes from 100 KB (files) and 1 MB (folders) up,
git markers (`M`, `??`, …), and noise folded away (build output, `.git`). In folders with more than 20 files,
extensions with at least 8 files fold into one line.

| Option | Effect |
| --- | --- |
| `-d`, `--depth N` | Levels to expand (default 2) |
| `--all` | Include gitignored files and build output |
| `--max N` | Line cap (default 80; `0` for none) |
| `--json` | Machine-readable output |

### `dev find [<pattern>] [<path>] [options]`

Finds files by name, respecting `.gitignore`, with paths relative to where you are. The pattern is a glob when it looks
like one (`*.py`) and a regular expression otherwise; it ignores case unless it has a capital letter. It uses `fd`
when installed.

| Option | Effect |
| --- | --- |
| `-e`, `--ext EXT` | An extension; repeat it |
| `-t f` · `-t d` | Files or folders only |
| `-g`, `--glob` · `--regex` | Force the pattern type |
| `-p`, `--full-path` | Match the whole path, not only the name |
| `--changed` | Only paths git reports as changed or untracked |
| `--since WHEN` | Changed within `30m`, `2h`, `2d`, `1w`, or since `YYYY-MM-DD` |
| `--size SIZE` | At least (`+1M`) or at most (`-100k`) that size |
| `--all` | Include gitignored files |
| `--max N` · `--json` | Result cap (default 60) · JSON |

### `dev grep <pattern> [<paths>…] [options]`

Searches file contents with ripgrep (a Python fallback when it is missing) and prints `file:line: text`, trimmed to
one line and capped, five matches per file by default. Case is smart unless you say otherwise.

| Option | Effect |
| --- | --- |
| `-i` · `-s` | Ignore case · case-sensitive |
| `-F` · `-w` | A literal string · whole words |
| `-g GLOB` | Include or exclude files: `-g '*.py' -g '!tests/**'` |
| `-t TYPE` | A ripgrep file type: `py`, `ts`, `java`, … |
| `-l` · `--count` | Matching files only · matching lines per file |
| `-C N` | Context lines |
| `--max N` · `--max-per-file N` | Line cap (default 60) · matches per file (default 5) |
| `--all` | Include gitignored files |
| `--ast [--lang LANG]` | Structural search with ast-grep (`$X` metavariables) |
| `--json` | JSON |

### `dev diff [REV…] [PATH…] [options]`

A token-light `git diff`: the changed files and their line counts first, then hunks with one line of context. Lock
files, minified files, snapshots, build output, and generated code fold to one line, and so does any file with more
than 300 changed lines. Outside git, or with two untracked paths, it compares the two paths directly.

| Option | Effect |
| --- | --- |
| `--staged` | Staged changes |
| `--names` | Changed paths only |
| `--word` | Word diff |
| `--syntax` | Structural diff with difftastic (`difft`) |
| `-U N` | Context lines (default 1) |
| `--max N` · `--fold N` | Total line cap (default 300) · fold files with more changed lines (default 300) |
| `--no-index` | Compare two paths directly |

### `dev rm <paths>… [flags]` · `dev rm --undo [N]` · `dev rm --list`

A safe delete. `dev rm` never unlinks: it moves paths to the macOS Trash and records each one in
`~/.local/state/devkit/trash.jsonl`, so `dev rm --undo` puts them back. The deletion of a tracked file is staged in
git, like `git rm`, and undoing it unstages it.

```text
$ dev rm README.md
✗ dev rm refused 1 of 1 path; nothing was deleted
  README.md: tracked by git (the deletion is staged, like git rm) → retry with --tracked
$ dev rm -r lib/devkit/__pycache__
trashed lib/devkit/__pycache__/ (1.7 MB) · undo: dev rm --undo
```

It refuses, unless you give the flag that matches the reason:

| Reason | Flag |
| --- | --- |
| A folder | `-r` |
| Tracked by git | `--tracked` (the deletion is staged) |
| Uncommitted changes, untracked files, gitignored local files that git cannot restore (`.env`, keys, databases), or a folder outside git in the workspace | `--discard` (it stays in the Trash) |
| A file that a running process has open, or a folder a process works in | `--force-in-use` |
| Outside `~/Development`, the scratchpad, and the temp folders | `--outside` |

Some paths have no flag, and the refusal says what to do instead: system and home folders (even when they do not
exist on this Mac), the folder you are in, the workspace root and its owner, host, and `_local` project folders, the
handoff repository and its managed folders, a repository checkout, a worktree (`dev wt rm`), a submodule, a `.git`
folder and anything inside it except a stale lock file, a folder that contains a repository, and devkit's own
folders. Gitignored build output and temp files need no flag.

| Option | Effect |
| --- | --- |
| `-f` | Skip paths that do not exist (it never overrides a safety check) |
| `--dry-run` | Show the plan, change nothing |
| `--why "…"` | A reason, kept in the manifest |
| `--undo [N]` | Restore the last `N` `dev rm` runs (default 1); a path that exists again is not overwritten |
| `--list` | Recent deletions, newest first |

### `dev mv <src>… <dest> [options]` · `dev cp <src>… <dest> [options]`

Move, rename, or copy without overwriting anything silently. With more than one source, the destination must be a
folder.

| Option | Effect |
| --- | --- |
| `-f`, `--force` | Replace what exists; the old version goes to the Trash, and `dev rm --undo` restores it |
| `--dry-run` | Show the plan, change nothing |
| `--cross` | `dev mv` only: move to another project or out of the workspace |
| `-r` | `dev cp` only: copy folders |
| `--skip-heavy` · `--include-heavy` | `dev cp -r` only: copy without, or with, `.git`, `node_modules`, and `.venv` |

- **Never clobbers.** When the destination exists, the command refuses unless you pass `-f`. A folder copied onto a
  folder replaces only the files present on both sides.
- **Keeps git right.** `dev mv` uses `git mv` for tracked files that stay in the same repository.
- **Keeps the layout.** A destination that breaks the workspace layout, a backup-style name (`*.bak`, `* copy.*`), a
  copy of a repository, or a sibling copy such as `repo-pr12` is refused; use `dev wt new <branch>` for a parallel
  checkout.
- **Protects the workspace.** `dev mv` refuses the paths that `dev rm` protects (use `dev adopt` to move a
  repository). `dev cp -r` refuses to copy `.git`, `node_modules`, or `.venv` until you choose `--skip-heavy` or
  `--include-heavy`.

## Tracking and disk

### `dev canary [--days N] [--limit N]`

The instruction-canary report: per agent, how many tracked replies in the last `N` days (default 7) started with the
`[Firefly> DevKit]` marker, then the most recent replies without it (default 20) with an excerpt. Replies that carry
the marker are also scored for the format of the status block; `dev`, `dev overview`, and `dev doctor` show that score
as `format N%`. The rate counts first replies only: a reply that carried the block after a reminder is counted
apart, and `dev doctor`, `dev overview`, and `PROJECTS.md` show it as `N corrected after a reminder`, with the rate per
surface (terminal, Claude Desktop, ChatGPT app) when sessions ran on more than one.

Its Stop hook section counts, per day and rule, what the Stop hook did at the end of a turn (the aim is no turn sent
back):

| Line | What it counts |
| --- | --- |
| `sent back` | Turns the Stop hook sent back for more work, such as a missing skill or a CI run with nothing to wake the agent |
| `prevented by a reminder` | Reminders given during the turn that the turn then satisfied, so no send-back was needed |
| `reminded, not sent back` | Presentation rules a final message missed (the status block, a role, the Progress line, the reply language), recorded and reminded at your next development prompt instead of sending a reply you already read back |
| `added to a send-back` | Presentation rules a final message missed in a turn that went back for other work: the reminder joined that send-back |

### `dev sync [--offline] [--scheduled] [--no-push] [--quiet]`

Rebuilds the projects map (`PROJECTS.md`, `TASKS.md`, `ACTIVITY.md`, `registry.json`), the generated blocks of the
handoff notes, this machine's presence file and the dashboard, then commits and pushes the handoff repository when
something changed. A sync you run, the hourly one and the one at the end of a session push at once; a background sync
(the hooks' and queued runs) pushes at most once every `sync.push_interval` seconds (default 300), and one background
flusher per Mac pushes what waited, on time. A file over 45 MB is never committed, and `git gc --auto` runs only in
the hourly sync. Hourly (`--scheduled`) and at the end of a session, it first backs up every project's branches
that the branch map shows as not backed up, with the checks of `dev backup` and only the commits older than
`backup.after_minutes` (default 30: a younger commit may still be amended); `backup.auto: false` turns that off, and
`--offline` or `--no-push` skip it. It backs up only the projects whose backup policy is `on` (by default a
private repository; a public one asks first, through `dev backup`), and it never asks. A push that is rejected because another machine pushed first is rebased and
tried once more; a push that still fails is recorded in the audit trail and shown in "Needs attention" until a push succeeds.
When you run `dev sync` yourself and its commit or push of the handoff repository fails, it ends with a warning line
instead of the check mark and exits with `1`, and the "synced" time `dev` shows stays at the last sync that worked;
the hourly sync prints the same warning (unless `--quiet`) and exits with `0`. A `.git/index.lock` that a stopped
git left in the handoff repository is removed once nothing uses it, and recorded (see
[Teams and machines › The handoff repository stopped syncing](teams.md#the-handoff-repository-stopped-syncing)).
Files it cannot write, in a read-only folder or on a full disk, are named, and it commits and pushes the others.

You rarely need to run it: devkit queues a background sync at every commit, push, merge, tag, PR,
release, and handoff change (see [Teams and machines › Near-real-time sync](teams.md#near-real-time-sync)), and the
`sync` job runs it every hour.

| Option | Effect |
| --- | --- |
| `--offline` | No GitHub API calls and no branch backup: it uses the cached PR data, of any age. The handoff repository is still pulled and pushed (add `--no-push` to keep it on this Mac) |
| `--scheduled` | Background mode (the `sync` job): pull first, release expired locks, refresh PR states and sizes, rotate logs. When the `gc` or `sleep` job is not installed, it also applies the safe cleanup (with `gc.auto` on) or runs `dev sleep` once a day. Without `--offline` or `--no-push`, that cleanup also deletes merged branches on `origin`; with either, it keeps every branch there |
| `--no-push` | Commit but do not push |
| `--quiet` | No output |

### `dev du [<name>] [--plan] [--refresh] [--json]`

What fills your disk, why, and what you can safely free. For each project on this Mac (a footer counts the portfolio
projects that are not): the main checkout, managed worktrees, Claude Code and Codex worktrees, and copies outside the
layout (flagged `!`), each with its size, branch or PR state, changes, last activity, and its largest ignored folders
by kind (build output, dependencies, caches), found by measuring. Then Colima, one line per profile (its status, its
disk on the Mac, and, for a running profile, what its virtual machine uses and the free space macOS has not got
back), what Docker holds, agent data and caches with whether each is safe to clear, and a plan to free space, ranked
by the space each item frees, with its safety, its risk, and its command. Only running profiles count as space to
return to macOS. A stopped profile other than `default` is a `check first` item with the
`colima delete -p <profile> --data` command to run yourself. Nothing is deleted.

The measurement is cached with its time and shown in under 2 seconds; it is taken again when it is older than 12
hours, or when it dates from before devkit measured each Colima profile. What it measures and what is safe to delete are in
[Disk use](disk.md).

| Option | Effect |
| --- | --- |
| `<name>` | One project, by alias or part of its name, and its plan items |
| `--plan` | Only the plan to free space |
| `--refresh` | Measure again now, with fresh PR states |
| `--json` | The measurement and the numbered plan as JSON, with full values (the dashboard reads it) |

### `dev free [<n>…] [--safe] [-y]`

Frees items of the plan that `dev du` showed, by number. Without numbers it prints the plan. With them, it lists
exactly what it deletes and the space, asks `Delete it? [y/N]` once, checks safety again at that moment (changed
files, commits that are not pushed, a program working in the folder), then reports what it freed; a refusal says
why and what to do. A number always means the item you saw: if a newer measurement changed the plan, `dev free`
prints the new plan and deletes nothing. It removes worktrees and copies with `git worktree remove`, deletes only
folders git ignores, runs the tool's own command for a cache or Docker images (and says which), and never prunes
Docker volumes. Every deletion is in the audit trail. A worktree whose branch the merge test of `dev branch prune`
finds merged, also by squash or cherry-pick, counts as merged, not as unpushed. It holds the lock that every command
that removes a worktree takes, so none removes one while it asks; when another one holds it for 5 seconds, it deletes
nothing and exits with `1` (see [Disk use › Free space](disk.md#free-space)).

| Option | Effect |
| --- | --- |
| `<n>…` | The plan items to free, for example `dev free 2 4` |
| `--safe` | Every item of the plan marked `safe` |
| `-y`, `--yes` | Do not ask first (for scripts); in a shell that is not a terminal, `dev free` refuses without it |

### `dev gc [<n>…] [--safe] [-y] [--apply] [--auto-only] [-v]`

The same as `dev free`, under its old name, for scripts. `--apply` runs the unattended cleanup instead: it plans with
fresh PR states, asks for confirmation in a terminal (skip it with `-y`), and then syncs; it exits with `0` after a
cleanup that worked even when that sync's push fails, which the sync's warning says. Run by an agent, it
applies without asking in auto mode, and needs `-y` in guided mode. `-v` also lists what that
cleanup keeps and why. `--auto-only` applies only the actions that are safe without a person, which is what the
nightly `gc` job runs. The rules are in [Disk and cleanup](disk-and-cleanup.md).

That cleanup also closes merged branches with the merge test of `dev branch prune`: an idle, clean worktree whose
branch is merged (also by content) goes with its branch; a merged local branch that has not moved for
`gc.grace_hours` goes; and a merged remote branch goes only when its pull request merged or devkit pushed it as a
backup. Anyone else's merged remote branch is listed as kept: `dev branch prune --apply` deletes it.

It also prunes the local pictures of visual diagnosis (`~/.local/state/devkit/visual/<project>/blobs/`) that are
older than 30 days and that no open finding uses (open, reopened, fixing, or fixed: the finding's capture, its
evidence captures, its verification capture, and the difference picture). The tiles and the marked copy of their
capture go with them. It checks again right before deleting, and keeps every picture of a project whose records it
cannot read.

Only when you set `codex.session_days`, it also removes the Codex chats untouched for that many days, and keeps one
that changed since the plan (see [Disk and cleanup › Codex sessions](disk-and-cleanup.md#codex-sessions)).

### `dev jobs [ls | show | run | logs | journal | set | enable | disable | install]`

devkit's scheduled background work as launchd jobs: `sync`, `sleep`, `gc`, `repair`, `audit`, `update-check`,
`doctor`, and `lessons`. See [Scheduled jobs and the audit trail](jobs-and-audit.md).

| Command | Effect |
| --- | --- |
| `dev jobs` · `dev jobs ls` | Every job: state (`on`, `not loaded`, `off`), schedule, last run, next run, and what it does |
| `dev jobs show <job>` | The job's command, schedule, timeout, notifications, log, and its recent runs |
| `dev jobs run <job>` | Runs it now, with the same log, journal entry, audit record, and notification |
| `dev jobs logs <job> [-n N]` | The last lines of its log (default 60) |
| `dev jobs journal [--days N] [-n N]` | Past runs of every job: start, result, duration, last line |
| `dev jobs set <job> --every 30m \| --at 03:30 \| --weekly "mon 09:00" [--why "…"]` | Changes the schedule in your configuration and reloads the job |
| `dev jobs enable <job>` · `dev jobs disable <job> [--why "…"]` | Turns a job on or off |
| `dev jobs install` | Writes and loads every enabled job from the configuration, unloads the ones turned off, and replaces the old `com.devkit.sync` agent. A load that launchd refuses is tried five times; a job that stays unloaded shows as `failed`, with launchd's reason |

### `dev audit [verify | export | show <id> | stats | config] [filters] [--format F] [-o FILE]`

The audit trail: every changing `dev` command, settings change, missed status block, handoff
write and push, settings repair, cleanup, and job run, with secrets redacted. See
[Scheduled jobs and the audit trail › The audit trail](jobs-and-audit.md#the-audit-trail).

| Command | Effect |
| --- | --- |
| `dev audit [filters]` | The matching records, newest first |
| `dev audit verify [--team]` | Checks that each record is chained to the one before it and reports the first broken link; `--team` also checks the handoff repository's copies |
| `dev audit export --format jsonl\|csv\|ocsf\|cef [-o FILE] [filters]` | The matching records in one format; `-o` writes a file only you can read, and the export itself is recorded |
| `dev audit show <id>` | One record in full, as JSON (a unique start of its id works) |
| `dev audit stats [filters]` | Record counts by category and by day |
| `dev audit config` | The audit settings in effect |

| Option | Effect |
| --- | --- |
| `--days N` | The window (default 7, unless `--since` or `--until`; fractions work) |
| `--since DATE` · `--until DATE` | From or up to a date, `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM` in local time; `--until` is included |
| `--action PREFIX` | Only actions that start with it: `job`, `dev.push`, `handoff`, or `guard` for records written before 26.11.19 |
| `--actor TEXT` | Only records whose `user@host agent` contains it |
| `-p PROJECT` · `--member NAME` | One project (`owner/repo`), or one crew member (`Tank`) |
| `--category C` | `change`, `decision`, `refusal`, `security`, `lifecycle`, `job`, `release`, `data`, or `config` |
| `--severity S` | This severity or a higher one: `info`, `notice`, `warning`, `critical` |
| `--outcome O` | `ok`, `blocked`, `failed`, or `recorded` |
| `--grep REGEX` | A regular expression over the action, target, detail, and reason |
| `--team` | Every machine, from `audit/` in the handoff repository, plus this one |
| `--format F` · `--json` | `table`, `json`, or `csv` (`--json` is `--format json`); for `export`, `jsonl`, `csv`, `ocsf`, or `cef` |
| `-o FILE`, `--out FILE` | With `export`: write to this file instead of the terminal |
| `-n N` | The newest N records (default 60) |
| `--quiet` | With `--publish`, the `audit` job's command (see [Internal commands](#internal-commands)): prints nothing |

## Environment

### `dev setup [-y] [--skip-packages] [--resume] [--preview]` · `dev setup prompt | commit-template | shell [--remove] [-y]`

The installation and configuration wizard. It detects the Mac, GitHub, and both agents. It asks which agents to use
(Claude Code and Codex, Claude Code only, or Codex only), and, in Customize, the development root, the handoff
repository, the agents' permission modes, your stacks, your git hosts and the commit template, clouds, the Docker VM
(and whether to start it at the end), automation, and the settings lock. It shows the review and applies it only after
you choose **Apply**: the packages for your stacks, hosts, and clouds, each chosen agent that is missing, `dev install`,
Docker; then the sign-in panels, the settings lock, and `dev doctor`, and a summary with the command for each item
left. Run it again to change your choices.

Before its first question, it checks that `dev install` would pin the checkout (`dev install --check-pin`). When it would not, the setup does not start: it prints `✗ dev install would refuse this checkout, so the setup did not start.` with the reason, says that nothing changed, and exits with `1`.

It asks nothing when an agent started it, when there is no terminal to answer from, or with `--yes`. It then takes
the recommended answer to each question (with `--yes`, it keeps the settings you saved before; for a setup that did
not finish, the answers you saved), and reports missing login, trust, sudo, or host permissions without claiming
setup completed. It always starts with a notice that says why it asks nothing and how to choose instead:

```text
  ! No questions this time: devkit takes the recommended answer to each.
    Why: devkit was started by an agent (Claude Code), not by you.
    Press Enter to answer the questions here, or Ctrl+C to stop.
    To choose later, run this in your own terminal:
      dev setup
    Going on in 10 seconds.
```

The countdown runs only when an agent is detected and both the input and the output are a terminal, so a person may
be there, for example when devkit takes your own terminal for an agent's. Enter opens the questions there, `Ctrl-C`
stops with `Nothing changed.` and exit code `2`, and when the 10 seconds are up it goes on with the recommended
answers. Without the countdown, the notice names `dev setup` to run in a terminal of your own.

| Option | Effect |
| --- | --- |
| `--resume` | Continue the last setup where it stopped: a quick check of the steps done, then every step that is not done, with the answers you gave. It also continues saved choices whose install never finished, in the line prompts too. With nothing to continue, it says so and exits with `0`. Plain `dev setup` offers the same when a saved setup did not finish |
| `--preview` | Draw every screen of the setup with fixed sample data, one after the other, as wide as the terminal, and change nothing; `COLUMNS=60 dev setup --preview` draws them 60 columns wide. The screens include **Pick up where you left off?** for a paused setup and for an unfinished install |
| `-y`, `--yes` | Take every default without asking; in a terminal, the sign-ins still ask |
| `--skip-packages` | Skip toolchain packages for this run; bootstrap prerequisites and selected-agent installers still apply |

Exit codes: `0` devkit is ready (sign-ins may be left), `1` a required step failed, `dev install` would refuse the checkout, or you quit before applying, `2`
not signed in to GitHub or stopped during the notice's countdown, `130` paused by you. See
[When a step fails or you stop it](getting-started.md#when-a-step-fails-or-you-stop-it).

`dev setup prompt` sets up only the [prompt helper](getting-started.md#the-prompt-helper): it says what it changes,
asks once, and then shows the helper in the prompt you use. With Starship it adds a marked block to
`~/.config/starship.toml` (or `$STARSHIP_CONFIG`) after a backup, and puts the helper after your git branch. Without
Starship, `oh-my-posh`, or Powerlevel10k it turns on devkit's own zsh block in `shell/devkit.zsh`, so `~/.zshrc` stays as
it is. For `oh-my-posh` and Powerlevel10k it points you to the snippet for your theme. A no is remembered: `dev install`
does not ask again. `--remove` removes the helper.

`dev setup commit-template` asks again whether new commit messages open with
[devkit's commit template](git-and-github.md#the-template-in-your-editor), even after a no. A yes sets
`commit.template` in the own git config of each repository that has none; repositories with a template of their own
keep it. `--remove` takes devkit's template out of every repository and records a no, so `dev install` leaves them
alone.

`dev setup shell` turns on the [zsh helpers](getting-started.md#tab-completion-and-the-zsh-helpers): fzf pickers on
<kbd>Ctrl</kbd>+<kbd>X</kbd> <kbd>i</kbd> (a work item), <kbd>p</kbd> (a project) and <kbd>b</kbd> (a branch),
`dpick`, and `dcd` without a project. It says what it changes and asks; the answer is a file that `shell/devkit.zsh`
reads, so `~/.zshrc` stays as it is. A saved no is remembered.

| Option | Effect |
| --- | --- |
| `-y`, `--yes` | Accept every default, without questions |
| `--skip-packages` | Skip toolchain packages and the installer's tools step for this run; keep saved requirements |
| `prompt` | Only the prompt helper |
| `commit-template` | Only the commit template |
| `shell` | Only the zsh helpers |
| `--remove` | With `prompt`, `commit-template` or `shell`: take it out again (the Starship block too, after a backup) |

### `dev doctor`

In a terminal it opens with a one-line header, `✦ devkit  doctor`, and the version. It checks the installation
against your saved choices in `~/.config/devkit/config.json`. Selected agents, stacks,
frameworks, hosts, clouds, and optional skill groups determine requirements. The base package groups and GitHub
remain required. An installed
CLI or app does not select an integration. Missing or broken selected components still fail; use `dev config show`
to inspect the choices and `dev setup` to change them.

A framework adds its runtime even when absent from `stacks`. An absent `frameworks` key keeps legacy defaults;
`[]` selects none. See [Configuration › Frameworks](configuration.md#frameworks). Installation health is separate
from the skills a particular task requires.

Checks the toolchain, GitHub sign-in and git identity, the telemetry settings gh and Homebrew save themselves (a
warning while one is on; see [Configuration › Data that leaves your Mac](configuration.md#data-that-leaves-your-mac)),
the workspace (PATH and the `dev` it finds first, which
must be the `~/.local/bin/dev` link to the pinned copy, shell, config, handoff repository with its push state,
layout), the [pinned copy](getting-started.md#the-pinned-copy) (its checksums, that the hooks run it, that the last
install finished, and that the checkout's release is installed), the generated instructions and skills, Claude Code (permission mode, attribution, hooks, plugins, MCP
servers), Codex (approval and sandbox, hook trust, profile models, MCP servers, plugins), Google Chrome when a
selected agent runs the Chrome DevTools MCP server, which starts it, and sign-in and quota for each selected agent.
Claude's permission check uses `claude.default_mode`. It also checks an agent
turned off in `dev setup` that still holds devkit's rules, hooks, or skills (with the fix,
`dev install --only <agent>`), the devkit plugin (validators, and whether each agent's
installed copy is current), whether every
required installation skill is installed for each selected agent, project settings that switch devkit off, sessions that ran with devkit
in the last 7 days, each git host and cloud you chose (its CLI installed and signed in, checked locally), Docker,
every enabled scheduled job (loaded, and its last run passed), the selected agents' desktop apps (Claude Desktop's Code tab runs its
bundled Claude Code on the same `~/.claude` settings, hooks, plugin, and skills; the ChatGPT app's bundled Codex sees
the same `~/.codex` configuration and has the same plugins enabled), the instruction canary (fails below 90% over 7
days, per surface, with corrected misses counted apart), the selected agents' third-party extensions (required ones on, vendor plugins
as `dev install` recorded them, skills and MCP servers at their pins, retired ones removed, no project plugin outside
devkit's catalog; see `dev ext ls`), and free disk. Each failure prints its fix. Exits with `1` if any check fails.

### `dev agents [status | test | rules] [claude | codex | all] [--json] [--model MODEL] [-v] [--section SECTION]`

`dev agents` reports, for Claude Code and Codex: version, desktop app, sign-in method, plan, account, login expiry,
quota and the last self-test. `--json` prints the same as JSON.

`dev agents rules` prints devkit's global rules for agents as `dev install` writes them into `~/.claude/CLAUDE.md`
and `~/.codex/AGENTS.md`. `--section` prints one section, by its number (`0` to `12`) or words from its title, for
example `dev agents rules --section "status block"`. The Claude Desktop extension's `devkit_rules` tool returns the
same text.

`dev agents test [claude|codex]` runs a short real session in a scratch repository and checks the integration from
recorded evidence: the session ran, the SessionStart hook recorded it, the pre-tool hook recorded its tool calls, the
reply carried the status block (and its format score), the global instructions were loaded, and the devkit plugin
skills are visible. `--model` picks the model for that session, and `-v` prints the agent's reply.

### `dev desktop pack | status [--no-validate] [--json]`

The devkit extension for Claude Desktop's chat and Cowork (see [Agent setup › The devkit
extension](agent-setup.md#the-devkit-extension)).

| Command | Effect |
| --- | --- |
| `dev desktop status [--json]` | The installed version, whether it is enabled, since when, the **devkit folder** setting, and whether its launcher finds your devkit checkout. It reads both shapes of Claude Desktop's install record: the older one keeps the version, and the one Claude Desktop 19 writes keeps only the bundle's hash, so the version comes from the extension's unpacked `manifest.json`. The installed build is current when its hash equals the SHA-256 of this version's bundle, `devkit-<version>.mcpb`, and by the version alone when either is missing. An older one whose launcher, icon, and manifest are this version's, but for the version number, is current too and reads `26.11.28 (same parts as 26.12.0: nothing to install)`. The same version from another build reads `26.12.0, a different build than ~/.local/share/devkit/desktop/devkit-26.12.0.mcpb`: run `dev install --only desktop`. `--json` adds `installed_hash` (the installed bundle's SHA-256), `build_matches` (`true` or `false`, `null` with nothing to compare), and `version_text` (the text `dev doctor` and `dev install` show for it) |
| `dev desktop pack [--no-validate]` | Builds the bundle `devkit-<version>.mcpb` (in `dist/desktop/` of a checkout; from the pinned copy, which is read-only, in `~/.local/share/devkit/desktop/`, where `dev install` keeps the newest three) and validates it with the `mcpb` CLI; `--no-validate` skips that check (no `npx` download). `dev install --only desktop` packs it and opens it in Claude Desktop when you run it in your terminal, and prints how to open it by hand when an agent or a scheduled job runs it |

### `dev mcp`

Serves devkit's tools over MCP (the Model Context Protocol) on standard input and output. The Claude Desktop
extension's launcher runs it; you do not run it yourself. Each tool runs a `dev` command without a shell and with a
timeout.

### `dev config [diff | repair | show | edit | validate | set | lock | unlock | status] [--check] [--quiet]`

Previews and enforces the agent settings that devkit manages. See [Agent setup](agent-setup.md).

| Command | Effect |
| --- | --- |
| `dev config` · `dev config diff` | A report of every difference between devkit's configuration and what is installed (Claude Code, Codex, instructions, skills, git). Each one says what it is (`+` new in this devkit version, not installed yet; `~` changed outside devkit; `−` removed outside devkit), shows its value in readable fields (a hook: what it does, its event, matcher, command and time limit), and names the fix. Exits with `0`; a broken config file exits with `2` |
| `dev config --check` | One line and exit `1` when a setting differs, nothing and exit `0` otherwise: for scripts and `dev doctor` |
| `dev config repair [--quiet]` | Restores the managed keys and logs what changed. Session start runs it in the background |
| `dev config show` | Fresh JSON with `config_file`, `devkit`, `effective`, and `errors`; exits `1` for invalid configuration |
| `dev config edit` | Edits a private candidate, waits for the editor, and validates before saving. Any concurrent saved-file change refuses the edit, preserves the other writer's values, and retains the private recovery candidate |
| `dev config validate` | Checks saved settings against the shared schema and checks devkit's configuration files; exits `1` on errors. A retired `safeguards` key is no error: it prints `retired setting safeguards is ignored; the next configuration change removes it` |
| `dev config set <key> <value>` | Sets a valid dotted key, including deep paths. JSON values retain their types; other values are text. Unknown keys, malformed paths, duplicate JSON keys, nonfinite numbers, and wrong types refuse. Updates are transactional and audited, and drop the retired `safeguards` key. See [Configuration](configuration.md) |
| `dev config lock` · `unlock` | Installs or removes a Claude Code managed-settings file (asks for your administrator password) that user settings cannot override |
| `dev config status` | The lock state and the most recent configuration events |

### `dev plugin validate`

Validates the devkit plugin with Claude Code's validator and with Codex's own manifest parser (version, display name,
logo and skills). Claude Code's runs as `claude plugin validate --strict --json`, so a warning Claude Code tolerates
when it loads the plugin (an unknown field, missing metadata) fails the check, and the line names the first three
findings. A Claude Code without `--strict` still validates the plugin, and the line says that warnings were not
checked. The doctor's "Claude Code validator" row runs the same check. Exits with `1` when a check fails.

```text
  ✓ Claude Code validator              validation passed with --strict
  ✓ Codex parser (.agents)             v26.12.0 · devkit · 23 skills · logo ok
  ✓ Codex parser (.claude-plugin)      v26.12.0 · devkit · 23 skills · logo ok
```

### `dev ext ls [--agent claude|codex] [--all] [-v] [--json]`

Lists every third-party plugin, skill, and MCP server devkit installs for Claude Code and Codex: where it comes from,
what pins it, whether it is installed and enabled, its license, and the layer that put it there. It reads the agents'
own files and starts no process, so agents may run it.

```text
$ dev ext ls --agent claude
NAME             KIND    SOURCE                   PIN                       STATE      ON   LICENSE     LAYER
superpowers      plugin  claude-plugins-official  ⚠ observed 7.0.2 22f0b46  installed  yes  MIT         team
chrome-devtools  mcp     npm chrome-devtools-mcp  version 1.16.0            added      yes  Apache-2.0  team
impeccable       skill   pbakaus/impeccable       sha f62fb698              linked     yes  Apache-2.0  team
```

| Column | Meaning |
| --- | --- |
| `PIN` | What fixes the code: `sha` (a commit), `version` (an exact npm or PyPI version), `local` (devkit's own), and two that devkit cannot pin, marked `⚠`: `observed` (a vendor marketplace plugin: the version and commit that got installed) and `url` (a remote MCP server) |
| `STATE` | `installed` (plugin), `linked` (skill), `added` (MCP server), `synced` (a plugin from your claude.ai account), or `missing` |
| `LAYER` | `team` (devkit's configuration), `user` (your overlay), `project` (a repository's `.claude/settings.json`), `account` (a plugin that is on for your claude.ai account, listed without drift), `agent` (it ships with the Codex app), `outside` (installed outside devkit), or `retired` (removed from devkit's defaults and still installed: `dev install` removes it) |

A row that drifted is yellow, with the reason under it. `--all` adds the skill groups this Mac does not install, `-v`
adds the one-line reason each entry is there, and `--json` prints every field. Ids are
`plugin:<agent>:<name@marketplace>`, `skill:<agent>:<name>`, and `mcp:<agent>:<name>`.

**Drift.** `dev install` records the version and commit of each vendor marketplace plugin it leaves installed, in
`~/.local/state/devkit/ext-lock.json`. When one changes outside devkit (Claude Code can update its official
marketplace on its own), the first session start after it, `dev status`, `dev doctor`, and `dev ext ls` name the
change, from the recorded version to the installed one, and the audit trail gets one `ext.drift` record for it. Later
session starts count it until you accept it. The same goes for a
skill or MCP server that is not at its pin, a required extension that is off, a retired one still installed, and a
plugin that a repository's `.claude/settings.json` enables outside the catalog. To accept a vendor change, run
`dev install`, or `dev ext update <name> --apply --why "…"`.

When you run `dev install` or `dev update` in your terminal, it lists those changes at its end and asks once whether
to accept them, with `--yes` too. Press Return to accept: that is your acknowledgment as well, so no later session asks
for `dev ext ack`. Type `n` to leave them as drift. A run without your terminal (an agent's, the setup wizard's) does
not ask: it accepts and lists them, as described next.

**Acceptances.** Each change `dev install` (without your terminal) or `dev ext update --apply` accepts, and each entry that ships with the
Codex app that `dev install` records for the first time, writes one `ext.accept` audit record with the terminal and
the parent processes, sends a desktop notification, and stays listed at the session start and in `dev status` until
you run [`dev ext ack`](#dev-ext-ack). The notification is a security notice: `DEVKIT_NO_NOTIFY=1` and
`progress.notify: false` do not turn it off. In Claude Code, the session start shows that list to you as a message, not
only to the agent. When the list is busy, does not parse, or cannot be written, nothing is accepted: the change stays as
drift, and `dev ext update --apply` says it was not recorded. It says why for each agent's copy it updates (Claude Code's
and Codex's without `--agent`) and goes on with the next: a list another devkit process holds exits with `75`, so run
the command again in a moment; a list that does not parse, is unsafe, or cannot be written exits with `2`, with the
repair to make first. When the copies fail in different ways, the command exits with the code that asks the most of
you: `2` (repair) before `1` (failed), and `1` before `75` (run it again). `dev ext ack`, which writes one list,
exits with `75` or `2` by the same rule when it cannot write that list, and with `1` when every acceptance it
lists was made outside a terminal.

### `dev ext outdated [<name>] [--agent claude|codex] [--json]`

For each extension, shows what upstream has now against its pin, and the compare or release link. It uses your own
`gh` sign-in and `npm`, with a 15-second limit per call, and reads the Claude marketplace copy that
`claude plugin marketplace update` keeps. Agents may run it.

```text
$ dev ext outdated --agent codex
50 up to date (6 kept current by Codex)
sites (codex plugin) is withdrawn from OpenAI's catalog: dev ext remove plugin:codex:sites@openai-curated-remote --why "withdrawn from OpenAI's catalog"
```

A skill compares its pinned commit with the default branch and counts only the files in its own folder: a repository
that moved elsewhere leaves the skill up to date. A plugin inside the `claude-plugins-official` marketplace without a
version of its own there (frontend-design, commit-commands, claude-md-management, claude-security) is read from its
own `plugin.json`. A Codex plugin from OpenAI's remote catalog is kept current by Codex itself: it counts as up to
date at Codex's own version, and the count says how many are. A remote MCP server shows its host, with nothing to
pin. With a `<name>`, it also prints the number of commits, the files changed, and a license change.

| Status | Means | Exit |
| --- | --- | --- |
| Outdated | Upstream moved past the pin: one line with both versions and the compare link | `0` |
| Up to date | The pin is current, or Codex keeps the plugin current | `0` |
| Not comparable | Nothing to compare by design, with the reason, such as a marketplace entry without a version, a local marketplace, or a plugin not installed in Codex | `0` |
| Could not be checked | Its upstream could not be reached, with the reason; never listed as up to date | `1` |
| Off its default branch | The pinned commit is not on its repository's default branch | `1` |
| Withdrawn | OpenAI took the plugin out of its catalog: the line gives the `dev ext remove` command | `1` |

The command exits with `1` only for what needs you, and with `2` when the catalog cannot be read.

### `dev ext update <name> [--to <ref>] --why "…" [--agent claude|codex] [--apply]`

Bumps a pin in devkit's team configuration, in the devkit checkout, after printing the review: the compare link, the
commits, the files changed (and how many in the skill's folder), and any license change. Only that pin changes in
`config/skills.json` or the agent's `plugins.json`. It refuses the default branch, a detached `HEAD`, and the pinned
copy, and needs `--why`, which goes in the audit trail as `ext.update`. Agents may run it; commit the change and open
a PR, which the Security engineer reviews.

The license comes from the root of the skill's repository. When there is none, devkit reads each skill that the pin
moves, at the new commit: the `license` line of its `SKILL.md` front matter, and a license file in its folder (the MIT
and Apache-2.0 texts, word for word). It must be the license recorded in `config/skills.json`. A skill that states
none, another one, or two that disagree is refused, and the message says where devkit looked.

```bash
dev branch new chore/bump-impeccable
dev ext update impeccable --why "the audit command fixes"            # to the newest commit of the default branch
dev ext update chrome-devtools --to 1.13.2 --why "the network panel fix"
```

`--to` takes a full 40-character commit SHA for a skill and an exact version for an MCP server; without it, the
newest upstream is used. `--apply` updates a vendor marketplace plugin on this Mac instead (`claude plugin update`, or
`codex plugin add`), after the same review, and records the new version as accepted, so it no longer shows as drift.

### `dev ext ack`

Acknowledges the reviewed acceptance list and records `ext.ack` with the terminal it came from. This clears the
list, but does not supply missing trust evidence. Inspect unexpected entries with `dev audit --action ext.accept`
before acknowledging them. Each acknowledgment also sends a desktop security notice, which neither the `notify`
setting nor `DEVKIT_NO_NOTIFY` turns off, and for 24 hours every session start says when it happened, how many
acceptances it confirmed, and from which terminal, so an acknowledgment you did not make shows.

### `dev ext add | remove | enable | disable`

`dev ext <verb> … --why "…" [--team | --project]` changes your own set of extensions on top of devkit's, then
applies that one entry on this Mac. Your choices live
in `ext` in `~/.config/devkit/config.json` (see [Configuration › Extensions](configuration.md#extensions)), so
`dev install` and `dev config repair` keep them. Each change needs `--why` and is audited as `ext.add`, `ext.remove`,
`ext.enable`, or `ext.disable`. devkit's own security plugins and devkit itself cannot be removed or turned off.

```bash
dev ext disable commit-commands --why "I commit with dev commit"
dev ext add mcp postgres --agent codex --license MIT --why "Postgres tools" --command "npx -y pg-mcp@2.1.0"
dev ext add mcp docs --license MIT --why "our docs" --url https://docs.example.com/mcp
dev ext add skill k6 --repo grafana/skills --ref <40-char sha> --path skills/k6 --license Apache-2.0 --why "load tests"
dev ext add plugin figma@claude-plugins-official --agent claude --license MIT --why "design handoff"
dev ext disable superpowers --agent claude --project --why "not in this repository"
```

| Option | Effect |
| --- | --- |
| `--team` | With `add` or `remove`: changes devkit's defaults in the checkout instead (a branch only, like `dev ext update`); `remove --team` retires the entry, so `dev install` uninstalls it on every Mac. Agents may run it; the change goes through a PR |
| `--project` | With `enable` or `disable`: a Claude Code plugin from devkit's catalog, in this project's `.claude/settings.json` (`claude plugin enable\|disable -s project`) |
| `--command "…"` | An MCP server's command line, quoted, with an exact version: `pkg@1.2.3` (npm) or `pkg==1.2.3` (PyPI) |
| `--url` | A remote MCP server: `https` only |

The same rules apply to your entries as to devkit's: a skill needs a full 40-character commit SHA, an MCP server an
exact version or an `https` URL, and every entry a license and a reason. An MCP server, in either agent, and a Codex
plugin have no on and off switch, so `disable` removes them and `enable` adds them back; a skill is linked or
unlinked by the skills step. When the managed-settings lock is on
(`dev config lock`), it keeps devkit's plugin set: run `dev config lock` again after a Claude plugin change.

### `dev install [--yes] [--only STEPS | --version VERSION | --unverified --why "…"]`

Pins devkit, then applies the configuration; safe to run again. It first makes a read-only, checksummed copy of the
checkout's commit in `~/.local/share/devkit/releases/<version>-<commit>/` and runs every step from that copy, so the
hooks, the status line, `~/.local/bin/dev`, the scheduled jobs, and the Claude Desktop extension run it,
never the checkout. It pins only a release (a `vYY.MM.PATCH` tag that GitHub has on the same commit) or a commit whose
`bin/dev ci --run` passed on this Mac, and refuses tracked files with uncommitted changes and code that does not
compile. It keeps the newest three copies and any copy in use, a running session's included, and retires the others: their `bin/dev` runs the
installed release, so a session that started before the install runs it too. It runs for whoever calls it; the
release or test evidence, your saved settings, and the host's permissions still apply. See
[Getting started › The pinned copy](getting-started.md#the-pinned-copy).

In a terminal it opens with a one-line header, `✦ devkit  install`, and the version, instead of the banner. Its last lines give the
outcome first: `✓ devkit <version> is installed.` with a reminder to open a new Terminal window,
`! devkit <version> is installed, but 2 parts need you.`, or `✗ devkit <version> did not finish installing.` with
the reason. Each part that needs you follows on a row of its own, `✗` for a required part and `!` for an optional
one, with what went wrong (failures that share a reason are one row) and the command that repeats only that part:

```text
  ! devkit 26.12.2 is installed, but 2 parts need you.

  ✗ Claude Code                  frontend-design and impeccable: claude did not answer
      Fix: dev install --only claude
  ! Documentation checks         not installed: lychee, vale. dev docs check skips them
      Fix: dev install --only docs

  Each command is safe to repeat. dev doctor checks every part again.
```

Then come the running sessions that still have the hooks of another devkit. It exits with `0` when everything
finished, `3` when devkit is installed but something did not finish (a skill whose source could not be reached, a
plugin, an optional tool), `1` when it stopped or a required step failed, and `2` when the configuration is invalid.
One install runs at a time on a Mac: a
second one changes nothing and says so. When the copy cannot be written (a full disk), the installed one stays.
Running it again after a stop is safe, and `dev doctor` says when the last install did not reach its last step.

| Option | Effect |
| --- | --- |
| `--only STEPS` | Re-applies only these steps from the installed copy, without pinning. `STEPS` is a comma-separated list of `config,tools,cli,git,handoff,instructions,skills,claude,codex,desktop,docker,docs,launchd,prompt,shell,bugs` |
| `--skip-packages` | Skips the `tools` step for this invocation, including after repinning. Leaves saved choices unchanged; doctor still requires selected tools, and a later install or update can install them |
| `--version VERSION` | Switches to a copy pinned by an earlier install, for a rollback: `26.11.2`, or `26.11.2-<commit>`. It checks the copy against its checksums first, and gives a copy that a newer install retired its own `bin/dev` back |
| `--unverified --why "…"` | Pins the checkout's commit although it is neither a release nor tested; the reason is recorded in the audit trail |
| `--check-pin` | Changes nothing: says whether `dev install` would pin the checkout. Exits with `0` when it would, and `1` when it would refuse, with the reason and the fix (check out a release, run `bin/dev ci --run`, or commit or discard local changes). The installer and `dev setup` run it before they ask anything. It goes without `--only` and `--version` (exit code `2`); with `--unverified --why "…"`, it says whether that install would pin the checkout |
| `--commit-template yes\|no` | The answer `dev setup` gives for the [commit template](git-and-github.md#the-template-in-your-editor): the git step records it, and `yes` sets `commit.template` in each repository that has none |
| `--yes`, `-y` | Accepts defaults without interaction, and asks nothing: the [commit template](git-and-github.md#the-template-in-your-editor) you never answered takes the setup's default, yes. Running sessions are listed and must restart to load the new hooks |

The `tools` step installs only the Homebrew and npm packages that are missing for your stacks, git hosts, and clouds
(and the Azure DevOps CLI extension), unless `packages.auto` is off. Turning automatic installation off leaves those
requirements selected. The `desktop` step builds the Claude Desktop extension and opens its installer when Claude
is selected, Claude Desktop is installed, and the extension is missing or out of date. It opens the installer only
when you are at the Mac (your own terminal, or `dev setup`); when a coding agent or a scheduled job runs it, it prints
how to install it by hand (`open <bundle> to install it in Claude Desktop: double-click it, or drag it onto Claude
Desktop → Settings → Extensions`), and the setup summary shows the outcome. The `launchd` step installs the
[scheduled jobs](jobs-and-audit.md). See
[Getting started › What dev install configures](getting-started.md#what-dev-install-configures).

### `dev update [--yes | --check [--quiet] [--record]]`

Updates keep your saved installation choices. They reapply the selected integrations and extension overlay rather
than enabling every supported agent, cloud, or optional skill group.

`dev update --check` tells you, without changing anything, whether a newer devkit release is out and what changes in
it. Agents may run it.

```text
$ dev update --check
installed  26.11.3 (pinned copy ~/.local/share/devkit/releases/26.11.3-…)
checkout   ~/Development/fireflysoftwaresolutions/devkit at v26.11.3 (detached)
newest     v26.11.4 · 1 release behind (checkout and pinned copy)
  26.11.4: Added · Removed
run in a terminal: dev update
```

It fetches the tags into the checkout's git store, as `dev update` does, and never moves the working tree, `HEAD`, or
the pinned copy. The lines under `newest` are the `CHANGELOG.md` headings of each newer release. A checkout on a
branch shows how many commits it is behind its upstream, and a pinned copy older than the checkout says to run
`dev install`. With no network it says the check could not be done, shows the last recorded result with its date, and
exits with `1`; it never says up to date. The daily `update-check` job runs `dev update --check --quiet --record`, and
the first session of the day and `dev status` show the result while a release is pending.

`dev update` itself updates the devkit checkout, then runs `dev install`, which pins the new commit. It always updates the checkout,
even when `dev` runs from the pinned copy. Before it changes anything, it lists the Claude Code and Codex sessions that
use devkit and still run, and asks once in a terminal: restart them after the update so they load the new hooks.
`dev update --yes` goes on without asking and prints the list. The `dev install` it runs asks nothing either: it runs with `--yes`, so a commit template you never answered takes the setup's default, yes. What it does depends on where the checkout is:

| The checkout is | `dev update` |
| --- | --- |
| At a release tag (how the installer leaves it) | Fetches the tags and checks out the newest release, the highest `vYY.MM.PATCH` compared as numbers (`v26.11.10` is newer than `v26.11.2`); at the newest release already, it says so and runs `dev install` only when the hooks do not run that release (after a rollback, or an install that stopped) |
| On a branch | `git pull --ff-only`; `dev install` then pins the new commit only after `bin/dev ci --run` passes for it. When the pull brings no new commit, it installs nothing, unless the hooks do not run the branch's commit or the last install did not finish |
| At a commit that is neither a release nor a branch | Refuses, and says how to check out a release or a branch |
| Changed: tracked files have local changes | Refuses, and changes nothing; commit or discard the changes first |

### `dev docker up | down | status | trim | volumes [--delete] | prune | autostart-on | autostart-off`

| Action | Effect |
| --- | --- |
| `up` | Start Colima with the configured resources (created on the first run) and print the Docker server summary |
| `down` | `colima stop` |
| `status` | `colima status` and `docker system df`, then a warning for each running profile whose Docker disk has less than 5 GB free or does not answer, and the anonymous volumes no container uses. It deletes nothing |
| `trim` | Return the space freed inside Colima's virtual machine to macOS: `fstrim` in each running profile, then how much macOS got back. Deletes nothing (see [Disk use › Colima's disk](disk.md#colimas-disk)) |
| `volumes` | List the anonymous volumes no container uses, with their size and when each was made. With `--delete`, delete them after you typed the confirmation, in your own terminal; an agent is refused with exit code `2`. Never a named volume (see [Docker › When Docker's disk fills up](docker.md#when-dockers-disk-fills-up)) |
| `prune` | `docker system prune -f` and `docker builder prune -f` (never volumes) |
| `autostart-on` · `autostart-off` | Start Colima at login with `brew services` (or stop doing so) |

### `dev version`

Version, install path, and copyright.

## Shell integration

`dev install` makes `~/.zshrc` source `shell/devkit.zsh`, which adds:

| Function | Effect |
| --- | --- |
| `dcd <name> [branch]` | `cd` into a project by its alias, id, or part of its name, or into its managed worktree for `branch` (when two or more match, `dev` lists them) |
| `dwt <branch> [--base REF]` | Create or reuse a managed worktree and `cd` into it |

It also puts `~/.local/bin` on the PATH, sets the Docker and telemetry environment variables, and loads Tab
completion for `dev`, `dcd`, and `dwt` (see [`dev completion`](#dev-completion-zsh--bash)).

With the zsh helpers on (`dev setup shell`) and fzf installed, it adds fzf pickers. A key you bound yourself keeps your
binding.

| Helper | Effect |
| --- | --- |
| <kbd>Ctrl</kbd>+<kbd>X</kbd> <kbd>i</kbd> | Insert a work item's id, picked from the project you are in |
| <kbd>Ctrl</kbd>+<kbd>X</kbd> <kbd>p</kbd> | Insert a project's alias |
| <kbd>Ctrl</kbd>+<kbd>X</kbd> <kbd>b</kbd> | Insert a branch of the repository you are in |
| `dpick [task\|project\|branch\|worktree\|step\|plan\|member]` | Print one, picked with fzf: `git switch "$(dpick branch)"` |
| `dcd` (no project) | Pick a project or worktree on this Mac, then `cd` into it |

### `dev completion zsh | bash`

Prints the Tab completion script for zsh or bash. Both are generated from `dev`'s own parser, so they offer every
command, subcommand, option, and choice that `dev --help` shows, with its help text as the description, and nothing
that only the agents' harness runs (`dev hook`). The zsh script is `shell/completions/_dev`, which
`shell/devkit.zsh` loads; bash users add `eval "$(dev completion bash)"` to `~/.bashrc`. CI fails when the checked-in
scripts differ from the parser (the D13 consistency check), and
`bin/dev completion zsh > shell/completions/_dev` and `bin/dev completion bash > shell/completions/dev.bash` bring them
up to date.

Where an argument takes something devkit knows, completion offers the live values, each with a description:

| Values | Offered for |
| --- | --- |
| Projects, by alias (the ones on this Mac first) | `dev go`, `status`, `open`, `claude`, `codex`, `handoff`, `ci`, `sec`, `du`, `wt new --repo`, every `-p`/`--project` |
| Worktrees of a project, by branch | `dev go <name>`, `dcd <name>`, `dev wt rm`, `dev claude -w`, `dev codex -w` |
| Work items of the project you are in (or of `-p`/`-i`) | the verbs of `dev task`; `show`, `history`, and `reopen` also offer done ones |
| Plan steps of this project's live run | `dev progress step --step`, `assign`, `begin`, `reopen`, `skip`, `--approves`, and the steps `dev crew` takes |
| Crew members by id, with their role | `dev crew show`, `brief`, `set`, `ask --to`, `delegate --to`, `dev progress assign --to`, `dev audit --member` |
| Kinds of work from the RACI | `--activity`, `dev crew raci` |
| Plans and specs of the project | `dev plan revise`, `approve`, `supersede` |
| Branches of the repository you are in | `--base`, `--branch`, `--since`, `dev branch embargo`, `dev backup` |
| Initiatives, pinned devkit copies | `-i`/`--initiative`, `dev task link --to`; `dev install --version` |

The values come from `dev __complete <kind>`, which answers without building the full parser: about 35 ms with
Homebrew's Python and about 100 ms with macOS's own `/usr/bin/python3`. The shell keeps them for 10 seconds
(`_dev_ttl`), so a second Tab costs under a millisecond. How long a Tab waits for the command:

| Tab | zsh and bash 4 or later | bash 3.2 (macOS) |
| --- | --- | --- |
| The first of its kind in this shell, with nothing to offer yet (`_dev_first_wait`) | 0.5 seconds | 1 second |
| A later one, with older values to offer (`_dev_wait`) | 0.1 seconds | 1 second |

bash 3.2 waits only in whole seconds. Past the wait, the Tab offers the values it has, and a later Tab picks up the new
ones once the command has finished in the background. A command still unfinished after 30 seconds (`_dev_stale`)
counts as dead, and the next Tab runs it again. The values wait in `~/.cache/devkit/complete`; each shell deletes the
files there that are older than a day.

Once `dev setup prompt` turned it on, it also draws the [prompt helper](getting-started.md#the-prompt-helper): before
each prompt, `_devkit_prompt` sets `DEVKIT_PROMPT` and `DEVKIT_PROMPT_ASK` inside devkit projects and unsets them
elsewhere. Because the shell sources the cache, it reads it only when the cache is a regular file of yours, not a
symlink, in a folder of yours, and no one else can write either; and only digits from it reach zsh arithmetic.

### `dev prompt [refresh]`

What the prompt helper shows in the current folder, for example `✦ devkit · 6 working · checks ✓  ! 1 question for
you`, and how it reaches your prompt (Starship, zsh, `oh-my-posh`, or Powerlevel10k). The helper reads a cache that
devkit's hooks and commands keep current (`dev status`, `dev alias`, `dev ci watch`), so a prompt runs no program and
costs well under 5 ms. `dev prompt refresh` writes that cache for every project on this Mac at once.

## Internal commands

`dev hook <event> --agent claude|codex` is the hook entry point that Claude Code and Codex call (see
[Agent setup › Hooks](agent-setup.md#hooks)). `dev __complete <kind> [arg] [-p PROJECT | -i SLUG] [--tab]` feeds shell
completion and the fzf pickers: `value:description` lines (`value<TAB>description` with `--tab`) for `projects`,
`initiatives`, `tasks`, `steps`, `crew`, `activities`, `plans`, `branches`, `worktrees`, `versions`, and `places`.
`dev jobs exec <job>` is what launchd runs for a scheduled job, `dev audit --publish` is the `audit` job's command,
and `dev sync --delay N` is the queued near-real-time sync.

See also [Concepts](concepts.md), [Configuration](configuration.md), and [Teams and machines](teams.md).
