"""Source-level passes: each one undoes exactly one obfuscation step.

Every pass takes the chunk, edits it in place and returns a short description
when it changed something, otherwise None. They are run to a fixed point, so
the order in which the obfuscator applied its steps does not matter.
"""
import math
from .lua_ast import *
from .lua_ast import Sym
from .templates import LINE_SHIM
from .vm import find_vm

P45 = 35184372088832.0


# ------------------------------------------------------------- helpers

def syms_in(node):
    """Symbols referenced (not merely declared) below node."""
    return {n.sym for n in walk(node) if isinstance(n, Name)}


def is_name(e, sym=None):
    return isinstance(e, Name) and (sym is None or e.sym is sym)


def is_global(e, name):
    return isinstance(e, Global) and e.name == name


def is_bin(e, op):
    return isinstance(e, Bin) and e.op == op


def has_str(node, text):
    return any(isinstance(n, Str) and n.v == text for n in walk(node))


def drop(stmts, dead):
    """Remove the given statement objects from a block."""
    ids = {id(s) for s in dead}
    stmts[:] = [s for s in stmts if id(s) not in ids]


def lua_mod(a, b):
    if b == 0 or a != a or b != b or math.isinf(a) or math.isinf(b):
        return math.nan
    return a - math.floor(a / b) * b


def substitute(chunk, mapping):
    """Replace references to symbols with fresh nodes produced by mapping[sym]()."""
    rewrite(chunk, lambda n: mapping[n.sym]() if isinstance(n, Name) and n.sym in mapping else n)


# ------------------------------------------------- NumbersToExpressions

def fold_numbers(chunk):
    """The step only ever emits +, - and % trees, so `60 * 60` in user code is left alone."""
    count = 0

    def fn(n):
        nonlocal count
        if isinstance(n, Bin) and n.op in "+-%" and isinstance(n.l, Num) and isinstance(n.r, Num):
            a, b = n.l.v, n.r.v
            v = a + b if n.op == "+" else a - b if n.op == "-" else lua_mod(a, b)
            if v == v and not math.isinf(v):
                count += 1
                return Num(v)
        elif isinstance(n, Un) and n.op == "-" and isinstance(n.e, Num):
            return Num(-n.e.v)
        return n

    rewrite(chunk, fn)
    return "folded %d number expressions" % count if count else None


# ------------------------------------------- dispatcher ("Cff" over a VM)

def _leaves(stmts, state, out):
    if len(stmts) == 1 and isinstance(stmts[0], If):
        s = stmts[0]
        c = s.clauses[0].cond
        if is_bin(c, "<=") and is_name(c.l, state) and isinstance(c.r, Num):
            if len(s.clauses) != 1 or s.orelse is None:
                return False
            return _leaves(s.clauses[0].body, state, out) and _leaves(s.orelse, state, out)
    out.append(stmts)
    return True


def _unflatten_body(body):
    if len(body) < 2:
        return False
    loop, decl = body[-1], body[-2]
    if not (isinstance(loop, While) and isinstance(loop.cond, Bool) and loop.cond.v):
        return False
    if not (isinstance(decl, Local) and len(decl.syms) == 1 and len(decl.exprs) == 1
            and isinstance(decl.exprs[0], Num) and decl.exprs[0].v == 1):
        return False
    state, leaves = decl.syms[0], []
    if not _leaves(loop.body, state, leaves):
        return False
    cases = []
    for i, leaf in enumerate(leaves):
        last = leaf[-1] if leaf else None
        if isinstance(last, Assign) and len(last.targets) == 1 and is_name(last.targets[0], state):
            if not (isinstance(last.exprs[0], Num) and last.exprs[0].v == i + 2):
                return False
            leaf = leaf[:-1]
        elif isinstance(last, Break) and i == len(leaves) - 1:
            leaf = leaf[:-1]
        elif not isinstance(last, Return):
            return False
        cases.extend(leaf)
    if state in syms_in(cases):
        return False

    start = len(body) - 2
    while start > 0 and (isinstance(body[start - 1], LocalFunc) or
                         (isinstance(body[start - 1], Local) and not body[start - 1].exprs)):
        start -= 1
    hoisted = body[start:-2]
    owner, placed, out = {}, set(), []
    for i, h in enumerate(hoisted):
        for s in ([h.sym] if isinstance(h, LocalFunc) else h.syms):
            owner[s] = i

    def place(i):
        if i in placed:
            return
        placed.add(i)
        if isinstance(hoisted[i], LocalFunc):
            for j in sorted({owner[s] for s in syms_in(hoisted[i].func) if s in owner}):
                place(j)
        out.append(hoisted[i])

    for c in cases:
        own = None
        if isinstance(c, Assign) and all(isinstance(t, Name) for t in c.targets):
            i = owner.get(c.targets[0].sym)
            if i is not None and i not in placed and isinstance(hoisted[i], Local) \
                    and hoisted[i].syms == [t.sym for t in c.targets]:
                own = i
        used = syms_in(c.exprs if own is not None else c)
        need = {owner[s] for s in used if s in owner}
        if own is not None:
            # keep the source order: whatever was declared before this goes first
            need |= set(range(own))
        recursive = own in need
        for j in sorted(need - {own}):
            place(j)
        if own is None or own in placed:
            out.append(c)
        elif recursive and len(c.exprs) == 1 and isinstance(c.exprs[0], Func) and len(c.targets) == 1:
            placed.add(own)
            out.append(LocalFunc(c.targets[0].sym, c.exprs[0]))
        elif recursive:
            place(own)
            out.append(c)
        else:
            placed.add(own)
            out.append(Local(hoisted[own].syms, c.exprs))
    # functions nobody calls still have to appear, but never after a return
    rest = [i for i in range(len(hoisted)) if i not in placed]
    if rest:
        tail = [out.pop()] if out and isinstance(out[-1], Return) else []
        for i in rest:
            place(i)
        out += tail
    body[start:] = out
    return True


def unflatten(chunk):
    count = 0
    for n in list(walk(chunk)):
        if isinstance(n, (Func, Chunk)) and _unflatten_body(n.body):
            count += 1
    return "unflattened %d dispatcher loops" % count if count else None


# ------------------------------------------------------- WrapInFunction

def unwrap(chunk):
    s = chunk.body[-1] if chunk.body else None
    if isinstance(s, Return) and len(s.exprs) == 1 and isinstance(s.exprs[0], Call):
        c = s.exprs[0]
        if isinstance(c.fn, Func) and not c.fn.params and c.fn.vararg \
                and len(c.args) == 1 and isinstance(c.args[0], Vararg):
            chunk.body[-1:] = c.fn.body
            return "unwrapped an outer function"
    return None


# --------------------------------------------------------- SplitStrings

def _joined(table):
    """Value of a shuffled chunk table {3,1,2,"c","a","b"} or {3,1,2,{"c","a","b"}}."""
    vals = [i.v for i in table.items if i.k is None]
    if len(vals) != len(table.items) or len(vals) < 2:
        return None
    if isinstance(vals[-1], Table):
        order, parts = vals[:-1], [i.v for i in vals[-1].items]
    else:
        half = len(vals) // 2
        order, parts = vals[:half], vals[half:]
    if len(order) != len(parts) or not all(isinstance(x, Num) for x in order) \
            or not all(isinstance(x, Str) for x in parts):
        return None
    idx = [int(x.v) for x in order]
    if sorted(idx) != list(range(1, len(idx) + 1)):
        return None
    return "".join(parts[i - 1].v for i in idx)


def _is_concat_func(f):
    return isinstance(f, Func) and len(f.params) == 1 and len(f.body) == 3 and isinstance(f.body[0], Local) \
        and isinstance(f.body[1], ForNum) and isinstance(f.body[2], Return) and any(is_bin(n, "..") for n in walk(f.body[1]))


def join_strings(chunk):
    custom, tconcat, decls = set(), set(), {}
    for n in walk(chunk):
        if isinstance(n, Local) and len(n.syms) == 1 and len(n.exprs) == 1:
            e = n.exprs[0]
            if _is_concat_func(e):
                custom.add(n.syms[0])
                decls[n.syms[0]] = n
            elif isinstance(e, Index) and is_global(e.obj, "table") and isinstance(e.key, Str) and e.key.v == "concat":
                tconcat.add(n.syms[0])
                decls[n.syms[0]] = n
        elif isinstance(n, LocalFunc) and _is_concat_func(n.func):
            custom.add(n.sym)
            decls[n.sym] = n
    count, touched = 0, set()

    def fn(n):
        nonlocal count
        v = None
        if isinstance(n, Call) and len(n.args) == 1 and isinstance(n.args[0], Table):
            t = n.args[0]
            if (isinstance(n.fn, Name) and n.fn.sym in custom) or _is_concat_func(n.fn):
                v = _joined(t)
            elif isinstance(n.fn, Name) and n.fn.sym in tconcat and len(t.items) > 1 \
                    and all(i.k is None and isinstance(i.v, Str) for i in t.items):
                v = "".join(i.v.v for i in t.items)
            if v is not None and isinstance(n.fn, Name):
                touched.add(n.fn.sym)
        elif is_bin(n, "..") and isinstance(n.l, Str) and isinstance(n.r, Str):
            v = n.l.v + n.r.v
        elif is_bin(n, "..") and isinstance(n.l, Str) and is_bin(n.r, "..") and isinstance(n.r.l, Str):
            count += 1
            return Bin("..", Str(n.l.v + n.r.l.v), n.r.r)
        if v is None:
            return n
        count += 1
        return Str(v)

    rewrite(chunk, fn)
    if not count:
        return None
    alive = syms_in(chunk)
    dead = [decls[s] for s in touched if s not in alive]
    for n in list(walk(chunk)):
        for f in getattr(n, "fields", ()):
            v = getattr(n, f)
            if isinstance(v, list) and dead:
                drop(v, dead)
    return "joined %d split strings" % count


# -------------------------------------------------------- ConstantArray

def _offset_call(f, target_of):
    """function(..., p, ...) return <target_of(p +/- n)> end -> (arg position, offset)"""
    if not (isinstance(f, Func) and len(f.body) == 1 and isinstance(f.body[0], Return) and len(f.body[0].exprs) == 1):
        return None
    arg = target_of(f.body[0].exprs[0])
    if arg is None:
        return None
    off = 0.0
    if isinstance(arg, Bin) and arg.op in "+-" and isinstance(arg.r, Num):
        off = arg.r.v if arg.op == "+" else -arg.r.v
        arg = arg.l
    if isinstance(arg, Name) and arg.sym in f.params:
        return f.params.index(arg.sym), int(off)
    return None


def _lookup_tables(node):
    """64- and 85-entry character tables used by the base64/base85 decoder."""
    out = {}
    for n in walk(node):
        if isinstance(n, Table) and len(n.items) in (64, 85) and all(
                isinstance(i.k, Str) and len(i.k.v) == 1 and isinstance(i.v, Num) for i in n.items):
            out[len(n.items)] = {i.k.v: int(i.v.v) for i in n.items}
    return out


def decode64(s, table):
    out, value, count, i = [], 0, 0, 0
    while i < len(s):
        c = table.get(s[i])
        if c is not None:
            value = value * 64 + c
            count += 1
            if count == 4:
                out += (chr(value >> 16 & 255), chr(value >> 8 & 255), chr(value & 255))
                value = count = 0
        elif s[i] == "=":
            value <<= 6 * (4 - count)
            out.append(chr(value >> 16 & 255))
            if s[i + 1:i + 2] != "=":
                out.append(chr(value >> 8 & 255))
            break
        i += 1
    return "".join(out)


def decode85(s, table):
    out = []
    for i in range(0, len(s), 5):
        part = s[i:i + 5]
        if len(part) < 2 or any(c not in table for c in part):
            continue
        value = 0
        for j in range(5):
            value = value * 85 + (table[part[j]] if j < len(part) else 84)
        out += [chr(value >> sh & 255) for sh in (24, 16, 8, 0)][:len(part) - 1]
    return "".join(out)


def _prefixes(node):
    """Prefix characters selecting base64 / base85 in the mixed decoder, in that order."""
    for n in walk(node):
        if isinstance(n, If) and len(n.clauses) == 2:
            keys = [c.cond.r.v for c in n.clauses if is_bin(c.cond, "==") and isinstance(c.cond.r, Str)]
            if len(keys) == 2 and all(len(k) == 1 for k in keys):
                return keys
    return None


def constant_array(chunk):
    body = chunk.body
    for wrap in body:
        if not isinstance(wrap, (LocalFunc, Local)):
            continue
        if isinstance(wrap, Local):
            if len(wrap.exprs) != 1 or len(wrap.syms) != 1:
                continue
            wsym, wfunc = wrap.syms[0], wrap.exprs[0]
        else:
            wsym, wfunc = wrap.sym, wrap.func
        got = _offset_call(wfunc, lambda e: e.key if isinstance(e, Index) and isinstance(e.obj, Name) else None)
        if not got or len(wfunc.params) != 1:
            continue
        arr = wfunc.body[0].exprs[0].obj.sym
        decl = next((s for s in body if isinstance(s, Local) and s.syms == [arr] and len(s.exprs) == 1
                     and isinstance(s.exprs[0], Table)), None)
        if decl is None or not all(i.k is None and isinstance(i.v, (Str, Num, Bool)) for i in decl.exprs[0].items):
            continue
        values = [i.v for i in decl.exprs[0].items]
        users = [s for s in body if s is not decl and s is not wrap and arr in syms_in(s)]
        decoder = None
        for u in users:
            if isinstance(u, ForIn):                          # rotation: reverse three ranges
                for t in u.exprs[0].args[0].items:
                    a, b = (int(i.v.v) for i in t.v.items)
                    values[a - 1:b] = values[a - 1:b][::-1]
            else:
                decoder = u
        if decoder is not None:
            tables, prefixes = _lookup_tables(decoder), _prefixes(decoder)
            if not tables:
                continue
            for i, v in enumerate(values):
                if not isinstance(v, Str):
                    continue
                s, kind = v.v, min(tables)
                if len(tables) == 2:
                    if s[:1] not in prefixes:
                        continue
                    kind = (64, 85)[prefixes.index(s[0])]
                    s = s[1:]
                values[i] = Str((decode64 if kind == 64 else decode85)(s, tables[kind]))
        base = got[1]

        # optional per-function tables of extra wrappers with decoy arguments
        local_wrappers, wrapper_decls = {}, []
        for n in walk(chunk):
            if isinstance(n, Local) and len(n.syms) == 1 and len(n.exprs) == 1 and isinstance(n.exprs[0], Table) \
                    and n.exprs[0].items:
                entries = {}
                for it in n.exprs[0].items:
                    g = _offset_call(it.v, lambda e: e.args[0] if isinstance(e, Call) and is_name(e.fn, wsym)
                                     and len(e.args) == 1 else None)
                    if g and isinstance(it.k, Str):
                        entries[it.k.v] = g
                if len(entries) == len(n.exprs[0].items):
                    local_wrappers[n.syms[0]] = entries
                    wrapper_decls.append(n)
        count = 0

        def fn(n):
            nonlocal count
            if not isinstance(n, Call):
                return n
            at = None
            if is_name(n.fn, wsym) and len(n.args) == 1 and isinstance(n.args[0], Num):
                at = n.args[0].v
            elif isinstance(n.fn, Index) and isinstance(n.fn.obj, Name) and n.fn.obj.sym in local_wrappers \
                    and isinstance(n.fn.key, Str):
                pos, off = local_wrappers[n.fn.obj.sym][n.fn.key.v]
                at = n.args[pos].v + off
            if at is None or not 1 <= at + base <= len(values):
                return n
            count += 1
            v = values[int(at + base) - 1]
            return type(v)(v.v)

        rewrite(chunk, fn)
        if wrapper_decls:
            for n in walk(chunk):
                for f in n.fields:
                    if isinstance(getattr(n, f), list):
                        drop(getattr(n, f), wrapper_decls)
        rest = [s for s in body if s not in users and s is not decl and s is not wrap]
        if syms_in(rest) & {arr, wsym}:
            raise ValueError("constant array is used in an unexpected way")
        body[:] = rest
        return "inlined a constant array (%d entries, %d uses)" % (len(values), count)
    return None


# ------------------------------------------------------- EncryptStrings

class StringCipher:
    def __init__(self, mul45, add45, mul8, secret):
        self.mul45, self.add45, self.mul8, self.secret = mul45, add45, int(mul8), int(secret)

    def decrypt(self, data, seed):
        s45, s8 = seed % P45, int(seed % 255) + 2
        prev, queue, out = self.secret, [], []
        for c in data:
            if not queue:
                s45 = lua_mod(s45 * self.mul45 + self.add45, P45)
                while True:
                    s8 = s8 * self.mul8 % 257
                    if s8 != 1:
                        break
                r = s8 % 32
                n = math.floor(s45 / 2.0 ** (13 - (s8 - r) // 32)) % 4294967296 / 2.0 ** r
                rnd = math.floor(n % 1 * 4294967296) + math.floor(n)
                queue = [rnd & 255, rnd >> 8 & 255, rnd >> 16 & 255, rnd >> 24 & 255]
            prev = (ord(c) + queue.pop() + prev) % 256
            out.append(chr(prev))
        return "".join(out)


def _cipher_from(node, decrypt_func):
    mul45 = add45 = mul8 = secret = None
    for n in walk(node):
        if is_bin(n, "%") and isinstance(n.r, Num):
            if n.r.v == P45 and is_bin(n.l, "+") and is_bin(n.l.l, "*") and isinstance(n.l.l.r, Num):
                mul45, add45 = n.l.l.r.v, n.l.r.v
            elif n.r.v == 257 and is_bin(n.l, "*") and isinstance(n.l.r, Num):
                mul8 = n.l.r.v
    for n in walk(decrypt_func.body):
        if isinstance(n, Local) and len(n.syms) == 1 and len(n.exprs) == 1 and isinstance(n.exprs[0], Num):
            secret = n.exprs[0].v
    if None in (mul45, add45, mul8, secret):
        return None
    return StringCipher(mul45, add45, mul8, secret)


def decrypt_strings(chunk):
    body = chunk.body
    for block in body:
        if not isinstance(block, Do):
            continue
        f = next((s for s in block.body if isinstance(s, FuncStat) and isinstance(s.target, Name)
                  and len(s.func.params) == 2), None)
        if f is None:
            continue
        cipher = _cipher_from(block, f.func)
        if cipher is None:
            continue
        dsym, count, ssyms = f.target.sym, 0, set()

        def fn(n):
            nonlocal count
            if isinstance(n, Index) and isinstance(n.obj, Name) and isinstance(n.key, Call) and is_name(n.key.fn, dsym) \
                    and len(n.key.args) == 2 and isinstance(n.key.args[0], Str) and isinstance(n.key.args[1], Num):
                count += 1
                ssyms.add(n.obj.sym)
                return Str(cipher.decrypt(n.key.args[0].v, n.key.args[1].v))
            return n

        rewrite(chunk, fn)
        body.remove(block)
        if dsym in syms_in(chunk):
            raise ValueError("string decryptor is used in an unexpected way")
        body[:] = [s for s in body if not (isinstance(s, Local) and not s.exprs and dsym in s.syms)]
        return "decrypted %d strings" % count
    return None


# -------------------------------------------------------- ProxifyLocals

META_OPS = {"__add": "+", "__sub": "-", "__mul": "*", "__div": "/", "__pow": "^", "__concat": "..", "__index": "[]"}


def _proxy_parts(e, setmt):
    """setmetatable({[key]=value}, {__set=..., __get=...}) -> (key, value, set op, get op)"""
    if not (isinstance(e, Call) and isinstance(e.fn, Name) and e.fn.sym in setmt and len(e.args) == 2
            and all(isinstance(a, Table) for a in e.args)):
        return None
    box, meta = e.args[0].items, e.args[1].items
    if len(box) != 1 or len(meta) != 2 or not isinstance(box[0].k, Str):
        return None
    ops = {}
    for it in meta:
        if not (isinstance(it.k, Str) and it.k.v in META_OPS and isinstance(it.v, Func) and len(it.v.body) == 1):
            return None
        ops["set" if isinstance(it.v.body[0], Assign) else "get"] = META_OPS[it.k.v]
    if len(ops) != 2:
        return None
    return box[0].k.v, box[0].v, ops["set"], ops["get"]


def unproxify(chunk):
    setmt = {n.syms[0] for n in walk(chunk) if isinstance(n, Local) and len(n.syms) == 1 and len(n.exprs) == 1
             and is_global(n.exprs[0], "setmetatable")}
    if not setmt:
        return None
    info = {}
    for n in walk(chunk):
        if isinstance(n, (Local, Assign)):
            syms = n.syms if isinstance(n, Local) else [t.sym if isinstance(t, Name) else None for t in n.targets]
            for s, e in zip(syms, n.exprs):
                p = _proxy_parts(e, setmt)
                if p and s is not None:
                    info[s] = (p[0], p[2], p[3])
    if not info:
        return None
    empties = {n.syms[0] for n in chunk.body if isinstance(n, Local) and len(n.syms) == 1 and len(n.exprs) == 1
               and isinstance(n.exprs[0], Func) and not n.exprs[0].body}

    def proxied(e):
        return info.get(e.sym) if isinstance(e, Name) else None

    def fn(n):
        if isinstance(n, Call):
            p = _proxy_parts(n, setmt)
            return p[1] if p else n
        if isinstance(n, Index):
            p = proxied(n.obj)
            if p and (p[2] == "[]" or (isinstance(n.key, Str) and n.key.v == p[0])):
                return _Unproxied(n.obj.sym)
        elif isinstance(n, Bin):
            p = proxied(n.l)
            if p and n.op == p[2] and isinstance(n.r, LITERALS):
                return _Unproxied(n.l.sym)
        elif isinstance(n, CallStat) and isinstance(n.call, Call) and isinstance(n.call.fn, Name) \
                and n.call.fn.sym in empties and n.call.args and isinstance(n.call.args[0], Bin):
            a = n.call.args[0]
            p = proxied(a.l)
            if p and a.op == p[1]:
                return Assign([_Unproxied(a.l.sym)], [a.r] + n.call.args[1:])
        elif isinstance(n, Local) and len(n.exprs) >= len(n.syms):
            # the step pads missing initialisers with nil
            while n.exprs and isinstance(n.exprs[-1], Nil):
                n.exprs.pop()
        return n

    rewrite(chunk, fn)
    rewrite(chunk, lambda n: Name(n.sym) if isinstance(n, _Unproxied) else n)
    used = syms_in(chunk)
    chunk.body[:] = [s for s in chunk.body if not (isinstance(s, Local) and len(s.syms) == 1 and s.syms[0] not in used
                                                   and s.syms[0] in (setmt | empties))]
    return "removed metatable proxies from %d locals" % len(info)


class _Unproxied(Node):
    """Marks an already rewritten access so it is not matched twice."""
    __slots__ = ("sym",)
    fields = ("sym",)

    def __init__(self, sym):
        self.sym = sym


# ---------------------------------------------- AntiTamper / Watermark

def anti_tamper(chunk):
    for s in chunk.body:
        if isinstance(s, Do) and has_str(s, "Tamper Detected!"):
            chunk.body.remove(s)
            return "removed the anti-tamper block"
    # the same code after it went through a VM has no enclosing `do`
    body = chunk.body
    for i, s in enumerate(body[:-1]):
        # local valid = "text"; for i = 0, n do ... end; ...; if not valid then return <endless loop> end
        if not (isinstance(s, Local) and len(s.exprs) == 1 and isinstance(s.exprs[0], Str)
                and isinstance(body[i + 1], ForNum) and s.syms[0] in syms_in(body[i + 1])):
            continue
        for j in range(i + 2, len(body)):
            t = body[j]
            if isinstance(t, If) and s.syms[0] in syms_in(t.clauses[0].cond) and has_str(body[i:j], "Tamper Detected!") \
                    and any(isinstance(n, While) for n in walk(t)):
                declared = {x for n in body[i:j] for x in (n.syms if isinstance(n, Local) else
                                                           [n.sym] if isinstance(n, LocalFunc) else [])}
                still = declared & syms_in(body[j + 1:])
                body[i:j + 1] = [Local(sorted(still, key=id), [])] if still else []
                return "removed the anti-tamper block"
    return None


def watermark(chunk):
    names, marks = set(), []
    for s in chunk.body:
        c = s.call if isinstance(s, CallStat) else None
        if isinstance(c, Method) and c.name == "gsub" and isinstance(c.obj, Str) and len(c.args) == 2 \
                and isinstance(c.args[0], Str) and c.args[0].v == ".+" and isinstance(c.args[1], Func) \
                and len(c.args[1].body) == 1 and isinstance(c.args[1].body[0], Assign) \
                and isinstance(c.args[1].body[0].targets[0], Global):
            names.add(c.args[1].body[0].targets[0].name)
            marks.append(s)
    checks = []
    for s in chunk.body:
        if isinstance(s, If) and is_bin(s.clauses[0].cond, "~=") and isinstance(s.clauses[0].cond.l, Global) \
                and s.clauses[0].cond.l.name in names:
            checks.append(s)
    if not marks or (not checks and find_vm(chunk)):
        return None                    # the matching check is still inside the VM
    drop(chunk.body, marks + checks)
    return "removed the watermark"


# ---------------------------------------------------------- AddVararg

def strip_varargs(chunk):
    """A trailing `...` the function never reads is harmless noise."""
    count = 0

    def uses(body):
        stack = list(body)
        while stack:
            n = stack.pop()
            if isinstance(n, Vararg):
                return True
            if isinstance(n, Func):
                continue
            for f in n.fields:
                v = getattr(n, f)
                if isinstance(v, Node):
                    stack.append(v)
                elif isinstance(v, list):
                    stack.extend(x for x in v if isinstance(x, Node))
        return False

    for n in walk(chunk):
        if isinstance(n, Func) and n.vararg and not uses(n.body):
            n.vararg = False
            count += 1
    return "dropped %d unused varargs" % count if count else None


# ------------------------------------------------ Luau iteration shim

def iteration_shim(chunk):
    """Luau mode wraps `for ... in x` as (function(...) <honour __iter, plain tables> end)(x)."""
    count = 0
    for n in walk(chunk):
        if isinstance(n, ForIn) and len(n.exprs) == 1 and isinstance(n.exprs[0], Call):
            f = n.exprs[0].fn
            if isinstance(f, Func) and f.vararg and not f.params and has_str(f, "__iter") \
                    and any(is_global(x, "next") for x in walk(f)):
                n.exprs = n.exprs[0].args
                count += 1
    return "unwrapped %d generic for loops" % count if count else None


# ----------------------------------------- line-number shim (line mode)

def canon(node, roles=None):
    """Structure of a tree with local names and large magic numbers abstracted away."""
    names = dict(roles or {})

    def sym(s):
        return names.setdefault(s, "$%d" % len(names))

    def go(n):
        if isinstance(n, list):
            return "[%s]" % " ".join(go(x) for x in n)
        if isinstance(n, Sym):
            return sym(n)
        if isinstance(n, Num):
            return "#" if abs(n.v) >= 1024 else repr(n.v)
        if isinstance(n, If) and len(n.clauses) > 1:
            n = If(n.clauses[:1], [If(n.clauses[1:], n.orelse)])
        if isinstance(n, Node):
            return "(%s %s)" % (type(n).__name__, " ".join(go(getattr(n, f)) for f in n.fields))
        return repr(n)

    return go(node)


def line_shim(chunk):
    """Scripts that mention `file:12: ` strings get a traceback-rewriting prologue instead of a VM."""
    body, shim = chunk.body, parse(LINE_SHIM).body
    for at in range(len(body) - len(shim) + 1):
        if not (isinstance(body[at], Local) and len(body[at].exprs) == 1 and isinstance(body[at].exprs[0], Table)
                and all(isinstance(i.k, Num) and isinstance(i.v, Num) for i in body[at].exprs[0].items)):
            continue
        part = body[at:at + len(shim)]
        if canon(part[1:]) != canon(shim[1:]):
            continue
        back = {}
        for ours, theirs in zip(shim, part):
            for a, b in zip(*[[s.sym] if isinstance(s, LocalFunc) else s.syms for s in (ours, theirs)]):
                g = {"__leakD_debug": "debug", "__leakD_error": "error", "__leakD_assert": "assert",
                     "__leakD_pcall": "pcall"}.get(a.name)
                if g:
                    back[b] = lambda g=g: Global(g)
        del body[at:at + len(shim)]
        substitute(chunk, back)
        return "removed the line-number shim"
    return None


# ------------------------------------------------------ local limit

MAX_LOCALS = 180          # Lua allows 200 per function; leave room for hidden loop state


def _declared(s):
    return s.syms if isinstance(s, Local) else [s.sym] if isinstance(s, LocalFunc) else []


def _active_locals(stmts):
    now = most = 0
    for s in stmts:
        now += len(_declared(s))
        inner = 0
        if isinstance(s, If):
            inner = max(_active_locals(b) for b in [c.body for c in s.clauses] + [s.orelse or []])
        elif isinstance(s, (Do, While, Repeat)):
            inner = _active_locals(s.body)
        elif isinstance(s, (ForNum, ForIn)):
            inner = _active_locals(s.body) + (1 if isinstance(s, ForNum) else len(s.syms)) + 3
        most = max(most, now + inner)
    return max(most, now)


def limit_locals(chunk):
    """The VM does not record `do` blocks, so big scripts can end up with too many
    locals in one function. Put short-lived ones back into blocks of their own."""
    for f in walk(chunk):
        if not isinstance(f, (Func, Chunk)) or _active_locals(f.body) <= MAX_LOCALS:
            continue
        body, last = f.body, {}
        for k, s in enumerate(body):
            for sym in syms_in(s):
                last[sym] = k
        out, i = [], 0
        while i < len(body):
            end, k, count = i, i, 0
            while k <= end and count <= MAX_LOCALS // 2:
                for sym in _declared(body[k]):
                    count += 1
                    end = max(end, last.get(sym, k))
                k += 1
            if not count or count > MAX_LOCALS // 2 or end - i > len(body) // 2 or isinstance(body[end], (Return, Break)):
                out.append(body[i])
                i += 1
            else:
                out.append(Do(body[i:end + 1]))
                i = end + 1
        f.body[:] = out


SOURCE_PASSES = [fold_numbers, unflatten, unwrap, watermark, join_strings, constant_array, decrypt_strings,
                 unproxify, anti_tamper, iteration_shim, line_shim]
