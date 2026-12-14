### Changed

- A long crew run stays fast to read: each save moves the messages settled for a day (closed, answered, or read
  by the member or session they went to) out of the live run into its settled archive,
  `~/.local/state/devkit/messaging-v2/settled/`. `dev crew read`, `dev crew inbox --all`, `dev crew answer` and the
  dashboard's run view still show them, and `dev gc` removes them only with the rest of an ended run's messages.
  On a run of 7,396 messages the run file went from 11.1 MB to 6.1 MB.
- devkit's hooks read a run once per process instead of up to 18 times, read devkit's own private state records
  without the JSON nesting check that files from teammates and other programs keep, and no longer parse a run idle
  for hours to learn that it is not live.

### Fixed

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
