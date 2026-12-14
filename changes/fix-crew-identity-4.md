### Security

- A devkit hook that a crew member's tool call runs (`dev hook prompt`, `dev hook pre-tool`, `dev hook
  session-start` with a payload the member wrote), or that the call's shell replaces itself with, acts as no session:
  it settles none of the developer's escalations, gives no call the tech lead's identity, and takes no session's
  process or run over. A Claude Code hook must also run below its session's agent process. Each such run is recorded
  as `caller.hook-refused` in the audit trail.
- A process that only calls itself `claude` or `codex` (`exec -a claude`) no longer counts as an agent: devkit reads
  the path the process was started from and its executable from the kernel.
- The pin of a background command's call stays while the command runs, so a hook that the command starts after its
  call closed still reads as inside that call.
- A session record that another session id took over gets its process back at the session's next prompt or
  main-session tool call.
