# Dead and duplicated code

`dev dead` finds code that nothing uses, code that can never run, and, when you ask, blocks copied from elsewhere. It
keeps new dead code out of a change, and it lists what an old project already holds. It never deletes anything.

```bash
dev dead                       # what this branch's change adds, against the same base as dev test
dev dead --all                 # the whole repository: reports, never fails
dev dead --duplicates          # also blocks copied from elsewhere
dev dead --accept "3f9a01bc: the payment provider calls it by name"
```

`dev dead` exits with `1` when the change adds a finding that is sure and has no reason. A change also owns what it
leaves behind: when it removes the last use of a function or an import, that function or import is its finding.

## What it finds

| Kind | What it means | How sure it can be |
| --- | --- | --- |
| `unused-function`, `unused-class`, `unused-method`, `unused-constant`, `unused-type`, `unused-export` | Nothing outside its own definition names it | sure or likely |
| `unused-import` | The file never uses what it imports | sure or likely |
| `unreachable` | It comes after a `return`, a `raise`, a `throw`, or a `break`, or its condition is always false | sure or likely |
| `test-only` | Only tests use it | likely |
| `unused-file` | No file imports it or names it (Python, JavaScript, TypeScript) | likely |
| `duplicate` | With `--duplicates`: at least 100 tokens and 8 lines that stand elsewhere too, the same but for white space and comments; test files are left out | sure |

Each finding has an id, its file and line, the reason, and how to look before you delete it. Only a sure one stops
anything: a likely one is a question. The id comes from the file, the name, and the kind, so an edit elsewhere keeps it.

## When a finding is sure

A wrong "nobody uses this" makes people delete live code, so devkit prefers to miss dead code. Sure means that devkit read
every file of the repository and found the name nowhere outside its own definition: not in code, a string, a template, a
configuration file, a minified script, or a binary. What a decorator or an annotation registers, a framework's hook, a
route, and a migration count as used.

A finding is only likely when something could still reach it:

- a comment or a document names it, or a file writes the same words in another spelling, such as `early-bird` for
  `early_bird`;
- the project is a library, so another project may use a public name;
- another file takes the whole module as a value: it hands it to `getattr`, `vars`, or `getmembers`, spreads or indexes an
  `import * as`, or passes it on;
- names like it are put together at run time, such as `f"visit_{kind}"`, or its file reaches methods or its own names by a
  computed name;
- a public method may be called on an object handed to other code, or by a base class;
- a configuration file names its file, or another file hands on all of its exports;
- it is the unused import of a module of the project, which may register something;
- it stands in a test or an example folder;
- devkit could not read a file or a submodule that may use it, or the brackets of its own file do not match.

**Your own tools.** When the project configures vulture, knip, ts-prune, ESLint's `no-unused` rules, golangci-lint,
PHPStan, or PMD, what that tool covers is likely at most, and the finding gives the tool's command. With ruff, unused
imports stay sure, unless its configuration has an exception for F401. devkit never runs these tools, so who has them
installed does not change the answer.

## The same answer everywhere

One tree gives the same findings, ids, order, and exit code, to the byte of `--json`: on any machine and Python from 3.9, in
any folder of the repository and any locale, and whatever your own git settings ignore. Two things can still differ:

- **What the change is.** Without `--all`, `dev dead` compares with the base your clone knows, as `dev test` does. A clone
  without `origin/main`, or with an old one, sees another change. In CI, fetch the whole history.
- **Untracked files.** They are part of your tree, unless the repository ignores them.

Python code is read by the grammar of Python 3.9, the oldest Python devkit runs on. In a file with newer syntax, such as
`match`, nothing is reported and every name counts as used, and the output lists the file.

## Configuration

`.devkit/dead-code.json` is the only configuration. Commit it: the decisions belong to the code, so your team, CI, and the
next clone read the same ones. Without it, nothing is left out and nothing is accepted.

```json
{"version": 1,
 "leave_out": ["web/generated/", "legacy/*.php"],
 "accepted": {
  "3f9a01bc": {"code": "9c1b5f0e2d44", "file": "billing/fees.py", "kind": "unused-function", "name": "late", "why": "the payment provider calls it by name"}
 }}
```

| Setting | What it does |
| --- | --- |
| `version` | Always `1` |
| `leave_out` | Folders that end in `/`, and paths or patterns, whose code is not reported; what they use still counts as used |
| `accepted` | What the team keeps, by id, each with its reason. `--accept` and `--baseline` write it, one line per finding, so two branches rarely conflict; `baseline` marks what a baseline accepted |

A broken file, an unknown setting, a missing reason, or a path that matches no file is an error that names the line. Then
`dev dead` exits with `2`, and the gates say that nothing was checked.

### Keep something, with a reason

`dev dead --accept "<id>: <why>"` accepts one finding. The entry holds a digest of the code it was given for. When that code
changes, is used again, or goes away, `dev dead` says so and the entry no longer counts. `dev dead --prune` takes such
entries out of the file, as the next `--accept` does.

### Start in an old project

`dev dead --baseline --why "it was there before we checked"` accepts everything the project holds today, so only new dead
code fails. It leaves out what your current change adds. Then remove the old findings when you work near them.

## Where it acts

- **The end of a turn.** The Stop hook sends the turn back once when the session's change adds sure dead code to a file the
  turn edited.
- **A crew member's report.** The [crew gates](crew.md#every-report-is-checked) do the same for the lines the member wrote.
- **Review.** The Code reviewer (Seraph) runs `dev dead` in every review.
- **Your local CI run.** `dev ci --run` names the sure dead code of the change when its steps end. It never changes the
  result.
- **The map of an existing project.** `dev flow map` counts what looks dead in each module.

The first two read only the changed files and the files that hold the new names. A change that adds no definition and
removes no use costs nothing. They stop after 4 seconds and skip changed files over 500 KB. Then they let the work through
and say so: `dead code not checked: ran out of time`. That is no clean answer; run `dev dead`, which has no limit.

### In your pipeline

A developer who works without an agent meets none of these gates. Run `dev dead` in CI, where a sure finding fails the job.
devkit needs Python 3.9 and git, and runs from a clone. On GitHub Actions:

```yaml
- uses: actions/checkout@<commit SHA>
  with:
    fetch-depth: 0 # the base of the change
- name: Dead code
  run: |
    git clone --quiet --depth 1 --branch v<devkit version> https://github.com/fireflysoftwaresolutions/devkit "$RUNNER_TEMP/devkit"
    python3 "$RUNNER_TEMP/devkit/bin/dev" dead
```

Pin a devkit version, so that a new one never changes the answer by itself. On another host, clone with the whole history
and run the same two commands. `dev ci --run` then runs the step on your Mac too.

## What it cannot see

- Uses outside the repository: another service, a plugin, a scheduled job, a person at a console, and files that git
  ignores.
- Two unused functions that call each other, and one whose name is also a common word somewhere else.
- Python, JavaScript, TypeScript, Java, Kotlin, PHP, Go, and C# are read. In other languages, and in Vue and Svelte
  files, devkit only sees the names they use.
- A file that says `DO NOT EDIT`, `@generated`, or "auto-generated by" in its first 1,200 characters, or marks a class as
  generated, is left alone.
- Public code of files that tools read by name, such as `tasks.py`, `settings.py`, and `conftest.py`.
- One `globals()`, `exec`, or `eval` in a Python file makes all of its findings likely.
- Names with letters outside ASCII.
- Unused parameters, local variables, and fields, unused CSS, and public methods outside Python.
- C# `using` lines. Go's compiler already refuses unused imports.
- A copied block whose names were changed.

## See also

- [Commands › Quality](commands.md#quality): every option.
- [Testing](testing.md): tests that can fail, and unfinished work.
