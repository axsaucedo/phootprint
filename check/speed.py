"""Times the program against dust on one generated tree. Fails when it takes more than 1.10 times as long."""

import argparse
import os
import random
import shutil
import statistics
import subprocess
import sys
import time

import tree
from checks import HERE, PROGRAM

TREE = os.path.join(HERE, "tmp/speed-tree")
ENTRIES, FOLDERS, CLONES, HARD_LINKS, LINKS = 200_000, 16_000, 10_000, 2_000, 2_000
ROUNDS = 20
MARK = 1.10


def build(root):
    """Folder by folder, as real trees grow. A few folders hold thousands of files, most hold a handful."""
    r = random.Random(20261224)
    # A fresh clone has no tmp/ yet.
    os.makedirs(root)
    folders = [root]
    for i in range(FOLDERS):
        folders.append(f"{r.choice(folders)}/d{i}")
        os.mkdir(folders[-1])
    files = ENTRIES - FOLDERS
    kinds = ["clone"] * CLONES + ["hard link"] * HARD_LINKS + ["link"] * LINKS
    kinds += ["file"] * (files - len(kinds))
    r.shuffle(kinds)
    homes = sorted(r.choices(range(len(folders)), [min(r.paretovariate(1.1), 5000) for _ in folders], k=files))
    written = []
    for i, (kind, home) in enumerate(zip(kinds, homes)):
        path = f"{folders[home]}/f{i}"
        if kind == "file" or not written:
            tree.write(path, min(int(r.lognormvariate(7.4, 1.6)), 4 << 20))
            written.append(path)
        elif kind == "clone":
            tree.clone(r.choice(written), path)
        elif kind == "hard link":
            os.link(r.choice(written), path)
        else:
            os.symlink(r.choice(written), path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--program", default=PROGRAM, help="a slowed one shows that this check can fail")
    program = parser.parse_args().program
    if not os.path.exists(TREE):
        print("building tmp/speed-tree, kept for the next run", flush=True)
        # Clones that were deleted leave a flag that slows the scan, so a half built tree goes as a whole.
        shutil.rmtree(TREE + ".part", ignore_errors=True)
        build(TREE + ".part")
        os.rename(TREE + ".part", TREE)

    commands = {"disk-usage": [program, "-k", TREE], "dust": ["dust", "-b", "-c", "-P", "-o", "kib", TREE]}
    times = {name: [] for name in commands}

    def once(name):
        with open(os.path.join(HERE, f"tmp/speed-{name}.txt"), "w") as out:
            start = time.perf_counter()
            subprocess.run(commands[name], stdout=out, check=True)
            return time.perf_counter() - start

    for name in commands:
        once(name)
    with open(os.path.join(HERE, "tmp/speed-disk-usage.txt")) as f:
        got = f.readline().split("\t")[0]
    want = subprocess.run(["du", "-sk", TREE], capture_output=True, text=True, check=True).stdout.split("\t")[0]
    if got != want:
        sys.exit(f"we say {got} KiB, du says {want}, so the time means nothing")
    print(f"{ENTRIES} entries, {got} KiB as du -sk, {ROUNDS} rounds, source: program (dust)", flush=True)

    before = os.getloadavg()
    for i in range(ROUNDS):
        for name in sorted(commands, reverse=i % 2):
            times[name].append(once(name))
    for name, t in times.items():
        print(f"{name:11} median {statistics.median(t) * 1000:.0f} ms, range {min(t) * 1000:.0f}-{max(t) * 1000:.0f}")
    print("load average before {:.0f} {:.0f} {:.0f}, after {:.0f} {:.0f} {:.0f}".format(*before, *os.getloadavg()))
    ratio = statistics.median(times["disk-usage"]) / statistics.median(times["dust"])
    print(f"{'ok  ' if ratio <= MARK else 'FAIL'} ratio of medians {ratio:.2f}, the mark is {MARK:.2f}")
    sys.exit(ratio > MARK)


if __name__ == "__main__":
    main()
