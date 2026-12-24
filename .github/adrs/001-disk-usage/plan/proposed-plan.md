# Plan

Status: proposed. One branch per phase, merged into main by the orchestrator after it runs the checks itself.

Checks are Python 3 with the standard library, in `check/`. They run the built program from outside and compare it with live programs. Each check names its intent and its source: `program`, `system`, `specification` or `ours`. `make test` prints the count of each. A phase commits its checks first, failing, then the product.

| Phase | What works at the end | Intents | How it is verified |
|---|---|---|---|
| 1. Numbers | the list, with `-k`, `-l`, `-x`, `-n`, and errors | 1, 2, 4, 5, 6, 7 | every folder row equals `du -k`, totals also equal `gdu` and `dust`, length rows equal `gdu --apparent-size`, on generated trees with a printed seed; another disk is a small image; errors and exit code as `du` |
| 2. Frees and JSON | the frees column and `--json` | 8, 9 | real deletes on a test image; the JSON follows the published format and adds up to `du` |
| 3. Screen | walking in and out, switching | 3, 4 | the program runs in a pseudo terminal, keys are sent, and the numbers in view equal `du` for that folder |
| 4. Speed and soak | speed mark met, 10,000 trees | 10, all | `make speed` turn by turn with `dust` on 200,000 entries, median at most 1.10; `make soak` 10,000 random trees without a difference |

**Holdouts.** While phase 1 is built, another worker writes `holdout/` from the intents and the two ADRs. The orchestrator runs it at each gate and tells the builder what behaviour is wrong, not what the check does.

**Targets.** `setup`, `build`, `run`, `test`, `speed`, `soak`, `holdout`, `lint`, `count`.

**Size.** `src/` has `main.rs`, `scan.rs`, `screen.rs`. If the product passes 1,500 lines, something is wrong.

**Fail fast.** A phase stops at 45 minutes, or when a step fails three times, and reports. Steer, do not advance, when: a `du` row differs and the cause is not ours, the bulk call lists in another order than `du` walks, or a delete frees less than promised.
