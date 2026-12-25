# Walkthrough learnings

A reader who did not write the page follows it in zsh in a fresh local clone.

- 2026-12-25. All 16 steps and the set-up work as written, and all pictures show the words and numbers the reader gets. The gaps are in the words around them.
- 2026-12-25. The owner's `cat` is an alias for `bat`. The lists come out narrower than in the pictures, which come from `bash`. Try a page in the shell of its reader.
- 2026-12-25. Step 1 leaves an amber line in the shell, and the page called left colours broken. The page now says what the line is and that `q` ends every screen.
- 2026-12-25. Starting again with the disk of step 8 attached empties the demo folder and stops with `Resource busy`, and `demo.sh` then repeats the advice that failed. The page now says to detach first, and the script points to the page.
- 2026-12-25. With the disk attached the other steps show about 41000 KB more. Step 8 now says so. A second run of step 8 gives the same numbers, and step 9 without step 8 only prints errors.
- 2026-12-25. By length `hole.img` still shows 16K in the second column, which the line 'Broken' of step 3 seemed to call wrong. It now names the column.
- 2026-12-25. The program shows `▲ 1 not read` in every folder, also in one that was read in full, beside sizes of that folder only. The page explains it. The program is not changed.
- 2026-12-25. `du -sh` says 90M where the program says 91M, since the program rounds up as `gdu -h` does. The page now says so.
- 2026-12-25. The size of this repository in the text is not that of a fresh clone, which is about 103000 KB. The page now gives both.
- 2026-12-25. `make speed` once, at a load of 81: ratio 0.83, 66 seconds with building the tree. The page says 0.84 and about a minute.
- 2026-12-25. Not tried: the clone from GitHub, `~/Programming`, the glow in a real ph pane, the turning mark during a scan, `make test`, `make soak` and `make holdout`.

Another reader, who did not write the page either, pastes every block with absolute paths into its own fresh zsh, started in `/`.

- 2026-12-25. 24 of the 25 blocks run in the order of the page and pass, each pasted as one bracketed paste into the owner's own zsh set-up. The 25th, `make test`, was only looked at with `make -n`.
- 2026-12-25. No block needs an earlier one. Every block that uses the demo passes after the demo is thrown away. The speed block ran once, without its tree, and the block on the owner's Programming folder ran once.
- 2026-12-25. The nine screens of steps 1, 2, 3, 6 and 15 are the same as their pictures, byte for byte. The lists differ from theirs only in inode numbers, times, speeds and the disk's own 4 KB.
- 2026-12-25. Step 9 works with the disk of step 8 still attached, and so do step 1 and the remove command. `demo.sh` detaches the old disk first.
- 2026-12-25. Three picture texts still had paths from `tmp`, and the page still said that nobody had tried the Programming folder. Both are corrected.
- 2026-12-25. `make speed` once, at a load of 14 to 28: ratio 0.83, about a minute with building the tree. The page says 0.81.
- 2026-12-25. Not tried: `make test`, `make soak`, `make holdout`, the glow in a real ph pane, and the turning mark, which this reader did not catch.
