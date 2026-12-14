### Security

- A session started from another session's shell reads as nested, and so never settles the developer's
  escalations, whatever time zone it runs in: devkit compares the kernel's record of when a session's process
  started, not a start time that `ps` prints in the caller's time zone. The same holds for the check that a Claude
  Code hook runs below its session's process.
