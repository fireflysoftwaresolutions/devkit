# Working on devkit

These rules are for an agent that changes devkit itself. `agents/AGENTS.md` is something else: the global
instructions devkit installs for every project, not rules for this repository. The full guide is
[Developing devkit](docs/development.md); [CONTRIBUTING.md](CONTRIBUTING.md) has the pull request rules.

## Build and test

devkit is standard-library Python and runs from this folder; nothing to build or install.

```bash
python3 -m unittest discover -s tests -t .              # the whole suite, once, before the push
/usr/bin/python3 -m unittest discover -s tests -t .     # the same on Python 3.9, the macOS system Python
bin/dev test                                            # failed tests first, then what your change can break
python3 -m unittest tests.test_consistency              # the parts of devkit that describe each other agree
python3 -m compileall -q lib bin
bin/dev test audit tests/ && bin/dev stubs && bin/dev docs check
bin/dev ci --run                                        # everything CI runs, before the one push
```

Keep `-t .`: it runs `tests/` as a package, so the run gets a temporary home and never touches your own devkit
state, settings, or handoff repository.

## Rules

- Standard library only, compatible with Python 3.9. Hooks fail open (`hooks.config_change` is the exception) and refuse no tool call; a `dev` command that
  refuses names the right way to do the thing.
- Every test can fail for a real bug: `bin/dev test prove` checks that new tests fail without your change.
- Update the docs in the same branch: every command and option goes in [Commands](docs/commands.md).
- Write what users notice in a change fragment, `changes/<branch with / as ->.md` (see
  [changes/README.md](changes/README.md)). Never edit `CHANGELOG.md` on a branch: `dev ci --run` fails it.
- Commit with `bin/dev commit` (Conventional Commits, a why, and a `Verified:` line). No AI attribution and no plan
  labels in code, comments, docs, commits, or pull requests.

## Generated files: never edit them by hand

| Files | Source | Regenerate with |
| --- | --- | --- |
| `plugin/agents/*.md` | `config/crew.json` | `bin/dev crew sync` |
| `shell/completions/_dev`, `shell/completions/dev.bash` | the parser in `lib/devkit/cli.py` | `bin/dev completion zsh > shell/completions/_dev`, `bin/dev completion bash > shell/completions/dev.bash` |
| `docs/images/diagrams/*.svg` | `docs/diagrams/*.json` | `bin/dev diagram render docs/diagrams/<name>.json` |
| `CHANGELOG.md` | `changes/*.md` | `dev release`, on the release branch |

## Do not

- Run `./install.sh` or `bin/dev install` to try a change: they rewrite your agents' global settings and pin the
  checkout. Follow [Trying a change in your own sessions](docs/development.md#trying-a-change-in-your-own-sessions)
  when you mean to.
- Add a dependency, or a tool the tests need, without the maintainers' agreement.
- Push to `main`, or merge with `gh pr merge`: use `bin/dev push` and `bin/dev pr merge`.
