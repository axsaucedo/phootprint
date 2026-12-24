"""Runs every check for random trees on very many of them, 50 side by side, so each program runs once per 50."""

import argparse
import atexit
import os
import signal
import sys

import checks
import tree

TOGETHER = 50
ROOT = os.path.join(checks.WORK, "trees")


def failures(seeds, root):
    """Builds one tree per seed, runs every check on root, and removes the trees."""
    os.mkdir(ROOT)
    for seed in seeds:
        tree.build(f"{ROOT}/{seed}", seed)
    lines = []
    for function in checks.EVERY_TREE:
        try:
            function(root)
        except Exception as e:
            lines.append(f"{function.__name__}: {type(e).__name__}: {str(e)[:600]}")
    checks.remove(ROOT)
    return lines


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=int.from_bytes(os.urandom(3), "big"), help="of the first tree")
    parser.add_argument("--trees", type=int, default=10000)
    parser.add_argument("--program", default=checks.PROGRAM, help="a broken one shows that the soak can fail")
    options = parser.parse_args()
    checks.PROGRAM = options.program
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, lambda *_: sys.exit(130))
    os.makedirs(checks.WORK)
    atexit.register(checks.clean)

    end = options.seed + options.trees
    print(f"{options.trees} random trees from seed {options.seed}", flush=True)
    done = roots = bad = 0
    for first in range(options.seed, end, TOGETHER):
        seeds = range(first, min(first + TOGETHER, end))
        lines = failures(seeds, ROOT)
        done += len(seeds)
        roots += 1
        if lines:
            bad += 1
            print(f"FAIL seeds {seeds[0]} to {seeds[-1]}", *lines, sep="\n  ")
            alone = {seed: failures([seed], f"{ROOT}/{seed}") for seed in seeds}
            for seed in (s for s in seeds if alone[s]):
                print(f"  seed {seed}, again with: make test ARGS='--seed {seed} --trees 1'", *alone[seed], sep="\n    ")
            if not any(alone.values()):
                print("  no tree of these fails alone: a timeout under load, or only side by side")
        if done % 1000 == 0 or lines:
            print(f"{done} trees, {bad} of {roots} roots fail", flush=True)
        if bad == 5:
            print("stopped after 5 roots that fail")
            break
    print(f"dust gave up on {checks.DUST_GAVE_UP.count(ROOT)} of {roots} roots, gdu gave the total there")
    print(f"{done} trees from seed {options.seed}, {roots} roots of up to {TOGETHER}, {bad} roots fail")
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
