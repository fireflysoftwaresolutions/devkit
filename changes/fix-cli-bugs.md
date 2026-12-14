### Fixed

- `dev ci --run` reads a quoted workflow value followed by a comment (`UV_LOCKED: "1" # note`) without its
  quotes, so a step sees `1`, as on CI.
- `dev ci --run` keeps a variable or a `cd` set inside `$(…)`, `( … )` or one element of a pipeline in that
  subshell, as the shell does: `LOG=~/.bashrc; X=$(LOG=pytest.log; echo); pytest > "$LOG"` now blocks the
  evidence instead of running into `~/.bashrc`.
- `dev pr merge` never deletes a long-lived branch: the default branch, `develop` and the other permanent branches,
  and any branch the delivery policy names in its branch model or release flow stay here and on GitHub. The merge
  says the remote branch was deleted only once origin no longer has it. `dev branch prune`, `dev branch clean`,
  `dev release` and the nightly cleanup keep the branches the delivery policy names too.
- `dev docs check` reads the same files with markdownlint, lychee, Vale and the diagram check: the files git shows
  (tracked, or untracked and not ignored), without dot folders, dependency and build folders, and test fixtures.
  It prints this rule first, so a gitignored folder of generated Markdown no longer fails the check, and named
  folders get their diagrams checked too.
- `dev docs check` no longer stops with an `OSError` traceback: a long list of files runs in parts that fit the
  system's argument limit, and a linter that cannot start fails the check with its name, the reason, and how to
  reinstall it, while the other linters still run.
- `dev ci init` gives a `node --test` script that names its files (`node --test test/*.test.js`) its reporter
  flags before the files, so it writes the JUnit report.
- `dev ci audit` reads `npm install -g` as the shell does: the value of an option such as `--prefix "$dir"` and a
  line continuation are no packages, and `pkg@${VERSION}` is pinned. `curl --retry` in a download step no longer
  counts as a test retry.
