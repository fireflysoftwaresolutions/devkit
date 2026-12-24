### Added

- `dev progress show` lists the plan's steps by state or name, with what each waits for, and `--json` for a script.

### Fixed

- The tech lead's notice and a step's history say why a crew member's report did not pass the crew gates: the missing
  proof, a Check that is not ✓, or gates that did not judge it.
- A reviewer's request for changes counts under a report whose Check is ✗ or ⚠, and takes back the approval it gave
  earlier. A ✓ it gives one step there counts when every proof holds.
- A review whose own last record is not ✓, or a step the reviewer sent back by name, is no longer approved by the ✓ of
  the report.
- On a branch too wide for plain `dev test`, `dev test run <test files>` meets the crew gate when it covers the test
  files the member changed, and the gate says so. A partial `dev test` does not meet it alone.
- A `Waived proof: dev ci --run — <why>` line reaches the gate when it is bold or numbered, and when the tech lead
  sends it to the member in a message.
- A step given to a crew member who works in two or more lanes joins none of them by itself: it waits for a launch
  that names it, or for the lane whose member closes it by name.
- A launch whose description names two steps equally, or none while several wait, takes no step, and the tech lead gets
  the line that says which it does. Before, it took the oldest one.
- `dev crew brief --step` holds its step for the launch it starts, and a launch takes the step it names from a lane that
  the step had only joined from the queue.
- A member's `dev progress step` without `--step` no longer closes a step that joined its lane after its earlier work.
- After a compaction gives the conversation a new session id, or it goes back to its first one, a new
  `dev watch --wait` waits instead of ending at once with exit 3.
- `dev progress assign --scope "+a,-b"` adds and removes globs of the scope a step has. The overlap notice between two
  steps of one member no longer names finished or waiting steps.
- A step a member closed stays closed when it goes on to a step without a scope on the same files.
- `dev progress step` and `note` print only the running steps and lanes of a plan with more than 40 steps, and the
  Agents line marks a lane that ended.
- The tech lead hears when a member's command has not started (it may wait for a permission) or has no process left.
- The tech lead is told before a launch for a step another lane already runs, and when a review still waits for work
  the same member approved in a later one.
- `dev progress begin` starts a working member's step in that member's lane, so the member can close it.
- A member can read a long crew message from a command that carries only its call token, such as a loop or a pipe.
- A message a member's lane ended without reading reaches the lane that takes its step next, and its sender is told.
- `dev crew ask --decision` takes `--why`, shown beside the question, and the help of `ask` and `answer` gives the
  limits.
- The tech lead hears at most every 15 minutes that a reading member's lane may have changed files.
- The tech lead's `dev watch --wait` in the background knows its caller while many crew lanes keep the session's record
  busy.
