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

**The screen** opens when stdin and stdout are both terminals. Otherwise the list is printed. Every key redraws the whole screen, at the terminal's current size. From top to bottom:

1. The folder's path.
2. `space 1.5M, frees at least 1.2M, 3 not read`, with `length` in place of `space` after `s`, and without the last part when all was read. A `▲` stands before the count of what was not read.
3. A line across the window that carries the names of the columns: `size`, `at least`, `share`, `name`.
4. One row per entry, largest first by the number shown: `▌` on the selected row or a blank, size, frees at least, a bar, name, with `/` after a folder's name. The bar shows the entry's share of the folder by the number shown, in eighths of a cell. A row reads in the same way everywhere: mark, size, frees at least, bar between two `│`, name.
5. On the last row the keys, and at the right the place in the list, as `3/45`.

Below 60 columns the bar and its two `│` go. Below 8 rows the column line and the key row go. The list scrolls to keep the selected line in view, and `s` keeps the same entry selected. Walking does not scan again. A folder shows the same numbers as its row in the list. Up and Down move. Enter or Right goes into a folder and does nothing on a file. Left or Backspace goes out, and the folder just left is selected. `s` switches between space and length. `q` or Ctrl-C ends and restores the terminal, with the same exit code. Going out stops at the starting folder. A folder opens with its first entry selected, and Up and Down stop at the ends. Equal sizes are in order of name, by bytes. Keys that arrive together all count. It is drawn with plain escape codes, with line wrap off so that the terminal cuts long names.

**The look** is that of phactory (`docs/look.md` in its repository).

- What glows is drawn in its two neon colours, exactly: `184,44,255` for the path, the column line, the bars and the keys, and `55,13,77` as a ground behind neon and for the two `│` beside a bar, which should stay faint. In a ph pane its shader finds these by colour and lights them. No other colour of ours comes near them.
- Outside ph (the variable `PH_PANE` is not set) there is no shader, so the program paints the turn itself: from purple `168,112,255` over blue `0,176,255` to hot pink `255,94,135` and back, one turn in 56 cells, by the place on the screen (x + y), on a ground of very dark purple `13,2,20`. The keys stand on the turning colour at 0.3, as the deep neon is neon at 0.3.
- The selected row stands on `50,34,77`, the colour phactory gives a selection and its shader leaves alone. Its text is `230,230,230`. Other names are `176,176,186`, quiet text `150,150,150`.
- What was not read is amber `255,176,32` with `▲`, phactory's mark for something that needs him. An error on a terminal is red `255,92,108` with `✕`. Neither colour is used for anything else.
- Things move in 200 ms, fast at first and then settling: the bars go from their old length to the new one, and the ground of the row that was selected fades out while the new one comes up. The state changes first and the drawing follows. No key waits for it, and nothing is drawn once it has settled.
- A scan that takes longer than 200 ms shows `◐ reading PATH`, the mark turning five times a second, and takes the line away again.
- The list, the usage and the errors have colours only on a terminal. A pipe, a file and `--json` get no escape code at all.

**Errors on the way.** Paths on stderr are always escaped, also with `-k`. An empty folder that cannot be searched is no error, as with `du`.

**The scan** reads each folder with `getattrlistbulk` on 8 threads around one shared stack of folders, and asks for the private size with a second call only under rule 3 of ADR-001. An `fstat` on each opened folder gives its device and blocks, since the bulk call describes the folder under a mounted disk. Hard links are charged after the scan, in one pass in listing order. A FAT disk says 0 blocks in the bulk call, so a file with a length and no blocks is asked again with `fstatat`.

## Options considered

- Reading: bulk call (chosen, 0.7 times `dust`). One call per file (2.6 times with private size).
- Screen: escape codes and termios through `libc` (chosen, no more crates). `crossterm` (about 20 crates for ten keys). `ratatui` (a framework).
- JSON: ncdu's format (chosen, published). Our own (nobody else reads it).
