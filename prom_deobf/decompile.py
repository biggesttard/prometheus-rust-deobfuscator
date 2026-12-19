"""Turns decoded VM bytecode back into structured Lua.

Outline, per function:
  1. drop dead register clears, build def-use webs (Flow)
  2. decide which webs were source locals and which were expression temporaries
  3. walk the code once, keeping temporaries as pending expressions and emitting
     statements; loops and branches are recognised from the compiler's layout
  4. place `local` declarations in the innermost block that covers all uses

Pending expressions are only merged while that keeps the original evaluation
order; otherwise they are written out to a local first.
"""
import math
from collections import defaultdict

from .lua_ast import *
from .lua_ast import Sym
from .printer import is_ident
from .vm import Ins

BINOPS = {"Add": "+", "Sub": "-", "Mul": "*", "Div": "/", "IDiv": "//", "Mod": "%", "Pow": "^", "Concat": "..",
          "Lt": "<", "Le": "<=", "Gt": ">", "Ge": ">=", "Eq": "==", "Ne": "~="}
UNOPS = {"Not": "not", "Neg": "-", "Len": "#"}
CALLS = ("Call", "Call0", "Call1", "Call2", "Call3")
TAILCALLS = ("TailCall", "TailCall0", "TailCall1", "TailCall2", "TailCall3")
RETURNS = ("Return", "Return0", "Return1", "Return2", "Return3")
# store instructions and the operand holding the stored value
STORES = {"Move": 1, "Cell": 1, "SetCell": 1, "SetUp": 1, "SetGlobal": 1, "SetTable": 2}
FLUSH_SIZE = 50          # array items per Expand


class DecompileError(Exception):
    pass


class NeedStatement(Exception):
    """An expression could not be built without emitting a statement first."""


class Unstructured(Exception):
    def __init__(self, target):
        self.target = target


class Restart(Exception):
    pass


# ------------------------------------------------------------ data flow

def uses_of(ins, captures):
    o, a = ins.op, ins.args
    if o in ("Move", "Cell", "GetCell", "Take", "SetUp", "SetGlobal") or o in UNOPS:
        return [a[1]]
    if o in BINOPS or o == "GetTable":
        return [a[1], a[2]]
    if o == "SetCell":
        return [a[0], a[1]]
    if o in ("IterCheck", "JFalse", "JTrue", "Return", "Return1"):
        return [a[0]]
    if o in ("SetTable", "CheckMethod", "Return3", "ForPrep"):
        return a[:3]
    if o in ("Return2", "TailCall"):
        return a[:2]
    if o == "AddSub":
        return a[1:4]
    if o == "Expand":
        return [a[0]] + (a[2] if isinstance(a[2], list) else [a[2]])
    if o == "Args":
        return a[1] + ([a[2]] if a[2] else [])
    if o == "Call":
        return [a[1], a[2]]
    if o in CALLS:
        return [a[1]] + (a[2] or [])
    if o in TAILCALLS:
        return [a[0]] + (a[1] or [])
    if o == "Closure":
        return [r for r in captures[a[1] - 1] if r > 0]
    if o == "ForCheck":
        return a[1:4]
    if o == "ForNext":
        return [a[0], a[1]] + ([a[2]] if a[2] else [])
    if o == "IterNext":
        return a[:3]
    return []


def defs_of(ins):
    o, a = ins.op, ins.args
    if o in BINOPS or o in UNOPS or o in ("Load", "Nil", "Move", "Cell", "GetCell", "GetUp", "Global", "GetTable",
                                          "GetSort", "Table", "Args", "Take", "Vararg", "Closure", "AddSub",
                                          "ForCheck", "ForNext"):
        return [a[0]]
    if o in CALLS:
        return [a[0]] if a[0] else []
    if o == "Nils":
        return a[0]
    if o == "ForPrep":
        return a[:3]
    if o == "IterNext":
        return [a[2], abs(a[3][1]), abs(a[3][2])]
    return []


def successors(i, ins):
    o, a = ins.op, ins.args
    if o == "Jmp":
        return [a[0]]
    if o in ("JFalse", "JTrue"):
        return [i + 1, a[1]]
    if o == "ForNext":
        return [i + 1, a[3]]
    if o == "IterNext":
        return [a[3][3] if a[3][3] >= 0 else i + 1, a[3][0]]
    if o in RETURNS or o in TAILCALLS:
        return []
    return [i + 1]


def liveness(code, captures):
    """Registers live before each instruction, as bit masks."""
    n = len(code)
    use = [0] * n
    kill = [0] * n
    for i, ins in enumerate(code):
        for r in uses_of(ins, captures):
            use[i] |= 1 << r
        for r in defs_of(ins):
            kill[i] |= 1 << r
    live = [0] * (n + 1)
    changed = True
    while changed:
        changed = False
        for i in range(n - 1, -1, -1):
            out = 0
            for s in successors(i, code[i]):
                if s <= n:
                    out |= live[s]
            new = use[i] | (out & ~kill[i])
            if new != live[i]:
                live[i] = new
                changed = True
    return live


def drop_dead_clears(code, captures):
    live = liveness(code, captures)
    out, where = [], []
    for i, ins in enumerate(code):
        where.append(len(out))
        if ins.op in ("Nil", "Nils"):
            for r in (ins.args[0] if ins.op == "Nils" else [ins.args[0]]):
                if live[i + 1] >> r & 1:
                    out.append(Ins("Nil", [r, 0, 0, 0], ins.line))
        else:
            out.append(Ins(ins.op, list(ins.args), ins.line))
    where.append(len(out))
    for ins in out:
        a = ins.args
        if ins.op == "Jmp":
            a[0] = where[a[0]]
        elif ins.op in ("JFalse", "JTrue"):
            a[1] = where[a[1]]
        elif ins.op == "ForNext":
            a[3] = where[a[3]]
        elif ins.op == "IterNext":
            x = a[3]
            a[3] = [where[x[0]], x[1], x[2], where[x[3]] if x[3] >= 0 else -1]
    return out


class Web:
    """All definitions and uses that must share one variable."""
    __slots__ = ("reg", "defs", "uses", "count", "local", "temp", "cell", "const", "sym", "own", "decl")

    def __init__(self, reg):
        self.reg, self.defs, self.uses = reg, [], []
        self.count = 0              # uses that matter when deciding whether it can be inlined
        self.local = self.temp = self.cell = self.own = self.decl = False
        self.const = self.sym = None


class Flow:
    def __init__(self, code, captures):
        self.code, self.captures = code, captures
        n = len(code)
        ids, by_reg, gen = [], defaultdict(int), [[] for _ in range(n)]
        regs = {r for ins in code for r in uses_of(ins, captures) + defs_of(ins)}
        entry = 0
        for r in sorted(regs):
            by_reg[r] |= 1 << len(ids)
            entry |= 1 << len(ids)
            ids.append((-1, r))
        for i, ins in enumerate(code):
            for r in defs_of(ins):
                gen[i].append((r, 1 << len(ids)))
                by_reg[r] |= 1 << len(ids)
                ids.append((i, r))
        reach = [0] * (n + 1)
        if n:
            reach[0] = entry
        work, queued = list(range(n - 1, -1, -1)), [True] * n
        while work:
            i = work.pop()
            queued[i] = False
            out = reach[i]
            for r, bit in gen[i]:
                out &= ~by_reg[r]
            for r, bit in gen[i]:
                out |= bit
            for s in successors(i, code[i]):
                if s < n and reach[s] | out != reach[s]:
                    reach[s] |= out
                    if not queued[s]:
                        queued[s] = True
                        work.append(s)
        parent = list(range(len(ids)))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def members(mask):
            out = []
            while mask:
                low = mask & -mask
                out.append(low.bit_length() - 1)
                mask ^= low
            return out

        pairs = []
        for i, ins in enumerate(code):
            regs = uses_of(ins, captures)
            for r in dict.fromkeys(regs):
                ds = members(reach[i] & by_reg[r])
                if not ds:
                    continue            # unreachable code
                for d in ds[1:]:
                    parent[find(d)] = find(ds[0])
                pairs.append((i, r, ds[0], regs.count(r)))
        webs = {}

        def web(d):
            d = find(d)
            if d not in webs:
                webs[d] = Web(ids[d][1])
            return webs[d]

        self.defs, self.uses = {}, {}
        for d, (i, r) in enumerate(ids):
            w = web(d)
            w.defs.append(i)
            self.defs[i, r] = w
        for i, r, d, times in pairs:
            w = web(d)
            w.count += times           # `f(x, x)` uses x twice
            w.uses.append(i)
            self.uses[i, r] = w
        for w in webs.values():
            w.defs.sort()
        self.webs = [w for w in webs.values() if w.uses or w.defs != [-1]]
        self.live = liveness(code, captures)
        self.reach, self.by_reg, self._web, self._members = reach, by_reg, web, members

    def live_webs(self, pc):
        out, mask = [], self.live[pc]
        for r in self._members(mask):
            ds = self._members(self.reach[pc] & self.by_reg[r])
            if ds:
                out.append(self._web(ds[0]))
        return out


# ---------------------------------------------------- pending expressions

class Pending:
    __slots__ = ("web", "expr", "impure", "reads", "seq", "order", "closed")

    def __init__(self, web, expr, impure, reads, seq):
        self.web, self.expr, self.impure, self.reads, self.seq = web, expr, impure, reads, seq
        self.order = self.closed = None    # constructor state: item positions / complete


class Multi:
    """A call or `...` whose whole value list is still open."""
    def __init__(self, e):
        self.e = e


class Elem:
    """One value taken from a Multi."""
    def __init__(self, group, index):
        self.group, self.index = group, index


class Group:
    def __init__(self, e):
        self.e, self.webs = e, {}


class Tup:
    """Packed argument list."""
    def __init__(self, items, tail, order):
        self.items, self.tail, self.order = items, tail, order


class MethodRef:
    def __init__(self, obj, name, web):
        self.obj, self.name, self.web = obj, name, web


class CompoundRead:
    """Old value in `t[k] op= v`."""


SELF = object()
NONE = frozenset()


def one(e):
    return Paren(e) if isinstance(e, MULTI) else e


def negate(e):
    if isinstance(e, Un) and e.op == "not":
        return e.e
    if isinstance(e, Bin) and e.op in ("==", "~="):
        return Bin("~=" if e.op == "==" else "==", e.l, e.r)
    return Un("not", e)


def literal(v):
    if v is None:
        return Nil()
    if isinstance(v, bool):
        return Bool(v)
    if isinstance(v, str):
        return Str(v)
    if v != v:
        return Bin("/", Num(0.0), Num(0.0))
    if math.isinf(v):
        return Index(Global("math"), Str("huge")) if v > 0 else Un("-", Index(Global("math"), Str("huge")))
    return Num(float(v))


# ---------------------------------------------------------- the function

class Decompiler:
    def __init__(self, proto, upvalues, luau=False):
        self.p, self.up, self.luau = proto, upvalues, luau
        self.captures = [c.captures for c in proto.children]
        self.code = drop_dead_clears(proto.code, self.captures)
        self.no_compound = set()

    def run(self):
        while True:
            try:
                return self._run()
            except Restart:
                pass

    def _run(self):
        self.flow = Flow(self.code, self.captures)
        self.pend, self.names, self.selfs = {}, {}, set()
        self.out, self.pure, self.seq = [], 0, 0
        self.open_table = None
        self.cells, self.live, self.keep = {}, {}, []
        self.loops_done, self.wrapping = set(), set()
        self.scan()
        self.classify()
        body = self.process(0, len(self.code), None, None)
        self.place(body)
        while body and isinstance(body[-1], Return) and not body[-1].exprs:
            body.pop()
        return Func(self.params, self.p.vararg, body)

    # ------------------------------------------------ pattern prescan

    def use(self, i, r):
        w = self.flow.uses.get((i, r))
        if w is None:
            raise DecompileError("register %d is read before it is written at %d" % (r, i))
        return w

    def scan(self):
        code, F, n = self.code, self.flow, len(self.code)
        self.andor, self.compound, self.method_at = {}, {}, set()
        self.loops, self.back = defaultdict(list), []
        spans = []                                # [def, use] intervals certainly inside one statement
        self.loopvars = {}

        def op(i):
            return code[i].op if 0 <= i < n else None

        def temp(w, end=None):
            w.temp = True
            spans.append((w.defs[0], end if end is not None else max(w.uses, default=w.defs[0])))

        for i, ins in enumerate(code):
            a = ins.args
            if ins.op == "Jmp" and a[0] <= i:
                self.loops[a[0]].append(i)
                self.back.append((a[0], i))
            elif ins.op == "ForNext":
                self.back.append((a[3], i))
            elif ins.op == "IterNext" and a[3][3] >= 0:
                self.back.append((a[3][3], i))

        for i, ins in enumerate(code):
            a = ins.args
            o = ins.op
            if o == "ForPrep":
                for r in a[:3]:
                    temp(self.use(i, r), i)
                    F.defs[i, r].own = True
                    F.defs[i, r].local = True
                F.defs[i + 1, code[i + 1].args[0]].temp = True
            elif o == "IterCheck":
                it = a[0]
                nxt = code[i + 1].args
                regs = nxt[:3] if op(i + 1) == "IterNext" else [nxt[1]] + nxt[2]
                for r in regs:
                    w = self.use(i + 1, r)
                    w.temp = True
                    spans.append((w.defs[0], i))
                if op(i + 1) == "IterNext":
                    F.defs[i + 1, nxt[2]].own = True
                    F.defs[i + 1, nxt[2]].temp = True
                    for v in nxt[3][1:3]:
                        w = F.defs[i + 1, abs(v)]
                        w.local, w.cell, w.decl = True, v < 0, True
                else:
                    for j in range(i + 1, i + 6):
                        for r in defs_of(code[j]):
                            F.defs[j, r].temp = True
                    for j in self.loop_targets(i):
                        w = F.defs[j, code[j].args[0]]
                        w.local = w.decl = True
            elif o == "Move" and op(i + 1) in ("JFalse", "JTrue") and code[i + 1].args[0] == a[1]:
                t = code[i + 1].args[1]
                w, res = self.use(i, a[1]), F.defs[i, a[0]]
                if t >= i + 4 and op(t - 1) == "Jmp" and code[t - 1].args[0] == t and len(res.defs) == 2 \
                        and w is self.use(i + 1, a[1]) and w.uses == [i, i + 1] and F.defs.get((t - 2, a[0])) is res:
                    self.andor[i] = t
                    temp(w)
                    temp(res)
            elif o == "CheckMethod":
                f, obj, k = (self.use(i, r) for r in a[:3])
                call = next((u for u in f.uses if u > i), None)
                if op(i - 1) == "GetTable" and code[i - 1].args[:3] == a[:3] and call is not None:
                    self.method_at.add(i - 1)
                    temp(f)
                    if k.uses == [i - 1, i]:
                        temp(k)
                    last = obj.uses[-1]
                    if obj.count == len(obj.uses) == 3 and obj.uses[:2] == [i - 1, i] and \
                            (last == call or (op(last) == "Args" and code[last].args[0] in uses_of(code[call], []))):
                        obj.count = 1
            elif o in ("Args", "Vararg") or (o in CALLS and a[3] == -1):
                temp(F.defs[i, a[0]])
            elif o == "Table":
                w = F.defs[i, a[0]]
                if len(w.defs) == 1:
                    builds = [u for u in w.uses if op(u) in ("SetTable", "Expand") and code[u].args[0] == a[0]
                              and (op(u) == "Expand" or a[0] not in code[u].args[1:3])]
                    w.count -= len(builds)
                    ends = [u for u in builds if op(u) == "Expand"]
                    if ends:
                        spans.append((i, ends[-1]))
            elif o == "SetTable" and op(i - 1) in BINOPS and i not in self.no_compound:
                b, k, v = (self.use(i, r) for r in a[:3])
                g = b.uses[0]
                if b.uses == k.uses == [g, i] and b is not k and v.uses == [i] and op(g) == "GetTable" \
                        and code[g].args[1:3] == a[:2] and F.defs[i - 1, code[i - 1].args[0]] is v:
                    old = F.defs[g, code[g].args[0]]
                    if old.uses == [i - 1] and code[i - 1].args[1] == old.reg and len(old.defs) == 1:
                        self.compound[g] = self.compound[i] = i
                        for w in (b, k, old, v):
                            temp(w)
        # operands the compiler always copies into a temporary
        for i, ins in enumerate(code):
            a = ins.args
            regs = {"JFalse": a[:1], "JTrue": a[:1], "Cell": a[1:2],
                    "Args": a[1]}.get(ins.op, ())
            for r in regs:
                w = self.use(i, r)
                if len(w.defs) == 1 and w.count == 1 and w.defs[0] >= 0:
                    temp(w, i)
            if ins.op in CALLS or ins.op in TAILCALLS:
                # a call spread over several lines: its first argument follows right after the function
                w = self.use(i, a[1] if ins.op in CALLS else a[0])
                d = w.defs[0]
                if len(w.defs) == 1 and w.count == 1 and d >= 0 and code[d].op in ("GetTable", "Global", "GetUp", "GetCell", "Closure"):
                    # (`local function f` is always copied once, so a closure called directly is an inline one)
                    j = next(j for j in range(d + 1, i + 1) if code[j].op != "Nils")
                    if code[d].op == "Closure" or code[j].line == code[d].line:
                        temp(w, i)
            if ins.op in ("Return2", "Return3"):
                for r in a[:2 if ins.op == "Return2" else 3]:
                    w = self.use(i, r)
                    if len(w.defs) == 1 and w.count == 1 and code[w.defs[0]].op == "Load":
                        temp(w, i)
            if ins.op == "SetTable":
                # function t.name() ... end
                w, f = self.use(i, a[0]), self.use(i, a[2])
                if len(w.defs) == 1 and w.count == 1 and w.defs[0] >= 0 and code[w.defs[0]].op in ("GetCell", "GetUp") \
                        and len(f.defs) == 1 and w.defs[0] < f.defs[0] and code[f.defs[0]].op == "Closure":
                    temp(w, i)

        # `a, b = x, y` evaluates everything first and then stores in one go
        i = 0
        while i < n:
            j, sources = i, []
            while j < n and op(j) in STORES:
                w = self.use(j, code[j].args[STORES[op(j)]])
                if len(w.defs) != 1 or w.count != 1 or not 0 <= w.defs[0] < i or w in sources \
                        or code[w.defs[0]].line != code[j].line:
                    break
                sources.append(w)
                j += 1
            if j - i > 1:
                for w in sources:
                    w.temp = True
            i = max(j, i + 1)
        self.spans = spans

    def loop_targets(self, i):
        """Instructions storing the variables of the 1- or 3+-variable generic `for` checked at i."""
        code, j, out = self.code, i + 7, []
        while code[j].op == "Take" and code[j].args[1] == code[i + 1].args[0] \
                and code[j].args[2] == len(out) + 1 and code[j + 1].op in ("Move", "Cell"):
            out.append(j + 1)
            j += 2
        return out

    def in_loop(self, d, u):
        """Is the use inside a loop that does not contain the definition?"""
        return any(s <= u <= q and not s <= d <= q for s, q in self.back)

    def classify(self):
        code, F = self.code, self.flow
        self.params, entry = [], {}
        for r in self.p.params:
            s = Sym()
            self.params.append(s)
            entry[abs(r)] = (s, r < 0)
        first_def = {}
        for i, ins in enumerate(code):
            for r in defs_of(ins):
                first_def.setdefault(r, i)

        # Literals the compiler moved out of loops: they come first, in register order, and are
        # never written again. A loop that always exits early leaves no jump back, so it is
        # enough that some of them are seen in a loop.
        front = []
        for i, ins in enumerate(code):
            w = F.defs[i, ins.args[0]] if ins.op == "Load" and ins.line == self.p.line else None
            if w is None or len(w.defs) != 1 or not w.uses or front and front[-1][1].reg >= w.reg:
                break
            front.append((i, w))
        if not any(self.in_loop(i, u) for i, w in front for u in w.uses):
            front = []
        for i, w in front:
            ins = code[i]
            w.const = self.p.constants.get(ins.args[1])
            w.temp = True
            first_def.pop(w.reg, None)
            w.own = True
        hoisted = {w.reg for w in F.webs if w.own and w.temp}
        fresh = sorted((i, r) for r, i in first_def.items() if r not in hoisted)

        by_reg = defaultdict(list)
        for w in F.webs:
            if w.defs[0] == -1 and w.reg in entry:
                w.sym, w.cell = entry[w.reg]
                w.local = True
            if any(d >= 0 and code[d].op == "Cell" for d in w.defs):
                w.cell = w.local = w.decl = True
            if w.temp or w.own:
                if w.own and not w.temp:
                    w.sym = Sym()
                if w.temp:
                    w.local = False
                if w.own:
                    continue
            by_reg[w.reg].append(w)

        def certain(w):
            return w.local or len(w.defs) > 1 or w.count != 1 or self.in_loop(w.defs[0], w.uses[0]) or w.defs[0] < 0

        def inside(w):
            d, u = w.defs[0], w.uses[-1]
            return any(s < d < e and u <= e for s, e in self.spans)

        def joined(w):
            """Set on both arms of a branch: looks the same for `local x` and for an if-expression."""
            ends = {code[d + 1].args[0] if d + 1 < len(code) and code[d + 1].op == "Jmp" else d + 1 for d in w.defs}
            return len(ends) == 1 and w.count == 1 and not w.local

        def if_expression(w):
            """Luau only: note where each arm of `if c then a else b` starts."""
            if not (self.luau and len(w.defs) > 1 and w.defs[0] > 0 and not w.temp and joined(w)):
                return False
            heads = []
            for d in w.defs[:-1]:
                heads += [i for i in range(d) if code[i].op == "JFalse" and code[i].args[1] == d + 2]
            end = w.defs[-1] + 1
            if len(heads) != len(w.defs) - 1 or heads != sorted(heads) or w.uses[0] < end \
                    or any(heads[k + 1] <= w.defs[k] for k in range(len(heads) - 1)):
                return False
            self.ternary[heads[0]] = (w, heads, end)
            return True

        def split_lines(w):
            return code[w.defs[0]].line != code[w.uses[0]].line

        def still_held(w):
            """A new register was opened after the use although this one would have been free."""
            u = w.uses[-1]
            return last_def[w.reg] < u and any(i > u and r > w.reg for i, r in fresh)

        last_def = {r: i for i, ins in enumerate(code) for r in defs_of(ins)}

        self.ternary = {}
        for webs in by_reg.values():
            webs.sort(key=lambda w: w.defs[0])
            for w in webs:
                if if_expression(w):
                    w.temp = True
            for w in webs:
                if not w.temp and not certain(w) and inside(w):
                    w.temp = True
            last = max((k for k, w in enumerate(webs) if w.temp), default=-1)
            for w in webs[:last + 1]:
                if not w.temp:
                    if certain(w):
                        w.local = True
                        w.sym = w.sym or Sym()
                    else:
                        w.temp = True
            shared = None
            rest = webs[last + 1:]
            for k, w in enumerate(rest):
                if shared is None and not certain(w):
                    maybe = [x for x in rest[k:] if not certain(x)]
                    if not (still_held(w) or all(split_lines(x) for x in maybe)):
                        w.temp = True
                        continue
                elif shared is None and joined(w):
                    w.local, w.sym = True, w.sym or Sym()
                    continue
                w.local = True
                if shared is None or w.cell or w.decl:
                    shared = w.sym or Sym()
                w.sym = w.sym or shared

    # ---------------------------------------------- pending bookkeeping

    def emit(self, s):
        if self.pure:
            raise NeedStatement()
        self.out.append(s)
        self.open_table = None

    def snapshot(self):
        pend = {}
        for w, p in self.pend.items():
            if p.order is not None:
                q = Pending(w, Table(list(p.expr.items)), p.impure, p.reads, p.seq)
                q.order, q.closed = list(p.order), p.closed
                p = q
            pend[w] = p
        t = self.open_table
        if t:
            t = (t, list(t[0].expr.items), list(t[0].order), t[0].closed)
        return pend, dict(self.names), set(self.selfs), self.out, list(self.out), self.pure, t, set(self.loops_done)

    def restore(self, snap):
        pend, names, selfs, out, stmts, self.pure, t, done = snap
        self.pend, self.names, self.selfs, self.loops_done = dict(pend), dict(names), set(selfs), set(done)
        self.out = out
        out[:] = stmts
        self.open_table = None
        if t:
            self.open_table, items, order, closed = t
            p = self.open_table[0]
            p.expr.items[:], p.order, p.closed = items, list(order), closed

    def next_seq(self):
        self.seq += 1
        return self.seq

    def flush(self, p):
        """Write a pending expression out to a local of its own."""
        if self.pure:
            raise NeedStatement()
        if p.web not in self.pend:
            return
        e = p.expr
        if isinstance(e, (Multi, Tup)):
            raise DecompileError("value list is live across a statement")
        if isinstance(e, CompoundRead):
            self.no_compound.add(self.compound[p.web.defs[0]])
            raise Restart()
        if isinstance(e, Elem):
            return self.flush_group(e.group)
        del self.pend[p.web]
        if isinstance(e, MethodRef):
            obj = e.obj
            if e.web is not None:
                self.selfs.discard(e.web)
                obj = self.name(e.web)
                self.emit(Assign([obj], [one(e.obj)]))
            e = Index(obj, Str(e.name))
        self.emit(Assign([self.name(p.web)], [one(e)]))

    def name(self, w):
        if w.local:
            return Name(w.sym)
        if w not in self.names:
            self.names[w] = Sym()
        return Name(self.names[w])

    def flush_group(self, g):
        first = min(p.seq for p in self.pend.values() if isinstance(p.expr, Elem) and p.expr.group is g)
        for p in self.ordered():
            if p.impure and p.seq < first:
                self.flush(p)
        targets = []
        for k in range(1, max(g.webs) + 1):
            w = g.webs.get(k)
            if w is not None:
                self.pend.pop(w, None)
            targets.append(self.name(w) if w is not None else Name(Sym()))
        self.emit(Assign(targets, [g.e]))

    def ordered(self):
        return sorted(self.pend.values(), key=lambda p: p.seq)

    def before_statement(self, writes=()):
        for p in self.ordered():
            if p.impure or any(s in p.reads for s in writes):
                self.flush(p)

    def flush_control(self):
        for p in self.ordered():
            if not isinstance(p.expr, LITERALS):
                self.flush(p)

    def take(self, webs, elems=False):
        """Consume operands given in textual order -> (exprs, impure, reads, seqs)."""
        if not elems:
            for w in webs:
                p = self.pend.get(w)
                if p and isinstance(p.expr, Elem):
                    self.flush_group(p.expr.group)
        while True:
            used = [self.pend[w] for w in webs if w in self.pend]
            seqs = [p.seq for p in used if p.impure]
            ids = {id(p) for p in used}
            if not seqs or (seqs == sorted(seqs) and not any(
                    p.impure and p.seq > seqs[0] and id(p) not in ids for p in self.pend.values())):
                break
            self.flush(next(p for p in self.ordered() if p.impure))
        exprs, impure, reads, order = [], False, set(), []
        for w in webs:
            p = self.pend.pop(w, None)
            if p is not None:
                exprs.append(p.expr)
                impure = impure or p.impure
                reads |= p.reads
                # a literal may have been loaded long before (outside a loop), so its position says nothing
                order.append(None if isinstance(p.expr, LITERALS) else p.seq)
                continue
            order.append(None)
            if w.own and w.temp:
                exprs.append(literal(w.const))
            elif w in self.names:
                exprs.append(Name(self.names[w]))
            elif w in self.selfs:
                exprs.append(SELF)
            elif w.local:
                exprs.append(Name(w.sym))
                reads.add(w.sym)
            else:
                raise DecompileError("register %d has no value" % w.reg)
        return exprs, impure, frozenset(reads), order

    def put(self, i, r, e, impure, reads=NONE):
        w = self.flow.defs[i, r]
        if w.local or not w.uses:
            if w.sym is None:
                w.sym, w.local = Sym(), True
            self.before_statement([w.sym])
            self.emit(Assign([Name(w.sym)], [one(e)]))
            return None
        p = self.pend[w] = Pending(w, e, impure, reads, self.next_seq())
        return p

    # ------------------------------------------------- straight-line code

    def step(self, i):
        ins = self.code[i]
        o, a = ins.op, ins.args
        use = self.use
        if o == "Load":
            w = self.flow.defs[i, a[0]]
            if w.own and w.temp:
                return                     # hoisted literal, inlined where it is used
            self.put(i, a[0], literal(self.p.constants.get(a[1])), False)
        elif o == "Nil":
            self.put(i, a[0], Nil(), False)
        elif o == "Move":
            (e,), imp, reads, _ = self.take([use(i, a[1])])
            self.put(i, a[0], e, imp, reads)
        elif o in BINOPS:
            (l, r), _, reads, _ = self.take([use(i, a[1]), use(i, a[2])])
            self.put(i, a[0], Bin(BINOPS[o], l, r), True, reads)
        elif o == "AddSub":
            (x, y, z), _, reads, _ = self.take([use(i, r) for r in a[1:4]])
            self.put(i, a[0], Bin("-", Bin("+", x, y), z), True, reads)
        elif o in UNOPS:
            (e,), imp, reads, _ = self.take([use(i, a[1])])
            if o == "Neg" and isinstance(e, Num):
                self.put(i, a[0], Num(-e.v), False)
            else:
                self.put(i, a[0], Un(UNOPS[o], e), imp or o != "Not", reads)
        elif o == "Global":
            self.put(i, a[0], Global(self.p.constants[a[1]]), True)
        elif o == "GetSort":
            self.put(i, a[0], Index(Global("table"), Str("sort")), True)
        elif o == "GetUp":
            self.put(i, a[0], Name(self.up[a[1] - 1]), True)
        elif o == "GetCell":
            self.put(i, a[0], Name(self.cell(i, a[1])), True)
        elif o == "GetTable":
            self.get_table(i, a)
        elif o == "CheckMethod":
            if i - 1 not in self.method_at:
                raise DecompileError("stray method check")
        elif o == "Vararg":
            self.put(i, a[0], Multi(Vararg()), False)
        elif o == "Take":
            self.take_value(i, a)
        elif o == "Args":
            self.args(i, a)
        elif o in CALLS:
            e, reads = self.call(i, a[1], a[2], o == "Call")
            if a[3] == 0:
                self.before_statement()
                self.emit(CallStat(e))
            else:
                self.put(i, a[0], Multi(e) if a[3] == -1 else e, True, reads)
        elif o in TAILCALLS:
            e, _ = self.call(i, a[0], a[1], o == "TailCall")
            self.before_statement()
            self.emit(Return([e]))
        elif o in RETURNS:
            self.returns(i, o, a)
        elif o == "Closure":
            self.put(i, a[0], self.closure(i, a[1]), False)
        elif o == "Table":
            self.new_table(i, a)
        elif o == "SetTable":
            self.set_table(i, a)
        elif o == "Expand":
            self.expand(i, a)
        elif o in STORES:
            self.store([i])
        else:
            raise DecompileError("unexpected %s at %d" % (o, i))

    def cell(self, i, r):
        w = self.use(i, r)
        if w.sym is None:
            raise DecompileError("register %d does not hold a captured variable" % r)
        return w.sym

    def closure(self, i, index):
        child = self.p.children[index - 1]
        ups = [self.cell(i, c) if c > 0 else self.up[-c - 1] for c in child.captures]
        return Decompiler(child, ups, self.luau).run()

    def get_table(self, i, a):
        obj, key = self.use(i, a[1]), self.use(i, a[2])
        if i in self.compound:
            self.put(i, a[0], CompoundRead(), True)
            return
        (o, k), _, reads, _ = self.take([obj, key])
        if i in self.method_at:
            temp = obj if obj.count == 1 and not obj.local and obj not in self.names else None
            if temp is None or isinstance(k, Str):
                if temp is not None:
                    self.selfs.add(temp)
                self.put(i, a[0], MethodRef(o, k.v, temp), True, reads)
                return
        self.put(i, a[0], Index(o, k), True, reads)

    def take_value(self, i, a):
        tup, index = self.use(i, a[1]), a[2]
        p = self.pend.get(tup)
        if p is not None:
            if not isinstance(p.expr, Multi):
                raise DecompileError("value taken from something that is not a list")
            del self.pend[tup]
            if tup.uses == [i] and index == 1:
                self.put(i, a[0], p.expr.e, True, p.reads)
                return
            self.group = Group(p.expr.e)
            self.group.web = tup
        g = self.group
        if g.web is not tup or index in g.webs:
            raise DecompileError("value list is read more than once")
        w = self.flow.defs[i, a[0]]
        g.webs[index] = w
        self.pend[w] = Pending(w, Elem(g, index), True, NONE, self.next_seq())
        if i == max(tup.uses) and any(x.local or not x.uses for x in g.webs.values()):
            self.flush_group(g)

    def args(self, i, a):
        webs = [self.use(i, r) for r in a[1]] + ([self.use(i, a[2])] if a[2] else [])
        es, imp, reads, order = self.take(webs)
        tail = es.pop().e if a[2] else None
        self.put(i, a[0], Tup([e if e is SELF else one(e) for e in es], tail, order), imp, reads)

    def call(self, i, fn, args, packed):
        f = self.use(i, fn)
        webs = [f] + ([self.use(i, args)] if packed else [self.use(i, r) for r in args or []])
        es, _, reads, _ = self.take(webs)
        f, es = es[0], es[1:]
        if packed:
            t = es[0]
            es = t.items + ([t.tail] if t.tail is not None else [])
        else:
            es = [e if e is SELF else one(e) for e in es]
        if isinstance(f, MethodRef):
            if f.web is not None:
                self.selfs.discard(f.web)
            return Method(f.obj, f.name, es[1:]), reads
        if SELF in es:
            raise DecompileError("method receiver used without its method")
        return Call(f, es), reads

    def returns(self, i, o, a):
        if o == "Return":
            (t,), _, _, _ = self.take([self.use(i, a[0])])
            if isinstance(t, Multi):
                es = [t.e]
            else:
                es = t.items + ([t.tail] if t.tail is not None else [])
        else:
            es = [one(e) for e in self.take([self.use(i, r) for r in a[:int(o[6:])]])[0]]
        self.before_statement()
        self.emit(Return(es))

    # ------------------------------------------------ table constructors

    def new_table(self, i, a):
        w = self.flow.defs[i, a[0]]
        t = Table([])
        p = self.put(i, a[0], t, False)
        if p is None:
            p = Pending(w, t, False, NONE, 0)
            self.open_table = (p, len(self.out))
        p.order, p.closed = [], False

    def builder(self, w, reads):
        """The constructor that can still take more items for web w, if any."""
        p = self.pend.get(w)
        if p is not None:
            return p if p.order is not None and not p.closed else None
        t = self.open_table
        if t and not self.pure and t[0].web is w and not t[0].closed and len(self.out) == t[1] and w.sym not in reads:
            for q in self.pend.values():
                if q.impure and not (len(q.web.uses) == 1 and self.code[q.web.uses[0]].op == "Expand"
                                     and self.flow.uses.get((q.web.uses[0], w.reg)) is w):
                    return None
            return t[0]
        return None

    def add_items(self, p, items, impure, reads):
        pairs = list(zip(p.order, p.expr.items)) + items
        pairs.sort(key=lambda x: x[0])
        p.order = [x[0] for x in pairs]
        p.expr.items[:] = [x[1] for x in pairs]
        p.impure = p.impure or impure
        p.reads = p.reads | reads

    def set_table(self, i, a):
        t, k, v = (self.use(i, r) for r in a[:3])
        if i in self.compound:
            (t, k, v), _, _, _ = self.take([t, k, v])
            if not (isinstance(v, Bin) and isinstance(v.l, CompoundRead)):
                self.no_compound.add(i)
                raise Restart()
            self.before_statement()
            self.emit(Compound(v.op, Index(t, k), one(v.r)))
            return
        if t is not k and t is not v and (t in self.pend or self.open_table):
            snap = self.snapshot()
            (ke, ve), imp, reads, seqs = self.take([k, v])
            p = self.builder(t, reads)
            if p is not None:
                pos = next((s for s in seqs if s is not None), None)
                self.add_items(p, [(self.next_seq() if pos is None else pos, Item(ke, ve))], imp, reads)
                return
            self.restore(snap)
        self.store([i])

    def expand(self, i, a):
        t = self.use(i, a[0])
        packed = not isinstance(a[2], list)
        webs = [self.use(i, a[2])] if packed else [self.use(i, r) for r in a[2]]
        es, imp, reads, seqs = self.take(webs)
        tail = None
        if packed:
            tail, seqs, es = es[0].tail, es[0].order, es[0].items
        p = self.builder(t, reads)
        if p is None:                          # the table had to be written out earlier
            base = Name(self.names[t]) if t in self.names else Name(t.sym) if t.local else None
            if base is None:
                p = self.pend.get(t)
                if p is None:
                    raise DecompileError("table under construction was lost")
                self.flush(p)
                base = Name(self.names[t])
            self.before_statement()
            for k, e in enumerate(es):
                self.emit(Assign([Index(base, Num(float(a[1] + k)))], [one(e)]))
            if tail is not None:
                k, v = Sym(), Sym()
                at = Name(k) if a[1] + len(es) == 1 else Bin("+", Name(k), Num(float(a[1] + len(es) - 1)))
                self.emit(ForIn([k, v], [Call(Global("pairs"), [Table([Item(None, tail)])])],
                                [Assign([Index(base, at)], [Name(v)])]))
            return
        # values without a position of their own go right after their neighbour
        items, prev = [], None
        for k, e in enumerate(es):
            s = seqs[k] if k < len(seqs) else None
            if s is None:
                s = prev if prev is not None else next((x for x in seqs[k:] if x is not None), self.seq) - 0.5
            elif prev is not None and s < prev:
                s = prev
            prev = s
            items.append((s, Item(None, one(e))))
        if tail is not None:
            items.append((self.next_seq(), Item(None, tail)))
        self.add_items(p, items, imp, reads)
        p.closed = packed or len(es) != FLUSH_SIZE

    # ------------------------------------------------------------ stores

    def run_of_stores(self, i, hi):
        """Consecutive stores of already computed values: a parallel assignment."""
        run, seen = [], set()
        while i < hi and self.code[i].op in STORES:
            ins = self.code[i]
            w = self.flow.uses.get((i, ins.args[STORES[ins.op]]))
            if w is None or w not in self.pend or w in seen or isinstance(self.pend[w].expr, (Multi, Tup, MethodRef)):
                break
            if ins.op == "Move" and not self.flow.defs[i, ins.args[0]].local:
                break
            if ins.op == "SetTable" and (i in self.compound or (
                    self.flow.uses[i, ins.args[0]] in self.pend
                    and isinstance(self.pend[self.flow.uses[i, ins.args[0]]].expr, Table))):
                break
            seen.add(w)
            run.append(i)
            i += 1
        if not run:
            return run
        groups = defaultdict(set)
        for w in seen:
            e = self.pend[w].expr
            if isinstance(e, Elem):
                groups[id(e.group)].add(w)
        for w in seen:                         # a partly used value list cannot be written as one statement
            e = self.pend[w].expr
            if isinstance(e, Elem) and (groups[id(e.group)] != set(e.group.webs.values())
                                        or sorted(e.group.webs) != list(range(1, len(e.group.webs) + 1))):
                return []
        return run

    def values(self, webs, exprs):
        """Expressions for a value list, folding a trailing run of Elems into its call."""
        out, k = [], 0
        while k < len(exprs):
            e = exprs[k]
            if isinstance(e, Elem):
                n = len(e.group.webs)
                tail = exprs[k:k + n]
                if k + n == len(exprs) and len(tail) == n and all(
                        isinstance(x, Elem) and x.group is e.group and x.index == j + 1 for j, x in enumerate(tail)):
                    return out + [e.group.e]
                return None
            out.append(one(e))
            k += 1
        return out

    def store(self, run):
        code = self.code
        vals = {i: self.use(i, code[i].args[STORES[code[i].op]]) for i in run}
        if len(run) > 1:
            run = sorted(run, key=lambda i: self.pend[vals[i]].seq)
        webs = []
        for i in run:
            if code[i].op == "SetTable":
                webs += [self.use(i, code[i].args[0]), self.use(i, code[i].args[1])]
        n = len(webs)
        webs += [vals[i] for i in run]
        if len(run) > 1:
            ids = [self.pend[w].expr for w in webs[n:]]
            if self.values(None, ids) is None:
                for e in ids:
                    if isinstance(e, Elem) and any(w in self.pend for w in e.group.webs.values()):
                        self.flush_group(e.group)
        es, _, _, _ = self.take(webs, elems=len(run) > 1)
        rhs = self.values(None, es[n:])
        places, targets, writes, cells = es[:n], [], [], set()
        for i in run:
            o, a = code[i].op, code[i].args
            if o == "SetTable":
                t, k = places.pop(0), places.pop(0)
                targets.append(Index(t, k))
            elif o == "SetGlobal":
                targets.append(Global(self.p.constants[a[0]]))
            elif o == "SetUp":
                targets.append(Name(self.up[a[0] - 1]))
            elif o == "SetCell":
                targets.append(Name(self.cell(i, a[0])))
            else:
                w = self.flow.defs[i, a[0]]
                if w.sym is None:
                    w.sym, w.local = Sym(), True
                if o == "Cell":
                    cells.add(w.sym)
                targets.append(Name(w.sym))
                writes.append(w.sym)
        self.before_statement(writes)
        s = Assign(targets, rhs)
        if cells:
            self.cells[id(s)] = cells
            self.keep.append(s)
        self.emit(s)

    # ------------------------------------------------------ control flow

    def process(self, lo, hi, brk, cont):
        """Decompile code[lo:hi] into a block."""
        saved, self.out, self.open_table = self.out, [], None
        start = self.seq
        try:
            self.sequence(lo, hi, brk, cont)
            for p in self.ordered():
                if p.seq > start:
                    self.flush(p)
            return self.out
        finally:
            self.out, self.open_table = saved, None

    def sequence(self, lo, hi, brk, cont, wrap=True):
        i = lo
        while i < hi:
            snap = self.snapshot() if self.code[i].op in ("JFalse", "JTrue", "ForPrep", "IterCheck", "Jmp") \
                or i in self.loops else None
            try:
                i = self.advance(i, hi, brk, cont)
            except Unstructured as u:
                e = u.target
                if snap is None or not wrap or not i < e <= hi or (i, e) in self.wrapping:
                    raise
                # a forward jump out of nested blocks: the loop it left had no back edge any more
                self.restore(snap)
                self.flush_control()
                self.wrapping.add((i, e))
                body = self.process(i, e, e, None)
                self.wrapping.discard((i, e))
                if body and isinstance(body[-1], Break):
                    body.pop()
                self.emit(Repeat(body, Bool(True)))
                i = e

    def advance(self, i, hi, brk, cont):
        """Handle the construct starting at i and return where the next one starts."""
        for q in sorted(self.loops.get(i, ()), reverse=True):
            if (i, q) not in self.loops_done and q < hi:
                if self.pure:
                    raise NeedStatement()
                return self.loop(i, q)
        o, a = self.code[i].op, self.code[i].args
        if i in self.andor:
            return self.logic(i)
        if o in STORES and not self.pure:
            run = self.run_of_stores(i, hi)
            if len(run) > 1:
                self.store(run)
                return i + len(run)
        if o not in ("JFalse", "JTrue", "Jmp", "ForPrep", "IterCheck"):
            self.step(i)
            return i + 1
        if i in self.ternary and not self.ternary[i][0].local and self.if_expression(i):
            return self.ternary[i][2]
        if self.pure:
            raise NeedStatement()
        if o == "Jmp":
            e = a[0]
            if e == brk:
                self.flush_control()
                self.emit(Break())
            elif e == i + 1 or (e == hi and i == hi - 1):
                pass
            elif e == cont:
                self.flush_control()
                self.emit(Continue())
            else:
                raise Unstructured(e)
            return i + 1
        if o == "ForPrep":
            return self.numeric_for(i)
        if o == "IterCheck":
            return self.generic_for(i)
        return self.branch(i, hi, brk, cont)

    def branch(self, i, hi, brk, cont):
        o, a = self.code[i].op, self.code[i].args
        (c,), _, _, _ = self.take([self.use(i, a[0])])
        self.flush_control()
        if o == "JTrue":
            c = negate(c)
        t = a[1]
        if t > hi or t <= i:
            if t == brk:
                self.emit(If([Clause(negate(c), [Break()])], None))
                return i + 1
            raise Unstructured(t)
        j = t - 1
        jump = self.code[j].args[0] if j > i and self.code[j].op == "Jmp" else None
        if jump is not None and t <= jump <= hi and jump != brk:
            then = self.process(i + 1, j, brk, cont)
            other = self.process(t, jump, brk, cont)
            if other and not then:
                c, then, other = negate(c), other, []
            self.emit(If([Clause(c, then)], other or None))
            return jump
        self.emit(If([Clause(c, self.process(i + 1, t, brk, cont))], None))
        return t

    def region(self, lo, hi):
        """Evaluate code that must reduce to pending expressions only."""
        saved = self.out
        self.out = []
        self.pure += 1
        try:
            while lo < hi:
                lo = self.advance(lo, hi, None, None)
        finally:
            self.pure -= 1
            self.out = saved

    def flush_used_in(self, lo, hi, skip):
        """Values computed earlier must not move into code that only runs conditionally."""
        last = max((p.seq for p in self.pend.values() if p.impure and p.web is not skip
                    and any(lo <= u < hi for u in p.web.uses)), default=None)
        if last is not None:
            for p in self.ordered():
                if p.impure and p.seq <= last and p.web is not skip:
                    self.flush(p)

    def if_expression(self, i):
        w, heads, end = self.ternary[i]
        cond = self.use(i, self.code[i].args[0])
        self.flush_used_in(i + 1, end, cond)
        snap = self.snapshot()
        reads = set()

        def arm(lo, hi):
            start = self.seq
            self.region(lo, hi)
            p = self.pend.pop(w, None)
            if p is None or any(q.seq > start for q in self.pend.values()):
                raise NeedStatement()
            reads.update(p.reads)
            return p.expr

        def chain(k):
            h = heads[k]
            (c,), _, r, _ = self.take([self.use(h, self.code[h].args[0])])
            reads.update(r)
            a = arm(h + 1, w.defs[k] + 1)
            if k + 1 == len(heads):
                return IfExpr(c, a, arm(w.defs[k] + 2, end))
            self.region(w.defs[k] + 2, heads[k + 1])
            return IfExpr(c, a, chain(k + 1))

        try:
            e = chain(0)
            self.pend[w] = Pending(w, e, True, frozenset(reads), self.next_seq())
            return True
        except NeedStatement:
            self.restore(snap)
            if self.pure:
                raise
            w.temp, w.local, w.sym = False, True, Sym()
            return False

    def logic(self, i):
        """res = L; if [not] L then res = R end   ->   L and/or R"""
        t = self.andor[i]
        res = self.flow.defs[i, self.code[i].args[0]]
        left = self.use(i, self.code[i].args[1])
        word = "and" if self.code[i + 1].op == "JFalse" else "or"
        self.flush_used_in(i + 2, t, left)
        if not res.local:
            snap = self.snapshot()
            try:
                (l,), imp, reads, _ = self.take([left])
                start = self.seq
                self.region(i + 2, t - 1)
                r = self.pend.pop(res)
                if any(p.seq > start for p in self.pend.values()):
                    raise NeedStatement()
                self.put(i, res.reg, Bin(word, l, r.expr), imp or r.impure, reads | r.reads)
                return t
            except NeedStatement:
                self.restore(snap)
            if self.pure:
                raise NeedStatement()
            res.temp, res.local, res.sym = False, True, Sym()
        if self.pure:
            raise NeedStatement()
        (l,), _, _, _ = self.take([left])
        self.flush_control()
        self.emit(Assign([Name(res.sym)], [one(l)]))
        c = Name(res.sym)
        self.emit(If([Clause(c if word == "and" else negate(c), self.process(i + 2, t - 1, None, None))], None))
        return t

    def mark_loop(self, node, pc):
        self.live[id(node)] = {w.sym for w in self.flow.live_webs(pc) if w.sym is not None and not w.cell}
        self.keep.append(node)
        return node

    def loop(self, i, q):
        code = self.code
        self.loops_done.add((i, q))
        self.flush_control()
        out = q + 1
        head = next((j for j in range(i, q) if code[j].op == "JFalse" and code[j].args[1] == out), None)
        tail = next((j for j in range(q - 1, i - 1, -1) if code[j].op == "JTrue" and code[j].args[1] == out), None)
        if head is not None:
            snap = self.snapshot()
            try:
                self.region(i, head)
                (c,), _, _, _ = self.take([self.use(head, code[head].args[0])])
                node = While(c, self.process(head + 1, q, out, q))
            except NeedStatement:
                self.restore(snap)
                body, c = self.with_condition(i, head, out, None)
                body.append(If([Clause(negate(c), [Break()])], None))
                node = While(Bool(True), body + self.process(head + 1, q, out, q))
        elif tail is not None:
            body, c = self.with_condition(i, tail, out, None)
            if tail + 1 < q:
                body.append(If([Clause(c, [Break()])], None))
                node = While(Bool(True), body + self.process(tail + 1, q, out, q))
            else:
                node = Repeat(body, c)
        else:
            node = While(Bool(True), self.process(i, q, out, q))
        self.emit(self.mark_loop(node, i))
        return out

    def with_condition(self, lo, j, brk, cont):
        """Statements of code[lo:j] plus the condition tested at j."""
        saved = self.out
        try:
            def attempt(cut):
                self.out, self.open_table = [], None
                if cut is not None:                       # `continue` jumps to the condition
                    self.out = self.process(lo, cut, brk, cut)
                    self.sequence(cut, j, brk, None)
                else:
                    self.sequence(lo, j, brk, cont, wrap=False)
                (c,), _, _, _ = self.take([self.use(j, self.code[j].args[0])])
                self.flush_control()
                return self.out, c

            snap = self.snapshot()
            try:
                return attempt(None)
            except Unstructured as u:
                if not lo < u.target <= j:
                    raise
                self.out = saved
                self.restore(snap)
                return attempt(u.target)
        finally:
            self.out, self.open_table = saved, None

    def numeric_for(self, i):
        code, a = self.code, self.code[i].args
        end = code[i + 2].args[1]
        es, _, _, _ = self.take([self.use(i, r) for r in a[:3]])
        self.flush_control()
        w, start = self.flow.defs[i, a[0]], i + 3
        sym = w.sym
        if code[start].op == "Cell" and code[start].args[1] == a[0]:
            sym = self.flow.defs[start, code[start].args[0]].sym
            start += 1
        n = code[end - 1]
        back = end - 1 if n.op == "ForNext" and n.args[3] == i + 3 and n.args[0] == a[0] else None
        body = self.process(start, end if back is None else back, end, back)
        self.emit(self.mark_loop(ForNum(sym, es[0], es[1], es[2], body), i + 3))
        return end

    def generic_for(self, i):
        code = self.code
        head = code[i + 1]
        if head.op == "IterNext":
            regs, end = head.args[:3], head.args[3][0]
            syms = [self.loop_symbol(i + 1, abs(v)) for v in head.args[3][1:3]]
            start, top = i + 2, i + 2
            n = code[end - 1]
            back = end - 1 if n.op == "IterNext" and n.args[3][3] == start else None
        else:
            regs, end = [head.args[1]] + head.args[2], code[i + 5].args[1]
            stores = self.loop_targets(i)
            syms = [self.loop_symbol(j, code[j].args[0]) for j in stores]
            start, top = stores[-1] + 1, i + 1
            n = code[end - 1]
            back = end - 1 if n.op == "Jmp" and n.args[0] == i + 1 else None
            if back is not None:
                self.loops_done.add((i + 1, back))
        webs = [self.use(i + 1, r) for r in regs]
        ids = [self.pend[w].expr if w in self.pend else None for w in webs]
        if self.values(None, ids) is None:
            for e in ids:
                if isinstance(e, Elem) and any(w in self.pend for w in e.group.webs.values()):
                    self.flush_group(e.group)
        es = self.values(None, self.take(webs, elems=True)[0])
        while len(es) > 1 and isinstance(es[-1], Nil):
            es.pop()
        self.flush_control()
        body = self.process(start, end if back is None else back, end, back)
        self.emit(self.mark_loop(ForIn(syms, es, body), top))
        return end

    def loop_symbol(self, i, r):
        w = self.flow.defs[i, r]
        if w.sym is None:
            w.sym, w.local = Sym(), True
        return w.sym

    # -------------------------------------------------- declarations

    def place(self, body):
        declared = set(self.params) | set(self.up)
        for n in walk(body):
            if isinstance(n, Func):
                declared.update(n.params)
            elif isinstance(n, (Local, ForIn)):
                declared.update(n.syms)
            elif isinstance(n, (LocalFunc, ForNum)):
                declared.add(n.sym)
        for s in self.cells.values():
            declared |= s
        total = defaultdict(int)
        for n in walk(body):
            if isinstance(n, Name) and n.sym not in declared:
                total[n.sym] += 1
        self._place_block(body, total, (), NONE)

    def _refs(self, node, total):
        out = defaultdict(int)
        for n in walk(node):
            if isinstance(n, Name) and n.sym in total:
                out[n.sym] += 1
        return out

    def _place_block(self, block, total, extra, keep_out):
        """Returns reference counts of the symbols that still need a declaration further out."""
        counts, first = defaultdict(int), {}
        for k, s in enumerate(list(block) + list(extra)):
            for sym, n in self._statement_refs(s, total).items():
                counts[sym] += n
                first.setdefault(sym, k)
        here = defaultdict(list)
        for sym, n in counts.items():
            if n == total[sym] and sym not in keep_out:
                here[first[sym]].append(sym)
                total[sym] = 0              # done
        out = []
        for k, s in enumerate(block):
            new = here.get(k, [])
            cells = self.cells.get(id(s), NONE)
            if new or cells:
                if isinstance(s, Assign):
                    targets = [t.sym if isinstance(t, Name) else None for t in s.targets]
                    rhs = {n.sym for n in walk(s.exprs) if isinstance(n, Name)}
                    if set(targets) == set(new) | set(cells) and len(set(targets)) == len(targets) \
                            and not rhs & set(targets):
                        es = s.exprs
                        if all(isinstance(e, Nil) for e in es):
                            es = []
                        s = Local(targets, es)
                        new = cells = ()
                if new or cells:
                    out.append(Local(list(new) + sorted(cells, key=id), []))
            out.append(s)
        for k in (k for k in here if k >= len(block)):
            out.append(Local(here[k], []))
        block[:] = self._polish(out)
        return {s: n for s, n in counts.items() if total[s]}

    def _statement_refs(self, s, total):
        refs = defaultdict(int)

        def add(d):
            for k, n in d.items():
                refs[k] += n

        live = self.live.get(id(s), NONE)
        if isinstance(s, If):
            for c in s.clauses:
                add(self._refs(c.cond, total))
                add(self._place_block(c.body, total, (), NONE))
            if s.orelse:
                add(self._place_block(s.orelse, total, (), NONE))
        elif isinstance(s, While):
            add(self._refs(s.cond, total))
            add(self._place_block(s.body, total, (), live))
        elif isinstance(s, Repeat):
            add(self._place_block(s.body, total, (s.cond,), live))
        elif isinstance(s, ForNum):
            add(self._refs([s.init, s.limit, s.step], total))
            add(self._place_block(s.body, total, (), live))
        elif isinstance(s, ForIn):
            add(self._refs(s.exprs, total))
            add(self._place_block(s.body, total, (), live))
        else:
            add(self._refs(s, total))
        return refs

    @staticmethod
    def _polish(stmts):
        out = []
        for s in stmts:
            prev = out[-1] if out else None
            if isinstance(s, Assign) and len(s.targets) == 1 and len(s.exprs) == 1 and isinstance(s.exprs[0], Func):
                t = s.targets[0]
                if isinstance(t, Name) and isinstance(prev, Local) and prev.syms == [t.sym] and not prev.exprs:
                    out[-1] = LocalFunc(t.sym, s.exprs[0])
                    continue
                root = t
                while isinstance(root, Index) and isinstance(root.key, Str) and is_ident(root.key.v):
                    root = root.obj
                if isinstance(t, Global) or (isinstance(t, Index) and isinstance(root, (Name, Global))):
                    s = FuncStat(t, s.exprs[0])
            elif isinstance(s, Local) and len(s.syms) == 1 and len(s.exprs) == 1 and isinstance(s.exprs[0], Func):
                s = LocalFunc(s.syms[0], s.exprs[0])
            elif isinstance(s, If):
                while s.orelse and len(s.orelse) == 1 and isinstance(s.orelse[0], If):
                    inner = s.orelse[0]
                    s.clauses.extend(inner.clauses)
                    s.orelse = inner.orelse
            out.append(s)
        return out


def decompile(proto, luau=False):
    """Main function body as a list of statements."""
    return Decompiler(proto, [], luau).run().body
