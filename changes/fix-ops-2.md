### Added

- `dev docker volumes` lists the anonymous volumes no container uses, which crashed test runs leave behind, and
  `dev docker volumes --delete` deletes them. Only you can run it, in your own terminal: it shows the list and waits
  until you type the confirmation. A named volume is never touched, a Docker on another machine is refused, and an
  agent is told to give you the command.
- `dev team` and `dev doctor` say when another Mac on the same handoff repository runs an older devkit. Nothing is
  refused.

### Changed

- `dev sync` asks GitHub its two questions about each repository at the same time, at most eight at once.

### Fixed

- A scheduled job no longer stays unloaded after an update when launchd was still removing the old one: devkit waits
  for it, tries five times, and says so with the reason when the job is still not loaded.
- `dev install` keeps the three newest Claude Desktop bundles it packed and removes older ones, which piled up.
- The Claude Desktop extension's help no longer says that devkit's repository is private. Claude Desktop asks you to
  install the extension once for this; later updates ask only when the extension itself changed.
