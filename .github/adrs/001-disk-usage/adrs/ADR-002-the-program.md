# ADR-002: The program

Status: accepted.

One Rust program, `disk-usage`, with `libc` as its only dependency. It never deletes, never writes a file and never starts another program.

```
disk-usage [options] [FOLDER]     FOLDER is . when left out
  (stdout is a terminal)          opens the screen
  (stdout is not a terminal)      prints the list
  --json                          prints the scan in the ncdu export format, version 1.2
  -l, --length                    length of the files instead of space on disk
  -x, --one-disk                  stays on one disk
  -k                              whole kilobytes, rounded up, instead of 1.5M
  -n N                            N rows below the total, 20 when left out, 0 for all
```

A file or a symbolic link as the argument gives a list of one row, as `du` does, also on a terminal. A missing path gives one line on stderr, nothing on stdout and exit code 1. Short options combine as in `du`: `-kl` is `-k -l`, and `-n0` is `-n 0`. An unknown option or a second folder prints the usage on stderr and exits with 2. `--json` ignores `-l`, `-k` and `-n`. The screen ignores `-n`, starts with length under `-l`, and shows whole kilobytes under `-k`.

**The list** has one row per entry, columns separated by a tab: size, frees at least, path. The first row is the total, with the path as given. Then come files and folders at any depth, largest first, equal sizes by path, compared as bytes. Paths start with the argument, as `du` prints them. A folder's path ends as it does in `du`, without a slash. With `-k` paths are written raw, as `du` does. Without `-k` sizes print as `gdu -h` prints them: powers of 1,024, always rounded up, one decimal below 10. Control characters in paths print as `\u{hex}`, so a newline is `\u{a}`. The screen always escapes them. A later path of a hard link has a row with 0, on the screen too. `du -a` leaves that row out, and this is the only extra row. Any file with more than one link shows 0 in "frees at least", since deleting that one path frees nothing. "Frees at least" does not depend on `-l`.

**The JSON** is the published ncdu format, so other tools can read it. It holds each item's own values, not totals. The top name is the absolute path. Every item has `asize` (`st_size`, folders too), `dsize` and `ino`; `dev` where it differs from the parent, `nlink` above 1, `notreg` and `read_error` where they apply. With `-x` the other disk is left out here too. Frees is not part of that format and is left out. It is the same on a terminal. The format starts with a folder, so with a file as the argument it prints `Not a directory` on stderr and exits with 1. Folders have no `nlink`, since a reader takes it as a sign of a hard link. A name that is not valid UTF-8 cannot exist on APFS.

**The screen** opens when stdin and stdout are both terminals. Otherwise the list is printed. Every key redraws the whole screen, at the terminal's current size. Line 1 is the folder's path. Line 2 is `space 1.5M, frees at least 1.2M, 3 not read`, with `length` in place of `space` after `s`, and without the last part when all was read. Then one line per entry, largest first by the number shown: `>` on the selected line or a blank, size, frees at least, name, separated by blanks, with `/` after a folder's name. The list scrolls to keep the selected line in view, and `s` keeps the same entry selected. Walking does not scan again. A folder shows the same numbers as its row in the list. Up and Down move. Enter or Right goes into a folder and does nothing on a file. Left or Backspace goes out, and the folder just left is selected. `s` switches between space and length. `q` or Ctrl-C ends and restores the terminal. Ctrl-C does the same as `q`, with the same exit code. Going out stops at the starting folder. A folder opens with its first entry selected, and Up and Down stop at the ends. Equal sizes are in order of name, by bytes. Keys that arrive together all count. It is drawn with plain escape codes, with line wrap off so that the terminal cuts long names.

**Errors on the way.** Paths on stderr are always escaped, also with `-k`. An empty folder that cannot be searched is no error, as with `du`.

**The scan** reads each folder with `getattrlistbulk` on 8 threads around one shared stack of folders, and asks for the private size with a second call only under rule 3 of ADR-001. An `fstat` on each opened folder gives its device and blocks, since the bulk call describes the folder under a mounted disk. Hard links are charged after the scan, in one pass in listing order. A FAT disk says 0 blocks in the bulk call, so a file with a length and no blocks is asked again with `fstatat`.

## Options considered

- Reading: bulk call (chosen, 0.7 times `dust`). One call per file (2.6 times with private size).
- Screen: escape codes and termios through `libc` (chosen, no more crates). `crossterm` (about 20 crates for ten keys). `ratatui` (a framework).
- JSON: ncdu's format (chosen, published). Our own (nobody else reads it).
