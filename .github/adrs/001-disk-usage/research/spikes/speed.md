# Spike 3: speed

Run: 2026-12-24-disk-usage. The program, the generator and the raw output are thrown away; this page is what stays.

**Answer.** The mark is met, but not by the planned program. Asking every file for its private size takes 2.5 to 2.6 times as long as `dust`, with either system call. `getattrlistbulk` per folder, with a second call for private size only on files that may share blocks, takes 0.67 to 0.69 times as long. That shortcut has one known bad case, see "Where it still misses".

## What was run

- **Machine.** M1 Max, 8 fast and 2 slow cores, macOS 27.3, APFS, Rust 1.95, release build, `libc` 0.2.192 and std threads only.
- **Tree.** 213,163 entries below the root: 16,232 folders and 196,931 others, 1,300,956 KiB. Depth up to 14, largest folder about 12,000 files, median file about 1.6 KB. It has 11,880 clones, 1,962 hard links and 2,000 symbolic links. 22,361 files have a clone count above 1.
- **Reference.** `dust -b -c -P -o kib` 1.2.4, output to a file.
- **Method.** One warm-up each, then turn by turn with a rotating order. Time is wall time around the whole process, so ours includes adding up the folders but no sorting or list.
- **Correctness.** Each way of scanning gives 1,300,956, the same as `du -sk`, `gdu -sk` and `dust`. Device, inode, blocks and length equal `lstat` on every entry; link count equals it on every entry except folders. The ways that return all three clone fields agree on them.

## Final series

20 rounds each, 8 threads, milliseconds. Load average (1 min) is 24 to 21 in the first series and 24 to 23 in the repeat. The other workers were busy throughout.

| Program | Median | Range | To dust | Repeat median | Range | To dust |
|---|---|---|---|---|---|---|
| `dust` | 528 | 501-628 | 1.00 | 532 | 501-634 | 1.00 |
| one call per file, all fields | 1373 | 1287-1691 | 2.60 | 1361 | 1303-1515 | 2.56 |
| bulk, all fields | 1339 | 1194-1454 | 2.53 | 1329 | 1251-1477 | 2.50 |
| **bulk, private size only where needed** | **363** | 329-386 | **0.69** | **358** | 340-414 | **0.67** |
| bulk, clone id, count and flags, no private size | 368 | 325-411 | 0.70 | 356 | 331-404 | 0.67 |
| bulk, no clone fields | 316 | 294-388 | 0.60 | 313 | 297-345 | 0.59 |

One call per file without the clone fields has medians of 529 and 587 in two earlier, noisier series (0.92 and 1.04 times `dust`). So one call per file would do if private size were not needed.

## What the clone fields cost

Private size is nearly all of it: about 1 second. Clone id, clone count and the extra flags together add about 50 ms. More threads do not help private size: one call per file with all fields is fastest at 4 threads (1174 ms) and slower at 8 (1409 ms) and 16 (1552 ms). That looks like a lock in the kernel, which we did not trace.

## The rule for private size

Ask the bulk call for `ATTR_CMNEXT_EXT_FLAGS` too, then for each regular file:

1. `EF_MAY_SHARE_BLOCKS` is off: private size is the space of the file.
2. The clone count is above 1: private size is 0, a full clone owns nothing.
3. Otherwise: one `getattrlistat` for the private size.

This gives the same value as asking for every file, on the big tree and on a small one with a full clone, a clone changed in part, a clone whose partner is deleted, a cloned compressed file and a hard link. One difference is known: for a file with a 60 KB resource fork the kernel's private size is 60 KB less than its space, and rule 1 gives the full space. Which one a delete frees is not tested. Rule 1 also ignores snapshots, as the proposal does.

## Where it still misses

**The flag stays on after the clones are gone.** We cloned half of the tree and deleted the copy. About 100,000 files then fall under rule 3, and the scan takes 870 ms (840-918) against 537 for `dust`, 1.62 times, over 10 rounds. Without private size the same tree takes 379 ms, 0.71 times. On a folder made only of clones (106,330 entries) asking on the flag alone takes 1.45 times `dust`. Rule 2 removes those calls, but was added later and not timed there.

If real folders look like that, scan without private size, show the result, and fill in rule 3 afterwards. The scan itself then stays at about 0.7.

## Threads

8 threads. With rules 1 and 3, 15 rounds, load 21 to 39, medians for 2, 3, 4, 6, 8 and 10 threads are 921, 731, 629, 540, 488 and 470 ms, with `dust` at 590. 10 is within the noise of 8, and 8 is the number of fast cores.

## Structure

One stack of folders behind a mutex, with a condition variable and a count of busy workers. A worker pops a folder, reads it without the lock, keeps its entries in its own list, and pushes the subfolders in one go. The scan ends when the stack is empty and nobody is busy. A folder gets its number when it is pushed, so a parent always has a lower number than its children, and one backward pass adds up the totals. Hard links are counted once in that single-threaded step.

```rust
let mut g = q.lock().unwrap();
loop {
    if let Some((path, id)) = g.dirs.pop() {
        g.busy += 1;
        drop(g);
        read_bulk(&path, id, &q, &cv, &mut out, &mut errs, &mut buf); // pushes subfolders, notify_all
        g = q.lock().unwrap();
        g.busy -= 1;
    } else if g.busy == 0 {
        cv.notify_all();
        return (out, errs);
    } else {
        g = cv.wait(g).unwrap();
    }
}
```

## Traps for the build

- `FSOPT_PACK_INVAL_ATTRS` does not pack both the folder and the file group. A record has one or the other, so with link count, space and length asked in both, the layout is the same.
- Use `ATTR_FILE_DATALENGTH` for length. `ATTR_FILE_TOTALSIZE` includes the resource fork and differs from `st_size`.
- For a mounted disk the bulk call returns the folder underneath, as its manual says. Staying on one disk needs a check on the opened folder. Not tested here.
