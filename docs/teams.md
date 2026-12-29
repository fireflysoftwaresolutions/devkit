# Teams and machines

This guide explains how a team of developers, their Macs, and their agents share one handoff repository without
stepping on each other: work items with locks, a reason for every change of scope, versioned plans, append-only
session logs, presence, and merge rules that keep git from conflicting. On one Mac, agent sessions also talk to each
other, claim shared resources, and escalate disagreements to you (see [Sessions on one Mac](#sessions-on-one-mac)).

It applies equally to one developer with a laptop and a desktop, and to a team that shares a handoff repository.

## The rules in one minute

- **Claim before you work.** `dev task start <id>` takes a lock on the item and pushes it at once. Other machines see
  it, and their agents are told not to work on it.
- **Every change has a reason.** Changes of scope (`edit`, `move`, `block`, `cancel`, `link`) need `--why "…"`. Each change bumps the
  item's version, adds a changelog line (who, machine, agent, when, why), and makes one commit.
- **Write through `dev`.** Work items, session logs, and presence are written only by `dev`, so versions, locks, and
  history stay correct; a direct edit breaks them.
- **Finish or give back.** `dev task done <id>` when the work is verified, `dev task release <id>` when you stop
  without finishing. A lock is renewed only while a session works on the item's branch; otherwise it runs out after
  8 hours and the item goes back to todo. `dev pr merge` closes the items of the branch it merges.
- **Look before you start.** `dev team` shows who is working on what, on every machine.
- **Name an item by its id.** `<id>` on this page is the item's id, such as `T-fy3k2m9q1ab`, or a unique prefix of
  it. At a terminal, the number `dev task` shows in front of an item works too, while that list is unchanged and for
  30 minutes ([Work states › Numbers and ids](work-states.md#numbers-and-ids)).
- **Changes travel in minutes.** Every commit, push, PR, release, and handoff change queues a sync. It reaches GitHub
  within seconds, or once five minutes have passed since this Mac's last push (`sync.push_interval`); other machines get it at their next pull (see
  [Near-real-time sync](#near-real-time-sync)).

## Set up a shared handoff repository

Each developer gets a private `<login>/handoff` by default. To share one, point everyone at the same repository
before they install:

1. Create the repository once (for example `acme/handoff`, private) and give the team write access.
2. On each Mac, set `handoff_repo` in `~/.config/devkit/config.json` (or answer the `dev setup` question):

   ```json
   { "handoff_repo": "acme/handoff" }
   ```

3. Run `dev install --only handoff`. It clones the repository into `~/Development/.handoff` and writes the merge
   rules (see [Merge rules](#merge-rules)).

The same steps connect your second Mac to your own handoff repository.

## Work items

Each task, feature, bug, or spike is one Markdown file, `items/<scope>/<ID>.md`, where the scope is a project id
(`acme/billing`) or `initiatives/<slug>`. One file per item means two machines never edit the same file unless they
change the same item.

```markdown
---
id: F-fwmj1ge0dlf
type: feature
title: Define the refund event schema
scope: initiatives/payments
status: doing
bucket: now
priority: normal
assignee: maria
claimed_by: maria@laptop (claude)
claimed_at: 2026-11-05T17:13:59Z
lock_expires: 2026-11-06T01:13:59Z
due: 2026-11-20
links: []
version: 3
created: 2026-11-05T17:13:49Z
created_by: maria@laptop
updated: 2026-11-05T17:13:59Z
updated_by: maria@laptop
---
# Define the refund event schema

## Why
Both services must agree on the event before either ships.

## Done when
- [ ] The schema is merged in both repositories.

## Changelog
- v3 · 2026-11-05T17:13:59Z · maria@laptop (claude) · claim: lock until 2026-11-06T01:13:59Z
- v2 · 2026-11-05T17:13:55Z · maria@laptop (claude) · move: bucket=now — why: billing needs it first
- v1 · 2026-11-05T17:13:49Z · maria@laptop (claude) · create: feature “Define the refund event schema” in next — why: both services must agree on the event
```

| Field | Meaning |
| --- | --- |
| `id` | `T-` task, `F-` feature, `B-` bug, `S-` spike, then a time-ordered code that is unique across machines |
| `status` | `todo`, `doing`, `blocked`, `done`, or `cancelled` |
| `bucket` | `now`, `next`, or `later`: where it sits on the board |
| `assignee` | Who is expected to do it: the claimer by default, or the teammate from `dev task delegate` |
| `claimed_by`, `claimed_at`, `lock_expires` | The lock: who holds it (`user@host` and the agent) and when it ends |
| `links` | Links such as `initiative:<slug>`, which count the item toward an initiative's progress |
| `version`, `created*`, `updated*` | The audit trail; the changelog has one line per version |

The actor is your GitHub login, the machine's short host name, and the agent: `claude` or `codex` when an agent runs
the command (detected from its environment), `human` otherwise.

The item's changelog is the last `## Changelog` heading outside code blocks, at the end of the file, with only its
entries (one list item per version) after it. Plans use the same rule. A description or a plan can contain that
heading too, in a code example or as a section of its own, and devkit keeps those lines in the body. Frontmatter lines
that devkit doesn't know, such as another tool's keys, stay after devkit's own fields. Only `links` is read as a list,
so a title such as `[API] Export invoices [v2]` stays as you wrote it.

Every write compares the new text with the file on disk and refuses to drop a line that the command does not change,
so a file devkit misreads stops the command instead of shrinking (see
[Troubleshooting](troubleshooting.md#devkit-refused-to-write-a-task-or-plan-file)). In the frontmatter of a devkit
file (one with an `id:` line), a command may change a key's value but not remove the key, and every other line must
stay. A file without one is compared whole. devkit writes the new text to a temporary file in the same folder and
then swaps it in, so a reader never sees half a file.

### Lifecycle

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/work-item-lifecycle-dark.svg">
  <img src="images/diagrams/work-item-lifecycle-light.svg" alt="Life of a work item: dev task add creates it as todo; start or claim takes an 8-hour lock and makes it doing; release, delegate, or a lock that runs out returns it to todo; done, or a merge of its branch, releases the lock and closes it; block marks an item blocked and unblock returns it to todo; cancel with a reason closes any open item." width="100%">
</picture>

| Command | From | To | Lock |
| --- | --- | --- | --- |
| `dev task add "…"` | — | todo, in Next (or `--now`, `--later`) | none (`--claim` takes it at once) |
| `dev task start <id>` · `claim <id>` | todo | doing, in Now | taken for `work.lock_hours` (8), pushed at once |
| `dev task release <id>` | doing | todo | given back, pushed at once |
| `dev task done <id>` | any open state | done | given back, pushed at once |
| `dev task block <id> --why "…"` | todo or doing | blocked | unchanged |
| `dev task unblock <id>` | blocked | doing while it is claimed, todo otherwise | unchanged |
| `dev task cancel <id> --why "…"` | any open state | cancelled | cleared |
| `dev task delegate <id> --to <login>` | any open state | todo when you held the lock | yours is given back; the teammate claims it |
| `dev task link <id> --to <slug> --why "…"` | any state | unchanged; it now counts toward the initiative | unchanged |
| Lock not renewed for 8 hours | doing (blocked stays blocked) | todo | cleared by the hourly sync on any machine |
| `dev pr merge` merges the item's branch | any open state | done; the changelog names the PR and its merge commit | cleared |
| `dev task reconcile --apply` | doing without a lock · open on a merged branch | todo · done | cleared |

Claiming a blocked item keeps it blocked; run `dev task unblock <id>` when the blocker is gone.

A closed item keeps the state it was closed in. `dev task move`, `block`, and `cancel` refuse a done or cancelled
item and name `dev task reopen <id> --why "<what is left>"`, and `dev task unblock` refuses any item that is not
blocked.

### Locks across machines

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/handoff-sync-dark.svg">
  <img src="images/diagrams/handoff-sync-light.svg" alt="Two machines, one handoff repository: Maria's agent runs dev task start; devkit pulls, writes the lock into the item, and pushes it at once; Jordan's machine pulls at session start and on every sync, so Jordan's agent is told the task is claimed and its own claim is refused; while Maria works the Stop hook renews the lock and publishes presence and the session line; dev task done releases the lock and pushes at once; a lock nobody renews for 8 hours is released by the hourly sync on any machine." width="100%">
</picture>

1. **Claim.** `dev task start` pulls the handoff repository, checks the lock, writes it, commits, and pushes before it
   returns, and it reports success only when the lock is on the remote. If another machine pushed a change to the
   item first, devkit reads the item again as the remote has it and claims it again, so a lock taken there first
   refuses yours with the name of the holder. When the remote cannot be reached, the claim fails with "the lock did
   not reach the remote": the lock is committed on your Mac only, other machines do not see it, and the next
   `dev sync` pushes it. Run `dev task start <id>` again to confirm it.
2. **Respect.** Each session's context lists your claimed tasks and the tasks claimed by others with the line
   `Claimed by others — do NOT work on these`. It also names the people working on the same project right now.
   Changing an item that someone else holds is refused until the lock expires.
3. **Renew.** While a session works, the Stop hook's background sync (at most every 2 minutes) extends a lock your
   machine holds once less than half of the lock time is left, but only when one of your live sessions is on the
   item's branch: `dev task start` on a work branch links it (`branch:<name>`). When you claimed the item on the
   default branch, or before its branch existed, `dev branch new` and `dev wt new` link it to the branch they create
   and say so, if it is the only item you hold with no branch; with more than one, they name them, and `dev task start <id>`
   on the branch links the one it is for. An item with no branch, or whose branch nobody works on, is not renewed.
4. **Expire.** The hourly `sync` job on any machine releases locks whose time has run out, in one commit. A doing item
   goes back to todo, a blocked one stays blocked, and the changelog says whose lock expired and when.
5. **Finish.** `done` and `release` give the lock back and push at once. `dev pr merge` does it for every open item
   linked to the branch it merges.

The lock length is `work.lock_hours` in [Configuration](configuration.md). A lock belongs to the Mac, not to its
hostname, so it stays yours when macOS renames the Mac (see [Machine identity](#machine-identity)).

### Shipped and stale items

The board shows only work that is really open, because three commands close or reset what has shipped or stalled:

| Command | What it does with work items |
| --- | --- |
| `dev pr merge <n>` | After the merge, marks every open item linked to the merged branch as done, clears its lock, and writes `merged in PR #<n> (<short sha>)` in its changelog. The output names the items it closed. With `--auto`, a PR that can merge now, or that GitHub merges as soon as `gh` asks, has its items closed at once; while GitHub waits for the checks and reviews the base branch requires, nothing is closed, and `dev task reconcile --apply` closes them after the merge |
| `dev release` · `dev release --dry-run` | Lists the open items linked to the branches merged since the previous tag and refuses to tag while any is open. `--why "<reason>"` releases anyway; the reason goes in the audit (`dev.release.open-items`) and the output |
| `dev task reconcile` | Reports the project's doing items without a lock, its open items linked to a branch already merged into the default branch on `origin`, and items that share a title. It changes nothing |
| `dev task reconcile --apply` | Closes the items of merged branches (done, the merge commit as evidence) and sends the doing items without a lock back to todo, each with a changelog line, in one commit. Items that share a title are only reported |

A branch counts as merged when one of these shows it reached the default branch (for `dev release`, since the
previous tag):

- a merge commit names it, such as GitHub's `Merge pull request #7 from owner/feat/x` or git's `Merge branch 'feat/x'`;
- for a squash or rebase merge, which leaves no such commit, a merged pull request of the branch whose commit is in the
  default branch;
- for a fast-forward, the branch's last commit is in the default branch.

Branch names come back, such as a second `fix/login-timeout`. A merge counts for an item only when it is newer than the
moment the item was linked to the branch, so the merge of the name's earlier use never closes the new item.

To recover:

- **An item went back to todo while you were still on it.** Your session was on another branch, or on the default
  branch. Run `dev task start <id>` on the work branch: it takes the lock again and links the branch, so the lock is
  renewed from then on.
- **An item was closed by a merge but has work left.** Run `dev task reopen <id> --why "<what is left>"`.
- **`dev release` refuses because of open items.** Close the shipped ones (`dev task done <id>`, or
  `dev task reconcile --apply`), or release anyway with `dev release --why "<reason>"`.
- **Two items share a title.** Keep one and cancel the other: `dev task cancel <id> --why "duplicate of <other id>"`.

`dev doctor` and the dashboard's Health view report the same stale items, each with its fix.
[Work states](work-states.md) explains how work items, runs, decisions, and the other records drift, and what moves
each back.

### Reasons and history

`edit`, `move`, `block`, `cancel`, and `link` refuse to run without `--why`. Every other verb accepts it too. The reason goes into the
changelog line and the commit message, so `git log` in the handoff repository reads like a history of decisions:

```text
27be6fb F-fwmj1ge0dlf: move bucket=next (maria@laptop (claude)) — waiting for the API review
10d13c6 F-fwmj1ge0dlf: claim by maria@laptop (claude)
676d924 F-fwmj1ge0dlf: create feature “Define the refund event schema” (maria@laptop (human)) — both services must agree
```

`dev task show <id>` prints the fields, the description, and the history; `dev task history <id>` prints only the
history.

### Hand a task to a teammate

```bash
dev task delegate T-fy3k2m9q1ab --to jordan --why "Jordan owns the event bus" --due 2026-11-20
```

devkit releases your lock if you held it, sets `assignee` and the due date, records the reason, and prints a short
message that it also copies to the clipboard (`--no-copy` skips that). Paste it into Slack, Teams, or email:

```text
Hi @jordan, could you take this task: "Define the refund event schema"?

Why it matters: Jordan owns the event bus
Done means: the change is merged with tests, and the task is marked done.
Deadline: 2026-11-20
Task F-fwmj1ge0dlf in initiative payments

To pick it up, run `dev task start F-fwmj1ge0dlf -i payments`. It locks the task so nobody else starts it,
and `dev task show F-fwmj1ge0dlf -i payments` shows its full history. Ask me anything here.
```

Read it before you send it; it should sound like you. The `communicating` skill has the template for other messages
to teammates.

## Versioned plans

Plans and specs live in `plans/<scope>/` with frontmatter (id `P-…`, title, kind, scope, status, version, a hash of
the body, who created and last changed it) and a changelog at the end. The title lives only in the frontmatter, so a
new plan has no `#` heading of its own and passes `dev docs check`. Each revision adds a changelog line that reads
`<change>—why: <reason>`; lines written earlier stay as they were.

```bash
dev plan new "Refund events" --kind spec -i payments    # draft, version 1, from the spec template
$EDITOR ~/Development/.handoff/plans/initiatives/payments/2026-11-05-refund-events.md
dev plan revise ~/Development/.handoff/plans/initiatives/payments/2026-11-05-refund-events.md --why "added the retry rule"
dev plan approve <file>                                 # status approved, new version
dev plan supersede <file> --why "replaced by the v2 spec"
dev plan ls                                             # flags plans edited without a revision
```

An approval covers the text that was approved. When an approved plan's text changes, `dev plan revise` puts it back to
draft and its changelog line names the version the approval covered, such as `revised; back to draft: the approval
covered v3`; run `dev plan approve` again when the new text is agreed. A revision that leaves the text as it was keeps
the approval.

devkit compares the body with the hash it recorded. When the body changed without `dev plan revise`, `dev plan ls`
shows `✎ needs dev plan revise`, and the Stop hook does not let the agent finish its turn until it records the reason
for each plan it changed in that session. A plan written by another tool (Superpowers writes to the same folder) is
adopted into the format on its first revision: devkit adds its frontmatter and keeps every line of the file. When the
file starts with `---`, for another tool's frontmatter or a horizontal rule, those lines stay at the top of the body.
The kinds and their sections are in
[Templates](templates.md#plans-and-specs).

## Session logs

Every session that changes something adds one line to `sessions/<scope>/YYYY-MM.md`:

```text
- 2026-11-05 18:40 · maria@laptop · claude · `feat/refund-events` · 3 commit(s): … · status: … <!-- s:5f2c9a1b7d3e -->
- 2026-11-05 19:02 · maria@laptop · human · reviewed the schema with Jordan; next: publish from billing
```

The hooks write and refresh the first kind; `dev handoff --log "…"` adds the second. The files are append-only and
there is one per scope and month, so concurrent machines never conflict.

## Presence and `dev team`

Each machine writes only its own file, `presence/<user>@<machine id>.json`, when its sessions or locks change, and
otherwise at most every 10 minutes: its tracked sessions (agent,
project, branch, start time, latest status, progress of the current run, running subagents, turn start, and whether
the session is still active) and the locks it holds. A session that has ended is removed before the sync that ends it
publishes presence, and a session marked not active is left out wherever presence is read. Presence carries a summary
of each run, not its plan. The summary holds the goal and state, how many steps are done of the steps that count, up
to three steps that run or are blocked now, how many crew lanes work, and the ETA. A session of a 60-step run with six
lanes takes about 1 KB.

The file also names the devkit version that Mac runs. When it is older than this Mac's, `dev team` says so under that
Mac, and `dev doctor` warns in its **other Macs' devkit** row about each one active in the last 7 days. Nothing is
refused, and both Macs go on sharing the repository; run `dev update` on the older one. A file that names no version
was written by a devkit from before the files named one.

Another machine's presence file is that person's text, so devkit never shows it as written. `dev team` and
`dev progress` show its fields as plain text, without control characters. The session context the
model reads names a person, an agent, and a branch only in their plain shapes (`user@<machine id>`, an agent's name, a
branch name, none with a space, a quote, or a control character), and anything else as a neutral word: someone on
another Mac, an agent, a branch.

```bash
dev team               # machines active in the last 24 hours
dev team --hours 4
```

The session context, `dev progress`, the dashboard's Team view and `dev report` read the same files. They name each
person by the machine id, such as `ana@m-0a1b2c3d`, never by a hostname: what devkit shows lands in the handoff note,
in screenshots, and in shared logs, and a hostname often names the person.

### Machine identity

macOS changes a Mac's hostname with the network (`mac-158` at the office, `ana-mbp` at home). devkit used to name a
Mac by its hostname, so one Mac looked like more than one: its own locks read as another machine's, `dev team` listed it
more than once, and its lesson usage counted twice. devkit now names each Mac by a **machine id**:

- **The id** is `m-` and 8 random characters, created once in `~/.local/state/devkit/machine.json` (readable only by
  you). It stays the same whatever the hostname, and names this Mac's presence file, lesson usage file, and audit
  folder in the handoff repository.
- **The hostname stays on this Mac.** devkit records every hostname this Mac carried, with when it carried it,
  starting from this Mac's own audit log, in `machine.json` only. Nothing it writes into the handoff repository names
  a hostname: not presence, the note, the audit records, or the sync commits.
- **A rename keeps what is yours.** A lock, presence file, or usage file written under a hostname this Mac carried at
  the time it was written stays this Mac's: you can still renew, edit, and release your locks. A record another Mac
  wrote under the same name, before or after this Mac carried it, is never yours.
- **Former names fade.** This Mac's presence file under a former hostname goes once it has not been updated for 30
  minutes, and until then `dev team` shows the Mac once. Its usage files under former hostnames are folded into the
  id file by the larger value of each count.
- **Records name the id.** The audit trail records the id as `actor.host` (see [Audit trail](audit.md)), and the
  handoff's sync commits read `sync: 3 file(s) from m-0a1b2c3d`. This Mac's own SIEM export finds the hostname it
  carried at each record's time from `machine.json`. Records and presence files written before this release keep
  the hostname they named.

The id never leaves this Mac in a bug report: the [bug registry](bug-registry.md) refuses it like a hostname.

## Sessions on one Mac

Two or more agent sessions on this Mac, in any project, can see each other, send notes and questions, claim a shared
resource for a while, and escalate a disagreement to you, all through `dev session`. Nothing leaves this Mac.
[Sessions on one Mac](sessions.md) shows how.

## Near-real-time sync

A machine that waits for the hourly sync shows its teammates an old picture. devkit therefore syncs the handoff
repository right after anything happens that others should see:

| Event | Who notices |
| --- | --- |
| An agent runs `git commit`, `push`, `merge`, `tag`, `rebase`, `cherry-pick`, or `revert`, or `gh pr create`, `gh pr merge`, or `gh release create` | The PostToolUse hook |
| A `dev` command succeeds: `commit`, `push`, `pr`, `release`, `branch`, `rebase`, `wt`, `adopt`, `clone`, `new`, `delivery`, `initiative`, or `note` | `dev` itself |
| A task, plan, lesson, or delivery policy changes | The handoff write |
| A session starts | The SessionStart hook, which also pulls the claims of other machines |
| A turn ends | The Stop hook, at most every 2 minutes: the session line, lock renewal, and presence |

Each event queues one background sync, `dev sync --offline`, after a short delay (about 15 seconds; 10 after a
handoff write, one at session start). Events inside that window join the queued run instead of starting another, so
a burst of commits makes one sync, which takes about 3 seconds. The output goes to
`~/.local/state/devkit/logs/sync.log`.

When the push is rejected because another machine pushed first, devkit rebases on it and pushes once more. A push that
still fails is recorded in the audit trail as a failed `handoff.push`, and `dev` and `PROJECTS.md` show it under
"Needs attention" until a push succeeds. [Troubleshooting](troubleshooting.md#the-handoff-repository-does-not-push)
has the fixes.

## Merge rules

`dev install --only handoff` adds the lines the handoff repository's `.gitattributes` lacks, at its end, and sets the
`ours` merge driver. Lines already there are never changed or moved, so `dev update` brings an existing repository
the rules a newer devkit adds, and two Macs that upgrade only ever add lines:

| Path | Merge rule | Why |
| --- | --- | --- |
| `sessions/**` | `union` | Append-only logs: both machines' lines are kept |
| `log/**` | `union` | The monthly operations log is append-only too |
| `.gitattributes` | `union` | The rules file itself, so two Macs that add the same new rule do not conflict |
| `presence/*.json` | `ours` | Each machine writes only its own file |
| `PROJECTS.md`, `TASKS.md`, `ACTIVITY.md` | `ours` | Generated views: the local copy is kept and regenerated after the pull. Each Mac keeps its own projects map, `registry.json`, in its state folder, outside git |

Work items are separate files, so conflicts are rare. A sync rebases this Mac's commits on the remote's in a private
checkout, never in the repository's own, then moves the repository's checkout to the result with `git reset --keep`,
which changes nothing while a file it would change holds a change not committed yet. When two machines change the same item at the same moment, devkit settles it item by item: it takes the version pushed
first and applies your change to it again. Each field, the title, and the description take the side that changed
them, the links keep what either side added, and your changelog lines go on top of the other machine's, numbered after
them. Two changes to the same thing, such as a lock taken on both machines or a description edited on both, cannot be
settled that way: a claim reads the item again and is refused with the holder's name, and any other change keeps the
remote's version and saves this Mac's aside, as described next. On this Mac, devkit runs its pulls, commits, and pushes of the handoff repository one at a
time.

### The handoff repository stopped syncing

A pull that stopped on a conflict used to leave git in the middle of a rebase: every later pull, commit, and push then
failed without a word, and a Mac could keep its commits unpushed for hours. Now every conflict settles, and this Mac's
commits reach the remote:

1. Rebases in a private checkout. The repository's own checkout never goes through a rebase, so other devkit
   processes keep reading every file this Mac has, and a change a writer has not committed is never stashed, removed,
   or rewritten. A rebase devkit finds stopped in the repository's own checkout (an older devkit's, or one run by
   hand) it ends with `git rebase --abort` before the next read, pull, or commit, and when `dev sync` or
   `dev install` runs; your commits come back as they were.
2. Settles a conflict in a project's handoff note or an initiative's README during the pull. Two Macs regenerate the
   same note, so its generated blocks differ: devkit merges the hand-written text three ways with the generated blocks
   emptied, takes the blocks whole from this Mac, and after the pull writes the tasks block again from the work items
   both Macs have. When the hand-written text itself changed at the same place on both Macs, it keeps the remote's
   note, so the pull and the push go on, and saves this Mac's version and the one both started from in
   `~/.local/state/devkit/handoff-conflicts/`. A warning and a `handoff.note-conflict` record in the audit trail name
   the file and the `git merge-file` command that brings your changes back.
3. Settles a conflict in an append-only log (`log/*.md` and `sessions/**`) as the union of both sides, the remote's
   lines first. git applies a merge rule only from the commit it rebases onto, so a rule this Mac has not pushed yet
   cannot settle a conflict; devkit does it itself.
4. Merges a lesson that both Macs changed, such as a repeat recorded on each: the occurrences add up, the Evidence
   keeps both sides' lines, `last_seen` is the later day, and the changelog and version merge as for items. Any other
   field or section takes the side that changed it. A field both Macs changed differently keeps the remote's value,
   with both sides' repeats, Evidence, and changelogs; a side that removed the lesson loses to the side that changed
   it.
5. Keeps the remote's version of anything else it cannot merge, and saves this Mac's version and the one both started
   from in `~/.local/state/devkit/handoff-conflicts/`. A warning and a `handoff.conflict` record in the audit trail,
   kept at every audit level, name the file and the `git merge-file` command that brings your change back.
6. Falls back to a merge when a rebase still cannot finish, so the push goes on.

A git that was stopped while it wrote the index (a timeout, a full disk, a Mac that lost power) leaves
`.git/index.lock` behind, and while it stays, every add, commit, and pull of the repository fails. Before each pull
and commit, devkit removes that file once nothing can still be using it: no process has it open, no git works in the
repository (yours included), and it has not changed for 10 seconds. It warns, and records `handoff.index-lock` in the
audit trail. When git still refuses to stage or commit, the changes stay on this Mac as they are: the sync says so,
records `handoff.commit`, and `dev` shows it under **Needs attention** until a push succeeds. The next `dev sync`
tries again.

A stopped rebase that devkit ended is recorded as a sync problem: a `handoff.rebase-aborted` record in the audit trail,
kept at every audit level, with the files in conflict as its target, and the problem under "Needs attention" in
`dev status` and the dashboard until a push succeeds.

To bring back a change devkit saved aside, run the `git merge-file` command its warning printed, check the result, and
sync:

```bash
cd ~/Development/.handoff
git merge-file <file> <the version both started from> <this Mac's saved copy>   # as the warning prints it
git diff <file>              # keep the lines both sides need, remove any conflict markers
dev sync
```

`dev audit --action handoff.conflict` lists every file devkit saved aside, and
`dev audit --action handoff.rebase-aborted` every stopped rebase it ended.

## Writing the handoff repository

Write the shared records only through the commands that own them; they keep versions, locks, and history correct.
devkit no longer refuses a direct edit, so a wrong one shows only as a conflict or lost history later.

| Records | Write them with |
| --- | --- |
| Files under `items/`, `sessions/`, or `presence/` | `dev task` or `dev handoff --log` |
| `PROJECTS.md`, `TASKS.md`, `ACTIVITY.md`, or `log/` | Nothing: `dev sync` generates them |
| Files under `policies/` | `dev delivery apply` |
| Files under `lessons/` | `dev lesson add\|recur\|prevent\|retire` |
| A project's note or plans | The session of that project only (section 11 of the global instructions) |
| An initiative | The sessions of its member projects only |
| Initiative membership (`dev initiative new\|add\|rm`) | A portfolio-level session: membership is a portfolio decision |

A portfolio-level session (started in `~/Development` or in the handoff repository) may work across projects when you
ask it to.

See also [Initiatives](initiatives.md), [Progress and communication](progress-and-communication.md),
[Work states](work-states.md), and [Commands › dev task](commands.md#dev-task--p-project---i-slug---all-verb-).
