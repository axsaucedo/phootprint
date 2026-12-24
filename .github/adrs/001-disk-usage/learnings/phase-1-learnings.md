# Phase 1 learnings

- 2026-12-24. On FAT the bulk call claims to return the allocated size and says 0 for every file. ExFAT, HFS+ and APFS are right. The scan asks `fstatat` for each file with a length and 0 blocks, which on APFS also means one more call for each symbolic link.
- 2026-12-24. The bulk call fails as a whole with `EACCES` on a folder of mode 444, not entry by entry. So one line on stderr is what comes naturally.
- 2026-12-24. An empty folder of mode 444 is no error for `du` or `gdu`, since nothing in it is refused. The bulk call refuses it all the same, so the program looks whether the folder is empty before it complains.
- 2026-12-24. BSD `du` stops with "File name too long" where a path passes 1,024 bytes. GNU `du` goes on and is the reference there. The program opens such folders in steps.
- 2026-12-24. `dust` prints no total at all when a folder lies inside a folder of mode 444. The spike only had files in one, so its "equal, exit 0" holds for files only. The check uses `gdu` in that case.
- 2026-12-24. BSD `du` prints `?` for letters outside ASCII in the C locale. The checks run every program in a UTF-8 locale.
- 2026-12-24. Adding up rounded rows is invisible on APFS. Only the FAT disk catches it, so that check must stay.
- 2026-12-24. A special case for refused entries looked needed and never ran. Breaking it on purpose and seeing no check fail is what showed it.
- 2026-12-24. The first `make lint` let `use libc::{unlink}` through. It was found by trying forbidden lines one at a time.
- 2026-12-24. ADR-001 rounds every printed number up. For "frees at least" that can promise up to one unit too much, against its own "never too high". Phase 2 has to choose.
