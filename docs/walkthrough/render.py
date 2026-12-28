"""Makes the pictures of WALKTHROUGH.md from the real program.

    python3 docs/walkthrough/render.py                 all of them, in order
    python3 docs/walkthrough/render.py 03 04           only the ones whose names start so
    python3 docs/walkthrough/render.py film            only docs/film.svg, the film of the README

Each picture is a real shell in a pseudo terminal. The lines and keys below are typed into it, and what stands on its
screen afterwards is written as one SVG. The lines are those of the page, and the shell starts in the root of the clone.
16 needs the tree that 15 makes.
"""

import codecs
import fcntl
import os
import pty
import re
import select
import signal
import struct
import subprocess
import sys
import termios
import time
import unicodedata
from html import escape

HERE = os.path.dirname(os.path.abspath(__file__))
CELL, LINE, FONT, EDGE = 9, 20, 15, 14
GROUND, INK, NEON, DEEP = (13, 2, 20), (200, 200, 208), (184, 44, 255), (55, 13, 77)
NOTHING = (" ", None, None, False)
PROMPT = "$ "
UP, DOWN, RIGHT, LEFT = "\x1b[A", "\x1b[B", "\x1b[C", "\x1b[D"
# The paths of WALKTHROUGH.md, from the root of the clone.
ROOT = os.path.dirname(os.path.dirname(HERE))
RUN, DEMO, CAT = "target/release/phootprint", "tmp/demo", "/bin/cat"
READY = "sh docs/walkthrough/demo.sh"
DISK, USED = f"{DEMO}/disk", f"df -k {DEMO}/disk | awk '{{print $3}}'"
WIDE = 160

# Name, columns, rows, whether PH_PANE is set, what is typed. A shell picture is cut below its last line.
PICTURES = [
    ("01-look-in-ph", 96, 15, True, [f"{RUN} {DEMO}\n"]),
    ("02-look-elsewhere", 96, 15, False, [f"{RUN} {DEMO}\n"]),
    ("03-walk-in", 96, 13, True, [f"{RUN} {DEMO}\n", *"jjjll"]),
    ("04-walk-out", 96, 13, True, [f"{RUN} {DEMO}\n", *"jjjllhh"]),
    ("05-length", 96, 13, True, [f"{RUN} {DEMO}\n", "s"]),
    ("06-same-as-du", WIDE, 50, True, [
        f"{READY}\n",
        f"{RUN} -k -n 5 {DEMO} | {CAT}\n",
        f"du -ak {DEMO} | sort -rn | head -6\n",
        f"{RUN} -k -l -n 0 {DEMO} | head -1\n",
        f"gdu -k -s --apparent-size {DEMO}\n",
    ]),
    ("07-hard-links", WIDE, 50, True, [
        f"{READY}\n",
        f"stat -f 'inode %i, %l names, %N' {DEMO}/backup/*/db.bin\n",
        f"{RUN} -k {DEMO}/backup | {CAT}\n",
        f"du -sk {DEMO}/backup\n",
        f"{RUN} -k {DEMO}/backup/tuesday | {CAT}\n",
    ]),
    ("08-clones", 96, 10, True, [f"{RUN} {DEMO}\n", DOWN, RIGHT]),
    ("09-not-read", WIDE, 50, True, [f"{READY}\n", f"du -sk {DEMO}; echo $?\n", f"{RUN} {DEMO}; echo $?\n", "q"]),
    ("10-one-disk", WIDE, 50, True, [
        f"{READY} disk\n",
        f"{RUN} -k -n 3 {DEMO} | {CAT}\n",
        f"{RUN} -x -k -n 3 {DEMO} | {CAT}\n",
        f"gdu -x -sk {DEMO}\n",
        f"{READY}\n",
    ]),
    ("11-real-delete", WIDE, 60, True, [
        f"{READY} disk\n",
        f"{RUN} -k -n 3 {DISK} | {CAT}\n",
        f"{USED}\n",
        f"rm {DISK}/copy.bin; sync; {USED}\n",
        f"rm {DISK}/alone.bin; sync; {USED}\n",
        f"{RUN} -k -n 1 {DISK} | {CAT}\n",
        f"rm {DISK}/original.bin; sync; {USED}\n",
        f"{READY}\n",
    ]),
    ("12-list", WIDE, 50, True, [f"{READY}\n", f"{RUN} -n 8 {DEMO} | {CAT}\n"]),
    ("13-options", WIDE, 50, True, [
        f"{READY}\n",
        f"{RUN} -n 3 {DEMO}/projects | {CAT}\n",
        f"{RUN} -k -n 3 {DEMO}/projects | {CAT}\n",
        f"{RUN} -kln3 {DEMO} | {CAT}\n",
    ]),
    ("14-json", WIDE, 50, True, [
        f"{READY}\n",
        f"{RUN} --json {DEMO} > {DEMO}.json\n",
        f"head -c 700 {DEMO}.json; echo\n",
        f"jq '[.. | objects] | unique_by(.ino) | map(.dsize) | add / 1024' {DEMO}.json\n",
        f"du -sk {DEMO}\n",
    ]),
    ("15-speed", WIDE, 50, True, ["make speed\n"]),
    ("16-reading", WIDE, 6, True, [(f"{RUN} tmp/speed-tree\n", "◐")]),
    ("17-plain", WIDE, 50, True, [
        f"{READY}\n",
        f"{RUN} -n 4 {DEMO} < /dev/null\n",
        f"{RUN} -n 4 {DEMO} < /dev/null | {CAT}\n",
        f"{RUN} -n 0 {DEMO} | grep -c $'\\033'\n",
        f"{RUN} --json {DEMO} | grep -c $'\\033'\n",
    ]),
    ("18-small", 44, 12, True, [f"{RUN} {DEMO}\n"]),
    ("19-smaller", 44, 7, True, [f"{RUN} {DEMO}\n", DOWN]),
    ("20-odd-names", 96, 11, True, [f"{RUN} '{DEMO}/odd names'\n"]),
    ("22-search", 96, 13, True, [f"{RUN} {DEMO}\n", *"/od"]),
    ("23-all-keys", 96, 15, True, [f"{RUN} {DEMO}\n", "?"]),
    ("21-mistakes", WIDE, 50, True, [f"{RUN} tmp/nothing-here; echo $?\n", f"{RUN} --what; echo $?\n"]),
]


class Terminal:
    """As much of a terminal as the program and a plain shell use."""

    def __init__(self, columns, rows):
        self.columns, self.rows = columns, rows
        self.cells, self.x, self.y = self.empty(), 0, 0
        self.colour, self.ground, self.bold = None, None, False
        self.wrap, self.before, self.rest = True, None, ""

    def empty(self):
        return [[NOTHING] * self.columns for _ in range(self.rows)]

    def feed(self, text):
        text, self.rest = self.rest + text, ""
        while text:
            code = re.match(r"\x1b(\[([?>]?)([\d;]*)([@-~])|\][^\x07\x1b]*(\x07|\x1b\\)|[^\[\]])", text)
            if code:
                if code[4]:
                    self.code(code[2], [int(n or 0) for n in code[3].split(";")], code[4])
                text = text[code.end():]
            elif text[0] == "\x1b":
                self.rest = text  # The end of the code has not come yet.
                return
            else:
                self.put(text[0])
                text = text[1:]

    def code(self, private, numbers, kind):
        if private:
            if numbers[0] == 7:
                self.wrap = kind == "h"
            if numbers[0] == 1049 and kind == "h":
                self.before = self.cells, self.x, self.y
                self.cells = self.empty()
            elif numbers[0] == 1049 and self.before:
                (self.cells, self.x, self.y), self.before = self.before, None
        elif kind == "H":
            self.y, self.x = (max(n, 1) - 1 for n in (numbers + [1])[:2])
        elif kind == "K":
            for x in range(self.x, self.columns):
                self.cells[self.y][x] = (" ", None, self.ground, False)
        elif kind == "m":
            while numbers:
                n = numbers.pop(0)
                if n in (38, 48):
                    if numbers.pop(0) != 2:
                        sys.exit("only 24-bit colours are known")
                    colour, numbers = tuple(numbers[:3]), numbers[3:]
                    self.colour, self.ground = (colour, self.ground) if n == 38 else (self.colour, colour)
                elif n == 0:
                    self.colour, self.ground, self.bold = None, None, False
                elif n in (1, 22):
                    self.bold = n == 1
                elif n == 39 or 30 <= n <= 37 or 90 <= n <= 97:
                    self.colour = None  # The named colours differ per terminal, and only cargo uses one here.
                elif n == 49:
                    self.ground = None
                else:
                    sys.exit(f"unknown colour code {n}")
        else:
            sys.exit(f"unknown code {kind}")

    def put(self, c):
        if c == "\r":
            self.x = 0
        elif c == "\n":
            self.down()
        elif c == "\b":
            self.x = max(self.x - 1, 0)
        elif c == "\t":
            self.x = min(self.x // 8 * 8 + 8, self.columns - 1)
        elif unicodedata.combining(c) and self.x:
            old = self.cells[self.y][self.x - 1]
            self.cells[self.y][self.x - 1] = (old[0] + c, *old[1:])
        elif c >= " ":
            wide = unicodedata.east_asian_width(c) in "WF"
            if self.x + wide >= self.columns:
                if self.wrap:
                    self.x = 0
                    self.down()
                else:
                    self.x = self.columns - 1 - wide
            self.cells[self.y][self.x] = (c, self.colour, self.ground, self.bold)
            if wide:
                self.cells[self.y][self.x + 1] = ("", None, self.ground, False)
            self.x += 1 + wide

    def down(self):
        self.y += 1
        if self.y == self.rows:
            self.cells = self.cells[1:] + [[NOTHING] * self.columns]
            self.y -= 1

    def at_prompt(self):
        return self.x == len(PROMPT) and "".join(c[0] for c in self.cells[self.y][:self.x]) == PROMPT


def picture(columns, rows, pane, steps, each=None):
    """Types the steps into a shell and gives the cells of its screen. each gets the screen after every step."""
    settings = dict(os.environ)
    settings.pop("PH_PANE", None)
    if pane:
        settings["PH_PANE"] = "walkthrough"
    # The shell keeps no history and is the same for everyone.
    settings.update(PS1=PROMPT, HISTFILE="", TERM="xterm-256color", LC_ALL="en_US.UTF-8")
    settings["BASH_SILENCE_DEPRECATION_WARNING"] = "1"
    child, terminal = pty.fork()
    if child == 0:
        # The size must be there before the shell asks for it.
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        os.chdir(ROOT)  # Every block of the page starts in the root of the clone.
        os.execve("/bin/bash", ["bash", "--norc", "--noprofile", "--noediting", "-i"], settings)
    screen, decode = Terminal(columns, rows), codecs.getincrementaldecoder("utf-8")("replace").decode

    def wait(mark=None):
        """Until the shell asks for the next line, or the program is open, and nothing moves any more."""
        end, heard = time.monotonic() + 600, False
        while time.monotonic() < end:
            if select.select([terminal], [], [], 0.01 if mark else 0.4)[0]:
                screen.feed(decode(os.read(terminal, 65536)))
                heard = True
                if mark and any(mark == c[0] for row in screen.cells for c in row):
                    return
            elif heard and not mark and (screen.before or screen.at_prompt()):
                return
        sys.exit("nothing came in 10 minutes")

    try:
        wait()
        for step in steps:
            text, mark = step if isinstance(step, tuple) else (step, None)
            os.write(terminal, text.encode())
            wait(mark)
            if each:
                each([list(row) for row in screen.cells])
        cells = [list(row) for row in screen.cells]
        if not screen.before and rows >= 50:
            while all(c[0] == " " for c in cells[-1]) or cells[-1][0][0] + cells[-1][1][0] == PROMPT and all(
                    c[0] == " " for c in cells[-1][2:]):
                cells.pop()
        return cells
    finally:
        # The shell takes its program along when the terminal goes.
        os.close(terminal)
        os.kill(child, signal.SIGHUP)
        os.waitpid(child, 0)


def rgb(colour):
    return "#%02x%02x%02x" % colour


def shape(c, x, y):
    """Blocks and lines as x, y, width, height, so that they meet whatever the font does. None for a letter."""
    if c in "▏▎▍▌▋▊▉█":
        return [(x, y, CELL * ("▏▎▍▌▋▊▉█".index(c) + 1) / 8, LINE)]
    across, down = (x, y + LINE / 2 - 0.5, CELL, 1), (x + CELL / 2 - 0.5, y, 1, LINE)
    half = (x + CELL / 2 - 0.5, y + LINE / 2, 1, LINE / 2)
    return {"─": [across], "│": [down], "┬": [across, half]}.get(c)


def svg(name, title, width, height, body):
    with open(os.path.join(HERE, name + ".svg"), "w") as f:
        f.write(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
            f'font-family="Menlo, ui-monospace, Consolas, monospace" font-size="{FONT}">\n<title>{escape(title)}</title>\n'
            f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="9" fill="{rgb(GROUND)}" '
            f'stroke="{rgb(DEEP)}"/>\n' + "\n".join(body) + "\n</svg>\n"
        )


def marks(cells, top):
    """The rows as SVG, the first one at top."""
    boxes, letters = [], []

    def box(x, y, w, h, colour):
        # One box for neighbours of one colour, or fine gaps show between them.
        if boxes and boxes[-1][4] == colour and boxes[-1][1::2] == [y, h, colour][:2] and boxes[-1][0] + boxes[-1][2] == x:
            boxes[-1][2] += w
        else:
            boxes.append([x, y, w, h, colour])

    for i, row in enumerate(cells):
        y = top + i * LINE
        for j, (_, _, ground, _) in enumerate(row):
            if ground and ground != GROUND:
                box(EDGE + j * CELL, y, CELL, LINE, ground)
        run = None
        for j, (c, colour, _, bold) in enumerate(row):
            x, colour = EDGE + j * CELL, colour or INK
            shapes = shape(c, x, y) if c.strip() else []
            if shapes is not None:
                run = None
                for s in shapes:
                    box(*s, colour)
                continue
            # Every word has its own place, so that a font that is a little wider does not add up.
            if not run or run[2:] != [colour, bold] or not c.isascii():
                run = [x, "", colour, bold]
                letters.append((y, run))
            run[1] += c
            run = run if c.isascii() else None
    body = []
    for x, y, w, h, c in boxes:
        # Without this a scaled picture shows seams between the blocks. The thin lines would vanish with it.
        crisp = "" if 1 in (w, h) else ' shape-rendering="crispEdges"'
        body.append(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" fill="{rgb(c)}"{crisp}/>')
    for y, (x, text, colour, bold) in letters:
        weight = ' font-weight="bold"' if bold else ""
        body.append(f'<text x="{x}" y="{y + 15}" fill="{rgb(colour)}"{weight}>{escape(text)}</text>')
    return body


def draw(name, cells):
    svg(name, name, 2 * EDGE + len(cells[0]) * CELL, 2 * EDGE + len(cells) * LINE, marks(cells, EDGE))


# The story of the film: what the line under the screen says, and the keys for it.
FILM = [
    ("what fills this folder", [f"{RUN} {DEMO}\n"]),
    ("walk into a folder", [DOWN, DOWN, DOWN, RIGHT, RIGHT]),
    ("and out again", [LEFT, LEFT]),
    ("two clones: a delete of either frees at least 0", [UP, UP, RIGHT]),
    ("back", [LEFT]),
    ("by length instead of space on disk", ["s"]),
    ("and by space again", ["s"]),
]
SHOWN = {UP: "↑", DOWN: "↓", RIGHT: "→", LEFT: "←"}


def film():
    """docs/film.svg: the screen after every key, shown one after the other. A row that stays the same is kept once."""
    columns, rows, shots = 96, 15, []
    steps = [key for _, keys in FILM for key in keys]
    picture(columns, rows, False, steps, shots.append)
    kept, plan, n = {}, [], 0
    for label, keys in FILM:
        typed = []
        for i, key in enumerate(keys):
            typed.append(SHOWN.get(key, key.strip()))
            ids = [kept.setdefault("".join(marks([row], 0)), len(kept)) for row in shots[n]]
            # The last screen of a part of the story stays long enough to read it.
            plan.append((ids, label, " ".join(typed), 1.8 if i == len(keys) - 1 else 0.35))
            n += 1
    total, at, below = sum(p[3] for p in plan), 0, EDGE + rows * LINE + 22
    body = ["<defs>" + "".join(f'<g id="r{n}">{row}</g>' for row, n in kept.items()) + "</defs>"]
    for n, (ids, label, typed, seconds) in enumerate(plan):
        a, b, last = at / total, (at + seconds) / total, n == len(plan) - 1
        at += seconds
        values, times = ("visible;hidden", f"0;{b:.4f}") if n == 0 else ("hidden;visible", f"0;{a:.4f}") if last else (
            "hidden;visible;hidden", f"0;{a:.4f};{b:.4f}")
        # Where nothing moves, the last screen stays.
        body.append(f'<g visibility="{"visible" if last else "hidden"}"><animate attributeName="visibility" values="{values}" '
                    f'keyTimes="{times}" dur="{total:.2f}s" calcMode="discrete" repeatCount="indefinite"/>')
        body.append("".join(f'<use href="#r{i}" y="{EDGE + y * LINE}"/>' for y, i in enumerate(ids)))
        body.append(f'<text x="{EDGE}" y="{below}" fill="{rgb((255, 94, 135))}">{escape(typed)}</text>'
                    f'<text x="{EDGE + columns * CELL}" y="{below}" fill="{rgb((150, 150, 150))}" text-anchor="end">{escape(label)}</text></g>')
    svg("../film", "A short film of phootprint", 2 * EDGE + columns * CELL, 2 * EDGE + rows * LINE + 30, body)


def architecture():
    """The one picture that is drawn and not captured."""
    blue, pink, quiet, white = (0, 176, 255), (255, 94, 135), (150, 150, 150), (230, 230, 230)
    body = []

    def part(x, y, w, h, colour, title, *lines):
        body.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" fill="#1c0a2a" stroke="{rgb(colour)}" '
                    'stroke-width="1.5"/>')
        for i, line in enumerate((title, *lines)):
            size, ink = (15, white) if i == 0 else (12, quiet)
            body.append(f'<text x="{x + 14}" y="{y + 25 + i * 19}" font-size="{size}" fill="{rgb(ink)}">{escape(line)}</text>')

    def arrow(x1, y1, x2, y2, *words):
        middle = (x1 + x2) / 2
        body.append(f'<path d="M{x1} {y1} C{middle} {y1} {middle} {y2} {x2 - 7} {y2}" fill="none" '
                    f'stroke="{rgb(NEON)}" stroke-width="1.5"/>')
        body.append(f'<path d="M{x2} {y2} l-9 -5 v10 z" fill="{rgb(NEON)}"/>')

    purple = (168, 112, 255)
    part(20, 120, 140, 86, blue, "folder", "on disk,", "only read")
    part(200, 82, 230, 162, purple, "scan", "8 threads, one stack", "getattrlistbulk: many", "entries in one call", "a second call for a file",
         "that may share blocks", "src/scan.rs")
    part(470, 92, 200, 143, purple, "one pass", "in listing order", "adds up each folder", "a hard link is charged", "to its first path", "src/scan.rs")
    part(710, 20, 200, 86, pink, "screen", "keys walk the result", "src/screen.rs, look.rs")
    part(710, 120, 200, 86, pink, "list", "rows for a pipe", "src/main.rs")
    part(710, 220, 200, 86, pink, "JSON", "ncdu's export format", "src/json.rs")
    arrow(160, 163, 200, 163)
    arrow(430, 163, 470, 163)
    arrow(670, 163, 710, 63)
    arrow(670, 163, 710, 163)
    body.append(f'<path d="M315 244 V285 H703" fill="none" stroke="{rgb(NEON)}" stroke-width="1.5"/>')
    body.append(f'<path d="M710 285 l-9 -5 v10 z" fill="{rgb(NEON)}"/>')
    body.append(f'<text x="330" y="276" font-size="12" fill="{rgb(quiet)}">each entry with its own numbers</text>')
    svg("00-architecture", "How phootprint is built", 930, 326, body)


def main():
    wanted = tuple(sys.argv[1:]) or ("",)
    if "00".startswith(wanted):
        architecture()
    subprocess.run(READY.split(), check=True, cwd=ROOT)
    if "film".startswith(wanted):
        film()
        print("film", flush=True)
    for name, columns, rows, pane, steps in PICTURES:
        if name.startswith(wanted):
            draw(name, picture(columns, rows, pane, steps))
            print(name, flush=True)


if __name__ == "__main__":
    main()
