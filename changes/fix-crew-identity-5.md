### Security

- A session started from another session's shell reads as nested, and so never settles the developer's
  escalations, whatever time zone it runs in: devkit compares the kernel's record of when a session's process
  started, not a start time that `ps` prints in the caller's time zone. The same holds for the check that a Claude
  Code hook runs below its session's process.
- A devkit hook that a crew member's tool call runs with a `TMPDIR` of its own, or with `HOME` spelled another way,
  still acts as no session: the call pins live in the temporary folder the system gives your account, which no
  environment variable moves.
- A shell call that goes out without its call token (its session record was busy) still pins its shell, so a hook it
  runs acts as no session too.
- Only a real executable named after an agent proves one: a process started from a link named `claude` or `codex`
  is no agent. An agent whose program file an update deleted while it runs reads as one devkit cannot confirm, so
  its calls are refused until it restarts.
