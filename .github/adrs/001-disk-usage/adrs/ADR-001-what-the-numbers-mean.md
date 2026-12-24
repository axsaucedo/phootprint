# ADR-001: What the numbers mean

Status: accepted.

**Space** is the sum of `st_blocks * 512` over every entry reached, folders included, each inode once per device. A hard link is charged to the first path in listing order, depth first, as `du` does. The reference is `/usr/bin/du`, for every folder and for the total.

**Length** is the sum of `st_size` over files and symbolic links, each inode once per device with the same charge, folders as 0. The reference is `gdu --apparent-size -B1`. BSD `du -A` and `dust -s` mean something else.

**Frees at least** is the part of a folder's or file's space that a delete gives back for certain, when no snapshot holds it. A file counts only when all its links are inside what is deleted. It counts with:

1. its space, when the system says it cannot share blocks;
2. 0, when its clone count is above 1;
3. its private size as the kernel reports it, otherwise.

Disks that do not know clones use 1. The number can be too low, never too high: clones that are all inside the folder show 0. The screen and the usage text always say "at least". The reference is the free space of a test disk image before and after a real delete, with 1 MB of tolerance for bookkeeping.

**Rounding.** Totals are kept in bytes. Each printed row is rounded up on its own, as `du -k` does. Both columns round the same way, so that equal numbers of bytes print alike. "Never too high" is a promise about the bytes, not about the last printed digit.

**Not read.** What cannot be read is named on stderr, one line each, as `disk-usage: PATH: Permission denied` with the system's own error text. The rest is still counted, and the exit code is 1, as with `du`. A folder that can be listed but not searched (mode 444) is named once itself, where `du` names each entry in it. An unreadable folder has a row, as in GNU `du`. The screen shows the count for the whole scan. The lines themselves go to stderr after `q`, when the terminal is restored, and the exit code is then 1. An unreadable folder given as the argument prints a total of 0, as GNU does.

**One disk.** With `-x` a folder on another device is left out completely, as GNU does. BSD adds the mount point's own blocks.

**The argument.** One folder. A symbolic link given as the argument is not followed, as with `du`.

## Options considered

- Frees: private sizes only (chosen, never promises too much). One copy per full clone group when all are inside (promises too much in two cases). Reading the physical blocks of the whole disk (exact, far beyond version 1).
- Hard links in a folder row: as `du` (chosen, checkable). Shown in every folder (rows do not add up).
