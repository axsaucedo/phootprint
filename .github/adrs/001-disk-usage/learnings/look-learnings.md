# Look learnings

- 2026-12-25. A line cannot be cleared after a name that the terminal cuts. With wrap off the cursor stays on the last cell, and the code that clears the rest takes that letter. So the rest is cleared first and the name written after it, inside the synchronised update.
- 2026-12-25. ADR-002 names the three colours of the turn and not what lies between them. phactory eases from one to the next (`cycle` in its `src/look.rs`), so the program does too.
- 2026-12-25. A screen that moves draws many times for one key, so "one key, one redraw" no longer tells a check when to look. The random walk looks again at every redraw until the state is right. The other checks wait until nothing comes for 150 ms.
- 2026-12-25. What must glow is easy to check, and so is what must not come near it. phactory's own rule (`near_neon`) is in the check. The fading ground of the selection passes through darker purples and stays clear of it.
- 2026-12-25. No check covers that a key in the middle of a motion goes on from the picture on the screen. The checks see that it is taken at once and that the end is right. A jump would only be seen by eye.
- 2026-12-25. Six breakages by hand were each caught: neon one step off, colours that turn by column only, a last picture that is not drawn, a motion that starts from nothing, bars as shares of the largest entry, and errors in colour in a pipe.
