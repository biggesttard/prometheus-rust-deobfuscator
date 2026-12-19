"""Deobfuscate samples/ and compare with output/.

    python tests/check_samples.py                compare the text
    python tests/check_samples.py --lua lua5.1   also run the Lua 5.1 results and compare what they print
    python tests/check_samples.py --update       rewrite output/ after an intended change
"""
import argparse
import glob
import os
import subprocess
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from deobf import default_output  # noqa: E402
from prom_deobf import deobfuscate  # noqa: E402


def read(path):
    with open(path, encoding="latin-1", newline="") as f:
        return f.read()


def printed(lua, path):
    p = subprocess.run([lua, path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    return p.returncode, p.stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lua")
    ap.add_argument("--update", action="store_true")
    args = ap.parse_args()
    bad = 0
    paths = sorted(glob.glob(os.path.join(ROOT, "samples", "*.lua*")))
    if not paths:
        raise SystemExit("no samples found")
    for path in paths:
        got, out = deobfuscate(read(path)).source, default_output(path)
        if args.update:
            with open(out, "w", encoding="latin-1", newline="\n") as f:
                f.write(got)
        problem = None
        if not os.path.exists(out) or read(out) != got:
            problem = "differs from " + os.path.relpath(out, ROOT)
        elif args.lua and path.endswith(".lua"):
            original = os.path.join(ROOT, "samples", "original", "demo.lua")
            if printed(args.lua, original) != printed(args.lua, out):
                problem = "prints something else than the original"
        bad += problem is not None
        print("FAIL" if problem else "ok  ", os.path.basename(path), problem or "", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    # deeply nested sources need more stack than the main thread offers
    sys.setrecursionlimit(20000)
    threading.stack_size(200 * 1024 * 1024)
    code = [1]

    def run():
        code[0] = main()
    t = threading.Thread(target=run)
    t.start()
    t.join()
    sys.exit(code[0])
