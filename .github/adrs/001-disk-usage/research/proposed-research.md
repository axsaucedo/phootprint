# Research proposal

Run: 2026-12-24-disk-usage. Status: approved after review, see `DECISIONS.md`.

**Question.** What is the right answer for every number version 1 shows, where are the reference programs wrong, and what is the simplest program that gives those answers as fast as `dust`?

**What exists.** The research page that came before lists `dust`, `dua`, `gdu` and `ncdu`. Installed here: BSD `/usr/bin/du`, GNU `du` 9.11 as `gdu`, `dust` 1.2.4, Rust 1.95, macOS 27.3 on APFS. The page and its scripts are not in this repository, so its measurements are repeated, not trusted.

## Spikes

Each one tests one thing with the smallest code that can. The code is thrown away. The finding stays in `research/spikes/<name>.md`: what was run, what came out, what it means for the design. The first gate is spikes 1 and 2 together: no ADR before both have reported.

1. **reference.** Are the three programs right about space, and where are they wrong? `lstat` summed by hand proves only the walk and the sum, since `du` reads the same field. Cases: hard links inside the tree and to outside it, holes, symbolic links, compressed files, empty files and folders, odd names, unreadable folders, another disk mounted inside, rounding to a kilobyte. For length, confirm one sentence against `gdu --apparent-size -B1`: the sum of `st_size` over files and symbolic links, each inode once, folders as 0. List how the other two differ, without tracing their rounding.
2. **frees.** What does a delete really free? The truth is the free space of a test disk image before and after a real delete. Two rules are compared, fixed in advance. (a) The sum of the private sizes, a hard-linked file counting only when all its links are inside the folder. (b) The same, plus one copy of a group of full clones when all its members are inside, by clone id and reference count. Take (a) if (b) is not clearly right. Files changed in part are a lower bound, so the result is labelled "at least". A control comes first: deleting one plain file of known size must read right within 1 MB, or the readings do not count.
3. **speed.** Is one call per file on several threads, asking also for private size, clone id and reference count, enough? The mark, written before measuring: median wall time at most 1.10 times `dust` on the same tree of at least 200,000 entries, both warm, turn by turn, at least ten rounds. `getattrlistbulk` is tried only if this misses the mark.

Read, not run: the published ncdu JSON format, for intent 9.

## Rules for the spikes

Trees are generated under `./tmp`. Disk images are made with `hdiutil`, without sudo, with `-nobrowse`, mounted inside `./tmp`, and detached and removed by the exact path the spike made. Files on them are at least 50 MB, and the image is detached and attached again before a reading. Every script has one exit trap that restores permissions and detaches. No `-force`, no wildcard, and no tree is removed while an image is mounted in it. Never run `tmutil`: snapshots are out of reach without touching the owner's backups, so "frees" is defined for the case that no snapshot holds the blocks. Nothing outside the worktree is written or deleted.

## Done when

The definitions of space, length and frees each fit in a sentence, each has a source that is not us, the known errors of the references are listed, and `FORBIDDEN.md` names what would do the scan or the accounting for us. If two rounds do not settle one of them, take the smaller honest version and say so.
