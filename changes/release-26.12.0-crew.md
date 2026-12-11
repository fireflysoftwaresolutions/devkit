### Fixed

- `dev bug report --title "…"` no longer also sends an automatic report without your description. Since 26.11.19
  each titled report queued that copy too, and every copy landed on one registry bug, "A dev command does not work
  as expected", that nobody could act on. Your titled report is the one that goes, as the bug registry guide
  says; a copy an earlier devkit queued is retired at the next send instead of posted.
