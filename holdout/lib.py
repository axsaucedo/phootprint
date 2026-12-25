"""What the holdout checks stand on: results, references, a small terminal, test disks."""
import atexit, codecs, fcntl, os, plistlib, pty, re, select, signal, stat, struct, subprocess, sys, termios, time, unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.abspath(os.environ.get("DISK_USAGE_BIN") or os.path.join(ROOT, "target/release/disk-usage"))
WORK = os.path.join(ROOT, "tmp", "holdout-%d" % os.getpid())
COUNTS, DISKS, PROGRAM, SYSTEM, SPEC, OURS = {}, [], "program", "system", "specification", "ours"

def ok(intent, source, name, passed, expected="", seen=""):
    COUNTS.setdefault(source, [0, 0])[0 if passed else 1] += 1
    print("%s  %d  %-13s %s" % ("pass" if passed else "FAIL", intent, source, name), flush=True)
    if not passed:
        print("        expected %s\n        seen     %s" % (ascii(expected)[:500], ascii(seen)[:500]), flush=True)

def same(intent, source, name, expected, seen):
    passed = expected == seen
    if not passed and isinstance(expected, dict) and isinstance(seen, dict):
        keys = [k for k in {**expected, **seen} if expected.get(k) != seen.get(k)]
        expected, seen = ("%d differ, such as %s" % (len(keys), [(k[-150:], d.get(k)) for k in keys[:2]]) for d in (expected, seen))
    ok(intent, source, name, passed, expected, seen)

def run(cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd or ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    return p.returncode, os.fsdecode(p.stdout), os.fsdecode(p.stderr)

def prog(*args, cwd=None):
    return run([BIN, *args], cwd)

def split(out):
    return [tuple(line.split("\t", 2)) for line in out.split("\n")[:-1]]

def rows(*args, cwd=None):
    """The program's list as [(size, frees, path)]. With -k only for names without a newline."""
    return split(prog(*args, cwd=cwd)[1])

def sizes(listed):
    return {r[2]: r[0] for r in listed}

def du(path):
    """BSD du, every row in kilobytes."""
    return {p: s for s, p in (line.split("\t", 1) for line in run(["/usr/bin/du", "-ak", path])[1].split("\n")[:-1])}

def gdu(path, *flags):
    """GNU du, every row, names of any kind."""
    return {p: s for s, p in (line.split("\t", 1) for line in run(["gdu", "-a0", *flags, path])[1].split("\0")[:-1])}

def kilo(table):
    return {p: str(-(-int(b) // 1024)) for p, b in table.items()}

def esc(text):
    return "".join("\\u{%x}" % ord(c) if unicodedata.category(c) == "Cc" else c for c in text)

def like(intent, name, reference, listed, change=lambda p: p):
    """Every row equals the reference. du leaves out the later paths of a hard link, the program shows them with 0 (ADR-002)."""
    root = min(reference, key=len)
    later = {change(p): "0" for p in walk(root) if p not in reference and os.path.lexists(p) and os.lstat(p).st_nlink > 1}
    want = {change(p): s for p, s in reference.items()} | later
    same(intent, PROGRAM, name, (len(want), want) if len(want) != len(listed) else want, (len(listed), sizes(listed)) if len(want) != len(listed) else sizes(listed))

def walk(root):
    return [root] + [os.path.join(d, n) for d, folders, files in os.walk(root) for n in folders + files]

def put(path, size, fill=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(os.urandom(size) if fill is None else fill * size)
    return path

def link(old, new):
    os.makedirs(os.path.dirname(new), exist_ok=True)
    os.link(old, new, follow_symlinks=False)

def fresh(name):
    path = os.path.join(WORK, name)
    remove(path)
    os.makedirs(path)
    return path

def remove(path):
    if os.path.lexists(path):
        subprocess.run(["/bin/chmod", "-R", "u+rwx", path], stderr=subprocess.DEVNULL)
        subprocess.run(["/bin/rm", "-rf", path], check=True)

class Disk:
    """A small disk image, not shown in the Finder. On a busy machine hdiutil hangs at times, so it is stopped and tried again."""
    def __init__(self, name, fs="APFS", size="40m"):
        self.image, self.mount = os.path.join(WORK, name + ".sparseimage"), fresh(name)
        DISKS.append(self)
        self.hdiutil("create", "-ov", "-size", size, "-fs", fs, "-type", "SPARSE", "-volname", name, self.image)

    def hdiutil(self, verb, *args):
        for _ in range(3):
            try:
                return subprocess.run(["/usr/bin/hdiutil", verb, "-quiet", *args], check=True, timeout=60)
            except subprocess.TimeoutExpired:
                self.detach()
        raise RuntimeError("hdiutil %s hung three times, this says nothing about the program" % verb)

    def attach(self, mount=None):
        self.mount = mount or self.mount
        self.hdiutil("attach", "-nobrowse", "-owners", "on", "-mountpoint", self.mount, self.image)
        return self.mount

    def detach(self):
        """By the image's own path, since an image can be attached without a mount when its creation is cut short."""
        for force in ([], [], ["-force"], ["-force"], []):
            images = plistlib.loads(subprocess.run(["/usr/bin/hdiutil", "info", "-plist"], capture_output=True, check=True).stdout)["images"]
            devices = [i["system-entities"][0]["dev-entry"] for i in images if i["image-path"] == self.image and i["system-entities"]]
            if not devices:
                return
            try:
                subprocess.run(["/usr/bin/hdiutil", "detach", "-quiet", devices[0], *force], timeout=60)
            except subprocess.TimeoutExpired:
                pass  # the next turn uses force
            time.sleep(0.5)
        raise RuntimeError("cannot detach " + self.image)

    def free(self):
        """Free bytes after a remount, when the system has really given the blocks back."""
        self.detach()
        self.attach()
        seen = [-1]
        while len(seen) < 20 and seen[-1] not in seen[:-1]:
            time.sleep(0.2)
            v = os.statvfs(self.mount)
            seen.append(v.f_bavail * v.f_frsize)
        return seen[-1]

def detach_all():
    while DISKS:
        DISKS[-1].detach()
        DISKS.pop()

@atexit.register
def cleanup():
    detach_all()
    remove(WORK)

for number in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(number, lambda *a: sys.exit(1))

# The program runs under a leader, as under a shell. When a session leader ends, macOS revokes the terminal,
# and then nobody could look at the state the program left behind.
LEADER = """import signal, subprocess, sys, time
signal.signal(signal.SIGINT, lambda *a: None)
code = subprocess.run(sys.argv[2:], stderr=open(sys.argv[1] + ".err", "wb")).returncode
open(sys.argv[1] + ".code", "w").write(str(code) + ".")
time.sleep(600)"""
KEYS = {"up": "\x1b[A", "down": "\x1b[B", "right": "\x1b[C", "left": "\x1b[D", "enter": "\r", "back": "\x7f", "ctrl-c": "\x03"}
ROW = re.compile("([▌ ])\\s*(\\S+)\\s+(\\S+)\\s+(?:│([^│]*)│\\s*)?(.*)")  # mark, size, frees at least, bar, name
TOKEN = re.compile(r"\x1b\[([?>=]?)([\d;]*)([@-~])|\x1b[()].|\x1b[^\[()]|[^\x1b]", re.S)

class Screen:
    """Runs the program in a pseudo terminal and keeps what a real terminal would show. Every character is one column wide.
    A cell is (character, text colour, ground colour). 'pane' says whether the program thinks it runs in a ph pane."""
    def __init__(self, *args, height=60, width=250, pane=False):
        self.h, self.w, self.raw, self.rest, self.modes = height, width, "", "", {7: True, 25: True}
        self.pen, self.r, self.c = {}, 0, 0
        self.decode = codecs.getincrementaldecoder("utf-8")("replace").decode  # one read can end inside a character
        self.grid = [[(" ", None, None)] * width for _ in range(height)]
        self.log = os.path.join(WORK, "screen-%d" % time.monotonic_ns())
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            time.sleep(0.2)  # by then the parent has set the size
            os.environ.pop("PH_PANE", None)
            os.environ.update({"PH_PANE": "1"} if pane else {})
            os.execv(sys.executable, [sys.executable, "-c", LEADER, self.log, BIN, *args])
        self.tell_size()
        self.before = self.settings()
        self.read(10)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        subprocess.run(["/usr/bin/pkill", "-KILL", "-P", str(self.pid)])
        os.kill(self.pid, signal.SIGKILL)
        os.close(self.fd)
        os.waitpid(self.pid, 0)

    def tell_size(self):
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", self.h, self.w, 0, 0))

    def settings(self):
        now = termios.tcgetattr(self.fd)
        now[3] &= ~termios.PENDIN  # the kernel sets this one by itself
        return now

    def read(self, first=3):
        """Reads until the program is quiet, so until its motion of 200 ms has settled. Only the first byte may take long."""
        wait, end = first, time.time() + 20
        while time.time() < end and select.select([self.fd], [], [], 0 if self.code() is not None else wait)[0]:
            self.feed(self.decode(os.read(self.fd, 65536)))
            wait = 3 if self.modes.get(2026) else 0.3  # never in the middle of a synchronised redraw

    def feed(self, text):
        self.raw += text
        text, self.rest, at = self.rest + text, "", 0
        while at < len(text):
            m = TOKEN.match(text, at)
            if not m:
                self.rest = text[at:]
                return
            at = m.end()
            if m.group(3):
                self.control(m.group(1), [int(n or 0) for n in m.group(2).split(";")], m.group(3))
            elif len(m.group()) == 1:
                self.char(m.group())

    def char(self, c):
        if c == "\r":
            self.c = 0
        elif c == "\t":
            self.c = min(self.w - 1, self.c // 8 * 8 + 8)
        elif c == "\n":
            if self.r == self.h - 1:
                self.grid = self.grid[1:] + [[self.cell(" ")] * self.w]
            self.r = min(self.h - 1, self.r + 1)
        elif c >= " ":
            if self.c >= self.w and self.modes[7]:
                self.char("\r"), self.char("\n")
            self.c = min(self.c, self.w - 1)
            self.grid[self.r][self.c] = self.cell(c)
            self.c += 1

    def cell(self, c):
        return c, self.pen.get(38), self.pen.get(48)

    def paint(self, n):
        """Colours as 38;2;R;G;B and 48;2;R;G;B. Any other number is kept by itself, so that nothing stays on unseen."""
        while n:
            if n[0] in (38, 48) and n[1:2] == [2]:
                self.pen[n[0]] = tuple(n[2:5])
                n = n[5:]
                continue
            gone = {0: list(self.pen), 39: [38], 49: [48], 22: [1, 2]}.get(n[0], [n[0] - 20])
            self.pen = {k: v for k, v in self.pen.items() if k not in gone}
            if 0 < n[0] < 22 or n[0] in range(30, 39) or n[0] in range(40, 49):
                self.pen[n[0]] = True
            n = n[1:]

    def control(self, mark, n, kind):
        one = max(1, n[0])
        if kind in "Hf":
            self.r, self.c = min(one, self.h) - 1, min(max(1, (n + [1])[1]), self.w) - 1
        elif kind in "ABCDGd":
            self.r = min(self.h - 1, max(0, {"A": self.r - one, "B": self.r + one, "d": one - 1}.get(kind, self.r)))
            self.c = min(self.w - 1, max(0, {"D": self.c - one, "C": self.c + one, "G": one - 1}.get(kind, self.c)))
        elif kind in "JK":
            here = self.r * self.w + min(self.c, self.w - 1)
            low, high = (self.r * self.w, (self.r + 1) * self.w) if kind == "K" else (0, self.h * self.w)
            for i in range(*{0: (here, high), 1: (low, here + 1)}.get(n[0], (low, high))):
                self.grid[i // self.w][i % self.w] = self.cell(" ")
        elif kind == "m" and not mark:
            self.paint(n)
        elif kind in "hl" and mark == "?":
            self.modes.update({mode: kind == "h" for mode in n})

    def press(self, *keys):
        """Sends each key and waits for its redraw. Other text is sent in one piece."""
        for key in keys:
            os.write(self.fd, KEYS.get(key, key).encode())
            self.read()
        return self

    def resize(self, height, width):
        blank = (" ", None, None)
        self.grid = [[(self.grid[r] + [blank] * width)[c] if r < self.h else blank for c in range(width)] for r in range(height)]
        self.h, self.w, self.r, self.c = height, width, min(self.r, height - 1), min(self.c, width - 1)
        self.tell_size()
        self.read(0.5)

    def lines(self):
        return ["".join(cell[0] for cell in line).rstrip() for line in self.grid] + [""]

    def view(self):
        """The entries shown, as [(size, frees, name)], and the name of the selected one."""
        found = self.entries()
        return [(m[2], m[3], m[5]) for m in found], next((m[5] for m in found if m[1] == "▌"), None)

    def entries(self):
        """The rows between the column line and the key row, which are both gone below 8 rows (ADR-002). A row that does not read stays whole."""
        lines = self.lines()[3:self.h - 1] if self.h >= 8 else self.lines()[2:self.h]
        return [ROW.match(line) or [line] * 6 for line in lines if line]

    def code(self):
        """The exit code, None while the program runs."""
        text = open(self.log + ".code").read() if os.path.exists(self.log + ".code") else ""
        return int(text[:-1]) if text.endswith(".") else None

    def quit(self, *keys):
        """Ends the program and gives its exit code, None when it still runs after 10 seconds."""
        self.press(*keys)
        for _ in range(100):
            if self.code() is None:
                time.sleep(0.1)
        self.read(0)
        return self.code()

    def errors(self):
        return open(self.log + ".err").read()

    def left_behind(self):
        """What is not as before the program: settings, line wrap, cursor, other screen, mouse, paste and synchronised modes, colours."""
        on = [m for m in (1, 47, 1000, 1002, 1003, 1047, 1049, 2004, 2026) if self.modes.get(m)]
        return ["settings"] * (self.settings() != self.before) + ["wrap off"] * (not self.modes[7]) + ["no cursor"] * (not self.modes[25]) + ["colours"] * bool(self.pen) + on
