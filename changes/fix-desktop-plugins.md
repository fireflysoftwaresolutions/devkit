### Added

- `dev ext ls` lists the plugins Claude Code loads from your claude.ai account, with the layer `account`. They ran in
  every session with their hooks and servers, and devkit did not show them.
- `dev doctor` warns when one Claude Code plugin repeats another's skills, such as a synced copy of a plugin you also
  installed, and prints the command that turns the copy off.

### Changed

- devkit's skill descriptions are half as long. Claude Code drops descriptions when its skill list is full, so many of
  devkit's skills, `crew` and `handoff` among them, could show to Claude as a name only.
- Claude no longer runs devkit's slash commands by itself, and they take no room in its skill list. You type them as
  before.

### Fixed

- An update no longer asks you to install the Claude Desktop extension again when only its version number changed.
- The extension's instructions no longer tell a session in Claude Desktop's Code tab that it is a chat.
