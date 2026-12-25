# disk-usage

A fast disk usage explorer for the terminal on macOS. Its numbers match `du`, and beside them it says what a delete frees at least when files share their blocks.

```
make setup build
target/release/disk-usage ~/Programming              # opens the screen
target/release/disk-usage -n 10 ~/Programming | cat  # lists the ten biggest things
target/release/disk-usage --json . > scan.json       # the export format of ncdu
```

On the screen the arrows, Enter and Backspace walk, `s` switches between space on disk and length, `q` ends. `-l` starts with length, `-x` stays on one disk, `-k` prints whole kilobytes.

It never deletes anything.

**"Frees at least"** can be too low and is meant never to be too high. macOS does not say which files share their blocks, so two full clones in one folder show 0 although deleting both frees them. Blocks held by a snapshot are not known to it.

`make test` compares it with `du`, GNU `du` and `dust` (it needs `gdu` from Homebrew's coreutils and `dust`). `make speed` times it against `dust`, `make soak` runs 10,000 random trees, `make holdout` runs the checks that the builders never read.

`WALKTHROUGH.md` goes through every feature with pictures.

This repository is built by an autonomous run, one of a set exploring software factories. `RUN.md` is the brief, `REPORT.md` is what came of it, and the design record is under `.github/adrs/001-disk-usage/`.
