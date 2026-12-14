### Fixed

- `dev config repair` no longer crashes when two repairs run at once, as they do when several sessions start
  together or a repair's own write fires the settings hook of every open session. One repair runs at a time on a
  Mac; the next one waits, then compares what the first one left. Each skill copy is built in a private folder and
  renamed into place, and a backup that another process already rotated out no longer stops the rotation.
- A repair that wrote nothing, because the settings already held devkit's values, no longer logs them as
  repaired.
- `dev doctor`'s "no project switches devkit off" row reads a project's `disableAllHooks` as Claude Code does:
  any value but `false` at the top level counts, and one nested in another object does not.
- `dev config` names the right fix for user settings that are JSON but not an object: make the file an object,
  then run `dev install --only claude`. It no longer suggests `dev config repair` or `dev config edit`, which
  cannot fix that file.
- `dev config unlock` says so when it could not remove the managed-settings file: the lock is still on, devkit's
  hooks are in both settings tiers, and it prints the command that removes the file.
- The first commit of a new handoff repository that `dev install` creates leaves out a team policy file that no
  Mac could load and a file over the handoff size limit, as `dev sync` does.

### Security

- The skills step does not link a skill folder that holds `.claude-plugin/`. Claude Code would load that folder
  as a plugin, with its own hooks and MCP servers outside devkit's catalog. The step names the folder in a
  warning.
