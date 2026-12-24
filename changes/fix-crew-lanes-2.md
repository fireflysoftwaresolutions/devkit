### Added

- A step's `--scope` takes exclusions: `identity/**,!identity/tokens.py` leaves that file to another member. `assign`,
  `delegate`, the edit advice, `dev crew owner`, `dev commit`, and `dev test` in a lane honor them.
- A proof that ran inside a pipe, a redirect, a compound command, or a time limit wrapper counts for the crew gates:
  the `dev` command records its own exit code and result. A run that was killed leaves no record and still does not
  count.

### Changed

- A file that changes during a reviewer's command is credited to the call that names it. A file no call names has an
  unknown writer: the tech lead hears of it once, and the reviewer is not blamed. A read-only member's script that
  writes a file its command does not name no longer ends its report unverified.

### Fixed

- With many crew lanes, devkit's commands and hooks wait less for each other: a hook that changes nothing takes no lock
  and writes nothing, and a run's messages are written only when they change.
