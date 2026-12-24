# Forbidden dependencies

What this project may not borrow, so the run cannot import the hard part instead of building it. `make lint` enforces it.

- **Crates.** Only `libc`. That rules out the walkers (`walkdir`, `jwalk`, `ignore`), the tools themselves (`du-dust`, `dua-cli`, `parallel-disk-usage`), size and clone helpers, and terminal frameworks.
- **System walkers.** `fts`, `ftw` and `nftw` do the walk for us.
- **Other programs.** The product never starts one, so it cannot ask `du`. The checks may.
- **Deleting and writing.** The product has no call that removes, renames, creates or writes a file.
