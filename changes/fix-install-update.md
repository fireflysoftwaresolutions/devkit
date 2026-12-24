### Fixed

- With Claude Code or Codex turned off in `dev setup`, `dev config` no longer lists every skill as removed from that
  agent, and `dev config repair` no longer reinstalls every skill at each session start.
- `dev bug report --title` sends one report, yours. It also sent an automatic copy without your description, and
  every such copy landed on one bug nobody could act on. A copy still waiting on your Mac is dropped, not sent.
- A Stop or a PostToolUse hook no longer runs into its time limit on a long turn: the check for required skills reads
  each part of the transcript once, matches a repeated command once, and gives up after 4 seconds.
- A hook that the agent stops at its time limit is reported with how long it ran and where it was, not only by name.
- A disk-size measurement stopped halfway keeps the sizes it had measured, so the next run does not start from zero.
- The installer can be run again after a first download that stopped halfway. It downloads devkit beside its folder and
  moves it into place when it is complete; a folder that an earlier installer left without its files is replaced.
  Before, the next run said the folder was "a git checkout, but not of devkit" and stopped.
