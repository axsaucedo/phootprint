"""Builds a random tree from a seed. The same seed gives the same tree."""

import ctypes
import os
import random

LIBC = ctypes.CDLL(None, use_errno=True)
ODD = [
    "new\nline", "\n", "tab\t2", "1\t2", "4\n8\tx", "\x1b[31mred", "\x7f", "\x85", "caf\xe9", "cafe" + chr(0x301),
    chr(0x1F980), " lead", "trail ", "-rf", "*", "back\\slash", "\\n", "'quote\"", "%s", ".hidden", chr(0x202E),
]
SIZES = [0, 1, 511, 512, 513, 1023, 1024, 1025, 4095, 4096, 4097, 10240, 102400]


def write(path, size, hole=0):
    with open(path, "wb") as f:
        f.truncate(hole + size)
        f.seek(hole)
        f.write(b"x" * size)


def clone(old, new):
    if LIBC.clonefile(os.fsencode(old), os.fsencode(new), 1) != 0:
        raise OSError(ctypes.get_errno(), "clonefile", new)


def build(root, seed):
    r = random.Random(seed)
    os.mkdir(root)
    folders, files, links = [root], [], []
    for i in range(r.randint(5, 60)):
        name = r.choice(ODD) + str(i) if r.random() < 0.3 else f"{r.choice('abmxz')}{i}"
        path = os.path.join(r.choice(folders), name)
        kind = r.choices(
            ["folder", "file", "hole", "hard link", "link", "hard link to link", "clone", "pipe"],
            [25, 30, 6, 20, 8, 6, 8, 1],
        )[0]
        if kind == "folder":
            os.mkdir(path)
            folders.append(path)
        elif kind == "hole":
            write(path, r.choice(SIZES), r.randrange(1 << 24))
            files.append(path)
        elif kind == "hard link" and files:
            os.link(r.choice(files), path)
        elif kind == "hard link to link" and links:
            os.link(r.choice(links), path, follow_symlinks=False)
        elif kind == "clone" and files:
            clone(r.choice(files), path)
            # A clone that is changed in part shares the rest.
            if r.random() < 0.5 and os.path.getsize(path) > 20000:
                with open(path, "r+b") as f:
                    f.write(b"y" * 5000)
        elif kind == "link":
            os.symlink(r.choice(files + folders + ["nowhere", "x" * 300]), path)
            links.append(path)
        elif kind == "pipe":
            os.mkfifo(path)
        else:
            write(path, r.choice(SIZES) if r.random() < 0.6 else r.randrange(300000))
            files.append(path)
    # Modes come last and deepest first, so that nothing is built inside a closed folder.
    for path in sorted(folders[1:], key=len, reverse=True):
        if r.random() < 0.06:
            os.chmod(path, r.choice([0o000, 0o111, 0o444]))
