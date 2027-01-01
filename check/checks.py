"""Drives the built program from outside and compares it with programs that are right.

Every check names its intent and the source of its expected answer:
program (du, gdu or dust, run live), system (lstat), specification, or ours (only our own rule).
"""

import argparse
import atexit
import collections
import ctypes
import json
import os
import re
import resource
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import time
import unicodedata

import tree

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROGRAM = os.path.join(HERE, "target/release/phootprint")
WORK = os.path.join(HERE, "tmp/check-%d" % os.getpid())
CHECKS = []
MOUNTS = []
DUST_GAVE_UP = []  # the roots, for the soak to count


def check(intent, source, every_tree=False, timed=False):
    def add(function):
        function.part = "timed" if timed else "trees" if every_tree else "fixed"
        CHECKS.append((intent, source, function, every_tree))
        return function

    return add


# Running programs and reading their rows


def run(*command, cwd=None):
    # In the C locale du prints ? for every letter outside ASCII.
    env = dict(os.environ, LC_ALL="en_US.UTF-8")
    p = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=120)
    return p.returncode, os.fsdecode(p.stdout), os.fsdecode(p.stderr)


def ours(*args, cwd=None):
    return run(PROGRAM, *args, cwd=cwd)


def rows(text, root, column=1):
    """The size, or with column 2 what a delete frees, and the path. Names may hold newlines, so a row starts where a size is followed by the root."""
    size = r"\d[\d.]*[KMGTPE]?"
    starts = list(re.finditer(rf"(?:\A|(?<=\n))({size})\t(?:({size})\t)?(?={re.escape(root)}(?:/|\n))", text))
    ends = [m.start() for m in starts[1:]] + [len(text)]
    assert not text or (starts and starts[0].start() == 0), f"not a list of rows: {text[:200]!r}"
    return [(m[column], text[m.end() : end - 1]) for m, end in zip(starts, ends)]


def by_path(some_rows):
    d = {path: size for size, path in some_rows}
    assert len(d) == len(some_rows), "a path has two rows"
    return d


def escape(path):
    return "".join("\\u" + "{%x}" % ord(c) if unicodedata.category(c) == "Cc" else c for c in path)


def kilobytes(size):
    return str(-(-int(size) // 1024))


def same_rows(got, want, name=lambda path: path):
    """Every row of the reference is ours too. More rows are later hard links and unreadable folders, both 0."""
    got, want = by_path(got), by_path(want)
    paid = {(s.st_dev, s.st_ino) for s in map(os.lstat, want)}
    for path, size in want.items():
        assert got.get(name(path)) == size, f"{path!r}: we say {got.get(name(path))}, the reference says {size}"
    more = set(got) - {name(path) for path in want}
    for path in (p for p in everything(list(want)) if name(p) in more):
        s = os.lstat(path)
        later_link = not stat.S_ISDIR(s.st_mode) and s.st_nlink > 1 and (s.st_dev, s.st_ino) in paid
        assert later_link or not listable(path), f"{path!r}: the reference has no such row"
        assert got[name(path)] == "0", f"{path!r}: an extra row says {got[name(path)]}, not 0"
        more.remove(name(path))
    assert not more, f"rows for paths that do not exist: {more}"


def listable(path):
    try:
        os.listdir(path)
        return True
    except PermissionError:
        return False
    except NotADirectoryError:
        return True


def everything(paths):
    """What is directly in the folders among the paths given."""
    for path in paths:
        if os.path.isdir(path) and not os.path.islink(path) and os.access(path, os.R_OK | os.X_OK):
            yield from (os.path.join(path, n) for n in os.listdir(path))


# Checks that run on every random tree and on the fixed trees


@check("space of every folder and file, as du -ak", "program", True)
def space(root):
    # A mounted disk may still change by itself, so du must say the same before and after.
    for _ in range(5):
        before = run("du", "-ak", root)[1]
        got = ours("-k", "-n", "0", root)[1]
        if before == run("du", "-ak", root)[1]:
            return same_rows(rows(got, root), rows(before, root))
    raise AssertionError("du never says the same twice")


@check("length of every folder and file, as gdu -a --apparent-size -B1", "program", True)
def length(root):
    want = rows(run("gdu", "-a", "--apparent-size", "-B1", root)[1], root)
    got = rows(ours("-l", "-k", "-n", "0", root)[1], root)
    same_rows(got, [(kilobytes(size), path) for size, path in want])


@check("sizes for people, as gdu -ah, for space and for length", "program", True)
def human(root):
    for our_option, option in (([], []), (["-l"], ["--apparent-size"])):
        want = rows(run("gdu", "-ah", *option, root)[1], root)
        got = rows(ours("-n", "0", *our_option, root)[1], root)
        same_rows(got, want, escape)


@check("the total, as dust, or as gdu where dust gives up", "program", True)
def total(root):
    _, out, err = run("dust", "-b", "-c", "-P", "-o", "kib", "-d", "0", root)
    if not out and "No such file or directory" in err:
        # dust gives up when a folder is inside one that can be listed but not searched. GNU du does not.
        assert any(not os.access(f, os.X_OK) and os.access(f, os.R_OK) for f, _, _ in os.walk(root)), err
        DUST_GAVE_UP.append(root)
        out = run("gdu", "-sk", root)[1]
    want = re.match(r"\s*(\d+)", out)
    assert want, f"cannot read what dust says: {out!r}"
    got = rows(ours("-k", "-n", "0", root)[1], root)[0]
    assert got == (want[1], root), f"we say {got}, dust says {want[1]}"


@check("the total is the sum of lstat blocks and lengths, each inode once", "system", True)
def lstat_sum(root):
    seen, blocks, size = set(), 0, 0
    stack = [root]
    while stack:
        path = stack.pop()
        s = os.lstat(path)
        if (s.st_dev, s.st_ino) in seen:
            continue
        seen.add((s.st_dev, s.st_ino))
        blocks += s.st_blocks
        if stat.S_ISREG(s.st_mode) or stat.S_ISLNK(s.st_mode):
            size += s.st_size
        elif stat.S_ISDIR(s.st_mode) and os.access(path, os.R_OK | os.X_OK):
            stack += [os.path.join(path, n) for n in os.listdir(path)]
    for option, want in ((), blocks * 512), (("-l",), size):
        got = rows(ours("-k", *option, root)[1], root)[0][0]
        assert got == kilobytes(want), f"{option}: we say {got}, lstat adds up to {kilobytes(want)}"


@check("what cannot be read is named on stderr and the exit code is that of du", "program", True)
def unreadable(root):
    want_code, _, err = run("du", "-ak", root)
    code, _, got = ours("-k", root)
    want = set()
    start = "du: " + re.escape(root)
    for m in re.finditer(rf"du: ({re.escape(root)}.*?): ([A-Z][a-z ]+)\n(?={start}|\Z)", err, re.S):
        folder = os.path.dirname(m[1])
        # du names each entry of a folder that can be listed but not searched, we name the folder once.
        path = m[1] if m[1] == root or os.access(folder, os.X_OK) else folder
        want.add(f"phootprint: {escape(path)}: {m[2]}")
    assert bool(want) == bool(err), f"cannot read what du says: {err!r}"
    assert sorted(got.split("\n")[:-1]) == sorted(want), f"we say {got!r}, du says {err!r}"
    assert code == want_code, f"we exit with {code}, du with {want_code}"


@check("total first, then largest first, equal sizes by path, and -n cuts the list", "ours", True)
def order(root):
    want = by_path(rows(run("gdu", "-a", "--apparent-size", "-B1", root)[1], root))
    full = rows(ours("-l", "-k", "-n", "0", root)[1], root)
    below = [path for _, path in full[1:]]
    assert full[0][1] == root and root not in below, "the total is not the first row"
    assert below == sorted(below, key=lambda p: (-int(want.get(p, 0)), os.fsencode(p))), "the rows are not in order"
    assert rows(ours("-l", "-k", "-n", "3", root)[1], root) == full[:4], "-n 3 is not the first three rows"
    assert rows(ours("-l", "-k", root)[1], root) == full[:21], "without -n there are not 20 rows"


def clone_fields(path):
    """Private size, flags and clone count, as the kernel gives them. All 0 on a disk that does not know them."""
    # 5 bitmaps, all attributes that are returned, then private size, flags and clone count.
    ask = struct.pack("HHIIIII", 5, 0, 0x80000000, 0, 0, 0, 0x8 | 0x200 | 0x1000)
    answer = ctypes.create_string_buffer(64)
    # 0x29: do not follow links, keep the layout when a field is missing, take the clone fields.
    if tree.LIBC.getattrlist(os.fsencode(path), ask, answer, len(answer), 0x29) != 0:
        raise OSError(ctypes.get_errno(), "getattrlist", path)
    return struct.unpack_from("<qQI", answer, 24)


def certain(path):
    """What a file gives back for certain once no name is left, by the three rules of ADR-001."""
    s = os.lstat(path)
    if stat.S_ISREG(s.st_mode):
        private, flags, clones = clone_fields(path)
        if clones > 1:
            return 0
        if flags & 1:
            return private
    return s.st_blocks * 512


def walk(root):
    yield root
    for path in everything([root]):
        if stat.S_ISDIR(os.lstat(path).st_mode):
            yield from walk(path)
        else:
            yield path


@check("frees at least: the private size of each file, in every folder that holds all its links", "system", True)
def frees(root):
    want, links = collections.Counter(), collections.defaultdict(list)

    def add(folder, size):
        while len(folder) >= len(root):
            want[folder] += size
            folder = os.path.dirname(folder)

    paths = list(walk(root))
    for path in paths:
        s = os.lstat(path)
        if stat.S_ISDIR(s.st_mode):
            add(path, s.st_blocks * 512)
        else:
            want[path] = certain(path) if s.st_nlink == 1 else 0
            links[s.st_dev, s.st_ino].append(path)
    for names in links.values():
        # Every folder that holds all the names gets the file, once. A name that is not seen means none does.
        if len(names) == os.lstat(names[0]).st_nlink:
            add(os.path.commonpath([os.path.dirname(name) for name in names]), certain(names[0]))
    got = by_path(rows(ours("-k", "-n", "0", root)[1], root, 2))
    assert set(got) == set(want), f"rows differ: {set(got) ^ set(want)}"
    for path in paths:
        assert got[path] == kilobytes(want[path]), f"{path!r}: we say {got[path]}, not {kilobytes(want[path])}"


def export(root, *options, cwd=None):
    """The items of an export by path, each with its folder's device filled in."""
    out = ours("--json", *options, root, cwd=cwd)[1]
    major, minor, about, top = json.loads(out, parse_constant=lambda c: 1 / 0)
    assert (major, minor) == (1, 2), "nlink is part of version 1.2"
    assert about["progname"] == "phootprint" and type(about["progver"]) is str, about
    assert abs(about["timestamp"] - time.time()) < 60, about
    items = {}

    def add(item, folder, device):
        info = item[0] if type(item) is list else item
        assert type(info["name"]) is str, info
        path = info["name"] if folder is None else os.path.join(folder, info["name"])
        assert folder is None or "/" not in info["name"], info
        assert path not in items, f"{path!r} is there twice"
        items[path] = dict(info, dev=info.get("dev", device), folder=type(item) is list)
        for child in item[1:] if type(item) is list else []:
            add(child, path, items[path]["dev"])

    assert type(top) is list, "the top is not a folder"
    add(top, None, 0)
    return items


@check("--json has the fields, types and ranges of the published ncdu format", "specification", True)
def json_format(root):
    numbers = {"asize": 63, "dsize": 63, "dev": 64, "ino": 64, "nlink": 32}
    items = export(root)
    assert next(iter(items)).startswith("/"), "the top name is not absolute"
    for path, item in items.items():
        assert len(os.fsencode(item["name"])) <= 32768
        for field, value in item.items():
            if field in numbers:
                assert type(value) is int and 0 <= value < 1 << numbers[field], f"{path!r}: {field} is {value!r}"
            else:
                assert field in ("name", "folder", "notreg", "read_error"), f"{path!r}: {field}"
                assert field == "name" or type(value) is bool, f"{path!r}: {field} is {value!r}"
        assert item.get("nlink", 1) >= 1 and not (item["folder"] and item.get("notreg")), item


@check("--json holds what lstat says about each path, and all paths that can be read", "system", True)
def json_values(root):
    items = export(root)
    want = {os.path.abspath(path): path for path in walk(root)}
    assert set(items) == set(want), f"paths differ: {set(items) ^ set(want)}"
    for path, item in items.items():
        s = os.lstat(path)
        folder, file = stat.S_ISDIR(s.st_mode), stat.S_ISREG(s.st_mode)
        # A folder's link count says nothing about hard links, and a pipe or device has no length of its own.
        nlink = 1 if folder else s.st_nlink
        closed = folder and not (listable(path) and (os.access(path, os.X_OK) or not os.listdir(path)))
        got = tuple(item[k] for k in ("folder", "asize", "dsize", "ino", "dev"))
        assert got == (folder, s.st_size, s.st_blocks * 512, s.st_ino, s.st_dev), f"{path!r}: {item}, lstat says {s}"
        got = (item.get("nlink", 1), item.get("notreg", False), item.get("read_error", False))
        assert got == (nlink, not folder and not file, closed), f"{path!r}: {item}, lstat says {s}"


@check("--json adds up to du and gdu, each inode once", "program", True)
def json_sums(root):
    space, length = {}, {}
    for item in export(root).values():
        space[item["dev"], item["ino"]] = item["dsize"]
        if not item["folder"]:
            length[item["dev"], item["ino"]] = item["asize"]
    want = rows(run("du", "-sk", root)[1], root)[0][0]
    assert kilobytes(sum(space.values())) == want, f"we add up to {kilobytes(sum(space.values()))}, du says {want}"
    want = rows(run("gdu", "-s", "--apparent-size", "-B1", root)[1], root)[0][0]
    assert sum(length.values()) == int(want), f"we add up to {sum(length.values())}, gdu says {want}"


EVERY_TREE = [function for _, _, function, every_tree in CHECKS if every_tree]


def all_of_the_above(root):
    for function in EVERY_TREE:
        function(root)


# Fixed cases


@check("hard links across folders are paid by the first path in listing order, links to links too", "system")
def hard_links(work):
    for name in "mkzba":
        os.mkdir(f"{work}/{name}")
    tree.write(f"{work}/m/one", 100000)
    os.symlink("x" * 200, f"{work}/m/link")
    for name in "kzba":
        os.link(f"{work}/m/one", f"{work}/{name}/one")
        os.link(f"{work}/m/link", f"{work}/{name}/link", follow_symlinks=False)
    space_rows = by_path(rows(ours("-k", "-n", "0", work)[1], work))
    length_rows = by_path(rows(ours("-l", "-k", "-n", "0", work)[1], work))
    for i, name in enumerate(os.listdir(work)):
        assert space_rows[f"{work}/{name}"] == ("0" if i else "100"), f"folder {name} is number {i}"
        assert length_rows[f"{work}/{name}"] == ("0" if i else "98"), f"folder {name} is number {i}"
    all_of_the_above(work)


@check("a tree with holes, odd names and closed folders, by all of the above", "program")
def awkward(work):
    tree.write(f"{work}/hole", 100000, 50 << 20)
    for i, name in enumerate(tree.ODD):
        # One accent written in two ways is one name on APFS, so each gets a number.
        os.mkdir(f"{work}/{name}{i}")
        tree.write(f"{work}/{name}{i}/{name}", i * 5000)
    for mode in (0o000, 0o111, 0o444):
        os.makedirs(f"{work}/mode {mode:o}/inside")
        tree.write(f"{work}/mode {mode:o}/file", 5000)
        os.chmod(f"{work}/mode {mode:o}", mode)
    all_of_the_above(work)


@check("sizes for people at every border, as gdu -h", "program")
def borders(work):
    sizes = {0, 1, 9, 10, 1000, 1023}
    for unit in (1 << 10, 1 << 20, 1 << 30, 1 << 40):
        for n in (1, 1.1, 1.5, 9.9, 9.95, 10, 99.5, 999, 1023, 1023.5):
            sizes |= {int(n * unit) + d for d in (-1, 0, 1)}
    for size in sizes:
        with open(f"{work}/{size}", "wb") as f:
            f.truncate(size)
    human(work)


@check("a folder of many long names and later hard links in it", "program")
def large_folder(work):
    os.mkdir(f"{work}/many")
    os.mkdir(f"{work}/other")
    for i in range(3000):
        tree.write(f"{work}/many/{i:0200}", i % 7)
        if i % 5 == 0:
            os.link(f"{work}/many/{i:0200}", f"{work}/{'many' if i % 2 else 'other'}/link{i}")
    all_of_the_above(work)


@check("folders deeper than the longest path the system takes, as gdu", "program")
def deep(work):
    fd = os.open(work, os.O_RDONLY)
    for i in range(12):
        os.mkdir("d" * 200, dir_fd=fd)
        fd, old = os.open("d" * 200, os.O_RDONLY, dir_fd=fd), fd
        os.close(old)
    f = os.open("last", os.O_CREAT | os.O_WRONLY, dir_fd=fd)
    os.write(f, b"x" * 9000)
    os.close(f)
    os.close(fd)
    # BSD du gives up here with "File name too long".
    code, out, err = run("gdu", "-ak", work)
    got_code, got, got_err = ours("-k", "-n", "0", work)
    assert (code, err) == (0, ""), f"gdu fails: {err[-200:]!r}"
    assert (got_code, got_err) == (0, ""), f"we fail: {got_err[-200:]!r}"
    assert by_path(rows(got, work)) == by_path(rows(out, work)), "the rows differ"


@check("real folders of the system, with compressed files, by all of the above", "program")
def real_folders(work):
    for root in ("/System/Applications/Calculator.app", "/usr/share/dict", "/private/etc"):
        all_of_the_above(root)


@check("a file, a link, a broken link, a folder with slashes and no argument at all, as du", "program")
def arguments(work):
    os.mkdir(f"{work}/folder")
    tree.write(f"{work}/folder/file", 5000)
    os.symlink("folder", f"{work}/link")
    os.symlink("nowhere", f"{work}/broken")
    for argument in ("folder/file", "link", "broken", "link/", "folder", "folder/", "folder//", ".", "./", f"{work}/link"):
        code, out, err = run("du", "-ak", argument, cwd=work)
        got = ours("-k", "-n", "0", argument, cwd=work)
        assert (got[0], got[2]) == (code, err) == (0, ""), f"{argument}: {got}"
        assert sorted(re.sub(r"\t\d+\t", "\t", got[1]).split("\n")) == sorted(out.split("\n")), f"{got[1]!r}, du says {out!r}"
    assert ours("-k", cwd=work) == ours("-k", ".", cwd=work), "no argument is not the same as ."


@check("a path that is not there: one line on stderr, no list, exit 1, as du", "program")
def missing(work):
    tree.write(f"{work}/file", 1)
    for argument in ("nope", "nope/", "", "file/", "file/x"):
        code, out, err = run("du", "-ak", argument, cwd=work)
        got = ours("-k", argument, cwd=work)
        assert got == (code, out, err.replace("du:", "phootprint:", 1)), f"we say {got}, du says {err!r}"
        assert (code, out) == (1, "") and err.count("\n") == 1


@check("a closed folder as the argument has a total, as gdu", "program")
def closed_argument(work):
    for mode in (0o000, 0o111, 0o444):
        root = f"{work}/{mode:o}"
        os.mkdir(root)
        tree.write(f"{root}/file", 5000)
        os.chmod(root, mode)
        want_code, want, _ = run("gdu", "-ak", root)
        code, out, err = ours("-k", "-n", "0", root)
        assert (code, rows(out, root)) == (want_code, rows(want, root)) == (1, [("0", root)]), out
        assert err == f"phootprint: {root}: Permission denied\n", err


@check("a file as the argument frees what its row in a folder says", "system")
def file_argument(work):
    tree.write(f"{work}/plain", 100000)
    tree.write(f"{work}/linked", 100000)
    os.link(f"{work}/linked", f"{work}/other link")
    tree.write(f"{work}/cloned", 100000)
    tree.clone(f"{work}/cloned", f"{work}/clone")
    tree.write(f"{work}/changed", 1000000)
    tree.clone(f"{work}/changed", f"{work}/changed clone")
    with open(f"{work}/changed", "r+b") as f:
        f.write(b"y" * 100000)
        os.fsync(f.fileno())
    os.symlink("plain", f"{work}/link")
    want = {"plain": "100", "linked": "0", "cloned": "0", "link": "0", "changed": kilobytes(certain(f"{work}/changed"))}
    assert 100 <= int(want["changed"]) < 900, "the changed clone does not share a part"
    for name, size in want.items():
        out = ours("-k", f"{work}/{name}")[1]
        assert rows(out, f"{work}/{name}", 2) == [(size, f"{work}/{name}")], f"{name}: {out!r}, not {size}"


@check("--json of the working folder has its whole path, and a file is refused", "ours")
def json_argument(work):
    os.mkdir(f"{work}/folder")
    tree.write(f"{work}/file", 1)
    for argument in (".", "./", f"{work}/", "../json_argument"):
        assert os.path.normpath(next(iter(export(argument, cwd=work)))) == work
    code, out, err = ours("--json", "file", cwd=work)
    assert (code, out, err) == (1, "", "phootprint: file: Not a directory\n"), (code, out, err)
    os.chmod(f"{work}/folder", 0)
    assert (ours("--json", work)[0], ours("--json", work)[2]) == (1, ours(work)[2]), "errors differ from the list"
    assert export(work, "-l", "-k", "-n", "1") == export(work), "the other options change the export"


@check("wrong use names the mistake and prints the usage on stderr, and exits with 2", "ours")
def usage(work):
    for args, mistake in (
        (["-z"], "-z is no option"),
        (["--nope"], "--nope is no option"),
        (["-\x1b"], "-\\u{1b} is no option"),
        (["-ké"], "-ké is no option"),
        ([".", "there"], "there is a second folder, and only one can be read"),
        (["-n"], "-n needs a number"),
        (["-n", "x"], "-n needs a number, not x"),
        (["-n", "-1"], "-n needs a number, not -1"),
        (["-kz"], "-z is no option"),
        (["-zk"], "-z is no option"),
        (["-kn"], "-n needs a number"),
        (["-n0k"], "-n needs a number, not 0k"),
        (["-xn-1"], "-n needs a number, not -1"),
        (["-"], "- is no option"),
        (["--help"], None),
        (["-h"], None),
    ):
        code, out, err = ours(*args, cwd=work)
        assert err.startswith((f"phootprint: {mistake}\n" if mistake else "") + "usage: "), f"{args}: {err!r}"
        assert (code, out) == (2, ""), f"{args}: exit {code}, {out!r}"
        assert "phootprint [options] [FOLDER]" in err and "-x, --one-disk" in err, f"{args}: {err!r}"
    assert ours("--length", "--one-disk", cwd=work) == ours("-l", "-x", cwd=work), "long names differ"


@check("short options combine: -kl is -k -l, and -n0 is -n 0", "specification")
def combined_options(work):
    # The source is POSIX, guidelines 5 and 6 for the arguments of a utility.
    for i in range(30):
        tree.write(f"{work}/{i}", i * 1000, 1 << 20)
    for together, apart in (
        (["-kl"], ["-k", "-l"]),
        (["-lxk"], ["-k", "-l", "-x"]),
        (["-n0"], ["-n", "0"]),
        (["-xkn5"], ["-x", "-k", "-n", "5"]),
        (["-ln", "7"], ["-l", "-n", "7"]),
        (["-kn3", "-l"], ["-k", "-n", "3", "-l"]),
    ):
        want = ours(*apart, work)
        assert want[0] == 0 and ours(*together, work) == want, f"{together} is not {apart}: {ours(*together, work)}"


@check("without -k control characters in paths print as their number", "ours")
def control_characters(work):
    name = "a\nb\x1b\x85\xe9"
    tree.write(f"{work}/{name}", 0)
    out = ours(work)[1]
    assert out == f"0\t0\t{work}\n0\t0\t{work}/{escape(name)}\n", out
    assert "\\u" + "{a}b" in out, out


@check("each complaint is one write, so that it cannot run into a row of the list on a terminal", "ours")
def whole_lines(work):
    for name in "abc":
        os.mkdir(f"{work}/{name}", 0)
    # A datagram socket keeps every write apart.
    got, err = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
    with got, err:
        subprocess.run([PROGRAM, work], stdout=subprocess.DEVNULL, stderr=err)
        got.setblocking(False)
        writes = [got.recv(4096) for _ in "abc"]
    want = [f"phootprint: {work}/{name}: Permission denied\n".encode() for name in "abc"]
    assert writes == want, writes


@check("a reader that stops early gets no complaint", "ours")
def early_end(work):
    for i in range(3000):
        tree.write(f"{work}/{i:0200}", 0)
    # No shell: a quote in the path of the clone would end the command.
    with subprocess.Popen([PROGRAM, "-n", "0", work], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        head = subprocess.run(["head", "-n", "1"], stdin=p.stdout, capture_output=True)
        p.stdout.close()
        err = p.stderr.read()
    assert err == b"" and head.stdout.count(b"\n") == 1, err


@check("an output that cannot be written to its end is an error, for the list and for --json", "ours")
def cut_output(work):
    for i in range(30):
        tree.write(f"{work}/{i}", 0)

    def small():
        # A limit on the size of a file stands in for a full disk: it stops the write in the middle, too.
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        resource.setrlimit(resource.RLIMIT_FSIZE, (100, 100))

    for args in ([], ["-k", "-n", "0"], ["--json"]):
        with open(f"{work}/out", "wb") as out:
            p = subprocess.run([PROGRAM, *args, work], stdout=out, stderr=subprocess.PIPE, preexec_fn=small, timeout=60)
        assert os.path.getsize(f"{work}/out") == 100, "the output is not cut, so this check sees nothing"
        assert (p.returncode, p.stderr) == (1, b"phootprint: stdout: File too large\n"), f"{args}: {p}"


# Other disks: small images, mounted inside the work folder only


def image(work, name, at, *options):
    file = f"{work}/{name}.dmg"
    code, _, err = run("hdiutil", "create", "-quiet", "-size", "20m", "-volname", name, *options, file)
    assert code == 0, f"hdiutil create: {err}"
    attach(file, at)


def attach(file, at):
    os.makedirs(at, exist_ok=True)
    MOUNTS.append(at)
    code, _, err = run("hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", at, file)
    assert code == 0, f"hdiutil attach: {err}"


def detach_all():
    while MOUNTS:
        at = MOUNTS[-1]
        # A busy machine holds on to a disk for a while. Force is only for after two plain tries.
        for force in ([], [], ["-force"], ["-force"], ["-force"], ["-force"]):
            if not os.path.ismount(at) or run("hdiutil", "detach", "-quiet", *force, at)[0] == 0:
                break
            time.sleep(2)
        assert not os.path.ismount(at), f"cannot detach {at}"
        MOUNTS.pop()


def one_disk(root):
    for _ in range(5):
        before = run("gdu", "-axk", root)
        got = ours("-x", "-k", "-n", "0", root)
        if before == run("gdu", "-axk", root):
            assert got[0] == before[0] and bool(got[2]) == bool(before[2]), got[2]
            return same_rows(rows(got[1], root), rows(before[1], root))
    raise AssertionError("gdu never says the same twice")


@check("another disk inside: counted as du does, left out by -x as gdu does", "program")
def other_disk(work):
    root = f"{work}/root"
    os.makedirs(f"{root}/here")
    tree.write(f"{root}/here/file", 5000)
    image(work, "one", f"{root}/here/one", "-fs", "APFS")
    tree.write(f"{root}/here/one/file", 300000)
    os.mkdir(f"{root}/here/one/folder")
    os.link(f"{root}/here/one/file", f"{root}/here/one/folder/link")
    detach_all()
    # A copy of the image gives two disks with the same inode numbers, each with its own files.
    shutil.copy(f"{work}/one.dmg", f"{work}/two.dmg")
    attach(f"{work}/one.dmg", f"{root}/here/one")
    attach(f"{work}/two.dmg", f"{root}/two")
    a, b = (os.lstat(f"{root}/{n}/file") for n in ("here/one", "two"))
    assert a.st_ino == b.st_ino and a.st_dev != b.st_dev, "the two disks do not share an inode number"
    space(root)
    one_disk(root)
    one_disk(f"{root}/two")
    for function in (frees, json_format, json_values, json_sums):
        function(root)
    assert sorted(export(root, "-x")) == [root, f"{root}/here", f"{root}/here/file"], "-x does not hold for --json"
    inside = [p for _, p in rows(ours("-x", "-k", "-n", "0", root)[1], root)]
    assert sorted(inside) == [root, f"{root}/here", f"{root}/here/file"], inside
    # A closed disk is still another disk: -x leaves it out without a word.
    os.chmod(f"{root}/two", 0)
    one_disk(root)
    os.chmod(f"{root}/two", 0o755)


@check("a FAT disk, where folders own blocks and sizes round, as du and gdu", "program")
def fat(work):
    root = f"{work}/root"
    os.mkdir(root)
    image(work, "FAT", f"{root}/fat", "-fs", "MS-DOS FAT16", "-fsargs", "-c 1 -F 16")
    os.makedirs(f"{root}/fat/a/b/c")
    for i, size in enumerate((1, 300, 512, 513, 1024, 1025, 1536, 5000)):
        tree.write(f"{root}/fat/a/{i}", size)
        tree.write(f"{root}/fat/a/b/{i}", size + 1)
    odd = [p for _, p in rows(run("du", "-a", f"{root}/fat")[1], f"{root}/fat") if os.lstat(p).st_blocks % 2]
    assert len(odd) > 5, "no size on this disk needs rounding"
    assert os.lstat(f"{root}/fat/a").st_blocks > 0, "folders own no blocks on this disk"
    file = f"{root}/fat/a/7"
    assert rows(ours("-k", file)[1], file, 2) == [("5", file)], "FAT knows no clones, so a file frees its space"
    for start in (root, f"{root}/fat", f"{root}/fat/a"):
        all_of_the_above(start)
        one_disk(start)


def fill(path, size, at=0):
    """Random bytes, so that nothing can store them in less space."""
    with open(path, "r+b" if at else "wb") as f:
        f.seek(at)
        f.write(os.urandom(size))


MB = 1000000


def deletes(work):
    """What to build in the folders in and out, what is deleted, and what our number must be."""
    IN, OUT = f"{work}/in", f"{work}/out"

    def plain():
        fill(f"{IN}/a", 50 * MB)

    def links_inside():
        os.makedirs(f"{IN}/x/y")
        fill(f"{IN}/x/a", 50 * MB)
        os.link(f"{IN}/x/a", f"{IN}/x/y/a")
        os.link(f"{IN}/x/a", f"{IN}/b")

    def link_outside():
        links_inside()
        os.link(f"{IN}/b", f"{OUT}/b")

    def original_of_changed():
        fill(f"{IN}/a", 50 * MB)
        tree.clone(f"{IN}/a", f"{OUT}/a")
        fill(f"{OUT}/a", 10 * MB, 20 * MB)

    def compressed():
        with open(f"{work}/text", "w") as f:
            f.write(os.urandom(50 * MB).hex())
        assert run("ditto", "--hfsCompression", "--noclone", f"{work}/text", f"{IN}/a")[0] == 0
        os.remove(f"{work}/text")
        assert os.lstat(f"{IN}/a").st_flags & stat.UF_COMPRESSED, "ditto does not compress"

    def resource_fork():
        fill(f"{IN}/a", 50 * MB)
        fill(f"{IN}/a/..namedfork/rsrc", 50 * MB)

    def one_clone():
        fill(f"{IN}/a", 50 * MB)
        tree.clone(f"{IN}/a", f"{OUT}/a")

    def both_clones():
        fill(f"{IN}/a", 50 * MB)
        tree.clone(f"{IN}/a", f"{IN}/b")

    def third_changed():
        both_clones()
        tree.clone(f"{IN}/a", f"{OUT}/c")
        fill(f"{OUT}/c", 10 * MB, 20 * MB)

    return [
        (plain, IN, "equal"),
        (plain, f"{IN}/a", "equal"),
        (links_inside, IN, "equal"),
        (original_of_changed, IN, "equal"),
        (original_of_changed, f"{IN}/a", "equal"),
        (compressed, IN, "equal"),
        (resource_fork, IN, "equal"),
        (one_clone, IN, "zero"),
        (link_outside, IN, "zero"),
        (both_clones, IN, "not above"),
        (third_changed, IN, "not above"),
    ]


@check("frees at least, against the free space of a disk before and after a real delete", "system")
def real_deletes(work):
    disk = f"{work}/disk"
    options = ("-size", "2g", "-type", "SPARSE", "-fs", "APFS", "-volname", "frees")
    code, _, err = run("hdiutil", "create", "-quiet", *options, f"{work}/frees")
    assert code == 0, f"hdiutil create: {err}"

    def free():
        # Only a fresh mount tells what is really free.
        detach_all()
        attach(f"{work}/frees.sparseimage", disk)
        s = os.statvfs(disk)
        return s.f_bavail * s.f_frsize

    attach(f"{work}/frees.sparseimage", disk)
    cases = []
    for i, case in enumerate(deletes("")):
        folder = f"{disk}/{i}"
        os.makedirs(f"{folder}/in")
        os.makedirs(f"{folder}/out")
        build, _, _ = deletes(folder)[i]
        build()
        cases.append((build.__name__, folder + case[1], case[2]))
    before = free()
    wrong = []
    for name, target, rule in cases:
        # Bytes are not printed, and a kilobyte is far below the tolerance.
        said = int(rows(ours("-k", "-n", "0", target)[1], target, 2)[0][0]) * 1024
        shutil.rmtree(target) if os.path.isdir(target) else os.remove(target)
        after = free()
        freed, before = after - before, after
        right = {"equal": abs(said - freed) <= MB and freed > 9 * MB, "zero": said == 0 and freed < MB}
        if not right.get(rule, said <= freed + MB and freed > 9 * MB):
            wrong.append(f"{name} {os.path.basename(target)}: we say {said}, freed {freed}, must be {rule}")
    assert not wrong, "; ".join(wrong)


# The run


def remove(top):
    """Opens closed folders on the way down, then removes. Never enters a disk that is still mounted."""
    for folder, names, _ in os.walk(top):
        for path in (os.path.join(folder, name) for name in names):
            assert not os.path.ismount(path), f"{path} is still mounted, nothing removed"
            if not os.path.islink(path):
                try:
                    os.chmod(path, 0o755)
                except OSError as e:
                    assert e.errno == 63, e  # the path is too long, and such a folder is never closed
    shutil.rmtree(top)


def clean():
    detach_all()
    remove(WORK)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=int.from_bytes(os.urandom(3), "big"), help="of the first tree")
    parser.add_argument("--trees", type=int, default=200, help="how many random trees")
    parser.add_argument("--only", default="", help="only checks whose function name holds this")
    parser.add_argument("--part", choices=("trees", "fixed", "timed"), help="only those for random trees, those that measure time, or all others")
    options = parser.parse_args()
    chosen = [c for c in CHECKS if options.only in c[2].__name__ and options.part in (None, c[2].part)]
    failed = collections.defaultdict(list)
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, lambda *_: sys.exit(130))
    os.makedirs(WORK)
    atexit.register(clean)

    def attempt(function, work, where=""):
        try:
            function(work)
        except Exception as e:
            failed[function].append(f"{where}{type(e).__name__}: {str(e)[:600]}")

    for seed in range(options.seed, options.seed + options.trees):
        tree.build(f"{WORK}/tree", seed)
        for _, _, function, every_tree in chosen:
            if every_tree:
                attempt(function, f"{WORK}/tree", f"--seed {seed} --trees 1: ")
        remove(f"{WORK}/tree")
    for _, _, function, every_tree in chosen:
        if not every_tree:
            os.mkdir(f"{WORK}/{function.__name__}")
            attempt(function, f"{WORK}/{function.__name__}")
            detach_all()

    for intent, source, function, _ in chosen:
        print(f"{'FAIL' if failed[function] else 'ok  '} {source:13} {intent}")
        for line in failed[function][:3]:
            print(f"       {line}")
        if len(failed[function]) > 3:
            print(f"       and {len(failed[function]) - 3} more")
    sources = collections.Counter(source for _, source, _, _ in chosen)
    bad = sum(1 for lines in failed.values() if lines)
    print(f"{len(chosen) - bad} of {len(chosen)} checks pass, {options.trees} random trees from seed {options.seed}")
    print("sources: " + ", ".join(f"{s} {sources[s]}" for s in ("program", "system", "specification", "ours")))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    # screen.py adds its checks to the module, not to this script, so the module runs.
    import checks
    import screen  # noqa: F401

    checks.main()
