### Fixed

- The tech lead's notice and a step's history say why a crew member's report did not pass the crew gates: the missing
  proof, a Check that is not ✓, or gates that did not judge it.
- A reviewer's request for changes counts under a report whose Check is ✗ or ⚠, and takes back the approval it gave
  earlier. A ✓ it gives one step there counts when every proof holds.
- A review whose own last record is not ✓, or a step the reviewer sent back by name, is no longer approved by the ✓ of
  the report.
- On a branch too wide for plain `dev test`, `dev test run <test files>` meets the crew gate, and the gate says so.
- A `Waived proof: dev ci --run — <why>` line reaches the gate when it is bold or numbered, and when the tech lead
  sends it to the member in a message.
