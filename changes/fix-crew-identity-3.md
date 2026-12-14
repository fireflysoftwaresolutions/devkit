### Security

- devkit reads which program a process runs from the kernel (its whole argument list, the path it was started from
  and its executable) and never by trying words of its command line on disk. An empty file planted where the first
  word of Claude Desktop's program path would be (`~/Library/Application`) no longer hides the Code tab's Claude
  Code, so a `claude -p` that a crew member starts there reads as nested and its prompts never count as the
  developer's.
- A Claude Desktop session that an earlier devkit recorded under Claude.app's process claims its own Claude Code
  process again at its next prompt or shell call, so a `claude -p` that a crew member's shell replaces itself with
  reads as nested too.
- A session counts as another's parent only while its record's process is still the one that started at the recorded
  time, not another process that took its pid.

### Fixed

- Claude Desktop's helper processes (`Claude Helper.app`) no longer read as agents, and an agent whose program file
  an update deleted while it runs still reads as one.
