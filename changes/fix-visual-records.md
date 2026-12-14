### Added

- `dev visual scrub` takes the hostnames out of the visual records devkit wrote before it named each Mac by its
  machine id, since a hostname often names the person whose Mac it is and the records sync to the handoff
  repository. A record then names the Mac that took it by machine id when the evidence tells which Mac that was
  (this Mac's own hostnames and pictures, or the machine id its agent session names in other records), and names
  no Mac otherwise. It is a dry run until `--apply`, `--all` covers every project, and a second run changes
  nothing.

### Fixed

- A capture driver that fails no longer leaves its design detector running: devkit now finds the detector by the
  run's folder in its environment after the driver has ended, and never stops another process that took the
  ended driver's process id.
- `dev visual verify` gives advice that works when the picture before is on another Mac: a finding found again
  only by its old position asks the reviewer to look at the new capture before accepting it, and a comparison
  that cannot read the picture before points to `dev visual verify`, which needs none, instead of a new capture
  of the page as it is now.
