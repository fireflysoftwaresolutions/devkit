### Changed

- On a branch that reaches 50 or more test files, plain `dev test` runs the tests your uncommitted changes reach and
  says how many it left out (`partial` in `--json`), instead of starting nothing. With nothing uncommitted it still
  exits with `2`, and names the command for your last commit.
- `dev test prove` counts only a failure inside a test's body as proof. A test whose fixture, `setUp` or teardown fails
  without the change, or that is skipped without it, is listed as "cannot be proven." Before, the failing fixture
  counted as proof, and the skip made the command exit with `1`.

### Fixed

- `dev test` and `dev test prove` work in a uv workspace, or any repository whose root configures pytest for its
  packages: the tests run from that folder, a parametrized or untracked test is matched to its result, and
  `dev test run --failed` reruns the failures it recorded. Before, every test read "did not run," or its path was
  doubled (`packages/a/packages/a/tests/…`) and the failure was forgotten.
- `dev test --all` passes in a repository whose root folder has no test outside its packages.
- `dev test prove` lists a test file that gave no result, instead of leaving it out.
- `dev test prove` says how to prove a later change to a module that the branch adds: `--since <ref>`.
- `dev test prove` runs the copy's sources in a project installed in editable mode (uv, hatchling, setuptools), also in
  the child processes and console scripts that a test starts, and a package that the change adds is gone from the run
  without the change. Before, that run imported the new package from your checkout, and one such import, or one child
  with an environment of its own, left every test unproven.
- `dev test prove` no longer changes your `.venv` when the project's tests are declared as `uv run pytest`: `uv run`
  synced the linked environment with the temporary copy.
- A document that code names only in a comment no longer selects that code's tests.
- `dev test` stops the processes its tests leave running, and its runner when it is interrupted or stopped.
