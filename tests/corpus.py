"""Round trip real code: obfuscate every file of a folder, deobfuscate it and compare.

Nothing from the folder is executed. The result must parse, contain no leftovers and use
the same strings, names and number of functions as the original.

    python tests/corpus.py --obf leakD-rs.exe --dir path/to/lua/files [--presets Medium Strong]

Use --write DIR to keep the results, for instance to run the project's own tests on them.
"""
import argparse
import collections
import glob
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def fingerprint(text):
    from prom_deobf.lua_ast import Func, Global, Method, Str, parse, walk
    from prom_deobf.passes import join_strings
    c, chunk = collections.Counter(), parse(text)
    join_strings(chunk)                # "a" .. "b" and "ab" are the same thing
    for n in walk(chunk):
        if isinstance(n, Str):
            c["string " + repr(n.v)] += 1
        elif isinstance(n, Global):
            c["global " + n.name] += 1
        elif isinstance(n, Method):
            c["method " + n.name] += 1
        elif isinstance(n, Func):
            c["function"] += 1
    return c


def one(job):
    path, rel, preset, seed, obf, tmp, write = job
    sys.setrecursionlimit(20000)
    import threading
    threading.stack_size(200 * 1024 * 1024)
    box = []

    def run():
        try:
            box.append(check(path, rel, preset, seed, obf, tmp, write))
        except Exception as e:
            box.append(("FAIL", "%s: %s" % (type(e).__name__, str(e)[:200]), 0, 0))
    t = threading.Thread(target=run)
    t.start()
    t.join()
    return (rel, preset) + box[0]


def check(path, rel, preset, seed, obf, tmp, write):
    from prom_deobf import deobfuscate
    with open(path, encoding="latin-1", newline="") as f:
        original = f.read()
    if original.startswith("#"):
        original = original[original.index("\n"):]
    base = os.path.join(tmp, "%s.%s" % (rel.replace(os.sep, "_"), preset))
    with open(base + ".in.lua", "w", encoding="latin-1", newline="") as f:
        f.write(original)
    p = subprocess.run([obf, "--nocolors", "--preset", preset, "--seed", str(seed), "--Lua51", "--out",
                        base + ".obf.lua", base + ".in.lua"], capture_output=True, stdin=subprocess.DEVNULL)
    if p.returncode or not os.path.exists(base + ".obf.lua"):
        return "SKIP", "obfuscator refused: " + (p.stdout + p.stderr).decode("latin-1").strip()[-120:], 0, 0
    with open(base + ".obf.lua", encoding="latin-1", newline="") as f:
        text = f.read()
    start = time.time()
    r = deobfuscate(text)
    took = time.time() - start
    if write:
        out = os.path.join(write, preset, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="latin-1", newline="\n") as f:
            f.write(r.source)
    a, b = fingerprint(original), fingerprint(r.source)
    if r.warnings:
        return "FAIL", "; ".join(r.warnings), took, len(text)
    if a != b:
        diff = ["%s %+d" % (k, b[k] - a[k]) for k in (a | b) if a[k] != b[k]]
        return "DIFF", ", ".join(diff[:6])[:240], took, len(text)
    return "ok", "", took, len(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--obf", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--presets", nargs="+", default=["Strong"])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--min-size", type=int, default=0)
    ap.add_argument("--max-size", type=int, default=10 ** 9)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--write")
    ap.add_argument("--tmp")
    args = ap.parse_args()
    sys.stdout.reconfigure(errors="replace")
    tmp = args.tmp or tempfile.mkdtemp(prefix="corpus-")
    os.makedirs(tmp, exist_ok=True)
    files = [p for p in glob.glob(os.path.join(args.dir, "**", "*.lua"), recursive=True)
             if args.min_size <= os.path.getsize(p) <= args.max_size]
    files.sort(key=os.path.getsize, reverse=True)
    jobs = [(p, os.path.relpath(p, args.dir), pre, args.seed, args.obf, tmp, args.write)
            for p in files for pre in args.presets]
    count, slow = collections.Counter(), []
    with ProcessPoolExecutor(args.jobs) as pool:
        for f in as_completed([pool.submit(one, j) for j in jobs]):
            rel, preset, state, note, took, size = f.result()
            count[state] += 1
            slow.append((took, rel, preset, size))
            if state != "ok":
                print("%s %s [%s] %s" % (state, rel, preset, note), flush=True)
    print(", ".join("%d %s" % (n, k) for k, n in count.most_common()))
    for took, rel, preset, size in sorted(slow, reverse=True)[:4]:
        print("  %5.1fs  %s [%s], %d KB obfuscated" % (took, rel, preset, size // 1024))
    return 1 if count["FAIL"] or count["DIFF"] else 0


if __name__ == "__main__":
    sys.exit(main())
