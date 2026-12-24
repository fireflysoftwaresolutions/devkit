# Run CI on your Mac

This guide shows how to run what GitHub CI runs on your Mac before the one push, how to read what devkit skips and
why, and how to record the evidence that `dev push`, `dev pr create`, and `dev release` ask for. GitHub CI then
confirms; it does not find problems for you.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/local-ci-dark.svg">
  <img src="images/diagrams/local-ci-light.svg" alt="dev ci --run reads the run steps of the GitHub workflows that run on pushes and pull requests and sorts each one: a check runs here, a runner's own setup, an install, or a step that needs CI secrets is skipped with the reason, and a check it cannot run here records no evidence. When every check passes, it records evidence for the files it tested, which dev push reads; a check that cannot run here is run by hand and recorded with dev ci --mark-passed." width="100%">
</picture>

## Before you start

- The repository has GitHub Actions workflows (`.github/workflows/*.yml`) that run on pushes or pull requests. On
  GitLab, Bitbucket, or Azure, see [Other hosts](#other-hosts).
- The tools those steps call are installed on this Mac. devkit installs nothing for a step: a missing tool fails the
  step with exit code `127`.
- Docker runs (`dev docker up`) when a step needs it.

## Run it

1. See the plan without running anything:

   ```bash
   dev ci --run --dry-run
   ```

   Each `$` line is a step that runs here, in order; each `–` line is a step that is skipped, with the reason:

   ```text
     Local CI plan · 8 step(s) · 4 skipped · 6 setup action(s) ────────────────────
     $ tests › Compile
     $ tests › Unit tests
     – tests › Install the docs linters  CI plumbing ($GITHUB_ENV/OUTPUT)
     – Fold registry payloads › bug registry  workflow runs on issue_comment, issues, release, workflow_dispatch, not on push or pull requests
   ```

2. Run the steps, and record the evidence when all of them pass:

   ```bash
   dev ci --run
   ```

   It stops at the first failure; `--keep-going` runs on.

3. After a failure, fix it and run only what the fix can affect:

   ```bash
   dev ci --run --resume
   ```

   `--resume` runs the failed steps, the steps that never ran, and the passed steps the changes since can affect; a
   test step runs only its failed and affected tests (see
   [Testing › After a CI step fails](testing.md#after-a-ci-step-fails)). It says which changed file makes a step run
   again (see [What a resumed run keeps](#what-a-resumed-run-keeps)).

4. Check that HEAD has evidence:

   ```bash
   dev ci --evidence
   ```

## How a step runs

`dev ci --run` reads the GitHub Actions workflows that run on pushes and pull requests and runs their `run:` steps in
order, with `bash -eo pipefail`, `CI=true`, and the step's environment, stopping at the first failure (`--keep-going`
runs on). Each step may run as long as its workflow allows: its own `timeout-minutes`, else its job's. Without one,
it gets 1.5 times its longest local pass when that is over 30 minutes, else 30. `--step-timeout` sets one limit for
every step. A step past its limit ends with exit 124, prints the limit and where it came from, and names
`dev ci --run --resume --step-timeout <twice the limit>`. A step past its limit, Ctrl-C, SIGTERM, or SIGHUP stops
every process the step started, and `dev` then exits 124, 130, 143, or 129; under `nohup`, SIGHUP leaves the step
running. Each checkout keeps its own step logs and step records, so two worktrees of one repository can run
`dev ci --run` at once: the logs are in `~/.local/state/devkit/ci/logs/<repo>@<checkout>/`, where `<checkout>` is a
short hash of the checkout's path, and a checkout's logs and records go after 30 days without a run. A step that
removes its log file, the logs folder or the folder for `$GITHUB_OUTPUT` does not stop the run: the folders are
made again before the next step, and a log that is gone reads as empty text. A step's limit
still comes from its longest pass in any checkout of the repository. When macOS has only `python3`, a `python` shim
stands in for what `setup-python` provides on the runner.

devkit reads a workflow's values as the runner does: a quoted value followed by a comment (`UV_LOCKED: "1" # note`)
is `1`, without its quotes, and a value written over several lines (`>-`, `|`, or a plain value that goes on below its
key) is the text YAML makes of it, in `env`, `if`, `name`, `run`, and `working-directory`. A step's script runs with `bash`, so a variable or a `cd` set inside `$(…)`, `( … )`, or
one element of a pipeline stays in that subshell: in `LOG=~/.bashrc; X=$(LOG=pytest.log; echo); pytest > "$LOG"`,
`$LOG` is still `~/.bashrc` when `pytest` runs, so devkit blocks the evidence instead of writing into your dotfile.

## What is skipped, and why

Steps that cannot or must not run on your Mac are skipped, and each gets a line that says why:

| Skipped | Why |
| --- | --- |
| Setup actions (`uses:`) | Your local toolchain stands in for them |
| Dependency and tool installs (`npm ci`, `pip install`, `uv sync`, `uv tool install`, `pipx install`, …) | Your local environment is used; nothing is reinstalled |
| Side effects: publishing, deploying, pushing, system installs, coverage uploads | They change things outside your Mac |
| A hosted runner's own setup (the list below) | They would delete your caches and images, install system packages, rewrite your settings, or fill your home folder; a Mac has no use for a Linux runner's system caches |
| Steps that need CI secrets or write CI plumbing (`$GITHUB_ENV`, `$GITHUB_OUTPUT`) | They only make sense on the runner |
| Jobs that deploy or publish, run on Windows, or only on other events | They are not part of the check of a change |
| Workflows that no change starts: `push` with only a `tags` filter, `pull_request` with only `types: [closed]` | GitHub does not run them on a change either. A `push` limited to some branches still counts: its jobs run once the change lands there |
| Jobs that wait for a job GitHub skips, through any number of jobs in between | GitHub skips them too, unless their own `if:` calls `always()`, `failure()`, `success()`, or `cancelled()` |

devkit judges an `if:` as GitHub does for a pull request that is ready for review. When the answer depends on something
it does not know, such as a label or the branch's name, the job counts as a check that could not run here (see
[What blocks the evidence](#what-blocks-the-evidence)): run it yourself.

A hosted runner's own setup is:

- a step that deletes a path outside the checkout (`rm -rf /opt/hostedtoolcache/…`), or runs `docker` or
  `podman … prune`;
- setup run with `sudo` (`sudo systemctl …`), OS package installs and updates (`apt-get`, `brew`, `dnf`, `apk`,
  `choco`, …), `playwright install` and `install-deps`, and `git config --global` or `--system`;
- a Linux runner's own system setup (`fc-cache`, `ldconfig`, `locale-gen`, `update-ca-certificates`, …);
- `mkdir`, `cp`, `mv`, `ln`, `install`, `touch`, `tee`, `rsync`, or a shell redirect (`>`, `>>`, `2>`, `&>`) that
  writes into the home folder outside the checkout (`mkdir -p ~/.local/share/fonts`, `echo … > ~/.npmrc`), unless
  the same pipeline runs a check: `pytest | tee ~/pytest.log` and `pytest > ~/pytest.log` run.

A check that writes into a dotfile such as `~/.bashrc` blocks the evidence instead, through `tee` or a redirect, and
also through a variable the step set (`LOG=~/.bashrc; pytest > $LOG`). The same holds for a check that writes to a path this
Mac cannot tell, such as a command's output (`LOG=$(echo ~/.bashrc); pytest > $LOG`) or a variable that `read` sets
(a fresh `mktemp` path is known), and one that pipes into any `sudo` command (`sudo tee`, `sudo dd of=`, `sudo cat`).
A download written as root into a system folder, such as `curl … | sudo tee /etc/apt/keyrings/…`, stays setup.
devkit also reads the script a step hands to a shell with `-c` (`xvfb-run bash -c …`).

A step that only sets up the runner is skipped whole. A step that sets up a tool and then runs it keeps the check:
devkit cuts the step's script at its top-level commands (`&&`, `||`, `;`, `&`, a newline), leaves out the runner's
setup commands (the ones in the table, a download piped into a shell such as `curl … | sh`, and dependency installs),
and runs the rest as if the setup had succeeded. In `brew install gitleaks && gitleaks detect`, `gitleaks detect`
runs. When gitleaks is not installed on your Mac, the step fails with exit code 127, so the missing tool fails the
evidence instead of passing unseen. A script run with `source` or `.` is a check, and so is a command or process
substitution (`test -z "$(gofmt -l .)"`, `cat <(gitleaks detect)`), so it runs here without the install. A
substitution that only feeds a setup command (`apt-get install "linux-headers-$(uname -r)"`) stays setup.

## What blocks the evidence

A step that could be a real check but cannot run here (an unknown condition, an unresolved `${{ }}` expression, a
shell other than bash, a reusable workflow, a missing working directory) means no evidence is recorded. So does a
check that devkit cannot separate from its setup, because both sit inside a nested shell, a subshell, a substitution,
a heredoc, or a `case` statement (`bash -c 'brew install gitleaks && gitleaks detect'`), and a check that runs as
root with `sudo`. Under `sudo`, a test (`sudo test -f …`, `sudo [ … ]`) and a reporting command with a substitution
(`sudo echo "$(…)"`) are such root checks, not setup. A here-string (`<<<`) is not a heredoc, so
`brew install jq && jq . <<< "$X"` runs `jq . <<< "$X"`.
Run it yourself, then record the result with `dev ci --mark-passed --note "<command>: <result>"`.

A step that names a Docker context (`DOCKER_CONTEXT=`, `docker --context`, `docker context use`, or a program's
`--docker-context`) runs only when this Mac's Docker CLI has a context of that name. Otherwise it is one of these
checks that cannot run here, and no evidence is recorded: the `default` context on a runner is the runner's own
engine, and running the step against your current context would test another engine.

What devkit does not reproduce:

| On the runner | Here |
| --- | --- |
| A job's `services:` and `container:` | Not started: the steps run on this Mac. Start what they need yourself, such as with `dev docker up` and `docker compose`, or use Testcontainers in the tests |
| A job with a fixed `matrix` | It runs once, with this Mac's runtime, not once per combination |
| A job with a matrix built from an earlier job's outputs | Each combination the outputs give, when the run gets there |
| Linux-only paths and the runner's limits | Not reproduced here |

`dev ci --commands` and the test gate that `dev delivery` detects leave out the same runner-only setup, so the three
agree on what runs here: they list a step that installs and runs a scanner as the scan alone. Dependency installs
such as `npm ci` stay listed.

## What a resumed run keeps

`dev ci --run --resume` keeps a passed step only when devkit can show that no file changed since then reaches it. When
in doubt, the step runs again, and its line names the file:

```text
  ✓ test › Client suites  kept: passed on 4c8e363 · no change since reaches its tests
  test › Integration: the whole step (e2e/pages.py changed: pyproject.toml names e2e, so a test here could read it)
```

A test suite is kept when all of these hold:

- Its command is one plain test command. devkit reads past `uv run` and its usual options, a `package.json` script that
  is one test command (`pnpm --dir client run test:unit`), and options that pick fewer tests (`-m integration`). A
  chain (`&&`), a pipeline, a shell variable, a `make` target, or your own script proves nothing.
- The import graph of `dev test` finds no test of the suite that a changed file can reach.
- Each changed file is outside the folders the suite collects its tests from, and neither the command nor another file
  names the folder that holds it. Documents, workflows, lockfiles, linter settings, and `package.json` scripts do not
  count as naming it.

Any other passed step is kept when only documents or CI host settings changed.

## The evidence

**The evidence follows the files, not the commit.** It is recorded for the tree that was tested, including
uncommitted files, in `~/.local/state/devkit/ci/<repo>@<commit>.json` (kept 30 days). Commit exactly what you tested
and the evidence holds; change anything else and it no longer matches, and the refusal lists the files that changed
since the last run. When files change while the suite runs, nothing is recorded.

If the full suite passed in this session in another way, `dev push --ci-passed` (and the same option on
`dev pr create` and `dev release`) records an attestation for HEAD instead.

## Other hosts

`dev ci --run` reads only GitHub Actions workflows. On GitLab, Bitbucket, or Azure, or in a repository with no
workflows, it stops with `no GitHub Actions workflows to run here`. Run the suite your pipeline runs yourself, then
record it:

```bash
dev ci --mark-passed --note "./mvnw -B verify: 214 tests passed"
```

`dev push` accepts that evidence, and the note goes into the pull request's description. `dev ci status` and
`dev ci watch` follow the pipelines on all four hosts (see [CI/CD pipelines](ci-cd.md)).

See also [Git and GitHub](git-and-github.md#local-ci-evidence),
[Testing › After a CI step fails](testing.md#after-a-ci-step-fails), [CI/CD pipelines](ci-cd.md), and
[Commands › dev ci](commands.md#dev-ci---run----mark-passed----evidence).
