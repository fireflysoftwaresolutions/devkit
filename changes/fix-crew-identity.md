### Fixed

- In Claude Desktop's Code tab, `dev progress start`, `dev progress step`, `dev crew ask --decision` and every other
  command that changes the run work again, for the tech lead and for crew members. devkit did not recognize Claude
  Code there, because the app runs it from a folder whose path has a space in it (`Application Support`), so each
  such command was refused with "devkit could not tell which agent process runs this call". devkit now reads a
  program path with spaces whole, when it names an executable file on disk.
