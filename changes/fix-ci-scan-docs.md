### Fixed

- `dev ci --run` reads a workflow value written over several lines (`>-`, `|`) as YAML does. A folded variable reached
  the step as the literal text `>-`, and a folded `if:` blocked the evidence.
- `dev ci --run` no longer runs a job that waits for a job GitHub skips, through any number of jobs, and plans nothing
  for a workflow that only a tag or a closed pull request starts.
- `dev ci --run` no longer skips a job quietly because its `if:` holds a word such as `release` or `github.ref`. A
  condition that can be true on a pull request runs, or blocks the evidence when devkit cannot tell.
- `dev ci --run --resume` keeps a passed test suite that no changed file can reach also when its command goes through
  `uv run` options, a package script, or `-m`/`-k`, or when the change is in a folder the suite does not collect. It
  names the changed file that makes a step run again.
- `dev diagram check` fails a straight edge between nodes that are not in line. It passed a line that touched neither
  node. It also refuses a node shape the engine does not draw, and anything the check of the rendered file refuses.
- The check of an SVG file finds the fill under a text inside a shape drawn with arcs or relative commands. It refused
  the text of an emphasized `store` node in the dark theme, which is easy to read.
- `dev docs check` no longer asks for a `<title>` in the icons of an interface: SVGs outside the documentation folders
  that no page shows. Every other rule still applies to them.
- `dev lesson prevent` takes several lesson ids at once; it read them as one title and found no lesson. When a rule
  needs a recorded command or error first, the refusal names the command that records it.
- `dev ci audit` reads the options of `uv tool install`, `uvx`, and `pipx`: it reported a pinned tool after
  `--python 3.12`, and missed one without a version after `--with <package>==…`.
- `dev ci --run` no longer runs `uv tool install` and `pipx install` steps on your Mac.
- `dev sec scan` lists each scanner's findings worst first and says how many it leaves out. It cut the list without a
  word, and an error could be among the hidden ones.
- `dev sec scan docs` scans the folder `docs`. Without `./` it was read as a project's name.
- The registry's title of a `dev bug report --title` report names the `dev` command the text is about, not only "a dev
  command".

### Added

- `dev docker status` warns when Docker's disk has less than 5 GB free or its virtual machine does not answer, and lists
  the anonymous volumes no container uses. `dev ci --run` gives the same warning first in a repository that uses
  Testcontainers.
- `dev bug report --body "…"` adds a description of at most 200 characters, cleaned and reviewed as the title is.
- The hook that warns about known mistakes has three rules of its own, which need no recorded lesson: a wait loop on
  `pgrep -f`, a kill by command-line pattern (`pkill -f`), and a list in an unquoted zsh variable. They never refuse a
  call.
