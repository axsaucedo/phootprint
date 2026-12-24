# Research proposal

Run: 2026-12-24-disk-usage. Status: proposed.

**Question.** What is the right answer for every number version 1 shows, where are the reference programs wrong, and what is the simplest program that gives those answers as fast as `dust`?

**What exists.** The research page lists `dust`, `dua`, `gdu` and `ncdu`. Installed here: BSD `/usr/bin/du`, GNU `du` 9.11 as `gdu`, `dust` 1.2.4, Rust 1.95, macOS 27.3 on APFS. The scripts the page mentions are not in this repository, so its measurements are repeated, not trusted.

## Spikes

Each one tests one thing with the smallest code that can. The code is thrown away. The finding stays in `research/spikes/<name>.md`: what was run, what came out, what it means for the design.

1. **reference** (the first gate). Are the three programs right about space and length, and where are they wrong? The truth is `lstat` summed by hand and the arithmetic of a tree we wrote ourselves. Cases: hard links inside the tree and to outside it, holes, clones, symbolic links, compressed files, extended attributes, empty files and folders, odd names, unreadable folders, another disk mounted inside, rounding to a kilobyte, the same folder given twice. For length: trace why no two programs agree, and write one definition that can be checked against a real program.
2. **frees**. What does a delete really free? The truth is the free space of a test disk image before and after a real delete. Compare it with what macOS reports per file (private size, clone id, clone count, sharing flags) for: one of two full clones, both, a clone changed in part, three clones, hard links inside and outside the folder, and a snapshot present. Find the simplest rule for a folder that is right, and name the cases where it can only give a lower bound.
3. **speed**. Is `lstat` per file on several threads enough to match `dust` on a tree of at least 200,000 entries, or is `getattrlistbulk` needed? Take turns with `dust` and `du`, cached, at least ten rounds, medians. Include the cost of asking for what the frees rule needs.

Read, not run: the published ncdu JSON format, for intent 9.

## Rules for the spikes

Trees are generated under `./tmp`. Disk images are made with `hdiutil`, without sudo, attached at a mount point inside `./tmp`, and detached and removed by the exact path the spike made. Nothing outside the worktree is written or deleted.

## Done when

The definitions of space, length and frees each fit in a sentence, each has a source that is not us, and the known errors of the references are listed. If two rounds do not settle one of them, take the smaller honest version and say so.
