#!/usr/bin/env python3
"""Prometheus-Rust deobfuscator. Usage: python deobf.py input.lua [-o output.lua]"""
import argparse
import os
import sys

from prom_deobf import LuaSyntaxError, deobfuscate
from prom_deobf.decompile import DecompileError
from prom_deobf.vm import VMError

HERE = os.path.dirname(os.path.abspath(__file__))
CREDIT = "Based on Prometheus by Elias Oelschner, https://github.com/prometheus-lua/Prometheus"


def default_output(path):
    name, ext = os.path.splitext(os.path.basename(path))
    return os.path.join(HERE, "output", name + ".deobf" + (ext or ".lua"))


def main():
    ap = argparse.ArgumentParser(description="Deobfuscate Lua / Luau scripts produced by Prometheus-Rust.",
                                 epilog=CREDIT, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("-o", "--output", help="default: output/<name>.deobf.<ext>")
    ap.add_argument("--keep-names", action="store_true", help="keep the names found in the file where possible")
    ap.add_argument("--no-devirt", action="store_true", help="undo the outer layers only and leave the VM in place")
    ap.add_argument("--disasm", metavar="FILE", help="also write the VM bytecode listing")
    ap.add_argument("-q", "--quiet", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(errors="replace")

    sys.setrecursionlimit(20000)
    try:
        with open(args.input, encoding="latin-1", newline="") as f:
            text = f.read()
        r = deobfuscate(text, args.keep_names, not args.no_devirt)
    except (OSError, LuaSyntaxError, VMError, DecompileError) as e:
        sys.exit("error: %s: %s" % (type(e).__name__, e))
    out = args.output or default_output(args.input)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="latin-1", newline="\n") as f:
        f.write(r.source)
    if args.disasm:
        with open(args.disasm, "w", encoding="latin-1", newline="\n", errors="backslashreplace") as f:
            f.write("\n\n".join(r.disassembly) + "\n")
    if not args.quiet:
        for s in r.steps:
            print("  - " + s)
        for w in r.warnings:
            print("warning: " + w)
        print("wrote " + out)


if __name__ == "__main__":
    # deeply nested sources need more stack than the main thread offers
    import threading
    threading.stack_size(200 * 1024 * 1024)
    code = [1]           # stays 1 if the worker dies

    def run():
        try:
            main()
            code[0] = 0
        except SystemExit as e:
            code[0] = e.code
    t = threading.Thread(target=run)
    t.start()
    t.join()
    if isinstance(code[0], str):
        print(code[0], file=sys.stderr)
        code[0] = 1
    sys.exit(code[0])
