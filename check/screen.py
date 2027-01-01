"""Drives the screen in a pseudo terminal: sends keys and reads the last full redraw, with its colours.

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

# A redraw is one synchronised update: wrap off and cursor home at its start, plain colours and wrap on at its end.
START, END = "\x1b[?2026h\x1b[?7l\x1b[H", "\x1b[0m\x1b[?7h\x1b[?2026l"
OPEN, CLOSE = "\x1b[?1049h", "\x1b[?1049l"
UP, DOWN, RIGHT, LEFT = (("\x1b[" + c, "\x1bO" + c, letter) for c, letter in zip("ABCD", "kjlh"))
IN, OUT = ("\r", "\n", *RIGHT), ("\x7f", "\x08", *LEFT)
EIGHTHS = " ▏▎▍▌▋▊▉█"


# phactory's two neon colours, as ADR-002 gives them. Its shader lights exactly these.
NEON, DEEP = (184, 44, 255), (55, 13, 77)
PICKED, GROUND = (50, 34, 77), (13, 2, 20)
CHOSEN, NAME, QUIET, AMBER, RED = (230,) * 3, (176, 176, 186), (150,) * 3, (255, 176, 32), (255, 92, 108)


def turning(place):
    """ADR-002: purple, blue, hot pink and back, one turn in 56 cells. phactory eases between two of them."""
    stops = [(168, 112, 255), (0, 176, 255), (255, 94, 135)]
    k = place % 56 / 56 * 3
    u = k % 1
    u = u * u * (3 - 2 * u)
    return tuple(a + (b - a) * u for a, b in zip(stops[int(k)], stops[(int(k) + 1) % 3]))


def like(colour, want):
    return colour is not None and all(abs(a - b) <= 1 for a, b in zip(colour, want))


def near_neon(colour):
    """What phactory takes for neon: a colour less than 10 of 255 from the hue at its own brightness (near_neon there)."""
    along = sum(c * h / 317 for c, h in zip(colour, NEON))
    r, g, b = colour
    far = sum((c - along * h / 317) ** 2 for c, h in zip(colour, NEON)) ** 0.5
    return b > 30 and r > 20 and g < r and far < 10 * max(along / 317, 0.35)


def painted(text):
    """Lines of (character, colour, ground), with a last one of no character for the ground of the rest of the line."""
    colour = ground = None
    lines = []
    for line in text.split("\r\n"):
        cells, rest = [], None
        for codes, letter, character in re.findall(r"\x1b\[([\d;]*)([A-Za-z])|(.)", line, re.S):
            if letter == "K":
                rest = ground
            elif not letter:
                cells.append((character, colour, ground))
            else:
                assert letter == "m", f"an unknown code {codes}{letter} in {line!r}"
                n = [int(x) for x in codes.split(";")]
                while n:
                    if n[0] in (38, 48):
                        assert n[1] == 2 and len(n) >= 5, f"not a colour: {codes}"
                        colour, ground = (tuple(n[2:5]), ground) if n[0] == 38 else (colour, tuple(n[2:5]))
                        n = n[5:]
                    else:
                        assert n[0] in (0, 39, 49), f"another attribute: {codes}"
                        colour, ground = None if n[0] != 49 else colour, None if n[0] != 39 else ground
                        n = n[1:]
        lines.append([*cells, ("", None, rest)])
    return lines


def plain(text):
    return re.sub(r"\x1b\[[\d;]*m", "", text)


def surroundings(pane):
    """The variables for the program, in a pane of ph or not. They are handed on and never shown."""
    others = {name: value for name, value in os.environ.items() if name != "PH_PANE"}
    return {**others, "PH_PANE": "1"} if pane else others


class Screen:
    def __init__(self, *args, lines=24, columns=80, cwd=None, pane=False):
        self.out, self.lines, self.columns = b"", lines, columns
        self.terminal, self.inside = pty.openpty()
        self.resize(lines, columns)
        self.modes = termios.tcgetattr(self.inside)
        # Not as its controlling terminal: macOS cuts that off when the program ends, and the modes are gone.
        io = {"stdin": self.inside, "stdout": self.inside, "stderr": self.inside}
        self.program = subprocess.Popen([PROGRAM, *args], cwd=cwd, env=surroundings(pane), start_new_session=True, **io)

    def __enter__(self):
        try:
            self.wait_for(1)
            self.settle()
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

    def settle(self, seconds=0.15):
        """Reads until nothing comes any more, so to the end of a motion."""
        while self.read(seconds):
            pass

    def send(self, *keys):
        for key in keys:
            before = self.out.count(END.encode())
            os.write(self.terminal, key.encode())
            self.wait_for(before + 1)
            self.settle()

    def soon(self, look):
        """Looks again at every redraw, until it is right or nothing more comes."""
        while True:
            try:
                return look()
            except AssertionError:
                if not self.read(1):
                    raise

    def resize(self, lines, columns):
        """Nobody presses a key. The signal is the one the system sends to a program in its own terminal."""
        self.lines, self.columns = lines, columns
        before = self.out.count(END.encode())
        fcntl.ioctl(self.terminal, termios.TIOCSWINSZ, struct.pack("HHHH", lines, columns, 0, 0))
        if before:
            self.program.send_signal(signal.SIGWINCH)
            self.wait_for(before + 1)
            self.settle()
            assert self.out.count(END.encode()) == before + 1, "something moves on a new size"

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

    def frames(self):
        """Every full redraw so far, and nothing is drawn outside of them."""
        text = self.text()
        assert text.index(OPEN) < text.index(START), "it draws before the alternate screen is open"
        parts = text[text.index(START) : text.rindex(END)].split(END)
        assert all(p.startswith(START) for p in parts), "it draws outside a synchronised update"
        return [part[len(START) :] for part in parts]

    def cells(self):
        return painted(self.frames()[-1])

    def frame(self):
        lines = ["".join(c[0] for c in line) for line in self.cells()]
        assert len(lines) == self.lines, f"{len(lines)} lines on a terminal of {self.lines}"
        assert not re.search(r"[\x00-\x1f\x7f-\x9f]", "".join(lines)), f"control characters: {lines}"
        return lines

    def body(self):
        """The part of the window for the entries: how many lines it has, and which is the first."""
        return (self.lines - 4, 3) if self.lines >= 8 else (max(self.lines - 2, 0), 2)

    def rows(self):
        """(mark, size, frees, bar, name) of each row. A narrow window has no bar."""
        height, first = self.body()
        lines = self.frame()[first : first + height]
        while lines and not lines[-1]:
            lines.pop()
        bar = rf"  │([{EIGHTHS}]+)│  " if self.columns >= 60 else "(   )"
        found = [re.fullmatch(rf"([▌ ]) *([\d.]+[KMGTPE]?) +([\d.]+[KMGTPE]?){bar}(.+)", line) for line in lines]
        assert all(found), f"not a row: {lines}"
        return [m.groups() for m in found]

    def view(self):
        """The two lines on top, then (size, frees, name) of each row, and the name of the selected one."""
        path, sums = self.frame()[:2]
        found = self.rows()
        selected = [name for mark, _, _, _, name in found if mark == "▌"]
        assert len(selected) == (1 if found else 0), f"{len(selected)} rows are selected: {found}"
        return path, sums, [(size, frees, name) for _, size, frees, _, name in found], selected[0] if selected else None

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

        def look():
            path, sums, got, marked = screen.view()
            where = f"{at[-1]!r} after {keys}"
            assert path == escape(at[-1]), f"line 1 is {path!r} in {where}"
            total = kilobytes(sizes.get(at[-1], 0))
            assert re.match(rf"{word} {total}, frees at least \d+(, ▲ \d+ not read)?$", sums), f"{sums!r} is not {word} {total} in {where}"
            assert marked == (listed[names.index(selected)][1] if names else None), f"{marked!r} is selected, not {selected!r}, in {where}"
            got = [(size, name) for size, _, name in got]
            want = [(size, name) for size, name, _ in listed]
            assert len(got) == min(len(want), screen.body()[0]), f"{len(got)} of {len(want)} rows on {lines} lines in {where}"
            first = want.index(got[0]) if got else 0
            assert got == want[first : first + len(got)], f"{got} is not {want} in {where}"

        for _ in range(40):
            word, sizes = measures[0]
            listed = inside(at[-1], sizes)
            names = [n for _, _, n in listed]
            # Without a wait for the motion: the state is there at once, and the next key does not wait either.
            screen.soon(look)
            key = r.choice(r.choices((UP, DOWN, IN, OUT, ("s",)), (15, 35, 30, 12, 8))[0])
            keys.append(key)
            os.write(screen.terminal, key.encode())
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
        word, sizes = measures[0]
        listed = inside(at[-1], sizes)
        names = [n for _, _, n in listed]
        screen.settle()
        screen.soon(look)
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


@check("the screen: arrows in both forms, h j k l, Enter, Backspace, s and a lone Escape", "ours")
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
        screen.send("\x1b" + DOWN[0])  # both at once, and the arrow still counts
        now("", "middle")
        assert screen.end("q") == (0, ""), "q does not end it quietly"


def place(screen):
    """The path, the selected name and the last line."""
    path, _, _, selected = screen.view()
    return path, selected, screen.frame()[-1]


def numbered(work, names):
    """Files that stand on the screen in this order."""
    for i, name in enumerate(names):
        tree.write(f"{work}/{name}", (len(names) - i) * 20000)


@check("the screen: gg and G, Ctrl-D and Ctrl-U go to the ends and by half a screen", "ours")
def far_keys(work):
    for i in range(50):
        tree.write(f"{work}/{i:02}", 0)
    steps = [("G", 49), ("G", 49), ("g", 49), ("g", 0), ("\x04", 4), ("\x04", 8), ("\x15", 4), ("\x15", 0), ("\x15", 0)]
    steps += [("G", 49), ("\x04", 49), ("\x15", 45), ("g", 45), ("k", 44), ("g", 44), ("x", 44), ("g", 44), ("g", 0)]
    with Screen(work, lines=12) as screen:  # 8 rows
        for key, want in steps:
            screen.send(key)
            assert screen.view()[3] == f"{want:02}", f"{screen.view()[3]} after {key!r}, not {want}"
        # A pause between the two, while the light still moves and after it.
        for pause in (0.05, 0.5):
            screen.send("G")
            os.write(screen.terminal, b"g")
            time.sleep(pause)
            screen.send("g")
            assert screen.view()[3] == "00", f"gg with {pause} s between"


@check("the screen: / goes to the first match while one types, Enter keeps it, Escape goes back, n and N go round", "ours", timed=True)
def search(work):
    names = "zero", "apple", "Banana", "grape", "café 日本", "a[b"
    numbered(work, names)
    os.mkdir(f"{work}/folder")
    tree.write(f"{work}/folder/pear", 200000)
    tree.write(f"{work}/folder/apricot", 9000)
    with Screen(work) as screen:

        def now(selected, foot=""):
            _, got, last = place(screen)
            assert got == selected and last.startswith(foot), f"{got!r} with {last!r}, not {selected!r} with {foot!r}"

        assert screen.names() == ["folder/", *names], screen.names()
        keys = screen.frame()[-1][:20]
        screen.send("n")
        now("folder/", "no search yet ")
        screen.send("j", "/")
        now("zero", "/ ")
        typed = [("a", "apple", "/a "), ("n", "Banana", "/an "), ("q", "zero", "/anq   no match "), ("\x7f", "Banana", "/an ")]
        typed += [("\x08", "apple", "/a "), ("\x7f", "zero", "/ "), ("\x7f", "zero", "/ "), ("A", "zero", "/A   no match ")]
        for key, selected, foot in [*typed, ("\x7f", "zero", "/ ")]:
            screen.send(key)
            now(selected, foot)
        # Arrows and other keys are no letters.
        for key in ("p", UP[0], DOWN[0], LEFT[0], RIGHT[0], "\x1b[5~", "\t", "\x04"):
            screen.send(key)
            now("apple", "/p ")
        screen.send("\r")
        now("apple", keys)
        for key, selected in ("n", "grape"), ("n", "apple"), ("N", "grape"), ("N", "apple"):
            screen.send(key)
            now(selected, keys)
        # Escape gives back the place and the search from before.
        screen.send("/", *"zer")
        now("zero", "/zer ")
        screen.send("\x1b")
        now("apple", keys)
        screen.send("n")
        now("grape")
        # A key right after Escape counts.
        os.write(screen.terminal, b"/zero\x1bk")
        screen.settle(0.5)
        now("Banana", keys)
        # A capital, a letter of several bytes, and signs that mean something elsewhere.
        for text, selected in ("banana", "Banana"), ("Ban", "Banana"), ("BAN", "folder/"), ("é 日", "café 日本"), ("[", "a[b"):
            screen.send("g", "g", "/", *text)
            now(selected)
            screen.send("\r")
        # An empty search is the one from before.
        screen.send("g", "g", "/", "\r", "n")
        now("a[b")
        # The search goes along into another folder.
        screen.send("/", *"ap", "\r", "g", "g", "l")
        now("pear")
        for _ in range(2):  # the only match, from outside and from itself
            screen.send("n")
            now("apricot", keys)
        screen.send("/", *"pea", "\r", "h", "n")
        now("folder/", "/pea   no match ")
        # It says so for a moment only.
        assert screen.read(5), "the foot keeps its words"
        screen.settle()
        now("folder/", keys)
        assert not screen.read(2), "it draws after the words are gone"
        screen.send("/")
        assert screen.end("\x03") == (0, ""), "Ctrl-C does not end it while one types"


@check("the screen: a search sees names as they are shown, and a paste with control characters does no harm", "ours")
def search_escapes(work):
    names = "plain", "a\nb", "red\x1b[31m"
    numbered(work, names)
    with Screen(work) as screen:
        screen.send("/", *"u{a}")
        assert place(screen)[1] == escape(names[1]), place(screen)
        screen.send("\x1b", "/")
        os.write(screen.terminal, b"r\x1b[2J\x07e\x00\xc2\x85\x1b[31md\xff")
        screen.settle(0.5)
        _, selected, foot = place(screen)
        assert selected == escape(names[2]) and foot.startswith("/red "), (selected, foot)
        assert screen.end("\x03") == (0, ""), "it does not end quietly"
    assert sorted(os.listdir(work)) == sorted(names), "the folder has changed"


@check("the screen: ? shows all keys, and any key closes it and does nothing else", "ours")
def help_panel(work):
    numbered(work, "abcd")
    all_keys = "j k", "h", "l", "Enter", "Backspace", "gg G", "C-d C-u", "/", "n N", "s", "?", "q C-c"
    for lines, columns in ((24, 80), (8, 80), (14, 40), (30, 100)):
        with Screen(work, lines=lines, columns=columns) as screen:
            screen.send("j")
            before = screen.frames()[-1]
            for key in ("q", "?", "j", "G", "s", "h", "/", "\r", "\x1b", "\x03", *DOWN, "\x04"):
                screen.send("?")
                frame = screen.frame()
                missing = [k for k in all_keys if f" {k} " not in " ".join(frame).replace(",", " ")]
                assert not missing, f"no {missing} at {lines}x{columns}: {frame}"
                assert "all keys" in frame[2] and frame[-1].startswith("any key closes this"), frame
                assert all(len(line) <= columns for line in frame[1:]), frame
                screen.send(key)
                assert screen.frames()[-1] == before, f"{key!r} does more than close it"
            screen.send("?")
            screen.resize(lines + 1, columns)
            assert "all keys" in screen.frame()[2], "a new size closes it"
            screen.send("x")
            assert screen.end("q") == (0, ""), "q does not end it afterwards"


@check("the screen: h at the start says that there is nothing above, and nothing else changes", "ours", timed=True)
def top(work):
    numbered(work, "abc")
    with Screen(work) as screen:
        screen.send("j")
        before = screen.frames()[-1]
        for key in OUT:
            screen.send(key)
            path, selected, foot = place(screen)
            assert (path, selected) == (work, "b") and foot.startswith("nothing above this was read "), (path, selected, foot)
            assert screen.read(5), "the foot keeps its words"
            screen.settle()
            assert screen.frames()[-1] == before, "something else has changed"
        screen.send("h", "j")
        assert place(screen)[1] == "c" and "quit" in place(screen)[2], "a key waits for the words"


@check("the screen: every key is safe in a folder with one entry, with none, and in small windows", "ours")
def few_entries(work):
    os.makedirs(f"{work}/one/none")
    every = "j k G g g \x04 \x15 n N / x \r n N / n \r n N ? ? s s".split(" ")
    for lines, columns in ((24, 80), (8, 40), (5, 40), (2, 9), (1, 1)):
        with Screen(work, lines=lines, columns=columns) as screen:
            for path, selected in (work, "one/"), (f"{work}/one", "none/"), (f"{work}/one/none", None):
                for key in every:
                    screen.send(key)
                    if columns == 80 and "all keys" not in screen.frame()[2]:
                        assert (screen.view()[0], screen.view()[3]) == (path, selected), f"{screen.view()} after {key!r}"
                screen.send("l")
            screen.send("l", "h")
            if lines > 2:
                assert screen.view()[3] == "none/", screen.view()
            assert screen.end("q") == (0, ""), f"q does not end it at {lines}x{columns}"


@check("the screen: the foot shows the keys that fit, and a search is seen in every window", "ours")
def foot(work):
    long = "b" * 50
    numbered(work, ("a", long))
    for columns, want in ((80, "jk move l open h back / find ? all keys q quit"), (40, "jk move ? all keys q quit"), (20, "jk move")):
        with Screen(work, lines=8, columns=columns) as screen:
            last = screen.frame()[-1]
            assert last.split() == [*want.split(), "1/2"] and len(last) == columns, last
            screen.send("/", *long)
            _, selected, last = place(screen)
            assert selected == long and len(last) == columns and last.endswith("2/2"), last
            assert last.startswith("/b" if columns == 80 else "bb"), last
            screen.send("x")
            assert "bx   no match" in screen.frame()[-1], screen.frame()[-1]
    with Screen(work, lines=5, columns=40) as screen:
        screen.send("/", "x")
        assert screen.frame()[1] == "/x   no match", screen.frame()
        for key in "\x1b", "h":  # the total stays, whatever a key has to say
            screen.send(key)
            assert screen.frame()[1].startswith("space "), screen.frame()


@check("the screen: the list scrolls and keeps the selected line in view", "ours")
def scroll(work):
    for i in range(50):
        tree.write(f"{work}/{i:02}", 0)
    with Screen(work, lines=12) as screen:
        for step in [*range(1, 50), *range(48, -1, -1)]:
            screen.send(DOWN[0] if step > int(screen.view()[3]) else UP[0])
            names = screen.names()
            assert screen.view()[3] == f"{step:02}", f"{screen.view()[3]} is selected, not {step}"
            assert names == [f"{int(names[0]) + i:02}" for i in range(8)], names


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
    want = err.replace("closed\n:", "closed" + escape("\n") + ":").replace("du: ", "▲ phootprint: ")
    for key in ("q", "\x03"):
        with Screen(work) as screen:
            assert screen.view()[1].endswith(", ▲ 2 not read"), screen.view()[1]
            screen.send(IN[0])
            assert screen.view()[1].endswith(", ▲ 2 not read"), screen.view()[1]
            got = screen.end(key)
        said = sorted(plain(got[1]).splitlines())
        assert (got[0], said) == (code, sorted(want.splitlines())), f"{got}, du says {err!r}"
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
        screen.send(*[DOWN[0]] * 20)
        for lines, columns in ((8, 80), (40, 100), (3, 5), (9, 59), (2, 80), (1, 1), (7, 60), (5, 1), (12, 80)):
            screen.resize(lines, columns)
            for key in ("", DOWN[0], UP[0]):
                if key:
                    screen.send(key)
                frame = screen.frame()
                assert [("─" in "".join(frame)), ("quit" in frame[-1])] == [lines >= 8, lines >= 8 and columns > 55], frame
                if lines >= 8:
                    assert frame[-1].endswith(f" {'22' if key == DOWN[0] else '21'}/30"), frame[-1]
                    assert len(frame[-1]) == columns == len(frame[2]), f"{len(frame[-1])} cells of {columns}"
                if lines > 2:
                    want = "21" if key == DOWN[0] else "20"
                    assert screen.view()[3] == want, f"{screen.view()[3]} is selected at {lines}x{columns}"
    # A terminal that does not know its size.
    with Screen(work, lines=0) as screen:
        screen.lines = 24
        assert len(screen.names()) == 20, screen.names()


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
            for on, off in (OPEN, CLOSE), ("\x1b[?25l", "\x1b[?25h"), ("\x1b[?7l", "\x1b[?7h"), ("\x1b[?2026h", "\x1b[?2026l"):
                assert screen.text().rfind(on) < screen.text().rfind(off), f"{way!r} leaves {on!r} on"
            assert re.findall(r"\x1b\[[\d;]*m", screen.text())[-1] == "\x1b[0m", f"{way!r} leaves a colour on"


def on_terminal(outside, terminal, *args, keys):
    """The exit code and what reaches the terminal. It is read while the program runs: macOS 26 lets a write wait until somebody reads."""
    p, got, end = subprocess.Popen([PROGRAM, *args], stdin=keys, stdout=terminal), b"", time.monotonic() + 10
    try:
        while (running := p.poll() is None) or select.select([outside], [], [], 0)[0]:
            if select.select([outside], [], [], 0.05)[0]:
                got += os.read(outside, 1 << 16)
            assert not running or time.monotonic() < end, f"{args} still runs after 10 s: {got}"
    finally:
        p.kill()
        p.wait()
    return p.returncode, os.fsdecode(got).replace("\r\n", "\n")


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
            code, got = on_terminal(outside, terminal, "-k", path, keys=subprocess.DEVNULL if path == work else terminal)
            assert (code, plain(got)) == (0, ours("-k", path)[1]), got
        # The export is the same on a terminal, but for the time.
        code, got = on_terminal(outside, terminal, "--json", work, keys=terminal)
        same = [re.sub(r'"timestamp":\d+', "", text) for text in (got, ours("--json", work)[1])]
        assert code == 0 and same[0] == same[1], got


# The look


def some_files(work):
    """Entries of many sizes, a folder, and one that cannot be read."""
    for i, size in enumerate((400000, 250000, 90000, 30000, 9000, 0)):
        tree.write(f"{work}/file {i}", size)
    os.mkdir(f"{work}/folder")
    tree.write(f"{work}/folder/one", 60000)
    tree.write(f"{work}/folder/two", 20000)
    os.mkdir(f"{work}/closed")
    os.chmod(f"{work}/closed", 0)


def glowing(screen):
    """Every cell that must glow, with its place: (x + y, colour, ground)."""
    lines = screen.cells()
    path, line, keys = lines[0][:-1], lines[2][:-1], lines[-1][:-1]
    found = [(x, *cell[1:]) for x, cell in enumerate(path)] + [(x + 2, *c[1:]) for x, c in enumerate(line) if c[0] != " "]
    bars = 0
    for y, row in enumerate(lines[3 : 3 + len(screen.rows())], 3):
        left, right = (i for i, c in enumerate(row) if c[0] == "│")
        bar = [(x + y, *row[x][1:]) for x in range(left + 1, right) if row[x][0] != " "]
        found += bar
        bars += len(bar)
    caps = [(x + len(lines) - 1, *c[1:]) for x, c in enumerate(keys) if c[2] not in (None, GROUND) and c[0] != " "]
    assert bars > 20 and len(caps) >= 6, f"{bars} cells of bars, {len(caps)} of keys"
    return found, caps


@check("the look: in a pane of ph what glows has phactory's two neon colours, and nothing else comes near", "specification")
def look_in_a_pane(work):
    some_files(work)
    with Screen(work, lines=16, columns=100, pane=True) as screen:
        found, caps = glowing(screen)
        assert {colour for _, colour, _ in found + caps} == {NEON}, f"{found}"
        assert {ground for _, _, ground in caps} == {DEEP}, caps
        screen.send("s", *DOWN * 2, UP[0], IN[0], OUT[0], "s")
        seen = {c for text in screen.frames() for line in painted(text) for cell in line for c in cell[1:]} - {None}
        assert {NEON, DEEP, PICKED, CHOSEN, NAME, QUIET, AMBER} <= seen and GROUND not in seen, seen
        close = [c for c in seen - {NEON, DEEP} if near_neon(c)]
        assert not close, f"the shader takes {close} for neon"
        turned = [c for c in seen for place in range(56) if like(c, turning(place))]
        assert not turned, f"{turned} are colours for a terminal without the shader"
    os.chmod(f"{work}/closed", 0o755)


@check("the look: elsewhere the colours turn by place on a dark ground, and quiet things stay quiet", "specification")
def look_elsewhere(work):
    some_files(work)
    with Screen(work, lines=16, columns=100) as screen:
        found, caps = glowing(screen)
        for place, colour, ground in found + caps:
            assert like(colour, turning(place)), f"{colour} at {place}, not {turning(place)}"
        for place, _, ground in caps:
            assert like(ground, [c * 0.3 for c in turning(place)]), f"{ground} behind a key at {place}"
        lines = screen.cells()
        assert lines[0][0][1] == (168, 112, 255), lines[0][0]
        seen = {c for line in lines for cell in line for c in cell[1:]}
        assert not seen & {NEON, DEEP}, "neon without a shader"
        for y, line in enumerate(lines[:-1]):
            # A line that fills the window has no rest.
            line = line[: screen.columns]
            assert {c[2] for c in line} == {PICKED if y == 3 else GROUND}, f"grounds of line {y}: {line}"
        text = {c[1] for c in lines[3] if c[0].isalnum()}, {c[1] for c in lines[4][-6:-1] if c[0].isalnum()}
        assert text == ({CHOSEN}, {NAME}), text
        amber = "".join(c[0] for c in lines[1] if c[1] == AMBER)
        assert amber == "▲ 1 not read", amber
        assert not any(c[1] in (AMBER, RED) for line in lines[2:] for c in line), "amber or red for something else"
    os.chmod(f"{work}/closed", 0o755)


@check("the look: a bar is as long as the entry's share of the folder, by du and by gdu after s", "program")
def bars(work):
    some_files(work)
    os.chmod(f"{work}/closed", 0o755)
    tree.write(f"{work}/hole", 1000, 900000)
    space = {path: int(size) * 1024 for size, path in rows(run("du", "-ak", work)[1], work)}
    length = {path: int(size) for size, path in rows(run("gdu", "-a", "--apparent-size", "-B1", work)[1], work)}
    for columns in (60, 80, 200):
        with Screen(work, columns=columns) as screen:
            for sizes in (space, length):
                for _, _, _, bar, name in screen.rows():
                    got = sum(EIGHTHS.index(c) for c in bar)
                    share = sizes[f"{work}/{name.rstrip('/')}"] / sizes[work]
                    assert abs(got - share * len(bar) * 8) <= 0.51, f"{name}: {got} eighths of {len(bar)} cells, share {share}"
                    assert re.fullmatch("█*[^█ ]? *", bar), f"{name}: {bar!r}"
                screen.send("s")


@check("the look: the names of the columns stand over their columns", "ours")
def columns(work):
    some_files(work)
    for options in ([], ["-k"]):
        with Screen(*options, work, columns=90) as screen:
            line, row = screen.frame()[2:4]
            marks = [i for i, c in enumerate(row) if c == "│"]
            assert [i for i, c in enumerate(line) if c == "┬"] == marks, line
            size, frees = (m.end() for m in list(re.finditer(r"[\d.]+[KMG]?", row))[:2])
            assert (line.index("size") + 4, line.index("at least") + 8) == (size, frees), f"{line}\n{row}"
            assert marks[0] < line.index("share") < marks[1], line
            assert line.index("name") == marks[1] + 3 == row.index("file 0"), f"{line}\n{row}"
    os.chmod(f"{work}/closed", 0o755)


@check("motion: 200 ms from the old bars to the new, fast and then settling, and then silence", "ours", timed=True)
def motion(work):
    tree.write(f"{work}/solid", 400000)
    tree.write(f"{work}/hole", 1000, 40 << 20)

    def state(text):
        """The length of the bar and the ground of each entry in one redraw."""
        found = {}
        for line in painted(text)[3:-1]:
            word = "".join(c[0] for c in line)
            if "│" in word:
                name = word.rsplit("│", 1)[1].strip()
                found[name] = sum(EIGHTHS.index(c) for c in word.split("│")[1]), line[-1][2]
        return found

    with Screen(work) as screen:
        first = state(screen.frames()[-1])
        assert (first["solid"][1], first["hole"][1]) == (PICKED, GROUND), first
        for key in ("s", UP[0], DOWN[0], "s"):
            before, old = len(screen.frames()), state(screen.frames()[-1])
            began = time.time()
            os.write(screen.terminal, key.encode())
            screen.wait_for(before + 1)
            last = time.time()
            while screen.read(0.5):
                last = time.time()
            steps = [state(text) for text in screen.frames()[before:]]
            assert len(steps) >= 4 and 0.15 < last - began < 1, f"{len(steps)} redraws in {last - began:.2f} s"
            for name in ("solid", "hole"):
                for part, way in enumerate(([s[name][0] for s in steps], [s[name][1][1] for s in steps])):
                    start = old[name][0] if part == 0 else old[name][1][1]
                    sign = 1 if way[-1] >= start else -1
                    way = [(step - start) * sign for step in way]
                    assert way == sorted(way) and way[0] >= 0, f"{name} goes back and forth: {way}"
                    assert way[len(way) // 2] >= way[-1] * 0.6, f"{name} is slow at first: {way}"
            assert (steps[0]["hole"][0] != steps[-1]["hole"][0]) == (key == "s"), f"{key!r}: {steps}"
        settled = screen.frames()[-1]
        screen.resize(20, 90)
        screen.resize(24, 80)
        assert screen.frames()[-1] == settled, "the end of the motion is not the settled state"
        size = len(screen.out)
        assert not screen.read(0.5) and len(screen.out) == size, "it draws after it has settled"


@check("motion: keys in quick succession end where slow ones do, and none waits", "ours", timed=True)
def quick_keys(work):
    some_files(work)
    with Screen(work) as screen:
        os.write(screen.terminal, b"jjjlhG")
        screen.settle(0.5)
        assert place(screen)[:2] == (work, "file 5"), place(screen)
        os.write(screen.terminal, b"gg/fold\rlj")
        screen.settle(0.5)
        assert place(screen)[:2] == (f"{work}/folder", "two"), place(screen)
    keys = "s", DOWN[0], DOWN[0], "s", UP[0], IN[0], OUT[0], DOWN[0], "/", "e", "\r", "n", "?", "x", "G", "g", "g", "j"
    ends = []
    for pause in (None, 0.02, 0):
        with Screen(work) as screen:
            for key in keys:
                if pause is None:
                    screen.send(key)
                else:
                    os.write(screen.terminal, key.encode())
                    time.sleep(pause)
            screen.settle(0.5)
            ends.append(screen.frames()[-1])
    assert ends[0] == ends[1] == ends[2], "the last redraws differ"
    # Over a slow line the bytes of an arrow come one by one.
    for _ in range(5):
        with Screen(work) as screen:
            written = []
            for byte in DOWN[0]:
                os.write(screen.terminal, byte.encode())
                written.append(time.monotonic())
                time.sleep(0.01)
            screen.settle(0.5)
            counts = screen.view()[3] == screen.names()[1]
        # After 50 ms the program takes an Escape for a lone one, and it is right then.
        if counts or max(b - a for a, b in zip(written, written[1:])) < 0.04:
            break
    else:
        raise AssertionError("the Mac was too busy to send an arrow in 3 parts within 40 ms each, so nothing is known")
    assert counts, "an arrow in 3 parts does not count"
    os.chmod(f"{work}/closed", 0o755)


def on_a_terminal(*command, cwd=None, number=None, pane=False):
    """What a terminal gets that takes the output and the errors, but gives no keys, so that no screen opens."""
    outside, terminal = pty.openpty()
    try:
        p = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=terminal, stderr=terminal, cwd=cwd, env=surroundings(pane)
        )
        out, end = b"", time.time() + 60
        while p.poll() is None or select.select([outside], [], [], 0)[0]:
            if select.select([outside], [], [], 0.05)[0]:
                out += os.read(outside, 1 << 16)
            if number and "reading" in os.fsdecode(out):
                p.send_signal(number)
            assert time.time() < end, "it does not end"
        # When its buffer is full, macOS sends the \r of a line end twice. A screen shows the same.
        return p.returncode, re.sub("\r+\n", "\n", os.fsdecode(out))
    finally:
        p.kill()
        os.close(outside)
        os.close(terminal)


@check("a pipe, a file and --json get no escape code, on neither side", "ours")
def plain_output(work):
    some_files(work)
    cases = [work], ["-k", "-n", "0", work], ["--json", work], ["--nope"], [f"{work}/nope"], ["--json", f"{work}/file 1"]
    for pane in (False, True):
        for args in cases:
            with open(f"{work}/out", "w+b") as out, open(f"{work}/err", "w+b") as err:
                piped = subprocess.run([PROGRAM, *args], capture_output=True, env=surroundings(pane), timeout=60)
                subprocess.run([PROGRAM, *args], stdout=out, stderr=err, env=surroundings(pane), timeout=60)
                for text in (piped.stdout, piped.stderr, open(out.name, "rb").read(), open(err.name, "rb").read()):
                    assert b"\x1b" not in text, f"{args}: {text[:300]}"
                    assert not re.search("[▲✕◐]".encode(), text), f"{args}: {text[:300]}"
                assert piped.stdout + piped.stderr, f"{args} says nothing"
        # The unreadable folder is named on stderr, which may well be a terminal.
        assert "\x1b" not in on_a_terminal("/bin/sh", "-c", 'exec "$0" --json "$1" 2>&-', PROGRAM, work, pane=pane)[1]
    os.chmod(f"{work}/closed", 0o755)


@check("the list, the usage and the errors have colours on a terminal, and the same words", "specification")
def coloured_output(work):
    some_files(work)
    for pane in (False, True):

        def colours(text, words):
            line = next(line for line in painted(text.replace("\n", "\r\n")) if words in "".join(c[0] for c in line))
            at = "".join(c[0] for c in line).index(words)
            return {c[1] for c in line[at : at + len(words)] if c[0] != " "}

        def glows(text, words):
            got = colours(text, words)
            assert (got == {NEON}) if pane else (NEON not in got and len(got) > 2), f"{words}: {got}"

        # Both sides of the program go to one terminal, the list first.
        code, got = on_a_terminal(PROGRAM, work, pane=pane)
        want = ours(work)
        assert (code, plain(got)) == (1, want[1] + "▲ " + want[2]), got
        glows(got, work)
        assert colours(got, f"▲ phootprint: {work}/closed") == {AMBER}, got
        code, got = on_a_terminal(PROGRAM, "--nope", pane=pane)
        assert (code, plain(got)) == (2, "✕ " + ours("--nope")[2]), got
        assert colours(got, "✕ phootprint: --nope is no option") == {RED}, got
        glows(got, "--one-disk")
        code, got = on_a_terminal(PROGRAM, f"{work}/nope", pane=pane)
        assert (code, plain(got)) == (1, "✕ " + ours(f"{work}/nope")[2]), got
        assert colours(got, "✕ phootprint") == {RED}, got
        assert got.endswith("\x1b[0m\n") or got.endswith("\n\x1b[0m"), f"a colour stays on: {got!r}"
    os.chmod(f"{work}/closed", 0o755)


@check("on a terminal the list escapes control characters in names with -k too, a pipe keeps them raw", "ours")
def list_escapes(work):
    name = "a\nb\x1b]0;title\x07c"
    os.mkdir(f"{work}/{name}")
    for args in (["-k"], []):
        code, got = on_a_terminal(PROGRAM, *args, work)
        assert code == 0 and f"{work}/{escape(name)}\n" in plain(got), f"{args}: {got!r}"
        assert "\x1b]" not in got and "\x07" not in got, f"{args}: {got!r}"
    assert ours("-k", work)[1] == f"0\t0\t{work}\n0\t0\t{work}/{name}\n", "a pipe with -k does not get the raw path"


@check("a long scan says what it reads, takes the line away, and Ctrl-C ends it", "ours", timed=True)
def reading(work):
    slow = "/System/Library"
    code, got = on_a_terminal(PROGRAM, "-n", "1", slow)
    before, after = (plain(part) for part in got.rsplit("\r\x1b[K", 1))
    marks = re.findall(rf"([◐◓◑◒]) reading {slow}", before)
    assert marks[:2] == ["◐", "◓"], f"not a slow scan, or no line: {before[-300:]!r}"
    assert "reading" not in after and len(re.findall(rf"\t{slow}", after)) == 2, after[:300]
    assert "reading" not in on_a_terminal(PROGRAM, "-n", "1", work)[1], "a line for a quick scan"
    assert "◐" not in on_a_terminal(PROGRAM, "--json", slow)[1], "a line in the export"
    code, got = on_a_terminal(PROGRAM, slow, number=signal.SIGINT)
    assert code == -signal.SIGINT and got.endswith("\x1b[?7h"), f"{code}, {got[-100:]!r}"
