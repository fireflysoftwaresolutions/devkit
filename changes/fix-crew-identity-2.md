### Fixed

- A background command's record that its writer could not finish (the process ended before the record was in
  place) no longer leaves a temporary file in the call ledger forever: the cleanup of ended calls removes it once it
  is older than a kept record lives.
