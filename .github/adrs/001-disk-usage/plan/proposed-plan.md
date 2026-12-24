# Plan

Status: approved after review, see `DECISIONS.md`. One branch per phase, merged into main by the orchestrator after it runs the checks itself.

Checks are Python 3 with the standard library, in `check/`. They run the built program from outside and compare it with live programs. Each check names its intent and its source: `program`, `system`, `specification` or `ours`. `make test` prints the count of each. A phase commits its checks first, failing, then the product.

| Phase | What works at the end | Intents | How it is verified |
|---|---|---|---|
| 1. Numbers | the list, with `-k`, `-l`, `-x`, `-n`, and errors | 1, 2, 4, 5, 6, 7 | every folder and file row equals `du -ak`, and the only extra rows are later hard links and unreadable folders, both 0; totals also equal `gdu` and `dust`; length rows equal `gdu -a --apparent-size -B1`, rounded up to a kilobyte; sizes without `-k` equal `gdu -h`; on generated trees with a printed seed; another disk is a small image; errors and exit code as `du` |
| 2. Frees and JSON | the frees column and `--json` | 8, 9 | real deletes on a test image, files of 50 MB. Must equal the freed space within 1 MB: a plain file, hard links all inside, the original of a changed clone alone, a compressed file, a file with a resource fork. Must be 0: one of two full clones, a hard link with another link outside. Must not be above the freed space by more than 1 MB: both full clones, two full clones with a changed third outside; the JSON follows the published format and adds up to `du` |
| 3. Screen | walking in and out, switching | 3, 4 | the program runs in a pseudo terminal, keys are sent, and the numbers in view equal the rows of one `du -ak` run on the starting folder, not on the folder in view |
| 4. Speed and soak | speed mark met, 10,000 trees | 10, all | `make speed` runs `disk-usage -k` and `dust -b -c -P -o kib` turn by turn, output to a file, 20 rounds, on a generated tree of 200,000 entries of which about 5% are clones, median at most 1.10. The tree of former clones is a known limit: it goes in `REPORT.md`, and nothing is built for it; `make soak` 10,000 random trees without a difference |

**Holdouts.** While phase 1 is built, another worker writes `holdout/` from the intents and the two ADRs. The orchestrator runs it at each gate and tells the builder what behaviour is wrong, not what the check does.

**Targets.** `setup`, `build`, `run`, `test`, `speed`, `soak`, `holdout`, `lint`, `count`.

**Size.** `src/` has `main.rs`, `scan.rs`, `screen.rs`. If the product passes 1,500 lines, something is wrong.

**Fail fast.** A phase stops at 45 minutes, or when a step fails three times, and reports. Steer, do not advance, when: a `du` row differs and the cause is not ours, the bulk call lists in another order than `du` walks, or a delete frees less than promised.
