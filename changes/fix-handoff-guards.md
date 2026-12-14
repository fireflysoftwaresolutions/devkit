### Security

- `dev sync` checks a team policy file under any letter case. macOS reads `policy/audit.json` from
  `Policy/audit.json` or `policy/AUDIT.json` too, so a broken file under such a name was committed and pushed, and
  every Mac then loaded it as its team policy and withheld all audit text. A sync now holds it for repair, and a push
  refuses a commit that has it, naming the file, the reason and the repair.
- `dev handoff-import` commits through the same guards as `dev sync`: a file over the size a handoff file may have
  stays on this Mac, and an import that finds the handoff repository busy leaves its files for `dev sync` instead of
  committing without the lock.
- `dev handoff-import` skips a document whose path in `docs.txt` would leave the initiative's `docs/` folder (a `..`
  part, a leading `/`, a backslash, `?`, `#`, `%` or a control character), and says which line it skipped.
