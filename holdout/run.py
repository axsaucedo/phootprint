#!/usr/bin/env python3
"""Holdout checks for disk-usage, by intent. 'run.py 1 2 5' runs only those intents. DISK_USAGE_BIN names another program."""
import json, random, statistics
from lib import *

MB, BYTES, LENGTH = 1 << 20, ("-B1",), ("--apparent-size", "-B1")
ODD = [" b", "\n", "\t", "\x1b[31m", "'\"\\", chr(0xE9), "e" + chr(0x301), chr(0x1F600)]

def grow(root, seed, entries=60, odd=False):
    """A random tree: nested folders, links to files and to symbolic links, holes, a pipe. Names are plain unless odd."""
    rng, folders, files = random.Random(seed), [root], []
    for i in range(entries):
        path = os.path.join(rng.choice(folders[-6:]), rng.choice("zkbqa") + str(i) + (rng.choice(ODD) if odd else ""))
        kind = rng.random()
        if kind < 0.25:
            os.mkdir(path)
            folders.append(path)
        elif kind < 0.45 and files:
            link(rng.choice(files), path)
        elif kind < 0.5:
            os.symlink("nowhere" * rng.randint(1, 9), path)
            files.append(path)
        else:
            files.append(put(path, rng.choice([0, 1, 4096, rng.randint(1, 90000)])))
            if kind > 0.9:
                os.truncate(path, 3000000)
    os.mkfifo(root + "/pipe")
    return root

def nest(root, names, every=False):
    """Folders inside each other, made step by step because the path gets longer than PATH_MAX, 1,024."""
    os.chdir(root)
    for i, name in enumerate(names):
        os.mkdir(name)
        os.chdir(name)
        if every or i == len(names) - 1:
            put("./file", 5000 * (i % 50 + 1))
    os.chdir(ROOT)
    return root

LONG = ["%02d" % i + "n" * 200 for i in range(12)]

def total(*args):
    return rows("-k", *args)[0][0]

def in_order(intent, name, listed, exact):
    """Largest first, equal sizes by path. Names here hold no character below '/', where two readings of 'by path' differ."""
    seen = [r[2] for r in listed[1:]]
    ok(intent, OURS, name, len(seen) > 1 and seen == sorted(seen, key=lambda p: (-int(exact.get(p, 0)), p)), "sorted", seen[:9])

# 1. The total of a folder, the same number du gives

def total_follows_the_tree():
    root = grow(fresh("total"), 1)
    for change in ("as made", "a file is added", "a folder goes", "a folder is moved in"):
        if change == "a file is added":
            put(root + "/added", 777777)
        elif change == "a folder goes":
            remove(max((p for p in walk(root)[1:] if os.path.isdir(p)), key=lambda p: int(du(p)[p])))
        elif change == "a folder is moved in":
            os.rename(grow(fresh("aside"), 2), root + "/moved")
        code, out, err = prog("-k", root)
        same(1, PROGRAM, "total equals du, " + change, (0, run(["/usr/bin/du", "-sk", root])[1], ""), (code, "%s\t%s\n" % split(out)[0][::2], err))
    same(1, PROGRAM, "total equals dust", run(["dust", "-bcP", "-d0", "-okib", root])[1].split()[0], total(root) + "K")
    same(1, PROGRAM, "without a folder it takes the current one", run(["/usr/bin/du", "-sk"], root)[1], "%s\t%s\n" % rows("-k", cwd=root)[0][::2])

def extreme_shapes():
    root = nest(fresh("deep"), LONG, True)
    code, out, err = prog("-k", "-n0", root)  # BSD du gives up at PATH_MAX, GNU du does not
    same(1, PROGRAM, "paths over PATH_MAX, every row equals gdu", (0, "", kilo(gdu(root, *BYTES))), (code, err, sizes(split(out))))
    root = nest(fresh("thin"), ["d"] * 1500)
    same(1, PROGRAM, "1,500 folders deep equals gdu", run(["gdu", "-sk", root])[1].split()[0], total(root))
    root = fresh("wide")
    for i in range(20000):
        put(root + "/a folder/%05d" % i, 1 + i % 3 * 4096, b"x")
    like(1, "20,000 files in one folder, every row equals du", du(root), rows("-k", "-n0", root))
    for args in (["-n0"], ["--json"]):
        p = subprocess.Popen([BIN, *args, root], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.stdout.read(10)
        p.stdout.close()
        err = p.stderr.read().decode()
        ok(1, OURS, "a closed pipe gives no panic, " + args[0], p.wait(30) is not None and "panic" not in err, "no panic", err)

def arguments():
    root = fresh("args")
    same(1, PROGRAM, "an empty folder is 0 and no error", (0, "0\t%s\n" % root, ""), (lambda c, o, e: (c, o.replace("0\t", "", 1), e))(*prog("-k", root)))
    put(root + "/real/file", 50000)
    os.symlink("real", root + "/link")
    for name in ("/link", "/real/file"):
        same(1, PROGRAM, "one row like du for " + name, run(["/usr/bin/du", "-k", root + name])[1], "".join("%s\t%s\n" % r[::2] for r in rows("-k", root + name)))
    code, out, err = prog(root + "/missing")
    same(1, OURS, "a missing path: exit 1, no output, one line", (1, "", 1), (code, out, err.count("\n")))
    for args in (["--nonsense"], [root, root]):
        code, out, err = prog(*args)
        same(1, OURS, "usage on stderr, exit 2, for %d arguments" % len(args), (2, "", True), (code, out, len(err) > 40))

# 2. The biggest folders and files below it, sorted

def rows_like_du():
    for seeds in (range(20), range(20, 40)):
        both = fresh("rows")  # one scan over many trees, and links stay inside each
        for seed in seeds:
            os.mkdir(both + "/%d" % seed)
            grow(both + "/%d" % seed, seed)
        listed = rows("-k", "-n0", both)
        like(2, "every row of 20 random trees equals du -ak", du(both), listed)
    in_order(2, "largest first, equal sizes by path", listed, gdu(both, *BYTES))
    like(2, "sizes for people equal gdu -h", gdu(both, "-h"), rows("-n0", both))
    for args, count in ((["-n", "7"], 8), ([], 21), (["-n", "9999"], len(listed))):
        same(2, OURS, "the total and then the first rows with %s" % (args or "no -n"), listed[:count], rows("-k", *args, both))
    huge = put(both + "/new/inner/huge", 9 * MB)
    same(2, OURS, "a new big file takes the lead with its folders", [both, both + "/new", both + "/new/inner", huge], [r[2] for r in rows("-k", "-n3", both)])

def odd_names():
    root = grow(fresh("odd"), 5, 90, odd=True)
    put(root + "/end\x7f\x9b1m", 100)
    out = prog("-n0", root)[1]
    like(2, "control characters are escaped, sizes equal gdu -h", gdu(root, "-h"), split(out), esc)
    left = {c for c in out if unicodedata.category(c) == "Cc"} - {"\n", "\t"}
    ok(2, OURS, "no control character reaches the output", out and not left, "none", left or "no output")

# 3. Walking with the keyboard

def entries(folder, shown, exact, listed):
    """What the screen must show for a folder: sizes and order from GNU du, 'frees at least' from the program's own list."""
    frees = {r[2]: r[1] for r in listed}
    kids = sorted((e for e in os.scandir(folder)), key=lambda e: (-int(exact.get(e.path, 0)), e.path))
    return [(shown.get(e.path, "0"), frees.get(e.path), esc(e.name) + "/" * e.is_dir(follow_symlinks=False)) for e in kids]

def walk_tree(name):
    root = fresh(name)
    for i in range(45):
        put(root + "/big/f%02d" % i, 4096 * (i + 1))
    for path, size in (("/big/sub/one", 3 * MB), ("/big/sub/deeper/two", MB), ("/middle/x", 2 * MB), ("/middle/hole", 10), ("/small", 5000)):
        put(root + path, size)
    os.truncate(root + "/middle/hole", 50 * MB)
    os.mkdir(root + "/empty")
    return root

def walk_in_and_out():
    root = walk_tree("walk")
    listed, exact, human = rows("-n0", root), gdu(root, *BYTES), gdu(root, "-h")
    want = {f: (root + f, entries(root + f, human, exact, listed), "space %s," % human[root + f]) for f in ("", "/big", "/big/sub", "/big/sub/deeper", "/empty")}
    with Screen(root) as s:
        def shows(name, folder, selected):
            view, chosen = s.view()
            same(3, PROGRAM, name, (*want[folder], selected), (s.lines()[0], view, " ".join(s.lines()[1].split()[:2]), chosen))
        shows("the start shows the folder, sizes as gdu", "", "big/")
        s.press("enter")
        shows("Enter goes in", "/big", "sub/")
        s.press("right", "right" if s.view()[1] == "deeper/" else "down")
        s.press("right")
        shows("Right goes in twice, to a file", "/big/sub/deeper", "two")
        s.press("enter", "right")
        shows("Enter and Right do nothing on a file", "/big/sub/deeper", "two")
        s.press("left")
        shows("Left goes out to the folder just left", "/big/sub", "deeper/")
        s.press("back", "left", "left", "back", "left")
        shows("going out stops at the start", "", "big/")
        s.press("down", "down", "down")
        shows("Down reaches the empty folder", "", "empty/")
        s.press("enter", "down", "up", "enter", "s", "s")
        shows("an empty folder stands every key", "/empty", None)
        s.press("left", "up", "up")
        shows("Up goes back to the second entry", "", "middle/")
        s.press("\x1b[A\r\x1b[B")
        shows("keys that arrive together all count", "/big", "f44")
        remove(root + "/big/sub")
        s.press("left", "enter")
        same(3, OURS, "walking does not scan again", want["/big"][1], s.view()[0])
        same(3, OURS, "q ends with 0 and the terminal is as before", (0, [], ""), (s.quit("q"), s.left_behind(), s.errors()))
    with Screen(root) as s:
        same(3, OURS, "Ctrl-C ends it and the terminal is as before", (True, []), (s.quit("enter", "ctrl-c") is not None, s.left_behind()))
    with Screen(root + "/small") as s:
        same(3, OURS, "a file on a terminal gives one row and no screen", (0, 1, True, []), (s.quit(), s.raw.count("\n"), s.lines()[0].split() == prog(root + "/small")[1].split(), s.left_behind()))

def odd_terminals():
    root = walk_tree("resize")
    big = root + "/big"
    names = [r[2] for r in entries(big, {}, gdu(root, *BYTES), [])]
    with Screen(root, height=10) as s:
        view, chosen = s.press("enter", *["down"] * 30).view()
        same(3, OURS, "the list scrolls with the selected line", (names[30], big, 6), (chosen, s.lines()[0], len(view)))
        ok(3, OURS, "the rows shown are neighbours", "\n".join(r[2] for r in view) in "\n".join(names), names[23:38], [r[2] for r in view])
        for at, (height, width) in enumerate(((5, 60), (30, 250), (3, 40), (12, 100))):
            s.resize(height, width)
            view, chosen = s.press("down").view()
            room = height - 4 if height >= 8 else height - 2  # the column line and the key row need 8 rows
            same(3, OURS, "after a resize to %d x %d the next key moves on" % (width, height), (names[31 + at], big[:width - 1], True), (chosen, s.lines()[0][:width - 1], 1 <= len(view) <= room))
        same(3, OURS, "q works after the resizes", (0, []), (s.quit("q"), s.left_behind()))
    for height, width in ((1, 1), (2, 5), (3, 12)):
        with Screen(root, height=height, width=width) as s:
            code = s.quit("down", "enter", "down", "s", "left", "up", "q")
            same(3, OURS, "a terminal of %d x %d is survived" % (width, height), (0, [], ""), (code, s.left_behind(), s.errors()))

def odd_names_on_screen():
    root = fresh("escape")
    bad = "red\x1b[31m\x1b[2J\x1b]0;title\x07\nnew\x9b5m"
    put(root + "/" + bad + "/in\rside", 90000)
    with Screen(root) as s:
        same(3, OURS, "a name with escape codes is shown escaped", [esc(bad) + "/"], [r[2] for r in s.view()[0]])
        s.press("enter")
        same(3, OURS, "also as the path and one level down", (esc(root + "/" + bad), esc("in\rside")), (s.lines()[0], s.view()[1]))
        ok(3, OURS, "its codes never reach the terminal", s.raw and not any(x in s.raw for x in ("\x1b[31m", "\x1b]0;", "\x9b", "\x07")), "none", "some")
    root = nest(fresh("deepscreen"), LONG, True)
    want = gdu(root, "-h")
    inside = "/".join([root] + LONG[:11])
    with Screen(root) as s:
        s.press(*["enter"] * 11, "s", "s")
        same(3, PROGRAM, "eleven folders down, past PATH_MAX, sizes as gdu", [(want[inside + "/" + n], n[:9]) for n in (LONG[11], "file")], [(r[0], r[2][:9]) for r in s.view()[0]])
        s.press(*["left"] * 14)
        same(3, OURS, "and all the way back", (root, 0), (s.lines()[0], s.quit("q")))

NEON, GROUND, CHOSEN, TURN = (184, 44, 255), (55, 13, 77), (50, 34, 77), ((168, 112, 255), (0, 176, 255), (255, 94, 135))
QUIET = {(230, 230, 230), (176, 176, 186), (150, 150, 150)}

def turns(colour):
    """Whether a colour lies on the way between two of the three turning colours, give or take rounding."""
    for a, b in zip(TURN, TURN[1:] + TURN[:1]):
        at = min(1, max(0, sum((q - p) * (c - p) for p, q, c in zip(a, b, colour)) / sum((q - p) ** 2 for p, q in zip(a, b))))
        if max(abs(p + at * (q - p) - c) for p, q, c in zip(a, b, colour)) <= 2:
            return True
    return False

def look():
    root, glow = walk_tree("look"), {}
    for pane, where in ((True, "in a ph pane"), (False, "without ph")):
        with Screen(root, height=24, width=120, pane=pane) as s:
            s.press("down", "s", "s")
            used = {tuple(map(int, c)) for c in re.findall(r"[34]8;2;(\d+);(\d+);(\d+)", s.raw)}
            cells = {(y, x): cell for y, line in enumerate(s.grid) for x, cell in enumerate(line)}
            glow[pane] = {at: text for at, (c, text, _) in cells.items() if c not in " │" and text not in QUIET}
            same(3, OURS, "the path, the column line, the bars and the keys glow " + where, {0, 2, 3, 4, 23}, {y for y, _ in glow[pane]})
            # The ADR gives no ground for the keys outside ph, so the key row is left out here. It gives no colour for the │ either.
            same(3, OURS, "the only grounds at rest are the look's " + where, {GROUND if pane else (13, 2, 20), CHOSEN}, {g for (y, _), (_, _, g) in cells.items() if pane or y < 23} - {None})
            chosen = next(y for y, line in enumerate(s.lines()) if line.startswith("▌"))
            same(3, OURS, "the selected row alone stands on its ground " + where, ({chosen}, {(230, 230, 230)}), ({y for (y, _), c in cells.items() if c[2] == CHOSEN and y < 23}, {c[1] for (y, x), c in cells.items() if y == chosen and c[0].isalnum()}))
            if pane:
                same(3, OURS, "what glows is exactly neon and nothing turns, also in motion", ({NEON}, True, []), (set(glow[True].values()), GROUND in used, [c for c in used if turns(c)]))
                same(3, OURS, "the columns have names and the keys row the place", (["size", "at", "least", "share", "name"], "2/4"), (re.findall("[a-z]+", s.lines()[2]), s.lines()[23].split()[-1]))
                s.resize(7, 59)
                s.press("up")
                same(3, OURS, "a small window has no bars, column line or key row", (False, "big/", "▌"), ("│" in "".join(s.lines()), s.view()[1], s.lines()[2][:1]))
            else:
                by_place = {}
                for (y, x), colour in glow[False].items():
                    by_place.setdefault((x + y) % 56, set()).add(colour)
                same(3, OURS, "without ph the two neon colours are absent, also in motion", set(), used & {NEON, GROUND})
                same(3, OURS, "the colours turn by place, once in 56 cells, through all three", (56, 1, True, True), (len(by_place), max(map(len, by_place.values())), all(turns(c) for c in glow[False].values()),
                     all(any(max(abs(p - q) for p, q in zip(stop, c)) < 12 for c in glow[False].values()) for stop in TURN)))
    same(3, OURS, "the same cells glow in both", sorted(glow[True]), sorted(glow[False]))

def bars_and_motion():
    root = walk_tree("bars")
    exact = {"space": gdu(root, *BYTES), "length": gdu(root, *LENGTH)}
    with Screen(root) as s:
        for folder, keys in (("", []), ("/big", ["enter"]), ("/middle", ["left", "down", "enter"])):
            s.press(*keys)
            for by, key in (("space", []), ("length", ["s"])):
                s.press(*key)
                wrong = []
                for m in s.entries():
                    want = int(exact[by][root + folder + "/" + m[5].rstrip("/")]) / int(exact[by][root + folder]) * len(m[4]) * 8
                    drawn = sum(" ▏▎▍▌▋▊▉█".index(c) for c in m[4])
                    wrong += [(m[5], want, drawn)] if abs(want - drawn) > 1 else []
                same(3, PROGRAM, "bars show the share of %s by %s, to an eighth of a cell" % (folder or "the start", by), [], wrong)
            s.press("s")
        size = len(s.raw)
        time.sleep(1)
        s.read(0)
        same(3, OURS, "nothing is drawn once it has settled", size, len(s.raw))
    keys = ["down", "s", "up", "enter", *["down"] * 9, "s", "up", "enter", "left", "enter", "s", "down", "down", "right", "left"]
    grids = []
    for pause in (None, 0.02, 0):
        with Screen(root) as s:
            if pause is None:
                s.press(*keys)
            else:
                for key in keys if pause else ["".join(KEYS.get(k, k) for k in keys)]:
                    os.write(s.fd, KEYS.get(key, key).encode())
                    time.sleep(pause)
                s.read()
            grids.append((s.lines(), s.grid))
    for name, (lines, grid) in zip(("20 ms apart", "in one piece"), grids[1:]):
        same(3, OURS, "keys typed %s land where slow keys do, colours too" % name, (grids[0][0], True), (lines, grid == grids[0][1]))
    for key in ("q", "ctrl-c"):
        for pause in (0.02, 0.1):
            with Screen(root, pane=pause > 0.05) as s:
                os.write(s.fd, b"s" + KEYS["down"].encode())
                time.sleep(pause)
                same(3, OURS, "%s %d ms into a motion leaves the terminal as before" % (key, pause * 1000), (0, [], ""), (s.quit(key), s.left_behind(), s.errors()))

def plain_when_not_a_terminal():
    root = walk_tree("plain")
    os.chmod(root + "/empty", 0)
    for pane in (False, True):
        place = {k: v for k, v in os.environ.items() if k != "PH_PANE"} | ({"PH_PANE": "1"} if pane else {})
        found = []
        for args in ([root], ["-k", "-n0", root], ["--json", root], ["--nonsense"], [root + "/missing"]):
            p = subprocess.run([BIN, *args], stdin=subprocess.DEVNULL, capture_output=True, env=place)
            with open(WORK + "/out", "w+b") as f:
                subprocess.run([BIN, *args], stdin=subprocess.DEVNULL, stdout=f, stderr=f, env=place)
                f.seek(0)
                both = f.read()
            found += [args] if b"\x1b" in p.stdout + p.stderr + both or not both else []
        same(3, OURS, "no escape byte in a pipe, a file, JSON or errors, %s ph" % ("in" if pane else "without"), [], found)
    os.chmod(root + "/empty", 0o755)

# 4. Space on disk or length of the files

def length_rows():
    for seed in (11, 12, 13):
        root = grow(fresh("length"), seed, 80)
        exact, listed = gdu(root, *LENGTH), rows("-l", "-k", "-n0", root)
        like(4, "length of every row equals gdu, tree %d" % seed, kilo(exact), listed)
    like(4, "length for people equals gdu -h", gdu(root, "--apparent-size", "-h"), rows("--length", "-n0", root))
    in_order(4, "sorted by the exact length", listed, exact)
    same(4, OURS, "frees at least does not depend on -l", {r[2]: r[1] for r in rows("-k", "-n0", root)}, {r[2]: r[1] for r in listed})
    hole = put(root + "/hole", 100000)
    os.truncate(hole, 90 * MB)
    same(4, PROGRAM, "a new file with a hole leads by length, and space still equals du", (hole, kilo(gdu(root, *LENGTH))[root], du(root)[root]), (rows("-l", "-n1", root)[1][2], total("-l", root), total(root)))

def switch_deep_inside():
    root = walk_tree("switch")
    space, length = (gdu(root, "-h"), gdu(root, *BYTES), rows("-n0", root)), (gdu(root, "--apparent-size", "-h"), gdu(root, *LENGTH), rows("-n0", root))
    with Screen(root) as s:
        s.press("down", "enter")
        for name, keys, folder, by, selected in (("inside a folder by space", [], "/middle", "space", "x"), ("s shows length and keeps the entry", ["s"], "/middle", "length", "x"),
                                                 ("it stays length on the way out", ["left"], "", "length", "middle/"), ("s again is space, same entry", ["s"], "", "space", "middle/")):
            s.press(*keys)
            shown = space if by == "space" else length
            same(4, PROGRAM, name, (entries(root + folder, *shown), selected, [by, shown[0][root + folder] + ","]), (*s.view(), s.lines()[1].split()[:2]))
    with Screen("-l", "-k", root) as s:
        same(4, PROGRAM, "the screen starts with length under -l, kilobytes under -k", ["length", kilo(length[1])[root] + ","], s.lines()[1].split()[:2])

# 5. Hard links are counted once

def three_links():
    root = fresh("links")
    mid = root + "/outer/mid"
    paths = [mid + "/a/one", mid + "/b/two", mid + "/c/deep/three", fresh("outside") + "/four"]
    put(paths[0], 3 * MB)
    put(root + "/outer/other", 40000)
    for path in paths[1:3]:
        link(paths[0], path)
    listed, space = rows("-k", "-n0", root), du(root)
    like(5, "three links in nested folders, rows equal du", space, listed)
    want = {p: "0" for p in paths[:3] + [mid + "/a", mid + "/b", mid + "/c", mid + "/c/deep"]} | {p: space[p] for p in (mid, root + "/outer", root)}
    same(5, OURS, "only the folders that hold all links free the file", want, {r[2]: r[1] for r in listed if r[2] in want})
    for folder in (mid + "/a", mid + "/b", mid + "/c"):
        same(5, PROGRAM, "scanned alone, %s pays in full" % folder[-1], du(folder)[folder], total(folder))
    link(paths[0], paths[3])
    same(5, OURS, "a fourth link outside: same total, only the rest is freed", (space[root], space[root + "/outer/other"]), rows("-k", root)[0][:2])
    for n, path in enumerate(paths[::-1]):
        os.remove(path)
        like(5, "after removing link %d the rows equal du" % (n + 1), du(root), rows("-k", "-n0", root))

def many_links():
    root, rng = fresh("many"), random.Random(3)
    folders = [root + "/" + "/".join(rng.sample("mkzbaq", rng.randint(1, 3))) + str(i) for i in range(60)]
    for i in range(400):
        spots = [os.path.join(f, "%d-%d" % (i, n)) for n, f in enumerate(rng.choices(folders, k=3))]
        put(spots[0], rng.randint(1, 20000))
        link(spots[0], spots[1])
        link(spots[0], spots[2])
    like(5, "the first path in listing order pays, as du", du(root), rows("-k", "-n0", root))
    like(5, "the same by length, as gdu", kilo(gdu(root, *LENGTH)), rows("-l", "-k", "-n0", root))
    same(5, OURS, "8 more scans give the same rows", 1, len({prog("-k", "-n0", root)[1] for _ in range(8)}))

# 6. What could not be read

def unreadable():
    root = grow(fresh("locked"), 21)
    modes = {root + "/closed": 0, root + "/half": 0o111, root + "/names": 0o444, root + "/inside/closed too": 0}
    for folder in modes:
        put(folder + "/file", 70000)
        put(folder + "/more/file", 70000)
    whole = du(root)[root]
    for folder, mode in modes.items():
        os.chmod(folder, mode)
    # A folder that can be listed but not searched is named once, du names each entry in it (ADR-001).
    want = sorted({"disk-usage" + re.sub("(/names)/[^:]*", r"\1", line[2:]) for line in run(["/usr/bin/du", "-sk", root])[2].splitlines()})
    code, out, err = prog("-k", "-n0", root)
    same(6, PROGRAM, "each is named once with du's words, exit 1", (1, want), (code, sorted(err.splitlines())))
    known = {p: s for p, s in kilo(gdu(root, *BYTES)).items() if "/names/" not in p}
    like(6, "the rest is counted, with a row for each, as gdu", known, [r for r in split(out) if "/names/" not in r[2]])
    code, out, err = prog("--json", root)
    marked = sorted(p for p, info, _ in items(json.loads(out)) if info.get("read_error") and "/names/" not in p)
    same(6, SPEC, "JSON marks them with read_error, exit 1", (1, sorted(modes)), (code, marked))
    with Screen(root) as s:
        ok(6, OURS, "the screen counts them", s.lines()[1].endswith(", ▲ 4 not read"), "▲ 4 not read", s.lines()[1])
        while s.view()[1] != "inside/" and s.view()[1] != s.press("down").view()[1]:
            pass
        s.press("enter")
        ok(6, OURS, "also inside a folder, for the whole scan", s.lines()[1].endswith(", ▲ 4 not read") and s.lines()[0] == root + "/inside", "▲ 4 not read", s.lines()[:2])
        same(6, PROGRAM, "the lines come only after q, exit 1", ("", 1, want, []), (s.errors(), s.quit("q"), sorted(s.errors().splitlines()), s.left_behind()))
    for folder in modes:
        os.chmod(folder, 0o755)
    code, out, err = prog("-k", root)
    same(6, PROGRAM, "readable again: the full total, exit 0, silent", (0, whole, ""), (code, out.split("\t")[0], err))
    os.chmod(root, 0)
    code, out, err = prog("-k", root)
    same(6, PROGRAM, "an unreadable start is 0 as in gdu, named as in du", (*run(["gdu", "-k", root])[:2], "disk-usage" + run(["/usr/bin/du", "-k", root])[2][2:]), (code, "".join("%s\t%s\n" % r[::2] for r in split(out)), err))
    with Screen(root) as s:
        s.press("down", "enter", "s", "left")
        same(6, OURS, "the screen stands an unreadable start, exit 1", (True, 1, []), (s.lines()[1].endswith(", ▲ 1 not read"), s.quit("q"), s.left_behind()))

# 7. Staying on one disk

def two_disks():
    a, b = Disk("holdout-a"), Disk("holdout-b")
    root = a.attach() + "/tree"
    put(root + "/in/other/under the mount", 600000)
    b.attach(root + "/in/other")
    for folder in (root + "/files", b.mount + "/files"):
        for path in [put(folder + "/%02d" % i, 9000 + 5000 * i) for i in range(60)]:  # files first, since a link uses up numbers too
            link(path, path + " link")
    while (first := du(root)) and not time.sleep(1) and first != du(root):
        pass  # macOS writes to a new disk for a while
    shared = {os.lstat(p).st_ino for p in walk(root + "/files")[1:]} & {os.lstat(p).st_ino for p in walk(b.mount + "/files")[1:]}
    ok(7, SYSTEM, "the test holds: linked files on both disks share inode numbers", len(shared) > 9, "over 9", len(shared))
    like(7, "without -x both disks count, as du", du(root), rows("-k", "-n0", root))
    here = gdu(root, "-x", *BYTES)
    listed, links = rows("-x", "-k", "-n0", root), {p: "0" for p in walk(root + "/files") if p not in here}
    same(7, PROGRAM, "with -x every row equals gdu -x, no mount point", kilo(here) | links, sizes(listed))
    same(7, PROGRAM, "with -l and --one-disk too", kilo(gdu(root, "-x", *LENGTH))[root], total("-l", "--one-disk", root))
    same(7, PROGRAM, "-x from the other disk counts that disk", kilo(gdu(b.mount, "-x", *BYTES))[b.mount], total("-x", b.mount))
    with Screen("-x", "-k", root) as s:
        while s.view()[1] != "in/" and s.view()[1] != s.press("down").view()[1]:
            pass
        s.press("enter")
        same(7, OURS, "the screen leaves the other disk out", (root + "/in", []), (s.lines()[0], s.view()[0]))
    for args, paths in (([], walk(root)), (["-x"], [p for p in walk(root) if not p.startswith(b.mount)])):
        found = items(json.loads(prog("--json", *args, root)[1]))
        same(7, SYSTEM, "JSON holds the same paths " + "".join(args), sorted(paths), sorted(p for p, _, _ in found))
        same(7, PROGRAM, "and adds up by device and inode " + "".join(args), int(gdu(root, *args, *BYTES)[root]), added_up(found))
    b.detach()
    same(7, PROGRAM, "the disk gone, what was under it counts, with and without -x", [du(root)[root]] * 2, [total(root), total("-x", root)])

# 8. What a delete frees

def real_deletes():
    disk = Disk("holdout-free", size="400m")
    root, data = disk.attach() + "/t/", 20 * MB
    for original, copy in (("full/file", "copy/file"), ("part/file", "changed/file"), ("pair/x", "pair/y")):
        os.makedirs(os.path.dirname(root + copy), exist_ok=True)
        subprocess.run(["/bin/cp", "-c", put(root + original, data), root + copy], check=True)
    with open(root + "changed/file", "r+b") as f:
        f.write(os.urandom(5 * MB))
    for first, *others in (("links/mid/a/one", "links/mid/b/two", "links/mid/c/deep/three"), ("half/in/file", "half/out/file")):
        put(root + first, data)
        for other in others:
            link(root + first, root + other)
    put(root + "links/other", 3 * MB)
    # In this order the promise changes on the way: the last clone and the last link come to own the blocks.
    for victim, about in (("copy", "a clone, the original stays"), ("full", "the original, its clone is gone"), ("changed", "a clone changed in part"), ("part", "its original, now alone"),
                          ("links/mid/a", "one of three links"), ("links/mid", "the folder with all links left"), ("half/in", "one of two links"), ("half/out", "the last link"),
                          ("pair", "two clones in one folder"), ("links", "a plain file")):
        said = {r[2]: int(r[1]) * 1024 for r in rows("-k", "-n0", root[:-1])}.get(root + victim)
        before = disk.free()
        remove(root + victim)
        freed = disk.free() - before
        # Clones that are all inside may show less than a delete frees, never more (ADR-001).
        passed = said is not None and said <= freed + 1000000 and (victim == "pair" or said >= freed - 1000000)
        ok(8, SYSTEM, "deleting %s frees what was said" % about, passed, "%d freed" % freed, "%s said" % said)
    like(8, "after ten deletes the rows still equal du", du(root[:-1]), rows("-k", "-n0", root[:-1]))

def disk_without_clones():
    disk = Disk("holdout-hfs", fs="HFS+", size="60m")
    root = disk.attach() + "/t"
    link(put(root + "/a/file", 9 * MB), root + "/a/link")
    put(root + "/b/file", 5 * MB)
    frees = {r[2]: r[1] for r in rows("-k", "-n0", root) if os.path.isdir(r[2])}
    same(8, PROGRAM, "without clones each folder frees its space, as du", {p: s for p, s in du(root).items() if os.path.isdir(p)}, frees)
    before = disk.free()
    remove(root + "/a")
    freed = disk.free() - before
    ok(8, SYSTEM, "a real delete there frees it", abs(freed - int(frees[root + "/a"]) * 1024) < 1000000, "%d freed" % freed, frees)

def frees_in_the_views():
    root = grow(fresh("views"), 31)
    put(root + "/first/file", 3 * MB)
    os.mkdir(root + "/second")
    subprocess.run(["/bin/cp", "-c", root + "/first/file", root + "/second/file"], check=True)
    listed, exact = rows("-k", "-n0", root), gdu(root, *BYTES)
    same(8, OURS, "no row frees more than its space", [], [r for r in listed if int(r[1]) > int(r[0])])
    same(8, OURS, "a clone promises 0 on both sides", {root + "/first": "0", root + "/second": "0"}, {r[2]: r[1] for r in listed if r[2] in (root + "/first", root + "/second")})
    with Screen("-k", root) as s:
        same(8, OURS, "line 2 says at least, with the number of the list", "space %s, frees at least %s" % listed[0][:2], s.lines()[1])
        same(8, OURS, "the entries show the numbers of the list", entries(root, kilo(exact), exact, listed), s.view()[0])
    ok(8, OURS, "the usage says at least", "at least" in prog("--nonsense")[2].lower(), "at least", prog("--nonsense")[2])

# 9. JSON

def items(document):
    """Every item as (path, info, is a folder), read as the published format says: no dev means that of the parent."""
    found, todo = [], [("", document[3], 0)]
    while todo:
        parent, node, dev = todo.pop()
        info = {"dev": dev, **(node[0] if isinstance(node, list) else node)}
        path = os.path.join(parent, info["name"])
        found.append((path, info, isinstance(node, list)))
        todo += [(path, kid, info["dev"]) for kid in node[1:]] if isinstance(node, list) else []
    return found

def added_up(found):
    return sum({(info["dev"], info["ino"]): info["dsize"] for _, info, _ in found}.values())

def json_export():
    root = grow(fresh("json"), 41, 90, odd=True)
    os.mkdir(root + "/empty")
    for change in ("as made", "after a change"):
        if change != "as made":
            put(root + "/new \"folder\"\\/file\x01", 12345)
        code, out, err = prog("--json", root)
        top = json.loads(out)
        same(9, SPEC, "the frame of the format, " + change, (0, "", 4, 1, 2, True), (code, err, len(top), *top[:2], {"progname", "progver", "timestamp"} <= set(top[2])))
        found, wrong = items(top), []
        same(9, SYSTEM, "every name, once, " + change, sorted(walk(root)), sorted(p for p, _, _ in found))
        for path, info, folder in found:
            st = os.lstat(path)
            real = stat.S_ISDIR(st.st_mode)
            want = [st.st_size, st.st_blocks * 512, st.st_ino, real, not real and not stat.S_ISREG(st.st_mode), real or st.st_nlink]
            seen = [info.get("asize"), info.get("dsize"), info.get("ino"), folder, info.get("notreg", False), folder or info.get("nlink", 1)]
            wrong += [(path, want, seen)] if want != seen else []
        same(9, SYSTEM, "size, blocks, inode, kind and links equal lstat, " + change, [], wrong)
        same(9, PROGRAM, "it adds up to gdu's total, " + change, int(gdu(root, *BYTES)[root]), added_up(found))
    same(9, OURS, "-l, -k and -n change nothing", top[3], json.loads(prog("--json", "-l", "-k", "-n", "3", root)[1])[3])
    name = json.loads(prog("--json", cwd=root)[1])[3][0]["name"]
    ok(9, SPEC, "the top name is absolute, also for the current folder", os.path.isabs(name) and os.path.samefile(name, root), root, name)
    alone = json.loads(prog("--json", root + "/empty")[1])[3]
    ok(9, SPEC, "an empty folder is a list of one", isinstance(alone, list) and len(alone) == 1, "one item", alone)
    root = nest(fresh("jsondeep"), LONG, True)
    found = items(json.loads(prog("--json", root)[1]))
    want = gdu(root, *BYTES)
    same(9, PROGRAM, "past PATH_MAX it holds every path and gdu's total", (sorted(want), int(want[root])), (sorted(p for p, _, _ in found), added_up(found)))

# 10. Speed

def speed():
    root, rng, made = fresh("speed"), random.Random(10), 0
    folders, times = [root], ([], [])
    while made < 110000:  # many small folders as in node_modules, some deep, and a few flat ones as in caches
        folder = os.path.join(rng.choice(folders[-400:]), "d%d" % made)
        os.mkdir(folder)
        folders.append(folder)
        count = 6000 if len(folders) % 400 == 0 else rng.choice([2, 5, 8, 12, 30, 30, 200])
        for i in range(count):
            put(folder + "/f%d" % i, rng.choice([0, 80, 900, 5000]), b"x")
        made += count + 1
    for turn in range(16):
        for who in (turn % 2, 1 - turn % 2):
            start = time.perf_counter()
            subprocess.run([[BIN, "-k", root], ["dust", "-b", "-c", "-P", "-o", "kib", root]][who], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=True)
            times[who].extend([time.perf_counter() - start] if turn else [])  # the first turn warms up
    ours, dust = (statistics.median(t) * 1000 for t in times)
    same(10, PROGRAM, "the timed tree of %d entries has du's total" % made, run(["/usr/bin/du", "-sk", root])[1].split()[0], total(root))
    ok(10, PROGRAM, "%.0f ms against dust %.0f ms, %.2f times, median of 15 turns" % (ours, dust, ours / dust), ours <= 1.10 * dust, "1.10 at most", "%.2f" % (ours / dust))

CHECKS = {1: (total_follows_the_tree, extreme_shapes, arguments), 2: (rows_like_du, odd_names), 3: (walk_in_and_out, odd_terminals, odd_names_on_screen, look, bars_and_motion, plain_when_not_a_terminal),
          4: (length_rows, switch_deep_inside), 5: (three_links, many_links), 6: (unreadable,), 7: (two_disks,), 8: (real_deletes, disk_without_clones, frees_in_the_views),
          9: (json_export,), 10: (speed,)}

if __name__ == "__main__":
    wanted = [int(a) for a in sys.argv[1:]] or list(CHECKS)
    if not os.access(BIN, os.X_OK):
        sys.exit("no program at " + BIN)
    os.makedirs(WORK)
    for intent in wanted:
        for check in CHECKS[intent]:
            try:
                check()
                detach_all()
            except Exception as error:  # a check that cannot finish is a failed check
                ok(intent, OURS, check.__name__ + " runs to its end", False, "no error", "%s: %s" % (type(error).__name__, error))
    print(", ".join("%s: %d pass, %d fail" % (source, *n) for source, n in sorted(COUNTS.items())))
    sys.exit(any(n[1] for n in COUNTS.values()))
