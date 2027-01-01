# Checks

Scope: `check/`, `holdout/`, the check targets of the `Makefile`

The checks are Python programs that start the built program from outside and compare what it prints or draws with something else. They use only Python's standard library. Some attach small disk images with `hdiutil`, and some are timed, so they are slower and less steady on a busy machine.

## A check drives the real program from outside

No check imports or links anything of `src/`. Each starts `target/release/phootprint`, as a process or in a pseudo terminal (`check/screen.py`), and reads its output, its exit code and its colours.

Why: what a person or a script sees is what must be right.

## Every check names where its expected answer comes from

The `@check` line in `check/checks.py` and `check/screen.py` gives each check a source: `program` (another program run at the same moment), `system` (`lstat`, free space, the terminal), `specification` (a published format or the look in `adrs/program.md`), or `ours` (only our own rule). `make test` prints the count of each.

Why: a check whose answer we made up ourselves proves less, and the count keeps that visible.

## The references are du, GNU du and dust, run live

Space is compared with `/usr/bin/du`, length with `gdu`, and both with `dust` where it can read the tree. No output of another program is stored in the repository.

Why: a stored answer goes stale with the system. A live one cannot.

## "Frees at least" is checked with real deletes

A check makes a small APFS disk image, scans it, deletes files, and compares the free space before and after with what the program promised, with 1 MB of tolerance for the disk's own bookkeeping.

Why: a number that is wrong in the same way for every file passes every comparison of trees. Only a real delete shows it.

## Random trees find what written cases miss

`check/tree.py` builds a tree from a seed: nested folders, hard links, clones, holes, closed folders. `make test` runs the checks marked for every tree on 200 of them, and `make soak` on 10,000. A failure prints the seed to run it again alone.

Why: the cases that break a disk tool are combinations nobody writes down.

## The holdouts are written without sight of the program

`holdout/run.py` holds a second set of checks, written from the design by somebody who did not build the feature and did not read `src/` or `check/`. Who builds a feature does not read or edit `holdout/`.

Why: the builder's own checks share the builder's blind spots, such as an option that is only ever typed one way.

## Speed has a mark: at most 1.10 times dust

`check/speed.py` builds one tree of 200,000 entries in `tmp/speed-tree`, keeps it, and runs the program and `dust` 20 times in turn. It fails when the ratio of the medians is above `MARK`.

Why: "fast" needs a number, and turn by turn both programs get the same machine.

## A check is never weakened to make it pass

A check that fails is fixed in the program, or its failure is written down. A timed check that fails on a busy machine is run again alone, and a timeout is reported as unknown, never as a pass.

`make test-all` runs both sets, a soak and the speed side by side, and then alone what is marked `timed`, the holdouts 3 and 10, and the speed. It counts the checks against the files.

Why: the checks are the only proof the numbers have.

## Dependencies and calls are checked by lint

`make lint` runs `cargo fmt --check`, clippy with warnings as errors, and `check/forbidden.sh`, which reads `Cargo.lock` and `src/` for what `FORBIDDEN.md` rules out.

Why: "it only reads" is a promise that a later change could break without a single check of the numbers failing.
