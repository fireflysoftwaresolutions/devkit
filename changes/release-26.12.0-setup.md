### Fixed

- `dev config repair` no longer stops with FileNotFoundError, FileExistsError, OSError or Exception
  in its skills step. A session start, a settings change and the repair job each start a repair, and
  `dev install` runs the same step, so two often ran at once and removed what the other was copying.
  Now one skills step runs at a time on a Mac; one that waits more than two minutes changes nothing
  and says to run `dev install --only skills`.
- A skill devkit cannot copy, such as one with a file it cannot read or on a full disk, is named with
  the reason and the fix, and the other skills are still installed.
- `dev config repair` and `dev install` no longer stop with FileNotFoundError when two of them back up
  the same settings file at the same time.
- Only one `dev config repair` runs at a time: the next one waits for it, then repairs only what is
  still different. One that waits more than two minutes changes nothing and says to run
  `dev config repair` again.
- With Claude Code or Codex turned off in `dev setup`, `dev config` no longer lists every skill as
  removed from that agent, and `dev config repair` no longer reinstalls every skill each time it runs.
- `dev docs` no longer stops with OSError in a checkout with thousands of Markdown files, or when you
  run it outside a checkout: each checker now gets the files in runs that each fit on one command
  line. A checker the system cannot start fails the check and names the command that reinstalls it.
