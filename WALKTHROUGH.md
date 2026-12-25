# Walkthrough

## What it is

disk-usage shows what fills a folder, in the terminal, on macOS. You walk through the folders with the arrow keys, or you get a plain list or JSON for a script. Beside the size of each file and folder stands what a delete frees at least, because on a Mac two files can share their blocks and then a delete gives back less than `du` suggests. Its sizes are checked against `/usr/bin/du`, GNU `du` and `dust`, and the freed space against real deletes on a test disk. It never deletes anything.

## How it is built

![Diagram: the folder on disk goes to the scan, then to one pass that adds up, then to the screen or the list. The JSON comes straight from the scan.](docs/walkthrough/00-architecture.svg)

*A drawing, made by `docs/walkthrough/render.py`. All other pictures are captures. The picture is `docs/walkthrough/00-architecture.svg`.*

One Rust program, with `libc` as its only dependency. Eight threads share one stack of folders. Each reads a folder with `getattrlistbulk`, which gives many entries in one call. Then one pass walks the result in listing order, adds up every folder and charges a file with several names to the first one, as `du` does. The screen and the list show that result. The JSON takes the entries before the pass, since its format wants each item's own size.

All state is in memory and ends with the program. Walking does not read the disk again, so the screen shows the moment of the scan. There is no cache, no settings file, no background process and no delete key.

## Set up

You need Rust (tried with cargo 1.95), `python3`, and Xcode's command line tools. Steps 4 and 8 also use `gdu` (GNU `du`, from Homebrew's `coreutils`), step 12 `jq` and step 13 `dust`. All of them are on this Mac.

Every block on this page works in a fresh shell in any folder, and none needs an earlier one. All paths are those of the checkout on this Mac, `disk-usage`. On another machine, run `git clone git@github.com:axsaucedo/disk-usage.
```sh
make -C disk-usage setup
make -C disk-usage build
sh docs/walkthrough/demo.sh
```

| Command | Time on this Mac |
|---|---|
| `make -C disk-usage setup` | 0.6 s with `libc` already in cargo's cache. It fetches that one crate and shows where the programs for the checks are. |
| `make -C disk-usage build` | 3 s |
| `docs/walkthrough/demo.sh` | 0.7 s the first time |

The last command makes `tmp/demo`, about 90 MB, the known input of the steps below. It holds a big file, nested folders, one file with two names, a clone, a file with a hole, a folder that nobody may read, and odd names. The blocks that look at it start with the same command. It keeps a folder that is there, and makes one if it is missing.

To throw the demo away, with the JSON of step 12 and the disk of steps 8 and 9:

```sh
sh docs/walkthrough/demo.sh remove
```

The pictures are typed into a `bash` with the prompt `$ `. Your shell looks different around the program. Inode numbers and times differ too. The lists go through `/bin/cat` and not `cat`, since `cat` may be an alias for `bat`, which changes the columns.

## Feature tour

### 1. The screen and its look

In your ph pane:

```sh
sh docs/walkthrough/demo.sh
target/release/disk-usage tmp/demo
```

![The screen in neon purple: path, totals, a line with the column names, seven entries with bars, and a row of keys](docs/walkthrough/01-look-in-ph.svg)

*`target/release/disk-usage tmp/demo` with `PH_PANE` set, as in a ph pane, in a terminal of 96 by 15. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/01-look-in-ph.svg`.*

Press `q`, which ends the program from every screen. An amber line about `locked` stays in your shell, and step 7 explains it. Now the same without ph, where the program paints the turning colours itself:

```sh
sh docs/walkthrough/demo.sh
(unset PH_PANE; target/release/disk-usage tmp/demo)
```

![The same screen in colours that turn from purple over blue to hot pink](docs/walkthrough/02-look-elsewhere.svg)

*`target/release/disk-usage tmp/demo` without `PH_PANE`, the colours of a terminal without ph, in a terminal of 96 by 15. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/02-look-elsewhere.svg`.*

The columns are the size, what a delete frees at least, the share of this folder, and the name.

**Right:** the total is `91M`, `video.mov` is first with `40M`, and the bars grow within 200 ms. In ph the path, the line, the bars and the keys should also glow. That glow is not in the picture and nobody has judged it yet.

**Broken:** plain grey text, bars that do not end between the two thin lines, or what you type after `q` is coloured too.

### 2. Walk in and out

```sh
sh docs/walkthrough/demo.sh
target/release/disk-usage tmp/demo
```

Press `↓` three times to reach `projects/`, then `→` twice.

![The folder tmp/demo/projects/web with assets, node_modules and index.html](docs/walkthrough/03-walk-in.svg)

*`target/release/disk-usage tmp/demo`, then `↓ ↓ ↓ → →`, in a terminal of 96 by 13. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/03-walk-in.svg`.*

Now press `←` twice. Enter does the same as `→`, and Backspace the same as `←`.

![Back in tmp/demo with projects selected](docs/walkthrough/04-walk-out.svg)

*The same, then `← ←`, in a terminal of 96 by 13. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/04-walk-out.svg`.*

**Right:** on the way in the path ends in `projects/web`. On the way out you stand on `projects/` again, `4/7` at the bottom right. The light on the selected row fades over in 200 ms, and fast keys all count.

**Broken:** you come out on the first row, or a folder shows another size inside than its row did outside. `→` on a file does nothing, and that is right.

### 3. Space on disk or length

```sh
sh docs/walkthrough/demo.sh
target/release/disk-usage tmp/demo
```

Press `s`.

![The screen by length, with hole.img first at 100M](docs/walkthrough/05-length.svg)

*`target/release/disk-usage tmp/demo`, then `s`, in a terminal of 96 by 13. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/05-length.svg`.*

**Right:** `hole.img` jumps from near the bottom to the top. It is 100M long and takes 16K on disk. `video.mov` stays selected, and `s` again goes back.

**Broken:** `hole.img` stays at `16K` in the first column (in the second that is right), or the word in front of the total stays `space`.

### 4. The same numbers as du

```sh
sh docs/walkthrough/demo.sh
target/release/disk-usage -k -n 5 tmp/demo | /bin/cat
du -ak tmp/demo | sort -rn | head -6
target/release/disk-usage -k -l -n 0 tmp/demo | head -1
gdu -k -s --apparent-size tmp/demo
```

![The list of disk-usage above the list of du, with the same sizes, then both totals by length](docs/walkthrough/06-same-as-du.svg)

*The commands above, in a terminal of 160 columns. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/06-same-as-du.svg`.*

**Right:** the first column is the same in both lists, `92380` at the top. By length both totals say `194764`. Two entries of equal size may stand in another order.

**Broken:** any size that differs by even 1. Both programs also complain about `locked`, which step 7 explains.

### 5. A file with two names counts once

```sh
sh docs/walkthrough/demo.sh
stat -f 'inode %i, %l names, %N' tmp/demo/backup/*/db.bin
target/release/disk-usage -k tmp/demo/backup | /bin/cat
du -sk tmp/demo/backup
target/release/disk-usage -k tmp/demo/backup/tuesday | /bin/cat
```

![Both names have one inode. The first gets 16384, the second 0, and the total is 16404 as with du](docs/walkthrough/07-hard-links.svg)

*The commands above, in a terminal of 160 columns. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/07-hard-links.svg`.*

**Right:** the total is `16404`, not twice that. One name gets the 16384 and the other gets 0. Looked at alone, `tuesday` is charged in full but frees only `20`, because the other name keeps the file alive.

**Broken:** a total near 32788, or `tuesday` alone promising to free 16404.

### 6. What a delete frees at least

```sh
sh docs/walkthrough/demo.sh
target/release/disk-usage tmp/demo
```

Press `↓`, then `→`.

![Two files of 12M in the folder clones, both with 0 in the column at least](docs/walkthrough/08-clones.svg)

*`target/release/disk-usage tmp/demo`, then `↓ →`, in a terminal of 96 by 10. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/08-clones.svg`.*

`copy.bin` was made with `cp -c`, so it shares all its blocks with `original.bin`. `du` says 24 MB here too.

**Right:** both files show `12M` and frees at least `0`. The whole folder shows 0 as well, although deleting both files frees 12 MB. The number may be too low and is meant never to be too high. Step 9 proves it with a real delete.

**Broken:** `12M` in the second column of either file.

### 7. What could not be read

```sh
sh docs/walkthrough/demo.sh
du -sk tmp/demo; echo $?
target/release/disk-usage tmp/demo; echo $?
```

The second line of the screen says `▲ 1 not read`. Press `q`.

![After q an amber line names the folder locked, and the exit code is 1, as with du](docs/walkthrough/09-not-read.svg)

*The commands above, then `q`, in a terminal of 160 columns. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/09-not-read.svg`.*

**Right:** after `q` one amber line names `tmp/demo/locked`, and the exit code is 1. `du` says the same and also ends with 1. The `▲` counts for the whole scan, so it also stands in folders that were read in full.

**Broken:** no `▲`, no line after `q`, or an exit code of 0. Then the total would be too small and nobody would tell you.

### 8. Stay on one disk

With `disk`, `docs/walkthrough/demo.sh` also makes a disk image of 100 MB, `tmp/small.dmg`, and attaches it inside the demo folder. On it are `original.bin`, its clone `copy.bin`, and `alone.bin`. The last line of the block puts the disk away again.

```sh
sh docs/walkthrough/demo.sh disk
target/release/disk-usage -k -n 3 tmp/demo | /bin/cat
target/release/disk-usage -x -k -n 3 tmp/demo | /bin/cat
gdu -x -sk tmp/demo
sh docs/walkthrough/demo.sh
```

![With the disk the total is 133344, with -x it is 92380, as gdu says](docs/walkthrough/10-one-disk.svg)

*The commands above, in a terminal of 160 columns. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/10-one-disk.svg`.*

**Right:** with `-x` the disk is gone from the list and the total is `92380` again, as `gdu -x` says. Without it the total is about 41000 higher. The last digits of that one can differ, since macOS keeps notes of its own on a disk.

**Broken:** `tmp/demo/disk` in the second list. If `hdiutil` hangs, that is the busy Mac and not this program: it happened several times while the checks were built.

### 9. Delete for real and compare

The program does not delete, so `rm` does. It only touches a fresh small disk, the same as in step 8. `df` prints how many kilobytes are in use on it.

```sh
sh docs/walkthrough/demo.sh disk
target/release/disk-usage -k -n 3 tmp/demo/disk | /bin/cat
df -k tmp/demo/disk | awk '{print $3}'
rm tmp/demo/disk/copy.bin; sync; df -k tmp/demo/disk | awk '{print $3}'
rm tmp/demo/disk/alone.bin; sync; df -k tmp/demo/disk | awk '{print $3}'
target/release/disk-usage -k -n 1 tmp/demo/disk | /bin/cat
rm tmp/demo/disk/original.bin; sync; df -k tmp/demo/disk | awk '{print $3}'
sh docs/walkthrough/demo.sh
```

![The space in use stays the same after deleting the clone and falls by 16384 and by 12288 after the other two](docs/walkthrough/11-real-delete.svg)

*The commands above, in a terminal of 160 columns. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/11-real-delete.svg`.*

**Right:** the clone promises 0 and frees nothing. `alone.bin` promises 16384 and frees 16384. Now `original.bin` shares with nobody, so it promises 12288, and frees that. A few kilobytes of difference are the disk's own notes.

**Broken:** a delete that frees clearly less than the second column said.

### 10. The list in a pipe

```sh
sh docs/walkthrough/demo.sh
target/release/disk-usage -n 8 tmp/demo | /bin/cat
```

![The total and the eight biggest files and folders at any depth](docs/walkthrough/12-list.svg)

*The commands above, in a terminal of 160 columns. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/12-list.svg`.*

When the output is not a terminal you get rows instead of the screen: size, frees at least, path, with tabs between. The first is the total. Then come files and folders from any depth, biggest first. Without `-n` there are 20.

**Right:** nine rows, falling sizes. The amber line is on stderr, so it never gets into a file or the next program.

**Broken:** the screen opens, or rows are out of order.

### 11. Kilobytes, length, number of rows

```sh
sh docs/walkthrough/demo.sh
target/release/disk-usage -n 3 tmp/demo/projects | /bin/cat
target/release/disk-usage -k -n 3 tmp/demo/projects | /bin/cat
target/release/disk-usage -kln3 tmp/demo | /bin/cat
```

![The same list in readable sizes, in kilobytes, and by length with the options joined](docs/walkthrough/13-options.svg)

*The commands above, in a terminal of 160 columns. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/13-options.svg`.*

**Right:** `-k` prints whole kilobytes as `du -k` does, `-l` sorts by length, `-n` sets the rows, and `-n 0` means all. Without `-k` sizes are rounded up, so `du -h` may say 1M less. They can be joined, as in the last command. `-k` and `-l` work on the screen too.

**Broken:** `-kln3` prints the usage text instead of a list.

### 12. JSON

```sh
sh docs/walkthrough/demo.sh
target/release/disk-usage --json tmp/demo > tmp/demo.json
head -c 700 tmp/demo.json; echo
jq '[.. | objects] | unique_by(.ino) | map(.dsize) | add / 1024' tmp/demo.json
du -sk tmp/demo
```

![The start of the JSON, and its sum of 92380, the same as du](docs/walkthrough/14-json.svg)

*The commands above, in a terminal of 160 columns. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/14-json.svg`.*

**Right:** `jq` adds up every file once and gets `92380`, the number of `du`. The file is in the export format of `ncdu`. "Frees at least" is not in it, since the format has no field for it.

**Broken:** `jq` reports an error, or the two numbers differ.

### 13. Speed against dust

```sh
make -C disk-usage speed
target/release/disk-usage tmp/speed-tree
```

![200000 entries: disk-usage takes 482 ms, dust 592 ms, ratio 0.81](docs/walkthrough/15-speed.svg)

*`make -C disk-usage speed`, in a terminal of 160 columns. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/15-speed.svg`.*

The first line builds a tree of 200,000 entries, then runs both programs 20 times in turn. The first run takes about a minute. The tree stays in `tmp/speed-tree` and takes 1.4 GB. The second line opens it, so that you see a longer scan:

![A half circle and the words reading tmp/speed-tree](docs/walkthrough/16-reading.svg)

*`target/release/disk-usage tmp/speed-tree`, caught during the scan, in a terminal of 160 by 6. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/16-reading.svg`.*

Press `q`, then remove the tree:

```sh
rm -rf tmp/speed-tree
```

**Right:** the last line starts with `ok` and the ratio is at most 1.10. Here it is 0.81, on a busy Mac. A scan that takes longer than 200 ms shows a turning `◐`, and the screen follows.

**Broken:** the last line starts with `FAIL`. Other work on the Mac can cause that, so run it again alone before you believe it.

### 14. Plain output has no colours

```sh
sh docs/walkthrough/demo.sh
target/release/disk-usage -n 4 tmp/demo < /dev/null
target/release/disk-usage -n 4 tmp/demo < /dev/null | /bin/cat
target/release/disk-usage -n 0 tmp/demo | grep -c $'\033'
target/release/disk-usage --json tmp/demo | grep -c $'\033'
```

![The list in colour on a terminal, plain in a pipe, and 0 lines with colour codes](docs/walkthrough/17-plain.svg)

*The commands above with `PH_PANE` set, in a terminal of 160 columns. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/17-plain.svg`.*

Without a keyboard the program prints the list on the terminal, and then it has colours. `grep` counts the lines with a colour code in the plain output.

**Right:** the first list has a neon total, the second is plain, and both counts are `0`. The amber line keeps its colour, because stderr is still your terminal.

**Broken:** a count above 0.

### 15. Small windows and odd names

Make the pane narrow and low. You can also change the size while the program runs.

```sh
sh docs/walkthrough/demo.sh
target/release/disk-usage tmp/demo
```

![A narrow window without bars](docs/walkthrough/18-small.svg)

*`target/release/disk-usage tmp/demo`, in a terminal of 44 by 12. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/18-small.svg`.*

![A narrow and low window with two lines on top and five entries](docs/walkthrough/19-smaller.svg)

*`target/release/disk-usage tmp/demo`, then `↓`, in a terminal of 44 by 7. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/19-smaller.svg`.*

Then the names that break other programs:

```sh
sh docs/walkthrough/demo.sh
target/release/disk-usage 'tmp/demo/odd names'
```

![Five odd names, with a newline and an escape code written out](docs/walkthrough/20-odd-names.svg)

*`target/release/disk-usage 'tmp/demo/odd names'`, in a terminal of 96 by 11. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/20-odd-names.svg`.*

**Right:** below 60 columns the bars go, below 8 rows the column line and the keys go. Keys that do not fit are left out but still work. A newline shows as `\u{a}` and an escape code as `\u{1b}`.

**Broken:** a line that wraps, a row below the edge, or a name that turns red or takes two lines.

### 16. Mistakes

```sh
target/release/disk-usage tmp/nothing-here; echo $?
target/release/disk-usage --what; echo $?
```

![A red line for a missing path with exit code 1, and the usage text with exit code 2](docs/walkthrough/21-mistakes.svg)

*The commands above, in a terminal of 160 columns. A rendering of the program's real output, not a photograph of a window. ph's shader is not in it. The picture is `docs/walkthrough/21-mistakes.svg`.*

**Right:** a missing path gives one red line and exit code 1. An unknown option gives the usage text and exit code 2.

**Broken:** a Rust panic, or an exit code of 0.

## Try it on your own things

Start with this repository:

```sh
target/release/disk-usage disk-usage
```

Then a folder you know:

```sh
target/release/disk-usage ~/Programming
```

It reads the names, sizes and block counts of files, never what is in them. It writes no file, changes nothing and starts no other program, so there is nothing to undo. To check a number, compare the first column with `du`:

```sh
target/release/disk-usage -k -n 0 disk-usage | head -1
du -sk disk-usage
```

On a folder that changes in between, the two can differ.

For this walkthrough it ran on the demo folder, on generated trees, on this repository and once on `~/Programming`. There the screen came after about 20 s and `q` ended it, but nobody compared the numbers with `du`. The walkthrough did not try it on your home folder, on `/`, on iCloud Drive or on a network disk. The report names snapshots, network disks, iCloud placeholders and trees that change during the scan as not tested. In your home folder macOS may ask whether the terminal may open protected folders. If you say no, they are counted as not read.

## What is not there

- **It does not delete.** That is on purpose.
- **"Frees at least" can be far too low.** Clones that all lie in the folder you look at show 0, although deleting them together frees their blocks. Snapshots, such as those of Time Machine, are not known to it: they can hold blocks that it promises.
- **On `/`** a file may be met twice, and the freed number could then be too high.
- **A folder full of files whose clones are gone** takes about 1.6 times as long as `dust`, by an early measurement.
- **No import into `ncdu` was tried,** since it is not installed here.
- **A path wider than the window is cut at its end,** so in a narrow pane you may not see in which folder you are. The last cell then shows the last letter of the path, as in the pictures of step 15. This is a defect and it is not fixed.
- **There is no search, no filter, no rescan key and no colour setting.**
- **Only you can judge the look:** the glow under ph's shader, the movement, and whether neon only for the path, the line, the bars and the keys is right.

## If something looks wrong

The checks are in `check`. This one command builds the program and compares it with `du`, `gdu` and `dust`:

```sh
make -C disk-usage test
```

It was not run for this walkthrough. The last run before this page had 49 of 49 checks pass, in about 7 minutes on a busy Mac. `make -C disk-usage soak` and `make -C disk-usage holdout` were not run either: the first compares 10,000 random trees, the second runs checks that the builders never read. `REPORT.md` has their results but no time for a run.

Read `.github/adrs/001-disk-usage/adrs/ADR-001-what-the-numbers-mean.md` first when a number looks wrong, and `.github/adrs/001-disk-usage/adrs/ADR-002-the-program.md` beside it when the screen or an option does. In the code the numbers come from `src/scan.rs` and the screen from `src/screen.rs`.

The pictures come from `python3 docs/walkthrough/render.py`, which makes the demo first.
