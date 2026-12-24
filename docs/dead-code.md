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
| `unreachable` | It comes after a `return`, a `raise`, a `throw`, or a `break`, or its condition is always false | sure |
| `test-only` | Only tests use it | likely |
| `unused-file` | No file imports it or names it (Python, JavaScript, TypeScript) | likely |
| `duplicate` | With `--duplicates`: at least 100 tokens and 8 lines that stand elsewhere too, the same but for white space and comments; test files are left out | sure |

Each finding has an id, its file and line, the reason, and, when it is sure, what to check before you delete it. The id
comes from the file, the name, and the kind, so an edit elsewhere keeps it, and two runs on one tree give the same list.

## Why a finding is only likely

A wrong "nobody uses this" makes people delete live code, so devkit prefers to miss dead code. A name counts as used
wherever it is written outside its own definition: in code, a string, a template, or a configuration file. A function
that a decorator or an annotation registers, a framework's hook, a route, and a migration count as used too.

A finding is likely, and fails nothing, when something could still reach it:

- a comment or a document names it;
- the project is a library, so another project may use a public name;
- a public method may be called on an object handed to other code, or by a base class;
- names like it are put together at run time, such as `f"visit_{kind}"`, or the module looks its own names up;
- a configuration file names its file, or another file hands on all of its exports;
- it stands in a test or an example folder.

**Your own tools go first.** When the project configures ruff, vulture, knip, ts-prune, ESLint's `no-unused` rules,
golangci-lint, PHPStan, or PMD, `dev dead` names it. It asks an installed ruff for the unused imports and takes that
answer. For the others, what the tool covers is likely at most, and the finding gives the tool's command. devkit
installs and downloads nothing.

## Keep something, with a reason

`dev dead --accept "<id>: <why>"` writes the reason to `.devkit/dead-code.json` in your repository. Commit it: the
decision belongs to the code, so your team, CI, and the next clone read the same one. The file has one line per finding,
so two branches rarely conflict.

The entry holds a digest of the code it was given for. When that code changes, is used again, or goes away, `dev dead`
says so and the entry no longer counts. `dev dead --prune` takes such entries out of the file, as the next `--accept`
does.

### Start in an old project

`dev dead --baseline --why "it was there before we checked"` accepts everything the project holds today, so only new dead
code fails. It leaves out what your current change adds. Then remove the old findings when you work near them.

## Where it acts

- **The end of a turn.** The Stop hook sends the turn back once when the session's change adds sure dead code to a file the
  turn edited.
- **A crew member's report.** The [crew gates](crew.md#every-report-is-checked) do the same for the lines the member wrote.
- **Review.** The Code reviewer (Seraph) runs `dev dead` in every review.
- **The map of an existing project.** `dev flow map` counts what looks dead in each module.

The two gates read only the changed files and the files that hold the new names. They stop after 4 seconds and let the
work through. A change that adds no definition and removes no use costs nothing.

## What it cannot see

- Uses outside the repository: another service, a plugin, a scheduled job, a person at a console.
- Two unused functions that call each other, and one whose name is also a common word somewhere else.
- Python, JavaScript, TypeScript, Java, Kotlin, PHP, Go, and C# are read. In other languages, and in Vue and Svelte
  files, devkit only sees the names they use.
- Unused parameters, local variables, and fields, unused CSS, and public methods outside Python.
- C# `using` lines. Go's compiler already refuses unused imports.
- A copied block whose names were changed.

## See also

- [Commands › Quality](commands.md#quality): every option.
- [Testing](testing.md): tests that can fail, and unfinished work.
