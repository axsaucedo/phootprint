# Phase 3 learnings

- 2026-12-24. `make lint` forbids the word `extern` and `libc::write`, so the product cannot have a signal handler. A kqueue hears signals without one, and also those that are ignored.
- 2026-12-24. macOS adds PENDIN to the terminal modes when raw mode ends, until the next read. Restoring with a flush (`TCSAFLUSH`) avoids it, and keys typed right after `q` are lost.
- 2026-12-24. That flush waits until all output is read. It comes before the last output, or a check that waits for the end without reading would hang.
- 2026-12-24. macOS cuts a pseudo terminal off when the program that owns it as controlling terminal ends. The modes can then not be read, and a read never stops saying "end of file". The checks do not make it the controlling terminal, and send SIGWINCH themselves. That the system sends it was seen by hand.
- 2026-12-24. The first start of a new build took more than 10 seconds. The checks wait up to 60.
- 2026-12-24. A redraw left unread after a lone Escape made the next check read an old screen now and then. A breakage that had nothing to do with that check is what showed it.
- 2026-12-24. The check of the keys missed a broken "the folder just left is selected", because that folder was always the first row. Only the random walk caught it. The check now leaves a folder that is not first.
- 2026-12-24. `hdiutil attach` once took more than 120 seconds while another worker used images too. The check then left the image attached, although its file was gone, and it had to be detached by hand.
