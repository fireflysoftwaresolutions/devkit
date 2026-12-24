### Added

- `dev visual check <file>` checks an SVG or a local HTML page or slide deck at the size it is used at, before you
  hand it over. It fails on text that is cut off or runs out of its box, boxes of a row or column that almost line up
  or almost match in size, lines that stop short of the box they point at, parts that are missing, and slides that
  never showed. `--next` walks a deck slide by slide, and the result says how many states were seen. It refuses an SVG
  a browser would not draw, asks other hosts for nothing without `--remote`, says that contrast is not checked, and
  keeps no record.
- `dev visual capture VC-… --remove` takes a stray capture out of its audit, and `--move --audit VA-…` puts it,
  with its findings, into the right one. The audits' histories say who did it and why. A capture that somebody
  reviewed is not removed.
- `dev visual verify VF-… --accept --on VC-…` lets a reviewer accept a fix on another capture when the fix removed or
  moved what the finding's own recipe acts on. A capture of another route needs that route named with `--route`.
- `dev diagram check` reports an edge that runs along its target's box, so its arrowhead has no line into it.

### Changed

- Captures under 768 px wide emulate a touch screen, so `(hover: none)` and `(pointer: coarse)` rules apply.
- After a scroll step, a full-page capture shows a sticky or fixed bar in its place at the top instead of over the
  middle of the page, and the checks no longer blame the content under it. A finding whose picture before was taken
  with the bar in the middle shows that change once as a changed region.
- `dev visual finding set VF-… --status open` also sends a fixed or verified finding back. The next fix then needs new
  evidence before a reviewer can accept it.

### Fixed

- A relative `--storage-state` path works in `dev visual journey walk` and `dev visual map crawl`, and a missing
  sign-in file is named instead of advising to install the tools.
- Records name a sign-in file by its path in the project, and `dev visual verify` no longer refuses to compare two
  captures of one recipe because one of them holds the full path.
- `dev visual verify` walks a journey again at the address and with the sign-in file, widths, and emulation of its
  earlier walk, and crawls a map again with the options of its last crawl.
- `dev visual verify` reports an app that is down at once, for all the findings on it, instead of trying a browser for
  each one.
- `tap-target` measures the area that takes the tap, so a link stretched over its card passes.
- `overlap` leaves out text that is scrolled or clipped out of view, and `element-overflow` and `near-miss-alignment`
  no longer read the shapes of an inline SVG as page blocks.
- The line from a start dot in a state diagram begins at the dot, not 2 px away from it.
