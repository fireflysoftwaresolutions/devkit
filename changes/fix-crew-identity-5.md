### Security

- A session started from another session's shell reads as nested, and so never settles the developer's
  escalations, whatever time zone it runs in: devkit compares the kernel's record of when a session's process
  started, not a start time that `ps` prints in the caller's time zone. The same holds for the check that a Claude
  Code hook runs below its session's process.
- A devkit hook that a crew member's tool call runs with a `TMPDIR` of its own, or with `HOME` spelled another way,
  still acts as no session: the call pins live in the temporary folder the system gives your account, which no
  environment variable moves.
- That holds for `DIRHELPER_USER_DIR_SUFFIX` too, which macOS would add to that folder's name: devkit asks for the
  folder without it, and takes only an answer of the form `/private/var/folders/…/…/T`; with any other, the pins stay
  in devkit's own state folder.
- A shell call that goes out without its call token (its session record was busy) still pins its shell, so a hook it
  runs acts as no session too.
- Only a real executable named after an agent proves one: a process started from a link named `claude` or `codex`
  is no agent. An agent whose program file an update deleted while it runs reads as one devkit cannot confirm, so
  its hooks act as no session until it restarts.
- A devkit hook with no agent among its parent processes acts as no session, on Claude Code and on Codex: a process
  that a crew member's call left running (backgrounded, or forked twice) can no longer register a session or settle
  the developer's escalations from outside every tool call.
- From a command, devkit takes off only the stamp its own hook wrote for that call, compared word for word: shell
  code shaped like the stamp (a function named `dev` hidden in it) now stays in the command devkit keeps and in the
  crew gates' receipts, so a receipt never shows a `dev sec scan` or a `dev progress step` that did not run.
- A hook whose origin devkit cannot check (the system's process records fail) acts as no session and is audited as
  `caller.hook-refused`, instead of acting in the session its payload names.
- devkit checks where every hook runs, also when its input names no session: no input, an empty object, JSON that is
  no object, or text that is no JSON. Such a hook run from a crew member's tool call could otherwise act as the
  session it inherited, and a `dev hook session-start` there took over the main session's process and its run. A
  refused hook now also drops the session it inherited. A hook whose input is no JSON object no longer logs a hook
  error.
- A pin that is no regular file (a FIFO, a folder or a link left at a pin's name in the call-pin folder) no longer
  makes every hook wait until its time limit. devkit reads pins without waiting and without following links, treats
  such a pin like one that holds no text (a hook reads as inside a tool call while it is new), and removes it once it
  is ten minutes old, or dated more than ten minutes ahead.
