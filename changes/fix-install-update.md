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
- `dev install` that cannot write its copy (a full disk, a folder without permission) says so and names the version
  that stays installed, instead of ending as a devkit crash. When the copy being replaced cannot be replaced, the old one
  comes back; the same release installed again leaves its copy in place, so running hooks never miss it.
- Two `dev install` runs at once no longer write over each other: the second changes nothing and says why.
- An update no longer removes the copy that a running session's hooks still use. After three updates, every hook of a
  session that was never restarted failed.
- `dev install --version` of a release with no copy on this Mac says how to install it.
- An update without network no longer takes your skills away. When a skill's source cannot be reached, or one of its
  files cannot be copied, the skill stays as installed before, and `dev install` names it with the reason. It used to
  unlink every skill of that source and report `✓ 0 skills linked`.
- Without network, `dev install` tries the skills' host once, not once for each of its 45 sources, and says so in one
  line.
- `dev install` and `dev update` end with the truth: whether devkit is installed, each thing that did not finish, with
  its reason, and the running sessions to restart. When something did not finish, the exit code is `3`, no longer `0`.
  A plugin that could not be installed is no longer counted as installed.
- `dev doctor` says when the last install stopped before its last step. It no longer crashes when `gh auth status`
  answers in one line.
- Claude Code's MCP servers that did not change are left alone at each update, and one whose new version cannot be added
  comes back as it was.
- The impeccable engine's offer to sign in to its account service is off in Claude Code, Codex, and `dev impeccable`.
- `dev ext update` and `dev ext outdated <name>` can review a skill whose repository has no license file at its root,
  such as Angular's and Vercel's: they read the license from the skill's own `SKILL.md` or license file. A skill with
  no license, or not the recorded one, is still refused, with where devkit looked.

### Changed

- When a plugin was updated outside devkit, which Claude Code and Codex do on their own, `dev install` and
  `dev update` in your terminal ask once, at the end, whether to accept it. Your yes is also the acknowledgment, so
  session starts and `dev status` no longer ask for `dev ext ack` after every update. An agent's install is listed for
  you as before.
