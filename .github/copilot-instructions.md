# Working in phootprint

A disk usage explorer for the terminal on macOS, in Rust. `src/` is the program, `check/` the checks that compare it with other programs, `holdout/` a second set of checks, `docs/walkthrough/` the script that draws the pictures of `WALKTHROUGH.md`.

- `src/scan.rs` reads a folder with eight threads and adds it up in one pass. `src/screen.rs` and `src/look.rs` draw the screen, `src/main.rs` has the options and the list, `src/json.rs` the export.

## Rules

- **Keep it simple.** The simplest thing that works. Fewer files and fewer lines win.
- **It only reads.** The program never deletes, renames, creates or writes a file, and never starts another program. `FORBIDDEN.md` lists this and the dependencies that may not be used: only `libc`. `make lint` enforces it.
- **`du` decides.** Space on disk is what `/usr/bin/du` says, row by row. Length is what GNU `du --apparent-size` says. "Frees at least" may be too low and must never be too high.
- **Checks come before features.** A feature arrives with checks that fail before it and pass after. A check drives the real program from outside. It names where its expected answer comes from: a program run live, the system, a published format, or only our own rule.
- **Never weaken, skip or delete a check to make it pass.** If you think one is wrong, say so in the commit or the pull request and leave it.
- **Holdouts.** `holdout/` holds checks by somebody who did not build the feature. Who builds one does not read or edit them.
- **Timing under load.** The speed mark, the checks with disk images and the two timed checks of the screen (`motion` and `reading` in `check/screen.py`) can fail on a busy Mac or at low priority. Run them again alone with `make test ARGS="--only motion --trees 0"` before you call it a failure, and report a timeout as unknown, never as a pass.
- **The look.** Colours and motion are in `adrs/program.md`. Output to a pipe or a file and `--json` have no colour.
- **Commits.** Small, one logical change each, with a conventional subject and a body that says why and how it was verified.
- **Writing.** Short plain sentences, straight quotes, no hard-wrapped Markdown. Code comments say why, not what.

## Architecture

- `adrs/` is the current architecture and the single source of truth. Read `adrs/README.md` first.
- A change that alters a decision updates its file in `adrs/` in the same pull request, and the description names the file and decision.
- If `adrs/` disagrees with the code, the code wins: fix the file in the same change.
- `.github/adrs/001-disk-usage/` is the design record of the first version. Leave it as it is.

## Commands

`make` alone lists them: `setup`, `build`, `run`, `test`, `holdout`, `speed`, `soak`, `lint`, `clean`. Run `make lint` and `make test` before a commit, `make holdout` after a change to what the program prints or draws, and `make speed` after a change to the scan. `make test` needs `python3`, `gdu` from GNU coreutils, `dust` and `hdiutil`. Scratch files go in `tmp/`, which git ignores. After a change to the screen, draw the pictures again with `python3 docs/walkthrough/render.py`.

## Agent instruction files

`.github/copilot-instructions.md` is the one real file. `CLAUDE.md` and `AGENTS.md` at the root are symlinks to it. Only ever edit the real file.
