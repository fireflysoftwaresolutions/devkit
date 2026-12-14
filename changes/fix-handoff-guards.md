### Security

- `dev sync` checks a team policy file under any letter case. macOS reads `policy/audit.json` from
  `Policy/audit.json` or `policy/AUDIT.json` too, so a broken file under such a name was committed and pushed, and
  every Mac then loaded it as its team policy and withheld all audit text. A sync now holds it for repair, and a push
  refuses a commit that has it, naming the file, the reason and the repair.
