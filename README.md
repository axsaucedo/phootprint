<h1 align="center"><img src="docs/banner.png" alt="phootprint: what fills the disk" width="820"></h1>

A fast disk usage explorer for the terminal on macOS. Its sizes are those of `du`, and beside each one it says what a delete frees at least, because on a Mac two files can share their blocks and then a delete gives back less than `du` suggests.

![A short film of phootprint on a demo folder: the list of what fills it, a walk into a folder and out again, a look into a folder with two clones that each free at least 0, and a switch from space on disk to length and back.](docs/film.svg)

In the film `clones/` takes 24M and frees at least 0: its two files are clones of each other, so deleting one of them gives nothing back.

## Install

You need macOS and a recent [Rust](https://rustup.rs). It was built and tested with Rust 1.95 on macOS 27.3 on Apple silicon, and with nothing else.

```sh
cargo install phootprint --locked
```

That puts the command `phootprint` into cargo's bin folder. From a clone, `cargo install --path . --locked` does the same, and `make build` leaves it in `target/release/phootprint`.

## The first minute

```sh
phootprint ~/Documents              # opens the screen
phootprint -n 10 . | cat            # the total and the ten biggest things at any depth
phootprint --json . > scan.json     # the export format of ncdu
```

| Key or option | What happens |
|---|---|
| `j` `k` or Down, Up | move |
| `l`, Right or Enter | go into a folder |
| `h`, Left or Backspace | go out again |
| `g` `g`, `G` | go to the first and the last entry |
| Ctrl-D, Ctrl-U | go half a screen down and up |
| `/` | find a name in this folder while you type. A capital makes case count, Enter keeps the place, Escape goes back |
| `n` `N` | go to the next and the previous match |
| `s` | switch between space on disk and length |
| `?` | show all keys |
| `q` or Ctrl-C | quit |
| `-l` | start with length. Only the first column changes |
| `-x` | stay on one disk |
| `-k` | whole kilobytes, as `du -k` |
| `-n N` | N rows in the list in place of 20, 0 for all |

It reads names, sizes and block counts, never what is in a file. It writes nothing and starts no other program.

[WALKTHROUGH.md](WALKTHROUGH.md) shows every feature in 16 steps on a small demo folder, with pictures of the real program.

## What works

- Space on disk for every file and folder, the same number as `/usr/bin/du` (with `-k`, since the short forms such as `36M` are rounded up), and length, the same as GNU `du --apparent-size`
- A file with several names counts once, and is charged to the folder that `du` charges
- "Frees at least" for every file and folder, which knows hard links and clones
- A screen to walk through the folders with the keys of vim or the arrows, which follows the size of the window
- A search in the names of the folder on the screen
- A plain list in a pipe: the size, what a delete frees at least and the path, with tabs between them. And JSON in the export format of ncdu
- Folders that could not be read are counted, named on stderr, and give exit code 1, as with `du`
- `-x` stays on one disk
- Names with newlines or escape codes are shown escaped and cannot break the screen. Only `-k` into a pipe or a file writes them raw, as `du -k` does

## What is missing on purpose

- **It never deletes.** There is no delete key.
- No search through all folders at once, no filter, no rescan key, no settings file and no colour setting
- One folder per run
- macOS only. It reads folders with `getattrlistbulk`, which other systems do not have

**Take care with "frees at least".** It can be too low and is meant never to be too high. macOS does not say which files share their blocks, so two clones in one folder both show 0, and so does the folder, although deleting both frees them. Blocks that a snapshot holds, such as one of Time Machine, are not known to it, so there it can promise too much. On `/` a file may be met twice through firmlinks, with the same risk.

Known defects: a path that is wider than the window is cut at its end, so in a narrow window you may not see which folder you are in. A folder full of files whose clones are gone took about 1.6 times as long as `dust` in an early measurement.

## How it is checked

The checks start the real program and compare what it prints with other programs run at the same moment: `/usr/bin/du`, GNU `du` and [dust](https://github.com/bootandy/dust) for sizes, and free space before and after real deletes on a small disk image for "frees at least". Each check names where its expected answer comes from.

These numbers are from 27 December 2026, on one Apple laptop:

- `make test` ran 50 checks and 200 random trees, and all of them passed, in 12 minutes. 32 of the checks have an expected answer that is not ours: 20 from programs, 7 from the system, 5 from a specification. Two are timed checks of the screen, "motion" and "a long scan". On a very busy machine they can fail, and pass when run again alone.
- `make holdout` runs 160 checks that were written from the design by somebody who did not see the program. All 160 passed, 95 of them with an answer that is not ours. A run takes 4 to 12 minutes.
- `make soak N=500` compared 500 random trees with `du`, GNU `du` and `lstat` and found no difference, in 2 minutes. `dust` gave up on all ten groups of trees, so it checked none of them. The full soak of 10,000 trees found no difference on 24 December 2026 and was not repeated.
- `make speed` scans a tree of 200,000 entries 20 times in turn with `dust`. The one run gave 0.90 of the time that `dust` took, on a machine under heavy load. The mark is 1.10. Nobody has measured it on a quiet one.

```sh
make test       # needs python3, gdu (brew install coreutils), dust and hdiutil
make holdout
make speed      # builds a tree of 1.4 GB in tmp/ and keeps it
make soak N=500
make test-all   # all of these with one count, a soak of 500 trees, and the timed ones alone at the end: before a merge
make lint
```

Not tested: snapshots, network disks, iCloud placeholders, trees that change during the scan, and an import of the JSON into ncdu itself. A name that is not UTF-8, which other disks can hold, is printed changed in the list and in the JSON, with a replacement mark for each wrong byte. The escaping stops control characters only, so a right-to-left mark in a name still turns the text around it.

Few people have used it yet, so please [open an issue](https://github.com/axsaucedo/phootprint/issues) when a number differs from `du`. [adrs/](adrs/README.md) says what the numbers mean and how the program is built.

## License

[Apache-2.0](LICENSE). [NOTICE](NOTICE) says what comes from where.
