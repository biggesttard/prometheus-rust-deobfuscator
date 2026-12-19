"""Finds the register VM, identifies its shuffled opcodes and decodes the bytecode."""
from functools import lru_cache

from .lua_ast import *
from .lua_ast import Sym
from .templates import HANDLERS


class VMError(Exception):
    pass


class Ins:
    __slots__ = ("op", "args", "line")

    def __init__(self, op, args, line):
        self.op, self.args, self.line = op, args, line

    def __repr__(self):
        return "%s %s" % (self.op, " ".join(map(str, self.args)))


class Proto:
    """One decoded function. Registers and constants are 1-based, code positions 0-based."""

    def __init__(self):
        self.code, self.constants, self.children = [], {}, []
        self.captures, self.params = [], []
        self.vararg, self.line = False, 1


# ------------------------------------------------- template matching

def _normal(stmts):
    """Make bodies comparable: `elseif` becomes a nested `if`, and/or chains lean right."""
    def fn(n):
        while isinstance(n, Bin) and n.op in ("and", "or") and isinstance(n.l, Bin) and n.l.op == n.op:
            n = Bin(n.op, n.l.l, Bin(n.op, n.l.r, n.r))
        if isinstance(n, If) and len(n.clauses) > 1:
            return If(n.clauses[:1], [fn(If(n.clauses[1:], n.orelse))])
        return n
    return rewrite(stmts, fn)


def _match(t, a, bind):
    """Unify a template with actual code. Template names stand for any one variable."""
    if isinstance(t, list):
        return isinstance(a, list) and len(t) == len(a) and all(_match(x, y, bind) for x, y in zip(t, a))
    if isinstance(t, (Name, Global)):
        if not isinstance(a, (Name, Global)):
            return False
        return _bind(t.sym if isinstance(t, Name) else t.name, a.sym if isinstance(a, Name) else a.name, bind)
    if isinstance(t, Sym):
        return isinstance(a, Sym) and _bind(t, a, bind)
    if isinstance(t, Num):
        return isinstance(a, Num) and (a.v == t.v or (t.v == 9999 and abs(a.v) >= 1024))
    if isinstance(t, Node):
        return type(t) is type(a) and all(_match(getattr(t, f), getattr(a, f), bind) for f in t.fields)
    return t == a


def _bind(k, v, bind):
    fwd, back = bind
    if k in fwd or v in back:
        return fwd.get(k) is v or (fwd.get(k) == v and back.get(v) == k)
    fwd[k], back[v] = v, k
    return True


@lru_cache(None)
def _templates():
    return {name: _normal(parse(src).body) for name, src in HANDLERS.items()}


def _is_dispatch(s):
    return isinstance(s, While) and isinstance(s.cond, Bool) and s.cond.v and s.body and isinstance(s.body[-1], If)


def _big(n):
    return isinstance(n, Num) and abs(n.v) >= 1024


class Runtime:
    """Everything the randomised interpreter tells us about its own encoding."""

    def __init__(self, func):
        self.ops = {}              # opcode number -> (name, [slot of a, b, c, d])
        self.fields = {}
        loop = owner = None
        for f in walk(func):
            if isinstance(f, Func):
                for s in f.body:
                    if _is_dispatch(s) and len(f.params) >= 4:
                        loop, owner = s, f
        if loop is None:
            raise VMError("no dispatch loop")
        self._header(loop, owner)
        self._handlers(loop.body[-1])
        self._bind_params(func)

    def _header(self, loop, owner):
        keys = []
        for s in owner.body:
            if isinstance(s, Local):
                for sym, e in zip(s.syms, s.exprs):
                    if isinstance(e, Index) and _big(e.key):
                        keys.append((sym, int(e.key.v)))
        fetch = loop.body[0]                                   # I = code[pc]
        code = fetch.exprs[0].obj.sym
        self.instr = fetch.targets[0].sym
        self.fields["code"] = next(k for s, k in keys if s is code)
        self.fields["constants"] = next(k for s, k in keys if s is not code)
        self.heads = {}
        for s in loop.body:
            self._slot(s, self.heads)
        self.opcode = next(s for s, k in self.heads.items() if k == 1)
        self.line_base = next((int(n.r.v) for n in walk(loop.body[:-1]) if isinstance(n, Bin) and n.op == "%"), 65)

    def _slot(self, s, into):
        """opcode, a = I[1], I[2]"""
        if not isinstance(s, Assign) or len(s.targets) != len(s.exprs):
            return False
        for t, e in zip(s.targets, s.exprs):
            if not (isinstance(t, Name) and isinstance(e, Index) and isinstance(e.obj, Name) and e.obj.sym is self.instr
                    and isinstance(e.key, Num)):
                return False
        for t, e in zip(s.targets, s.exprs):
            into[t.sym] = int(e.key.v)
        return True

    def _handlers(self, node):
        stack = [node]
        while stack:
            n = stack.pop()
            c = n.clauses[0].cond
            if not (isinstance(c, Bin) and isinstance(c.l, Name) and c.l.sym is self.opcode and isinstance(c.r, Num)):
                raise VMError("unexpected node in the dispatch tree")
            if c.op == "==":
                self.ops[int(c.r.v)] = self._identify(n.clauses[0].body)
            for body in [n.clauses[0].body if c.op == "<=" else None, n.orelse]:
                # normally a single `if`; after a first decompilation `badop()` may follow it
                stack += [s for s in body or [] if isinstance(s, If)]
            for extra in n.clauses[1:]:
                stack.append(If([extra], None))

    def _identify(self, body):
        slots, i = dict(self.heads), 0
        while i < len(body) and self._slot(body[i], slots):
            i += 1
        body = _normal(body[i:])
        for name, t in _templates().items():
            bind = ({}, {})
            if _match(t, body, bind):
                got = bind[0]
                if name == "Closure":
                    nums = [int(n.key.v) for n in walk(body) if isinstance(n, Index) and _big(n.key)]
                    self.fields["children"], self.fields["captures"] = nums[0], nums[1]
                return name.rstrip("~"), [slots.get(got.get(x)) for x in "abcd"]
        return "Unknown", [2, 3, 4, 5]

    def _bind_params(self, func):
        for f in walk(func):
            if not (isinstance(f, Func) and f.params and f.vararg and f.body and isinstance(f.body[0], Local)):
                continue
            p, first = f.params[0], f.body[0].exprs
            if not (first and isinstance(first[0], Index) and _big(first[0].key) and isinstance(first[0].obj, Name)
                    and first[0].obj.sym is p):
                continue
            for s in f.body:
                if isinstance(s, If) and isinstance(s.clauses[0].cond, Bin) and s.clauses[0].cond.op == "and":
                    l = s.clauses[0].cond.l
                    if isinstance(l, Un) and isinstance(l.e, Index) and _big(l.e.key):
                        self.fields["params"] = int(first[0].key.v)
                        self.fields["vararg"] = int(l.e.key.v)
                        self.fields["size"] = next(
                            (int(n.l.key.v) for n in walk(f.body) if isinstance(n, Bin) and n.op == "or"
                             and isinstance(n.l, Index) and _big(n.l.key)), None)
                        return
        raise VMError("parameter binder not found")


# ------------------------------------------------------ data section

def _literal(e, names):
    if isinstance(e, (Bool, Num, Str)):
        return e.v
    if isinstance(e, Nil):
        return None
    if isinstance(e, Name) and e.sym in names:
        return names[e.sym]
    if isinstance(e, Index) and isinstance(e.obj, Name) and e.obj.sym in names and isinstance(e.key, Num):
        return names[e.obj.sym][int(e.key.v) - 1]
    if isinstance(e, Un) and e.op == "-":
        return -_literal(e.e, names)
    if isinstance(e, Bin) and isinstance(e.l, (Num, Un)) and e.op == "/":
        l, r = _literal(e.l, names), _literal(e.r, names)
        return l / r if r else (float("nan") if l == 0 or l != l else float("inf") * l)
    raise VMError("unexpected value in the data section: %r" % type(e).__name__)


def _load_tables(shards, count, names):
    tables = [None] + [{} for _ in range(count)]
    for shard in shards.items:
        for rec in shard.v.items:
            vals = [_literal(i.v, names) for i in rec.v.items]
            v = vals[2] if len(vals) > 2 else None
            tables[int(vals[0])][vals[1]] = tables[int(v)] if len(vals) > 3 and vals[3] else v
    return tables


def _array(t):
    out, i = [], 1
    while t and i in t:
        out.append(t[i])
        i += 1
    return out


def _decode(raw, rt):
    p, f = Proto(), rt.fields
    p.constants = raw.get(f["constants"]) or {}
    p.params = [int(x) for x in _array(raw.get(f["params"]))]
    p.vararg = bool(raw.get(f["vararg"]))
    known = set(f.values())
    p.line = next((v for k, v in raw.items() if k not in known and isinstance(v, float)), 1)
    p.captures = [int(x) for x in _array(raw.get(f.get("captures")))]
    line = p.line
    for rec in _array(raw[f["code"]]):
        op = int(rec[1])
        if op < 0:
            line, op = divmod(-op, rt.line_base)
        if op not in rt.ops:
            raise VMError("opcode %d has no handler" % op)
        name, slots = rt.ops[op]
        if name == "Unknown":
            raise VMError("handler of opcode %d was not recognised" % op)
        args = []
        for s in slots:
            v = rec.get(s) if s is not None else None
            args.append([int(x) for x in _array(v)] if isinstance(v, dict) else 0 if v is None else int(v))
        p.code.append(_fix(Ins(name, args, line)))
    p.children = [_decode(c, rt) for c in _array(raw.get(f.get("children")))]
    return p


def _fix(i):
    """Merge equivalent opcodes and make jump targets 0-based."""
    a = i.args
    if i.op == "Clear":
        i.op = "Nil"
    elif i.op == "ClearS":
        i.op = "Nils"
    elif i.op == "Jmp":
        a[0] -= 1
    elif i.op in ("JFalse", "JTrue"):
        a[1] -= 1
    elif i.op == "ForNext":
        a[3] -= 1
    elif i.op == "IterNext":
        a[3] = [a[3][0] - 1, a[3][1], a[3][2], a[3][3] - 1]
    elif i.op == "GlobalV":
        i.op = "Global"
    return i


def find_vm(chunk):
    """The `return (function(prototypes, ...) ... end)(rebuild(data, n, root), ...)` statement."""
    for s in chunk.body:
        if isinstance(s, Return) and len(s.exprs) == 1 and isinstance(s.exprs[0], Call):
            c = s.exprs[0]
            if isinstance(c.fn, Func) and c.args and isinstance(c.args[0], Call) and len(c.args[0].args) == 3 \
                    and isinstance(c.args[0].args[0], Table) and isinstance(c.args[0].args[1], Num):
                return s
    return None


def extract(chunk):
    """Return (statement, Runtime, main Proto), or None when the chunk contains no VM."""
    stmt = find_vm(chunk)
    if stmt is None:
        return None
    call = stmt.exprs[0]
    _inline_hoisted_strings(chunk, call.fn)
    rt = Runtime(call.fn)
    shards, count, root = call.args[0].args
    tables = _load_tables(shards, int(count.v), {})
    return stmt, rt, _decode(tables[int(root.v)][1], rt)


def _inline_hoisted_strings(chunk, func):
    """local cache = DATA; local s1, s2 = cache[1], cache[2] -> literals again"""
    data = {s.syms[0]: s.exprs[0] for s in chunk.body if isinstance(s, Local) and len(s.syms) == 1 and len(s.exprs) == 1
            and isinstance(s.exprs[0], Table) and s.exprs[0].items
            and all(i.k is None and isinstance(i.v, Str) for i in s.exprs[0].items)}
    if not data:
        return
    values = {}
    for s in walk(func):
        if isinstance(s, (Local, Assign)):
            syms = s.syms if isinstance(s, Local) else [t.sym if isinstance(t, Name) else None for t in s.targets]
            for sym, e in zip(syms, s.exprs):
                if isinstance(e, Name) and e.sym in data:
                    data[sym] = data[e.sym]
                elif isinstance(e, Index) and isinstance(e.obj, Name) and e.obj.sym in data and isinstance(e.key, Num):
                    values[sym] = data[e.obj.sym].items[int(e.key.v) - 1].v.v
    if values:
        # the assignments themselves are left untouched; nothing reads them any more
        targets = {id(t) for s in walk(func) if isinstance(s, Assign) for t in s.targets}
        rewrite(func, lambda n: Str(values[n.sym]) if isinstance(n, Name) and n.sym in values
                and id(n) not in targets else n)


def disassemble(p, name="main"):
    out = ["; function %s  params=%s vararg=%s captures=%s" % (name, p.params, p.vararg, p.captures)]
    for i, ins in enumerate(p.code):
        note = ""
        k = {"Load": 1, "Global": 1, "SetGlobal": 0}.get(ins.op)
        if k is not None:
            note = "   ; " + repr(p.constants.get(ins.args[k]))
        out.append("%5d  [line %d] %-10s %s%s" % (i, ins.line, ins.op, " ".join(map(str, ins.args)), note))
    for i, c in enumerate(p.children):
        out += [""] + disassemble(c, "%s.%d" % (name, i + 1))
    return out
