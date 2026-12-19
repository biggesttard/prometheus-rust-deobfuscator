"""Round-trip tests: obfuscate -> deobfuscate -> run both and compare the output.

    python tests/run.py --obf path/to/leakD-rs --lua path/to/lua5.1 [--seeds 3] [--fuzz 200]
"""
import argparse
import faulthandler
import glob
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.setrecursionlimit(6000)

PRESETS = ["Minify", "Weak", "Cff", "Vmify", "Medium", "Strong"]


def step(name, **settings):
    return {"Name": name, "Settings": settings}


# every step on its own, and stacks the presets never use
CONFIGS = {
    "wrap": [step("WrapInFunction"), step("WrapInFunction")],
    "addvararg": [step("AddVararg")],
    "numbers": [step("NumbersToExpressions")],
    "split": [step("SplitStrings")],
    "split-strcat": [step("SplitStrings", ConcatenationType="strcat", MinLength=1, MaxLength=2)],
    "split-table": [step("SplitStrings", ConcatenationType="table", MinLength=1, MaxLength=2)],
    "split-custom": [step("SplitStrings", ConcatenationType="custom", MinLength=1, MaxLength=2)],
    "proxify": [step("ProxifyLocals")],
    "encrypt": [step("EncryptStrings")],
    "constarray": [step("ConstantArray", Treshold=1, StringsOnly=False, Shuffle=True, Rotate=True,
                        LocalWrapperCount=2, LocalWrapperTreshold=1, LocalWrapperArgCount=5, Encoding="mixed")],
    "constarray64": [step("ConstantArray", Encoding="base64", Treshold=0.5)],
    "constarray85": [step("ConstantArray", Encoding="base85", StringsOnly=True)],
    "antitamper": [step("AntiTamper", UseDebug=False)],
    "antitamper-debug": [step("AntiTamper")],
    "vm-twice": [step("Vmify"), step("Vmify")],
    "antitamper-vm": [step("AntiTamper", UseDebug=False), step("Vmify")],
    "split-vm": [step("SplitStrings"), step("WatermarkCheck", Content="hi"), step("Vmify")],
    "watermarkcheck": [step("WatermarkCheck", Content="hi")],
    "source-stack": [step("SplitStrings"), step("ProxifyLocals"), step("EncryptStrings"), step("ConstantArray"),
                     step("NumbersToExpressions"), step("AddVararg"), step("WrapInFunction")],
    "before-vm": [step("EncryptStrings"), step("ConstantArray"), step("NumbersToExpressions"), step("Vmify")],
    "cff-twice": [step("Cff"), step("Cff"), step("ConstantArray"), step("Cff"), step("NumbersToExpressions")],
}


def run_lua(lua, path, timeout=20):
    r = subprocess.run([lua, path], capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    err = r.stderr.decode("latin-1").strip().splitlines()
    return r.returncode, r.stdout, err[0] if err else ""


def check(job):
    """A hanging job leaves its stack in <tmp>/hang-<case>.txt."""
    path = os.path.join(job[6], "hang-%s-%s-%d.txt" % (os.path.basename(job[2]), job[3], job[5]))
    with open(path, "w") as log:
        faulthandler.dump_traceback_later(15, file=log)
        started = time.time()
        try:
            return check_one(job) + (time.time() - started,)
        finally:
            faulthandler.cancel_dump_traceback_later()


def check_one(job):
    """Returns (label, problem or None, seconds spent deobfuscating)."""
    obf, lua, src, label, config, seed, tmp, luau = job
    from prom_deobf import deobfuscate
    base = os.path.join(tmp, "%s-%s-%d" % (os.path.basename(src), label, seed))
    name = "%s [%s seed %d]" % (os.path.basename(src), label, seed)
    lang = "--LuaU" if luau else "--Lua51"
    spent = 0
    try:
        if config is None:
            opts = ["--preset", label]
        else:
            with open(base + ".json", "w") as f:
                json.dump({"LuaVersion": "LuaU" if luau else "Lua51", "VarNamePrefix": "", "PrettyPrint": False,
                           "NameGenerator": "MangledShuffled", "Steps": config}, f)
            opts = ["--config", base + ".json"]

        def obfuscate(args, src, out):
            return subprocess.run([obf, "--nocolors", *args, "--seed", str(seed), lang, "--out", out, src],
                                  capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
        r = obfuscate(opts, src, base + ".obf.lua")
        if not os.path.exists(base + ".obf.lua"):
            return name, "SKIP: obfuscator failed: " + (r.stdout + r.stderr).decode("latin-1")[-300:], 0
        with open(base + ".obf.lua", encoding="latin-1", newline="") as f:
            text = f.read()
        start = time.time()
        result = deobfuscate(text)
        spent = time.time() - start
        with open(base + ".out.lua", "w", encoding="latin-1", newline="\n") as f:
            f.write(result.source)
        for left in ("Tamper Detected", "unknown VM opcode"):
            if left in result.source and left not in open(src, encoding="latin-1").read():
                return name, "leftover: " + left, spent
        a, b = src, base + ".out.lua"
        if luau:                            # no Luau runtime here: run both through the VM instead
            for x, y in ((src, base + ".a.lua"), (base + ".out.lua", base + ".b.lua")):
                r = obfuscate(["--preset", "Vmify"], x, y)
                if not os.path.exists(y):
                    return name, "result does not compile: " + (r.stdout + r.stderr).decode("latin-1")[-300:], spent
            a, b = base + ".a.lua", base + ".b.lua"
        want, got = run_lua(lua, a), run_lua(lua, b)
        if want[:2] != got[:2] and not luau and run_lua(lua, base + ".obf.lua")[:2] == got[:2]:
            return name, "SKIP: the obfuscator itself changed the behaviour", spent
        if want[:2] != got[:2]:
            w, g = want[1].splitlines(), got[1].splitlines()
            at = next((i for i, (x, y) in enumerate(zip(w, g)) if x != y), min(len(w), len(g)))
            return name, "output differs at line %d: %r / %r %s" % (at + 1, w[at:at + 1], g[at:at + 1], got[2]), spent
        return name, None, spent
    except Exception:
        return name, traceback.format_exc(limit=-3), spent


def main():
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--obf", required=True)
    ap.add_argument("--lua", required=True)
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--fuzz", type=int, default=0, help="number of random programs")
    ap.add_argument("--fuzz-start", type=int, default=0)
    ap.add_argument("--luau", action="store_true", help="let random programs use Luau syntax")
    ap.add_argument("--only", default="")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) * 3 // 4))
    ap.add_argument("--tmp")
    args = ap.parse_args()
    tmp = args.tmp or tempfile.mkdtemp(prefix="promtest")
    os.makedirs(tmp, exist_ok=True)
    jobs = []
    variants = [(p, None) for p in PRESETS] + list(CONFIGS.items())
    if args.fuzz:
        import fuzz
        for k in range(args.fuzz_start, args.fuzz_start + args.fuzz):
            src = os.path.join(tmp, "fuzz%d.lua" % k)
            with open(src, "w", newline="\n") as f:
                f.write(fuzz.program(k, args.luau))
            label, config = ("Vmify", None) if k % 4 else variants[k // 4 % len(variants)]
            jobs.append((args.obf, args.lua, src, label, config, k, tmp, args.luau))
    else:
        for src in sorted(glob.glob(os.path.join(HERE, "cases", "*.lua*"))):
            for label, config in variants:
                for seed in range(1, args.seeds + 1):
                    jobs.append((args.obf, args.lua, src, label, config, seed, tmp, src.endswith(".luau")))
    jobs = [j for j in jobs if args.only in "%s-%s" % (os.path.basename(j[2]), j[3])]
    start, bad, slow = time.time(), 0, 0
    with ProcessPoolExecutor(args.jobs) as pool:
        for name, problem, spent, total in pool.map(check, jobs, chunksize=2):
            if total > 10:
                print("slow: %s took %.0fs" % (name, total))
            slow = max(slow, spent)
            if problem and problem.startswith("SKIP"):
                print(name, problem)
            elif problem:
                bad += 1
                if bad <= 25:
                    print("FAIL", name, "\n    ", problem.strip().replace("\n", "\n     "))
    print("%d of %d passed in %.0fs (slowest deobfuscation %.2fs)" % (len(jobs) - bad, len(jobs), time.time() - start, slow))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
