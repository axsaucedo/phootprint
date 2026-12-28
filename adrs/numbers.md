# Numbers

Scope: `src/scan.rs`, and the printing of sizes in `src/main.rs` and `src/screen.rs`

Every row has two numbers: how much the entry takes, by space on disk or by length, and how much a delete of it frees at least. The first must equal what `du` prints, row by row. The second is ours, and its one promise is that it is never too high.

## Space is what /usr/bin/du says

Space is the sum of `st_blocks * 512` over every entry reached, folders included, each inode once per device. The reference is `/usr/bin/du`, for every folder and for the total.

Why: people check a disk tool against `du`, and a number that differs by one block is a bug report.

## Length is what GNU du says

Length is the sum of `st_size` over files and symbolic links, each inode once per device, folders as 0. The reference is `gdu --apparent-size -B1`.

Why: BSD `du -A` and `dust -s` mean something else by length, and GNU's meaning is the one that adds up.

## A file with several names is charged once, to its first path

A hard link is charged to the first path in listing order, depth first, as `du` does. The other names show 0. This is done in one pass after the scan, in `src/scan.rs`.

Why: only so do the rows of a folder add up to its total, and only so can each row be compared with `du`.

## "Frees at least" may be too low and never too high

It is the part of an entry's space that a delete gives back for certain. A file counts only when all its links are inside what is deleted. Then it counts with:

1. its space, when the system says it cannot share blocks;
2. 0, when its clone count is above 1;
3. its private size as the kernel reports it, otherwise.

A disk that does not know clones uses rule 1. Clones that are all inside one folder show 0, and so does the folder. The screen and the usage text always say "at least".

Why: macOS does not say which files share which blocks. A rule that guesses promises 50 MB in cases where a delete frees 10, and a number that promises too much is worse than one that promises too little.

## Snapshots are not known

A block that a snapshot holds is counted as freed. Nothing in the program asks about snapshots.

Why: there is no cheap way to ask per file. It is the one known case where the promise can fail, and the README says so.

## Each row is rounded up on its own

Totals are kept in bytes. Each printed row is rounded up, as `du -k` does, and both columns round the same way, so that equal numbers of bytes print alike. "Never too high" is a promise about the bytes, not about the last printed digit.

Why: a plain file must show the same number twice.

## What cannot be read is named, and the rest is counted

Each folder that cannot be read gives one line on stderr, `phootprint: PATH: Permission denied` with the system's own words, and the exit code is then 1, as with `du`. A folder that can be listed but not searched is named once itself. An unreadable folder still has a row. On the screen the count stands in the second line, and the lines come after `q`.

Why: a total that is silently too small is the worst answer a disk tool can give.

## With -x another disk is left out completely

A folder on another device has no row and adds nothing, as in GNU `du`. BSD `du` adds the blocks of the mount point itself.

Why: GNU's rule is the one that can be said in a sentence.

## One folder, and a link given as the argument is not followed

The program takes one folder. A symbolic link as the argument is measured as a link, as with `du`.

Why: the reference programs disagree about repeated folders, and nothing needs several.
