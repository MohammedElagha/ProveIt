#!/usr/bin/env python3
"""Measure what recording one command costs, without a model.

    bench.py [--tree NAME=CHECKOUT ...] [--files 2000 10000 50000] [--rounds 6] [--repeat 10] [--dirty 20] [--plain]

Builds one synthetic repository per size and prints median and p95 of evidence.execute(["true"]) in it. Several checkouts
of ProveIt take turns on the same repository, so that other load on the machine affects all of them.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WORKER = """
import json, sys, time
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1] + "/scripts")
from pathlib import Path
from proveit_lib import evidence, runs
root, state, times = Path(sys.argv[2]), Path(sys.argv[3]), []
if not state.exists():
    state.write_text(runs.create([root], mode="quick", baseline_id="none", task="T")["id"])
path = runs.run_path(state.read_text())
for _ in range(int(sys.argv[4]) + 1):
    start = time.perf_counter()
    evidence.execute(path, ["true"], root, "x")
    times.append(time.perf_counter() - start)
print(json.dumps(times[1:]))
"""


def build(root, count, dirty, plain):
    for n in range(count):
        file = root / ("d%03d" % (n // 100)) / ("f%05d.py" % n)
        if n % 100 == 0:
            file.parent.mkdir(parents=True)
        file.write_text("value = %d\n" % n)
    if not plain:
        time.sleep(1.1)  # files as young as the index would be read again by every Git call
        for step in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
            subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "gc.auto=0"] + step, cwd=str(root), check=True)
    for n in range(dirty):
        (root / ("d%03d" % (n // 100)) / ("f%05d.py" % n)).write_text("value = -%d\n" % n)
    time.sleep(2.1)  # younger hashes are not cached


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tree", action="append", metavar="NAME=CHECKOUT")
    p.add_argument("--files", type=int, nargs="+", default=[2000, 10000, 50000])
    p.add_argument("--rounds", type=int, default=6)
    p.add_argument("--repeat", type=int, default=10)
    p.add_argument("--dirty", type=int, default=20)
    p.add_argument("--plain", action="store_true", help="a folder without Git")
    args = p.parse_args()
    trees = dict(t.split("=", 1) for t in args.tree or ["current=%s" % Path(__file__).resolve().parents[2]])
    for count in args.files:
        tmp = Path(tempfile.mkdtemp(prefix="proveit-bench-"))
        try:
            build(tmp / "repo", count, args.dirty, args.plain)
            times = {name: [] for name in trees}
            for _ in range(args.rounds):
                for name, tree in trees.items():
                    env = dict(os.environ, PROVEIT_STATE_DIR=str(tmp / ("state-" + name)))
                    done = subprocess.run([sys.executable, "-c", WORKER, tree, str(tmp / "repo"), str(tmp / (name + ".run")), str(args.repeat)], env=env, stdout=subprocess.PIPE, check=True)
                    times[name] += json.loads(done.stdout)
            for name, values in times.items():
                values.sort()
                print("%6d files  %-8s median %7.1f ms   p95 %7.1f ms   (n=%d)" % (
                    count, name, values[len(values) // 2] * 1000, values[int(len(values) * 0.95)] * 1000, len(values)), flush=True)
        finally:
            shutil.rmtree(str(tmp), ignore_errors=True)


if __name__ == "__main__":
    main()
