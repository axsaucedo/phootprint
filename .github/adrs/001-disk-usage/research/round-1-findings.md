# Round 1 findings

Run: 2026-12-24-disk-usage. Details are in [reference](spikes/reference.md), [frees](spikes/frees.md) and [speed](spikes/speed.md).

**Held.** BSD `du`, GNU `du` and `dust` agree on the space of a folder, on every tree tried. Length as GNU gives it is one clear sentence. A small Rust program with only `libc` beats `dust`.

**Broke.**

- The page says "you can see what deleting would really free". No rule built on per-file fields gives that number exactly. Counting a group of clones once when all are inside promises 50 MB where a delete frees 10, because a changed copy outside can still hold the blocks and nothing on the file says so. The sum of private sizes never promises too much. The honest version is "frees at least".
- Asking every file for its private size costs 2.5 times `dust`. Asking only files that may share blocks costs 0.7 times.
- `dust` is a reference for totals only. It charges hard links to other folders than `du`, follows a link given as the argument and exits 0 on unreadable folders.

**Settled between two spikes.** The speed spike could not tell whether a file with a resource fork frees its space or the smaller private size the kernel gives. The frees spike has the answer: a real delete frees all of it. So for a file that cannot share blocks, its space is the better number.

**Known limit.** The "may share blocks" flag stays on after the clones are gone. A tree with 100,000 such files takes 1.6 times `dust`.

No second round is needed. What is left open does not change a decision: snapshots, network disks and firmlinks.
