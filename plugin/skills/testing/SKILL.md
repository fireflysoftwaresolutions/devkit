---
name: testing
description: "Write tests that can fail for a real bug and run only those a change can break: strategy per kind of code, TDD, `dev test`, `dev test audit`, `dev test prove`, flaky and slow suites. Use whenever you write, change, review, run or debug tests, or plan a test strategy."
---

# Testing

A test is worth writing only if it can fail for a real bug in the code it covers, and worth running only if the
change can break it. Everything below follows from those two rules.

## 1. Choose the right kind of test

| Code | Test it with | Notes |
| --- | --- | --- |
| Domain rules, calculations, parsing, state machines | Unit tests, many small ones | No mocks of your own code; property-based tests for wide input domains (`property-based-testing` skill) |
| Database, queues, HTTP clients, file formats | Integration tests against the real thing | Testcontainers for Postgres, MySQL, Kafka, Redis; no in-memory stand-ins for the production database |
| A public API (HTTP, events, library surface) | Contract tests | From the OpenAPI or schema; one per operation and error shape |
| UI components | Component tests on behavior (what the user sees and does) | A few end-to-end flows for the critical paths only (`playwright-cli`) |
| A CLI | Golden output for the main commands, exit codes for errors | |
| Framework wiring, generated code, trivial getters | Nothing | The framework's own tests cover it |

Mock only at the boundary you do not own (a payment provider, the clock, randomness). A test that mocks the code under
test, or asserts what a mock was told to return, proves nothing.

## 2. Write tests that can fail

- **One behavior per test**, named for that behavior: `rejects_an_expired_card`, not `test1` or `it works`.
- **Assert the outcome:** the returned value, the stored state, the error and its message, the event emitted. Not
  literals (`assert True`), not the same expression on both sides, not only that a mock was called.
- **Do not re-derive the expected value** with the same formula as the code. Use a known example worked out by hand.
- **Cover the edges** that break code: empty, one, many; boundaries (0, -1, max); invalid input; unicode; time zones and
  DST; duplicates; concurrency where it exists; and every error path the caller can see.
- **Deterministic:** a fixed clock, seeded randomness, no `sleep` (wait for a condition), no order dependence, no real
  network outside integration tests.
- **Fast:** a unit test runs in milliseconds. Put slow tests in an integration group that CI runs on its own job.
- **Fewer, sharper tests** beat many shallow ones. Do not add a test that duplicates one that already exists, and do not
  pad a change with tests that only execute lines for coverage.

**Ask what wrong program would pass.** Before you use a criterion, name a wrong program that satisfies its examples. When
there is one, add the case it fails: "a vote needs more than half" with 6 of 10 passes `>=` too, so add 5 of 10.

**One behavior, one test, at the lowest level that catches it.** A second level only when a different bug can hide there.

**The tests we do not write:**

| Not this | For example |
| --- | --- |
| Framework behavior | that the router returns 404 for an unknown path |
| Simple accessors | that `name` returns the name |
| Mocks of our own code | that the service called the repository once |
| A copy of the formula | `assertEqual(total(3), 3 * PRICE)` |
| Snapshots nobody reads | 400 lines of HTML accepted in each update |
| Tests written for coverage | a call with no assertion about its result |

Doubles stand only for outside providers, the clock, and randomness, and they misbehave as the real ones do: late, twice,
with a lost answer, or timing out after they acted.

devkit checks this mechanically:

```bash
dev test audit --changed          # tests that cannot fail: no assertion, trivial or swallowed assertions,
                                  # empty bodies; plus sleeps, skips without a reason, mock-only, duplicates
dev test prove                    # each new or changed test must FAIL with your production change removed
```

The Stop hook runs the audit on the test files a turn changed and sends the turn back when a test cannot fail. Fix the
test or delete it; never weaken the detector's finding by adding a meaningless assertion. A crew member's changed
tests get the same audit when it stops (the crew gates).

`dev test prove` runs the tests in a copy of the working tree that carries the checkout's git repository, and it
counts a changed test helper or fixture as part of the change, so a fix that lives only in a helper is proven too.
Only a failure inside a test's body is proof: a failing fixture or `setUp`, a skip, or an import error is "cannot be
proven." A test of a module the branch adds stops at its import, so prove a later change to that module against the
commit before it (`dev test prove --since <ref>`, or `--since HEAD` for uncommitted changes). A test helper the change
adds stays in the copy, so a test named for it that imports it (`test_hosts.py` for `hosts.py`) runs it as it is now:
a pass there is "cannot be proven: it tests a test helper the change adds …"; prove it with `--since <ref>`, the
commit before the helper. `--only <file>…` undoes only the files you name and keeps the rest of the branch. A run that hangs is stopped (`--timeout <minutes>`, 10 by
default) and the test that was running is named.
An exported copy (`git archive`) has no `.git`: a test that runs git on the repository root
fails there. Build test repositories from files: copy what the test needs into a temporary folder, `git init`, and
commit.

## 3. TDD done right

1. **Red, for the right reason.** Write the test, run it, and read the failure: it must fail because the behavior is
   missing (an assertion with the expected value), not because of an import error, a typo, or a missing fixture.
   `dev test red` checks that and records it with the commit; a module of yours that does not exist yet counts as
   missing behavior.
2. **Green, with the simplest code** that passes.
3. **Refactor** with the test green, then run the affected tests again (`dev test`).

The two records prove different things. `dev test red` proves that the test failed on that tree, not the minute the code
was typed. `dev test prove` proves that it fails without the finished change; for legacy code that had no test, it is
the only one you can have. The reviewer runs them; a sentence is no evidence.

**Code that has no tests yet.** Before you change it, write tests that pin what it does now, right or wrong, on the lines you
will touch. They pass at once, so a red run cannot prove them: `dev test mutants <file> --lines <a-b>` does. Then write the
red test for the new behavior. A refactor has no new behavior: planted faults are its proof.

For a bug: first a test that reproduces it and fails, then the fix (the `systematic-debugging` skill). A fix gets the
same review as a feature: what does it open, and how would somebody go around it?

## 4. Run only what the change can break

```bash
dev test                 # 1) the tests that failed last time; 2) if they pass, the tests affected by your changes
dev test plan            # what would run and why (changed file → tests), with the time estimate; runs nothing
dev test run --failed    # only the last failures
dev test run --all       # the full suite (once, before the push)
dev ci --run             # what CI runs, locally, with evidence for dev push
dev ci --run --resume    # after a fix: only the failed steps and what the fix affects
```

**Blast radius.** devkit maps the changed files to the tests that can see them: a changed test file selects itself; a
changed source file selects the tests that import it (directly or through other modules); docs select nothing, unless
code names the file outside its comments and Python docstrings; and a
change to build files, lockfiles, test configuration or shared fixtures (`conftest.py`, `jest.config.*`, `pom.xml`,
`package.json`, `go.mod`, …) selects everything, because everything can break. When the radius is everything, devkit
says which file caused it and how long the full run takes, instead of starting hours of tests silently. On a branch
100 or more files from its base whose changes reach 50 or more test files, plain `dev test` runs only the tests your
uncommitted changes reach and says how many it left out: a partial pass is evidence for those changes only. With
nothing uncommitted it starts none, exits 2, and names the command for your last commit (`dev test --since HEAD~1`).
`dev test --affected` runs the whole selection.

The loop:

1. Change code, run `dev test` (seconds to minutes).
2. A test fails: fix it, run `dev test` again. It starts with the failures, so you know at once whether the fix worked.
3. Done with the change: run the full suite **once** (`dev ci --run`).
4. A step fails there: fix it, `dev test run --failed`, then `dev ci --run --resume`. Never relaunch everything to check
   one fix.

**Incomplete runs.** For unittest, completion requires the outer invocation's receipt. A printed summary from a
nested runner cannot certify completion. A missing, invalid, or stopped receipt is incomplete even when the process
exits 0. Keep unresolved failures for tests that never finished; only a completed selection can establish that a recorded test
was renamed or deleted. Do not turn an inner zero-test summary into an empty successful run.

**A test file that does not load.** It stops no other test: pytest runs with `--continue-on-collection-errors`, and
unittest fails only that module's names, so `dev test run --failed` still runs every other recorded failure. When a
recorded pytest test was renamed, pytest says `not found` and exits 4; devkit drops that name and runs the rest again.
The summary names the file apart from the failures, for example
`✗ 1 test file did not load, so its tests did not run: tests/test_b.py:6 ModuleNotFoundError: No module named 'no_such_module'`:
fix that import or syntax error first, then `dev test` again.

After an interrupted full or partial CI test step, `dev ci --run --resume` reruns that whole step. Records without
valid completion evidence, including older records, require the same full rerun. A completed assertion failure can
still use failed-plus-affected selection. Unaffected steps can remain kept; a full unittest step preserves shell
expansion, quoting, working directory, and interpreter.

The native equivalents, when you run a tool directly: `pytest --lf` / `--ff` / `-x`; `jest --onlyFailures`,
`--findRelatedTests <files>`, `--onlyChanged`; `vitest related <files>`; `mvn -Dtest=A,B
-Dsurefire.failIfNoSpecifiedTests=false`; `gradle test --tests A` (with the build cache on); `go test ./pkg/...` (the
test cache skips unchanged packages); `phpunit --filter`, `--order-by=defects --stop-on-defect`.

## 5. Flaky tests

A test that passes on retry is a bug in the test or in the code. Reproduce it (`pytest --count 50 -x` with
pytest-repeat, `go test -count=100 -run X`, a loop over `jest -t X`), find the cause (shared state, order, time, async
waits, ports, randomness), and fix it. While you fix it, quarantine it with a task (`dev task add … --type bug`) and a
skip that names the task. Never retry until green: `dev run rerun --flaky "<evidence>"` is only for a failure proven to
be flaky, and the flaky test goes in the handoff note.

## 6. Measure whether tests are useful

- **Diff coverage, not global coverage:** the lines you changed must be covered (`diff-cover` with the coverage report).
  A global percentage is a floor, never a goal.
- **Planted faults where a mistake costs most** (money, permissions, votes, legal dates, data isolation): `dev test
  mutants <file>` changes one operator, number, or result at a time in a copy and runs the tests that reach it. Kill each
  survivor with a case, or accept it with its reason (`--accept "<id>: <why>"`). Never set a percentage as the goal: a
  wrong count of votes hides in the last few. For a whole module, use the stack's own tool: mutmut or cosmic-ray
  (Python), Stryker (JavaScript, TypeScript, C#), PIT (Java), Infection (PHP), go-mutesting (Go).
- **History:** a test that never failed in a year and duplicates another one is a candidate for deletion.

## 7. Diagnose an existing suite (old or external projects)

1. `dev test plan --all` and the last CI runs (`dev ci status`): how many tests, how long, which are slowest.
2. `dev test audit` on the whole suite: tests that cannot fail, skips, sleeps, duplicates.
3. Flaky history: the CI reruns, the retries in the pipeline config, and the tests marked flaky or skipped.
4. A mutation-testing sample on the most important module.
5. Propose, in this order: delete tests that cannot fail; fix flaky ones; move slow ones to an integration job;
   enable caching and parallelism in CI (`cicd` skill, `dev ci audit`); then add the missing tests where mutants survive.

Record the findings as tasks (`dev task add`) and lessons when a mistake could repeat (`learning-loop`).

## 8. Leave no dead code

`dev dead` lists what your change adds or leaves that nothing uses, or that can never run; the end of a turn sends sure
findings back. Use it, or delete it with its tests. Code that something outside the repository calls stays with its
reason: `dev dead --accept "<id>: <why>"`, and commit `.devkit/dead-code.json`. Do not add a call, a mention, or a test
only to silence it. A `likely` finding is a question: look for who uses the name before you delete it. In an old
project, start with `dev dead --baseline --why "…"`, so that only new dead code fails.

## Done when

- Every new test was red before the code (`dev test red`), fails without your change (`dev test prove`), and passes with
  it. In a run with a risk, no planted fault survives without a reason (`dev test mutants`).
- `dev test audit --changed` reports no high findings, and `dev dead` no sure ones.
- The affected tests pass (`dev test`), and the full suite passed once before the push (`dev ci --run`).

For lesson-prevention evidence, ordinary `dev test prove` is causal output only. Use
`dev test prove --isolated-imports [test files] --runs N` for supported direct unittest checks. Read the
eligibility result: observed external reads, subprocesses, native loads, unresolved inputs, or exhausted budgets
prevent a suppression receipt. Schema-3 evidence binds the check, scope, runtime, and bounded checkout snapshot;
it does not attest every arbitrary external input. Advisory documentation, skills, and warning rules remain recallable.
