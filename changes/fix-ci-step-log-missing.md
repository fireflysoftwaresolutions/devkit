### Fixed

- `dev ci --run` no longer stops with an unhandled `FileNotFoundError` when a step removes its
  log file, the logs folder, or the folder for `$GITHUB_OUTPUT`. The folders are made again
  before the next step, and a log that is gone reads as empty text.
