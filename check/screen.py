"""Drives the screen in a pseudo terminal: sends keys and reads the last full redraw.

Adds its checks to those of checks.py, which runs and counts them.
"""

import contextlib
import fcntl
import os
import pty
import random
import re
import select
import signal
import struct
import subprocess
import termios
import time

import tree
from checks import PROGRAM, by_path, check, escape, kilobytes, ours, rows, run

# A redraw starts with wrap off, cursor home and clear, and ends with wrap on.
START, END = "\x1b[?7l\x1b[H\x1b[2J", "\x1b[?7h"
OPEN, CLOSE = "\x1b[?1049h", "\x1b[?1049l"
UP, DOWN, RIGHT, LEFT = (("\x1b[" + c, "\x1bO" + c) for c in "ABCD")
IN, OUT = ("\r", "\n", *RIGHT), ("\x7f", "\x08", *LEFT)


class Screen:
    def __init__(self, *args, lines=24, columns=80, cwd=None):
        self.out, self.lines = b"", lines
        self.terminal, self.inside = pty.openpty()
        self.resize(lines, columns)
        self.modes = termios.tcgetattr(self.inside)
        # Not as its controlling terminal: macOS cuts that off when the program ends, and the modes are gone.
        io = {"stdin": self.inside, "stdout": self.inside, "stderr": self.inside}
        self.program = subprocess.Popen([PROGRAM, *args], cwd=cwd, start_new_session=True, **io)

    def __enter__(self):
        try:
            self.wait_for(1)
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        self.program.kill()
        self.program.wait()
        os.close(self.terminal)
        os.close(self.inside)

    def text(self):
        return os.fsdecode(self.out)

    def read(self, seconds):
        if select.select([self.terminal], [], [], seconds)[0]:
            self.out += os.read(self.terminal, 1 << 16)
            return True
        return False

    def wait_for(self, redraws):
        # The first start of a new build can take the system more than 10 seconds.
        end = time.time() + 60
        while self.out.count(END.encode()) < redraws:
            ended = self.program.poll() is not None
            if not self.read(0.05):
                assert not ended, f"it ended with {self.program.returncode}: {self.text()[-300:]!r}"
                assert time.time() < end, f"no redraw after 60 seconds, the last output is {self.text()[-300:]!r}"

    def send(self, *keys):
        for key in keys:
            before = self.out.count(END.encode())
            os.write(self.terminal, key.encode())
            self.wait_for(before + 1)

    def resize(self, lines, columns):
        """Nobody presses a key. The signal is the one the system sends to a program in its own terminal."""
        self.lines = lines
        before = self.out.count(END.encode())
        fcntl.ioctl(self.terminal, termios.TIOCSWINSZ, struct.pack("HHHH", lines, columns, 0, 0))
        if before:
            self.program.send_signal(signal.SIGWINCH)
            self.wait_for(before + 1)

    def end(self, key=None, number=None):
        """Ends it with a key or a signal. Gives the exit code and what the terminal shows afterwards."""
        if key:
            os.write(self.terminal, key.encode())
        else:
            self.program.send_signal(number)
        end = time.time() + 10
        while self.program.poll() is None:
            self.read(0.02)
            assert time.time() < end, "it does not end"
        while self.read(0):
            pass
        assert CLOSE in self.text(), "the alternate screen stays open"
        return self.program.returncode, self.text().rsplit(CLOSE, 1)[1].replace("\r\n", "\n")

    def frame(self):
        text = self.text()
        assert text.index(OPEN) < text.index(START), "it draws before the alternate screen is open"
        text = text[: text.rindex(END)]
        lines = text[text.rindex(START) + len(START) :].split("\r\n")
        assert len(lines) <= self.lines, f"{len(lines)} lines on a terminal of {self.lines}"
        assert not re.search(r"[\x00-\x1f\x7f-\x9f]", "".join(lines)), f"control characters: {lines}"
        return lines

    def view(self):
        """The two lines on top, then (size, frees, name) of each row, and the name of the selected one."""
        path, sums, *lines = self.frame()
        found = [re.fullmatch(r"([> ]) *([\d.]+[KMGTPE]?) +([\d.]+[KMGTPE]?) (.+)", line) for line in lines]
        assert all(found), f"not a row: {lines}"
        selected = [m[4] for m in found if m[1] == ">"]
        assert len(selected) == (1 if lines else 0), f"{len(selected)} rows are selected: {lines}"
        return path, sums, [m.groups()[1:] for m in found], selected[0] if selected else None

    def names(self):
        return [name for _, _, name in self.view()[2]]


def inside(folder, sizes):
    """What the screen must show of a folder: (size, name) from the reference, largest first."""
    # What cannot be read or searched is shown empty.
    names = os.listdir(folder) if os.access(folder, os.R_OK | os.X_OK) else []
    paths = {name: os.path.join(folder, name) for name in names}
    # The reference has no row for a later hard link, nor du for a closed folder. checks.py checks that.
    names.sort(key=lambda n: (-sizes.get(paths[n], 0), os.fsencode(n)))
    slash = {n: "/" if os.path.isdir(p) and not os.path.islink(p) else "" for n, p in paths.items()}
    return [(kilobytes(sizes.get(paths[n], 0)), escape(n) + slash[n], n) for n in names]


@check("the screen: a random walk in and out shows the rows of one du -ak, and of gdu after s", "program", True)
def walk(root):
    space = {p: int(size) * 1024 for size, p in rows(run("du", "-ak", root)[1], root)}
    length = {p: int(size) for size, p in rows(run("gdu", "-a", "--apparent-size", "-B1", root)[1], root)}
    # The same tree gives the same walk.
    r = random.Random(len(space) * 1000003 + sum(length.values()))
    lines = r.choice((4, 7, 12, 60))
    measures = [("space", space), ("length", length)]
    # The folders from the start to the one in view, and the selected name.
    at, keys = [root], []
    selected = next((n for _, _, n in inside(root, space)), None)
    with Screen("-k", root, lines=lines) as screen:
        for _ in range(40):
            word, sizes = measures[0]
            want = inside(at[-1], sizes)
            path, sums, got, marked = screen.view()
            where = f"{at[-1]!r} after {keys}"
            assert path == escape(at[-1]), f"line 1 is {path!r} in {where}"
            total = kilobytes(sizes.get(at[-1], 0))
            assert re.match(rf"{word} {total}, frees at least \d+(, \d+ not read)?$", sums), f"{sums!r} is not {word} {total} in {where}"
            names = [n for _, _, n in want]
            assert marked == (want[names.index(selected)][1] if want else None), f"{marked!r} is selected, not {selected!r}, in {where}"
            got = [(size, name) for size, _, name in got]
            want = [(size, name) for size, name, _ in want]
            assert len(got) == min(len(want), lines - 2), f"{len(got)} of {len(want)} rows on {lines} lines in {where}"
            first = want.index(got[0]) if got else 0
            assert got == want[first : first + len(got)], f"{got} is not {want} in {where}"

            key = r.choice(r.choices((UP, DOWN, IN, OUT, ("s",)), (15, 35, 30, 12, 8))[0])
            keys.append(key)
            screen.send(key)
            here = names.index(selected) if names else 0
            if key in UP and names:
                selected = names[max(here - 1, 0)]
            elif key in DOWN and names:
                selected = names[min(here + 1, len(names) - 1)]
            elif key in IN and names:
                path = os.path.join(at[-1], selected)
                if os.path.isdir(path) and not os.path.islink(path):
                    at.append(path)
                    selected = next((n for _, _, n in inside(path, sizes)), None)
            elif key in OUT and len(at) > 1:
                selected = os.path.basename(at.pop())
            elif key == "s":
                measures.reverse()
        assert screen.end("q")[0] == run("du", "-ak", root)[0], "the exit code is not that of du"


@check("the screen: sizes for people and -l, as gdu -ah, and -n changes nothing", "program")
def screen_human(work):
    for i, size in enumerate((0, 1, 1023, 5000, 11111, 1200000, 5 << 20)):
        tree.write(f"{work}/{i}", size)
    for options, reference, word in (([], [], "space"), (["-l", "-n", "2"], ["--apparent-size"], "length")):
        want = by_path(rows(run("gdu", "-ah", *reference, work)[1], work))
        with Screen(*options, work) as screen:
            _, sums, got, _ = screen.view()
        assert sums.startswith(f"{word} {want.pop(work)}, frees at least "), sums
        assert {f"{work}/{name}": size for size, _, name in got} == want, f"{got} is not {want}"


@check("the screen: both numbers of a folder are those of its row in the list", "ours")
def same_as_list(work):
    os.makedirs(f"{work}/a/b")
    tree.write(f"{work}/a/one", 50000)
    os.link(f"{work}/a/one", f"{work}/a/b/two")
    tree.write(f"{work}/a/b/three", 9000)
    tree.clone(f"{work}/a/b/three", f"{work}/four")
    listed = {path: (size, frees) for size, frees, path in (x.split("\t") for x in ours("-k", work)[1].splitlines())}
    with Screen("-k", work) as screen:
        for folder in (work, f"{work}/a", f"{work}/a/b"):
            path, sums, got, _ = screen.view()
            assert (path, sums) == (folder, "space {}, frees at least {}".format(*listed[folder])), (path, sums)
            for size, frees, name in got:
                assert (size, frees) == listed[f"{folder}/{name.rstrip('/')}"], f"{name}: {size} {frees}"
            names = screen.names()
            screen.send(*[DOWN[0]] * next((i for i, name in enumerate(names) if name.endswith("/")), 0), IN[0])


@check("the screen: arrows in both forms, Enter, Backspace, s and a lone Escape", "ours")
def keys(work):
    os.makedirs(f"{work}/big/deep")
    tree.write(f"{work}/big/deep/file", 90000)
    tree.write(f"{work}/hole", 10, 50 << 20)
    tree.write(f"{work}/middle", 50000)
    with Screen(work) as screen:

        def now(path, selected):
            got = screen.view()
            assert (got[0], got[3]) == (work + path, selected), f"{got} is not {path!r} with {selected!r}"

        now("", "big/")
        assert screen.names() == ["big/", "middle", "hole"], screen.names()
        for up, down in zip(UP, DOWN):
            screen.send(up)
            now("", "big/")
            screen.send(down)
            now("", "middle")
            screen.send(down, down)
            now("", "hole")
            screen.send(up, up)
            now("", "big/")
        screen.send(DOWN[0], DOWN[0])
        for key in IN:  # on a file
            screen.send(key)
            now("", "hole")
        screen.send("s")
        assert screen.names() == ["hole", "big/", "middle"], screen.names()
        now("", "hole")
        screen.send(DOWN[0], IN[0], OUT[0])
        now("", "big/")  # not the first row
        screen.send("s")
        now("", "big/")
        for go_in, go_out in zip(IN, OUT):
            screen.send(go_in)
            now("/big", "deep/")
            screen.send(go_in)
            now("/big/deep", "file")
            screen.send(go_out)
            now("/big", "deep/")
            screen.send(go_out)
            now("", "big/")
            screen.send(go_out)  # stops at the start
            now("", "big/")
        # A lone Escape, then a key that must still work. The other keys of a keyboard do nothing.
        screen.send("\x1b")
        now("", "big/")
        for other in ("x", "A", "\x1b[5~", "\x1b[H", "\x1bOP", "\t"):
            screen.send(other)
            now("", "big/")
        screen.send(DOWN[0])
        now("", "middle")
        assert screen.end("q") == (0, ""), "q does not end it quietly"


@check("the screen: the list scrolls and keeps the selected line in view", "ours")
def scroll(work):
    for i in range(50):
        tree.write(f"{work}/{i:02}", 0)
    with Screen(work, lines=12) as screen:
        for step in [*range(1, 50), *range(48, -1, -1)]:
            screen.send(DOWN[0] if step > int(screen.view()[3]) else UP[0])
            names = screen.names()
            assert screen.view()[3] == f"{step:02}", f"{screen.view()[3]} is selected, not {step}"
            assert names == [f"{int(names[0]) + i:02}" for i in range(10)], names


@check("the screen: what cannot be read is counted in line 2 and named after q, as du", "program")
def screen_unreadable(work):
    os.makedirs(f"{work}/open")
    tree.write(f"{work}/open/file", 5000)
    for name in ("closed", "open/closed\n"):
        os.mkdir(f"{work}/{name}")
        tree.write(f"{work}/{name}/file", 5000)
        os.chmod(f"{work}/{name}", 0)
    code, _, err = run("du", "-ak", work)
    assert (code, err.count("Permission denied")) == (1, 2), err
    want = err.replace("closed\n:", "closed" + escape("\n") + ":").replace("du: ", "disk-usage: ")
    for key in ("q", "\x03"):
        with Screen(work) as screen:
            assert screen.view()[1].endswith(", 2 not read"), screen.view()[1]
            screen.send(IN[0])
            assert screen.view()[1].endswith(", 2 not read"), screen.view()[1]
            got = screen.end(key)
        assert (got[0], sorted(got[1].splitlines())) == (code, sorted(want.splitlines())), f"{got}, du says {err!r}"
    os.chmod(f"{work}/closed", 0o755)
    os.chmod(f"{work}/open/closed\n", 0o755)


@check("the screen: control characters in names and in the path are escaped", "ours")
def screen_escapes(work):
    folder = "a\nb\x1b[2J\x85\xe9"
    os.mkdir(f"{work}/{folder}")
    tree.write(f"{work}/{folder}/\r\x7f", 1)
    with Screen(work) as screen:
        assert screen.names() == [escape(folder) + "/"], screen.names()
        screen.send(IN[0])
        assert screen.view()[0] == f"{work}/{escape(folder)}", screen.view()[0]
        assert screen.names() == ["\\u{d}\\u{7f}"], screen.names()


@check("the screen: a new size redraws by itself, and no size is too small", "ours")
def sizes(work):
    for i in range(30):
        tree.write(f"{work}/{i:02}", 0)
    with Screen(work, lines=12) as screen:
        screen.send(*DOWN * 10)
        for lines, columns in ((8, 80), (40, 100), (3, 5), (2, 80), (1, 1), (5, 1), (12, 80)):
            screen.resize(lines, columns)
            for key in ("", DOWN[0], UP[0]):
                if key:
                    screen.send(key)
                assert len(screen.frame()) == min(32, lines), f"{len(screen.frame())} lines at {lines}x{columns}"
                if lines > 2:
                    want = "21" if key == DOWN[0] else "20"
                    assert screen.view()[3] == want, f"{screen.view()[3]} is selected at {lines}x{columns}"
    # A terminal that does not know its size.
    with Screen(work, lines=0) as screen:
        screen.lines = 24
        assert len(screen.names()) == 22, screen.names()


@check("the screen: q, Ctrl-C and the signals give the terminal back as it was", "system")
def modes(work):
    os.mkdir(f"{work}/folder")
    ways = {"q": 0, "\x03": 0, signal.SIGTERM: -signal.SIGTERM, signal.SIGINT: -signal.SIGINT}
    for way, code in ways.items():
        with Screen(work) as screen:
            assert termios.tcgetattr(screen.inside) != screen.modes, "the modes do not change, so this check sees nothing"
            screen.send(IN[0])
            got = screen.end(**{"key" if isinstance(way, str) else "number": way})
            assert got == (code, ""), f"{way!r}: {got}"
            assert termios.tcgetattr(screen.inside) == screen.modes, f"{way!r}: other modes than before"
            for on, off in (OPEN, CLOSE), ("\x1b[?25l", "\x1b[?25h"), ("\x1b[?7l", END):
                assert screen.text().rfind(on) < screen.text().rfind(off), f"{way!r} leaves {on!r} on"


@check("the screen opens only for a folder, with a terminal on both sides", "ours")
def only_there(work):
    tree.write(f"{work}/file", 5000)
    want = ours("-k", work)[1]
    outside, terminal = pty.openpty()
    with contextlib.closing(os.fdopen(outside, "rb", 0)), contextlib.closing(os.fdopen(terminal, "wb", 0)):
        # Keys from a terminal and the list to a pipe, then the other way round.
        p = subprocess.run([PROGRAM, "-k", work], stdin=terminal, stdout=subprocess.PIPE, timeout=10)
        assert os.fsdecode(p.stdout) == want, p.stdout
        for path in (work, f"{work}/file"):
            keys_from = subprocess.DEVNULL if path == work else terminal
            p = subprocess.run([PROGRAM, "-k", path], stdin=keys_from, stdout=terminal, timeout=10)
            got = os.fsdecode(os.read(outside, 1 << 16)).replace("\r\n", "\n")
            assert (p.returncode, got) == (0, ours("-k", path)[1]), got
        # The export is the same on a terminal, but for the time.
        p = subprocess.run([PROGRAM, "--json", work], stdin=terminal, stdout=terminal, timeout=10)
        got = os.fsdecode(os.read(outside, 1 << 16)).replace("\r\n", "\n")
        same = [re.sub(r'"timestamp":\d+', "", text) for text in (got, ours("--json", work)[1])]
        assert p.returncode == 0 and same[0] == same[1], got
