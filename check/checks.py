"""Drives the built program from outside and compares it with programs that are right.

Every check names its intent and the source of its expected answer:
program (du, gdu or dust, run live), system (lstat), specification, or ours (only our own rule).
"""

import argparse
import atexit
import collections
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import unicodedata

import tree

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROGRAM = os.path.join(HERE, "target/release/disk-usage")
WORK = os.path.join(HERE, "tmp/check-%d" % os.getpid())
CHECKS = []
MOUNTS = []
DUST_GAVE_UP = []  # the roots, for the soak to count


def check(intent, source, every_tree=False):
    def add(function):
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


def rows(text, root):
    """Names may hold newlines, so a row starts where a size is followed by the root."""
    size = r"\d[\d.]*[KMGTPE]?"
    starts = list(re.finditer(rf"(?:\A|(?<=\n))({size})\t(?:({size})\t)?(?={re.escape(root)}(?:/|\n))", text))
    ends = [m.start() for m in starts[1:]] + [len(text)]
    assert not text or (starts and starts[0].start() == 0), f"not a list of rows: {text[:200]!r}"
    return [(m[1], text[m.end() : end - 1]) for m, end in zip(starts, ends)]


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
        want.add(f"disk-usage: {escape(path)}: {m[2]}")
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
        assert got == (code, out, err.replace("du:", "disk-usage:", 1)), f"we say {got}, du says {err!r}"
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
        assert err == f"disk-usage: {root}: Permission denied\n", err


@check("wrong use prints the usage on stderr and exits with 2", "ours")
def usage(work):
    for args in (["-z"], ["--nope"], [".", "."], ["-n"], ["-n", "x"], ["-n", "-1"], ["-kz"]):
        code, out, err = ours(*args, cwd=work)
        assert (code, out) == (2, ""), f"{args}: exit {code}, {out!r}"
        assert "disk-usage [options] [FOLDER]" in err and "-x, --one-disk" in err, f"{args}: {err!r}"
    assert ours("--length", "--one-disk", cwd=work) == ours("-l", "-x", cwd=work), "long names differ"


@check("without -k control characters in paths print as their number", "ours")
def control_characters(work):
    name = "a\nb\x1b\x85\xe9"
    tree.write(f"{work}/{name}", 0)
    out = ours(work)[1]
    assert out == f"0\t0\t{work}\n0\t0\t{work}/{escape(name)}\n", out
    assert "\\u" + "{a}b" in out, out


@check("a reader that stops early gets no complaint", "ours")
def early_end(work):
    for i in range(3000):
        tree.write(f"{work}/{i:0200}", 0)
    p = subprocess.run(f"'{PROGRAM}' -n 0 '{work}' | head -n 1", shell=True, capture_output=True)
    assert p.stderr == b"" and p.stdout.count(b"\n") == 1, p.stderr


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
        at = MOUNTS.pop()
        for force in ([], [], ["-force"], ["-force"]):
            if not os.path.ismount(at) or run("hdiutil", "detach", "-quiet", *force, at)[0] == 0:
                break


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
    for start in (root, f"{root}/fat", f"{root}/fat/a"):
        all_of_the_above(start)
        one_disk(start)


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
    options = parser.parse_args()
    chosen = [c for c in CHECKS if options.only in c[2].__name__]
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
