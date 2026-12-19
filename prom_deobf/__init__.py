"""Deobfuscator for Prometheus-Rust output."""
import gc

from .lua_ast import Local, LocalFunc, LuaSyntaxError, Str, Table, parse, walk
from .passes import SOURCE_PASSES, limit_locals, strip_varargs, syms_in
from .printer import to_source
from . import decompile as _decompile
from . import vm as _vm


class Result:
    def __init__(self):
        self.source = ""
        self.steps = []          # what was undone, in order
        self.warnings = []
        self.disassembly = []    # one listing per VM


def _fold(chunk, result):
    while True:
        done = [m for m in (f(chunk) for f in SOURCE_PASSES) if m]
        if not done:
            return
        result.steps += done


def _remove_unused_data(chunk):
    """String tables and loader helpers that only served the VM."""
    used = syms_in(chunk)
    for s in list(chunk.body):
        if isinstance(s, LocalFunc) and s.sym not in used:
            chunk.body.remove(s)
        elif isinstance(s, Local) and len(s.syms) == 1 and s.syms[0] not in used and len(s.exprs) == 1 \
                and isinstance(s.exprs[0], Table) and all(isinstance(i.v, Str) and i.k is None for i in s.exprs[0].items):
            chunk.body.remove(s)


def deobfuscate(text, keep_names=False, devirtualize=True, keep_varargs=False):
    """Undo every step that can be recognised. `text` is latin-1 decoded source."""
    # big files make millions of small objects; scanning them for cycles again and again is wasted time
    was_on = gc.isenabled()
    gc.disable()
    try:
        return _deobfuscate(text, keep_names, devirtualize, keep_varargs)
    finally:
        if was_on:
            gc.enable()


def _deobfuscate(text, keep_names, devirtualize, keep_varargs):
    result = Result()
    chunk = parse(text)
    _fold(chunk, result)
    while devirtualize:
        try:
            found = _vm.extract(chunk)
        except _vm.VMError as e:
            if not result.disassembly:
                raise
            result.warnings.append("inner VM left in place: %s" % e)
            break
        if found is None:
            break
        stmt, runtime, proto = found
        # only Luau builds carry a real `//` handler
        luau = any(name == "IDiv" for name, _ in runtime.ops.values())
        result.disassembly.append("\n".join(_vm.disassemble(proto)))
        at = chunk.body.index(stmt)
        chunk.body[at:] = []
        _remove_unused_data(chunk)
        chunk.body += _decompile.decompile(proto, luau)
        result.steps.append("devirtualized %d functions" % sum(1 for _ in _protos(proto)))
        # printing and parsing again normalises the tree, so a VM inside the VM is recognised too
        chunk = parse(to_source(chunk))
        _fold(chunk, result)
    limit_locals(chunk)
    if any(isinstance(n, Str) and n.v == "unknown VM opcode: " for n in walk(chunk)) and devirtualize:
        result.warnings.append("a VM is still present: its layout was not recognised")
    if not keep_varargs:
        m = strip_varargs(chunk)
        if m:
            result.steps.append(m)
    result.source = to_source(chunk, keep_names)
    return result


def _protos(p):
    yield p
    for c in p.children:
        yield from _protos(c)
