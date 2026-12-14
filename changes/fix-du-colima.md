### Fixed

- `dev du` measures each Colima profile on its own: its status, its disk on the Mac, and, for a running profile,
  what its virtual machine uses. Only running profiles count as space to return to macOS, so stopped profiles'
  disks are no longer reported as free space that the trim gives back.
- `dev du` lists each stopped profile other than the default one as a `check first` plan item. The item says that
  deleting the profile deletes its containers, images and volumes, and gives the `colima delete -p <profile> --data`
  command to run yourself. `dev free` never deletes a profile.
- The Colima section points only at plan items the plan shows, names the profile Docker's numbers come from, and
  says when devkit measured Colima. `dev du` measures again instead of showing a report that an earlier version
  cached.
