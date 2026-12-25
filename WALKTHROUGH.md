# Walkthrough

## What it is

disk-usage shows what fills a folder, in the terminal, on macOS. You walk through the folders with the arrow keys, or you get a plain list or JSON for a script. Beside the size of each file and folder stands what a delete frees at least, because on a Mac two files can share their blocks and then a delete gives back less than `du` suggests. Its sizes are checked against `/usr/bin/du`, GNU `du` and `dust`, and the freed space against real deletes on a test disk. It never deletes anything.

## How it is built

![Diagram: the folder on disk goes to the scan, then to one pass that adds up, then to the screen or the list. The JSON comes straight from the scan.](docs/walkthrough/00-architecture.svg)

*A drawing, made by `docs/walkthrough/render.py`. All other pictures are captures.*

One Rust program, with `libc` as its only dependency. Eight threads share one stack of folders. Each reads a folder with `getattrlistbulk`, which gives many entries in one call. Then one pass walks the result in listing order, adds up every folder and charges a file with several names to the first one, as `du` does. The screen and the list show that result. The JSON takes the entries before the pass, since its format wants each item's own size.

All state is in memory and ends with the program. Walking does not read the disk again, so the screen shows the moment of the scan. There is no cache, no settings file, no background process and no delete key.
