### Added

- Every request has a size: fix, feature, or product (`dev progress start --size`, `dev flow size`). A risk, such as money
  or personal data, raises it one step. A fix gets no plan and no document.
- In a product run, no step that builds product code starts before the architecture gate, whoever starts it. The gate opens
  when every stage before it is done and a member who wrote none of the design approved it, with nothing open in the
  documents. `--why` starts one step earlier and is recorded.
- The Progress line of a product run says its stage and whether there is code yet; `dev flow` says what is missing.
- Templates for the architecture, the decisions, the differences between documents, the alignment, and the gate review
  (`dev plan new --kind …`), and `dev flow check`, which names what each one lacks. Microservices need two measured reasons.
- `dev test red` records that new tests failed before the code, for the right reason, and `dev test mutants` plants faults in
  the code where a mistake costs most. Each surviving fault needs a case or a reason.
- Topics you close stay closed in every session of the project (`dev flow topic`), `dev flow promise` tells you once when
  something is ready, and `dev flow change` sends one correction to every member at work.
- `dev flow map` reads the architecture of a project that already exists from its code, and asks only what the code cannot
  say. Every brief names the map, and a product run in such a project needs it before the gate.
- A guide to choose an architecture style, from a script to microservices (`docs/architecture-styles.md`).

### Changed

- Auto mode judges first. In a feature or product run, each decision has a class: technical ones are taken, those you will
  notice are taken and told, and taste, money, publishing, accounts, deletion, and legal risk wait for you.
- Every member who writes code starts from a failing test, and the QA engineer is consulted before the code.
- The tech lead writes to you when there is news. The reminder after a silence no longer asks for "still working" messages.
- A feature or product run that grows by half gets a new estimate by itself, and the next update says so.

### Fixed

- A short answer, or the name of an option the agent offered, no longer changes the language of the replies.
- `dev sync` names a folder with a `.git` of its own that the handoff repository cannot back up, instead of saving an empty
  link and reporting success. A second sync says who holds the first one and that it did nothing.
- The hourly sync and the nightly cleanup measure only sizes older than a day, so they end within their time limit.
- Listing tags (`git tag -l`) no longer asks for the release skills.
- `dev test prove` no longer crashes in a repository that holds another repository.
- `dev sec scan` says that a scanner did not finish, and stops it, instead of calling its cut output invalid.
- A crew member owes `dev ci --run` only in a repository that has a pipeline.
- `dev install` on a Mac whose handoff folder already holds files joins the team's repository without deleting anything of
  it. It committed the folder as it was, which removed for everybody each file this Mac lacked.
- `dev install` refuses a public handoff repository, and changes nothing when the repository cannot be read.
