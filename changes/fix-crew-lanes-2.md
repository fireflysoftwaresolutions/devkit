### Added

- A step's `--scope` takes exclusions: `identity/**,!identity/tokens.py` leaves that file to another member. `assign`,
  `delegate`, the edit advice, `dev crew owner`, `dev commit`, and `dev test` in a lane honor them.
- A proof that ran inside a pipe, a redirect, a compound command, or a time limit wrapper counts for the crew gates:
  the `dev` command records its own exit code and result. A run that was killed leaves no record and still does not
  count. The audit trail names each proof met this way, and the reviewer is told to run it again.

### Changed

- A decision for the developer takes a question of up to 600 characters and options of up to 300 each. The question
  dialog and the lists show the start of a long option, and the whole text stands beside it and in `dev crew read D3`.
- A file that changes during a reviewer's command is credited to the call that names it. A file no call names is the
  reviewer's, and ends its report unverified, only when its command can write and no other agent was at work; the
  notice says how to clear a file the developer edited by hand. Otherwise its writer is unknown: the tech lead hears of
  it once, and the reviewer is not blamed.

### Fixed

- A reviewer resumed with SendMessage takes its review again even when a later step assigned to it can't start yet. When
  another lane runs that review meanwhile, the refusal names the command that records the verdict.
- With many crew lanes, devkit's commands and hooks wait less for each other: a hook that changes nothing takes no lock
  and writes nothing, and a run's messages are written only when they change.
