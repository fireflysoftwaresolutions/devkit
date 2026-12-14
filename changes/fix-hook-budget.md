### Added

- `dev time` shows how long devkit's hooks take on this Mac: for each hook event, its runs over the period, the
  median (p50), the time 95 percent of runs stay under (p95) and the longest run, beside the time limit the agent gives that hook.
  Each run is recorded in `~/.local/state/devkit/timing/hooks/`, one file per day, kept 92 days.

### Fixed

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

### Changed

- The SubagentStart hook's time limit is 10 seconds, like the other crew hooks, instead of 5, in both Claude Code
  and Codex. `dev install`, `dev update` and `dev config repair` write the new limit, and devkit trusts its changed
  Codex hook again.
