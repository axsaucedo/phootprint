# Architecture

These files are the architecture of disk-usage as it is now, one per area, and the single source of truth for it. A change that alters a decision edits its file in the same pull request, and git history is the log. Where a file and the code disagree, the code wins and the file is fixed in the same change. The record of how the first version was designed, with its research and spikes, is in `.github/adrs/001-disk-usage/` and is not kept current.

| File | Covers |
|---|---|
| `adrs/numbers.md` | What space, length and "frees at least" mean, and which program is right about each. |
| `adrs/program.md` | The command, the scan, the list, the JSON, the screen and its look. |
| `adrs/checks.md` | How the program is checked, and against what. |

## What runs

One program, `disk-usage`, built from `src/`. It reads one folder, keeps the result in memory, prints or shows it, and ends. There is no server, no store, no settings file and no background process.

## How to run it

`make` lists the commands.

| Command | Does |
|---|---|
| `make setup` | fetches the one crate and shows where the programs for the checks are |
| `make build` | builds `target/release/disk-usage` |
| `make run ARGS="-k src"` | builds and runs it |
| `make test` | the checks of `check/` |
| `make holdout` | the checks of `holdout/` |
| `make speed` | times it against `dust` |
| `make soak N=500` | the checks for random trees, on N of them |
| `make lint` | format, clippy and `FORBIDDEN.md` |
| `make clean` | removes the build and the demo folder |

## Map

| Path | Holds |
|---|---|
| `src/` | the program: `main.rs`, `scan.rs`, `screen.rs`, `look.rs`, `json.rs` |
| `check/` | the checks, in Python, and `forbidden.sh` |
| `holdout/` | a second set of checks, written without sight of the program |
| `docs/walkthrough/` | `render.py`, which draws the pictures and the film, and `demo.sh`, which makes the demo folder |
| `docs/` | the film, and the report and decisions of the first version |
| `.github/adrs/001-disk-usage/` | the design record of the first version |
