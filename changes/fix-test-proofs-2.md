### Added

- `dev test prove --only <file>…` undoes only the changed files you name and keeps every other change, so a branch with
  a new module can prove one later change.
- `dev test prove --timeout <minutes>`: each run has a time limit, 10 minutes by default and at most ten times the run
  with your change for the run without it. At the limit, every process of the run stops, and devkit names the test that
  was running. Before, a test that hung without your change hung the command.

### Fixed

- `dev test prove` no longer takes a failure around a test for proof in Jest, Vitest, Playwright, Node, and JUnit
  (`beforeEach`, `@BeforeEach`, and their relatives), in a unittest cleanup, or in a `TestCase` that pytest runs.
- `dev test prove` lists a test as "cannot be proven" when the process it starts cannot import what the change adds,
  whatever the other tests of the run imported.
