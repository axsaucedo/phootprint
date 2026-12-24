# Phase 2 learnings

- 2026-12-24. `getattrlistat` refuses `FSOPT_PACK_INVAL_ATTRS` unless `ATTR_CMN_RETURNED_ATTRS` is asked for too. The program then took 0 as the private size, which never promises too much, so nothing looked broken.
- 2026-12-24. Every random tree passed with that error in place. None had a clone that is changed in part, and only the real deletes caught it. The generator now makes such clones.
- 2026-12-24. The flag rule beats the private size. For a compressed file the kernel says private 0 and for a resource fork half, but both share nothing, and a delete frees 78.7 MB and 100 MB as rule 1 says. The spike listed both as cases that read too low.
- 2026-12-24. The lowest folder that holds all links of a file needs no second pass. When the last link is met, that folder is still being added up, so the bytes go straight to it.
- 2026-12-24. A folder has a link count above 1 on every disk. The export leaves `nlink` out for folders, because a reader takes it as a sign of a hard link.
- 2026-12-24. At a load above 100 `hdiutil detach` fails several times in a row. Tries without a pause left one image mounted.
- 2026-12-24. `hdiutil detach` says it is deprecated in favour of `diskutil eject`. It still works on macOS 27.3.
