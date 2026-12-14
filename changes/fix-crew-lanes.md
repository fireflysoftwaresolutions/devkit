### Fixed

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
