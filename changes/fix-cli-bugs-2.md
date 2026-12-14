### Fixed

- A branch counts as one the delivery policy names only when its branch model or release flow names it as a step
  of its own (`feat/* → staging → main`) or in backticks, and such a branch exists here or on origin. A merged
  branch named after a word of the flow's prose, such as `dev` or `release`, is no longer kept, and the reason for a
  kept branch names the policy field.
- `dev pr merge --keep-branch` no longer waits on origin for an answer it does not use. After an auto-merge GitHub
  completes at once, the merge gives GitHub a moment to delete the branch and says the branch is not deleted yet
  when it is still there, instead of blaming a branch protection rule.
