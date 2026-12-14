### Security

- `dev visual scrub` names the Mac a record's agent session names before it trusts this Mac's own evidence, so a
  picture this Mac also holds, which may have been synced or copied in, never names this Mac for a capture another
  Mac took.
- A browser run of `dev visual` accepts a folder from its caller only when devkit made it for that run: new, empty,
  owned by you, and below the temporary folder or devkit's own folders. Stopping the run finds its processes by that
  folder, so a shared folder such as your home folder could have named processes the run never started.
