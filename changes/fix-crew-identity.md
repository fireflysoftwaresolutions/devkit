### Fixed

- In Claude Desktop's Code tab, `dev progress start`, `dev progress step`, `dev crew ask --decision` and every other
  command that changes the run work again, for the tech lead and for crew members. devkit did not recognize Claude
  Code there, because the app runs it from a folder whose path has a space in it (`Application Support`), so each
  such command was refused with "devkit could not tell which agent process runs this call." devkit now reads a
  program path with spaces whole, when it names an executable file on disk.
- The cleanup of calls that ended without their session reaches every session folder alike when the call ledger's
  folder holds many thousands of names: the folders listed first no longer wait thousands of cleanups for their turn.
- A background command's record of its call is written whole before anyone can read it, so a `dev watch --wait` or
  another read that a background command starts no longer loses its caller when another command reads the records at
  that moment.
