# ADR-002: The program

Status: proposed.

One Rust program, `disk-usage`, with `libc` as its only dependency. It never deletes, never writes a file and never starts another program.

```
disk-usage [options] [FOLDER]     FOLDER is . when left out
  (stdout is a terminal)          opens the screen
  (stdout is not a terminal)      prints the list
  --list                          prints the list also on a terminal
  --json                          prints the scan in the ncdu export format, version 1.2
  -l, --length                    length of the files instead of space on disk
  -x, --one-disk                  stays on one disk
  -k                              whole kilobytes, rounded up, instead of 1.5M
  -n N                            N rows below the total, 20 when left out, 0 for all
```

**The list** has one row per entry, columns separated by a tab: size, frees at least, path. The first row is the total, with the path as given. Then come files and folders at any depth, largest first, equal sizes by path. Paths start with the argument, as `du` prints them. A folder's path ends as it does in `du`, without a slash. A header goes to stderr only when stderr is a terminal. With `-k` paths are written raw, as `du` does. Without it control characters are escaped. "Frees at least" does not depend on `-l`.

**The JSON** is the published ncdu format, so other tools can read it. It holds each item's own values, not totals. Frees is not part of that format and is left out. A name that is not valid UTF-8 cannot exist on APFS.

**The screen** shows one folder: its path, its total, what it frees at least, how many places could not be read, and its entries, largest first. Up, Down or `k`, `j` move. Enter, Right or `l` go in. Left, Backspace or `h` go out, and the folder just left is selected. `s` switches between space and length. `q` or Ctrl-C ends and restores the terminal. Going out stops at the starting folder. Control characters in names are escaped. It is drawn with plain escape codes, with line wrap off so that the terminal cuts long names.

**The scan** reads each folder with `getattrlistbulk` on 8 threads around one shared stack of folders, and asks for the private size with a second call only under rule 3 of ADR-001. An `fstat` on each opened folder gives its device and blocks, since the bulk call describes the folder under a mounted disk. Hard links are charged after the scan, in one pass in listing order.

## Options considered

- Reading: bulk call (chosen, 0.7 times `dust`). One call per file (2.6 times with private size).
- Screen: escape codes and termios through `libc` (chosen, no more crates). `crossterm` (about 20 crates for ten keys). `ratatui` (a framework).
- JSON: ncdu's format (chosen, published). Our own (nobody else reads it).
