# Program

Scope: `src/main.rs`, `src/scan.rs`, `src/screen.rs`, `src/look.rs`, `src/json.rs`, `FORBIDDEN.md`

One Rust program that reads a folder and shows what fills it: as a screen when it has a terminal on both sides, as a list otherwise, or as JSON. What the numbers mean is in `adrs/numbers.md`. The usage text in `src/main.rs` (`USAGE`) is the list of options.

## It only reads

The program never deletes, renames, creates or writes a file, and never starts another program. `FORBIDDEN.md` lists the calls and words that may not appear in `src/`, and `check/forbidden.sh` enforces it through `make lint`.

Why: a tool that people point at their home folder must not be able to harm it, and "it cannot" is a stronger promise than "it does not".

## The only dependency is libc

`Cargo.lock` holds `libc` and nothing else. The screen is drawn with escape codes and termios, the walk and the JSON are written here. The system's walkers `fts`, `ftw` and `nftw` are not used either.

Why: `crossterm` brings about 20 crates for ten keys. And the walk is the hard part of this program, so it is not borrowed.

## The scan reads folders in bulk, on 8 threads

Eight threads share one stack of folders. Each reads a folder with `getattrlistbulk`, which gives many entries in one call. An `fstat` on each opened folder gives its device and blocks. The private size of a file is asked with a second call, and only under rule 3 of "frees at least". A file with a length and no blocks is asked again with `fstatat`, since a FAT disk says 0 blocks in the bulk call.

Why: one call per file takes about 2.6 times as long as `dust`, the bulk call about 0.7 times. It ties the program to macOS.

## All state is in memory and ends with the program

The scan is read once. Walking on the screen does not read the disk again, so the screen shows the moment of the scan. There is no cache and no rescan key.

Why: it keeps the numbers of one run consistent with each other, and the program simple.

## The screen opens only with a terminal on both sides

When stdin and stdout are both terminals and the argument is a folder, the screen opens. Otherwise the list is printed. `--json` always prints JSON.

Why: the same command then works in a pipe, in a script and by hand, without a flag.

## The list is rows with tabs: size, frees at least, path

The first row is the total, with the path as given. Then come files and folders at any depth, largest first, equal sizes by path as bytes. `-n N` sets the rows, 20 when left out, 0 for all. With `-k` sizes are whole kilobytes, and in a pipe or a file paths are raw, as `du -k` prints them. Without it, and always on a terminal, control characters in a path are escaped. Short options combine, as `-kln3`.

Why: a script can cut the columns, and with `-k` the output can be compared with `du -ak` line by line.

## The JSON is the export format of ncdu

`--json` prints version 1.2 of ncdu's published format: each item with its own values, not totals, and the absolute path as the top name. "Frees at least" is not in it. A single file as the argument is an error, since the format starts with a folder.

Why: a published format can be read by other tools, and it has no field for our second number.

## The screen is redrawn whole, at the current size

Every key and every change of the window redraws the whole screen in one synchronised update. From the top: the path, the total with the count of what was not read, a line with the names of the columns, one row per entry with a bar for its share, and the keys with the place in the list. Below 60 columns the bars go. Below 8 rows the column line and the keys go. `s` keeps the same entry selected.

Why: with a whole redraw no size is too small and no state can be left behind.

## The keys are those of vim, and the arrows stay

`h j k l`, `gg`, `G`, Ctrl-D and Ctrl-U move, `/` searches, `n` and `N` go on. The arrows, Enter and Backspace do what they always did. `?` shows all keys in place of the entries, and the next key only closes it. No key deletes anything.

The search looks at the names of the folder on the screen, as they are shown, so escaped. It goes to the first match in the list while one types, and to where one was when nothing matches. Case counts only with a capital in it. The last search stays for `n` in other folders.

The last line shows the main keys. When they do not fit, moving, the end and `?` stay longest. It also shows what is typed, and for a moment why a key did nothing, such as `h` at the start: nothing above it was read, and it is not read then either. A window without that line shows what is typed in the second line, and the other words not at all, since the total stands there.

Why: who lives in a terminal has these keys in the fingers, and a line that names the way to all keys needs no manual.

## The look has two forms, chosen by PH_PANE

With `PH_PANE` set, as in a pane of phactory, the path, the column line, the bars and the keys are drawn in exactly two neon colours, `NEON` and its ground in `src/look.rs`, which the shader of phactory finds by colour and lights. No other colour comes near them. Without it the program paints a turn from purple over blue to hot pink by the place on the screen. What was not read is amber with a triangle, an error is red with a cross, and neither colour is used for anything else.

Why: the program was made to sit in phactory, and must look finished in any other terminal too.

## Things move for 200 ms and then nothing is drawn

Bars go from their old length to the new one and the light on the selected row fades over, fast at first and then settling. The state changes first and the drawing follows, so no key waits. One more redraw takes the words about a key that did nothing away, after 1.5 s. A scan that takes longer than 200 ms shows a turning mark and the path, and takes the line away again.

Why: motion shows what changed, and a screen that draws while nothing happens costs power.

## A pipe, a file and --json get no escape code

The list, the usage text and the errors have colours only when their stream is a terminal.

Why: output that goes into another program must be plain.

## Wrong arguments give the usage and exit code 2

An unknown option, `-n` without a number or a second folder prints one line that names the mistake and then the usage on stderr, and ends with 2. `--help` and `-h` print only the usage, with the same code. A path that is not there gives one line on stderr, nothing on stdout, and 1.

Why: these are the codes of `du`, and scripts rely on them.
