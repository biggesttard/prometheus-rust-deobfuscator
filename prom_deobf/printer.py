"""Readable naming and pretty printing."""
import math
import re
from .lua_ast import *
from .lua_ast import BINARY, KEYWORDS, UNARY_PREC

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def is_ident(s):
    return bool(IDENT.match(s)) and s not in KEYWORDS


# ------------------------------------------------------------- naming

def _clean(s):
    s = re.sub(r"[^A-Za-z0-9_]", "", s)
    return s if s and len(s) <= 32 and is_ident(s) else None


SERVICE = ("GetService", "WaitForChild", "FindFirstChild", "FindFirstChildOfClass", "FindFirstChildWhichIsA")
# generic names for the results of well known functions, always numbered
RESULTS = {
    "tostring": ["str"], "tonumber": ["num"], "type": ["kind"], "typeof": ["kind"], "pcall": ["ok", "result"],
    "xpcall": ["ok", "result"], "setmetatable": ["obj"], "getmetatable": ["meta"], "select": ["count"],
    "io.open": ["file", "err"], "string.format": ["str"], "string.rep": ["str"], "string.sub": ["str"],
    "string.gsub": ["str", "count"], "string.lower": ["str"], "string.upper": ["str"], "string.char": ["char"],
    "string.byte": ["byte"], "string.len": ["len"], "string.find": ["from", "to"], "table.concat": ["str"],
    "table.remove": ["item"], "math.random": ["num"], "math.floor": ["num"], "math.ceil": ["num"], "math.abs": ["num"],
    "math.min": ["min"], "math.max": ["max"], "math.sqrt": ["num"], "os.time": ["time"], "os.clock": ["time"],
    "tick": ["time"], "time": ["time"], "os.date": ["date"], "coroutine.create": ["thread"],
    "coroutine.wrap": ["fn"], "Vector3.new": ["vec"], "Vector2.new": ["vec"], "CFrame.new": ["cframe"],
    "Color3.new": ["color"], "Color3.fromRGB": ["color"], "loadstring": ["chunk", "err"], "load": ["chunk", "err"],
}
METHODS = {"gsub": ["str", "count"], "sub": ["str"], "format": ["str"], "lower": ["str"], "upper": ["str"], "rep": ["str"],
           "find": ["from", "to"], "GetChildren": ["children"], "GetDescendants": ["descendants"],
           "GetPlayers": ["players"], "Clone": ["clone"], "Connect": ["connection"], "Wait": ["result"]}


def _first_lower(s):
    return _clean(s[:1].lower() + s[1:]) if s[1:2].islower() else _clean(s)


class Namer:
    """Give every symbol a name that never shadows or collides with a visible one.

    Names are guesses. The ones taken from the code (fields, modules, services) are used as they
    are; generic ones such as `str` or `tbl` are always numbered, so they are easy to tell apart."""

    def __init__(self, chunk, keep=False):
        self.globals = {n.name for n in walk(chunk) if isinstance(n, Global)}
        self.keep = keep
        self.counts = {}
        self.alias = {}                # symbol -> dotted name of the library value it holds
        self.use = {}                  # symbol -> name suggested by where its value is stored
        self.meta, self.members = set(), {}
        self.colon, self.dot = set(), set()
        if not keep:
            self.survey(chunk)
            end = chunk.body[-1] if chunk.body else None
            if isinstance(end, Return) and len(end.exprs) == 1 and isinstance(end.exprs[0], Name) \
                    and end.exprs[0].sym in self.members:
                self.use[end.exprs[0].sym] = "M"           # the usual name of a module table
        self.block(chunk.body, set())

    # ------------------------------------------------ guessing

    def survey(self, chunk):
        """One look at the whole program: which symbols end up in a field with a telling name?"""
        stored = {}

        def field(key, v):
            if isinstance(v, Bin) and v.op == "or":
                v = v.l
            if isinstance(v, Name) and isinstance(key, Str):
                n = _clean(key.v)
                if n and not n.startswith("__"):           # `t.__index = t` says nothing about t
                    stored.setdefault(v.sym, set()).add(n)

        for n in walk(chunk):
            if isinstance(n, (Assign, FuncStat)):
                targets, exprs = ([n.target], [n.func]) if isinstance(n, FuncStat) else (n.targets, n.exprs)
                for i, t in enumerate(targets):
                    if isinstance(t, Index) and isinstance(t.key, Str):
                        if i < len(exprs):
                            field(t.key, exprs[i])
                        if isinstance(t.obj, Name):
                            self.members.setdefault(t.obj.sym, set()).add(t.key.v)
                            if t.key.v == "__index":
                                self.meta.add(t.obj.sym)
            elif isinstance(n, Table):
                for it in n.items:
                    if it.k is not None:
                        field(it.k, it.v)
            elif isinstance(n, Local):
                for sym, e in zip(n.syms, n.exprs):
                    if isinstance(e, Table):
                        self.members.setdefault(sym, set()).update(
                            it.k.v for it in e.items if isinstance(it.k, Str))
            elif isinstance(n, Method):
                self.colon.add(n.name)
            elif isinstance(n, Call):
                if isinstance(n.fn, Index) and isinstance(n.fn.key, Str):
                    self.dot.add(n.fn.key.v)
        for sym, names in stored.items():
            if len(names) == 1:
                self.use[sym] = next(iter(names))

    def dotted(self, e):
        """`string.format`, also through `local format = string.format`."""
        if isinstance(e, Global):
            return e.name
        if isinstance(e, Name):
            return self.alias.get(e.sym)
        if isinstance(e, Index) and isinstance(e.key, Str):
            o = self.dotted(e.obj)
            return "%s.%s" % (o, e.key.v) if o else None
        return None

    def results(self, e):
        """(names for the values of a call, are they generic)"""
        if isinstance(e, Method):
            if e.name in SERVICE and e.args and isinstance(e.args[0], Str):
                return [_clean(e.args[0].v)], False
            if e.name in METHODS:
                return METHODS[e.name], True
            m = re.match(r"(?:get|Get)_?([A-Za-z]\w*)\Z", e.name)
            return ([_first_lower(m.group(1))], False) if m else ([], True)
        fn = self.dotted(e.fn)
        if fn == "require" and len(e.args) == 1:
            a = e.args[0]
            if isinstance(a, Str):
                return [_clean(re.split(r"[./\\]", a.v)[-1])], False
            return [self.hint(a)[0]], False
        if fn == "Instance.new" and e.args and isinstance(e.args[0], Str):
            return [_first_lower(e.args[0].v)], False
        return RESULTS.get(fn, []), True

    def hint(self, e):
        """(name for a local holding the value of e, is it generic)"""
        if isinstance(e, Paren):
            e = e.e
        if isinstance(e, Func):
            return "fn", True
        if isinstance(e, Table):
            return "tbl", True
        if isinstance(e, Str) or is_concat(e):
            return "str", True
        if isinstance(e, Num) or isinstance(e, Un) and e.op == "-" and isinstance(e.e, Num):
            return "num", True
        if isinstance(e, Bool):
            return "flag", True
        if isinstance(e, Un) and e.op == "#":
            return "len", True
        if isinstance(e, (Call, Method)):
            names, generic = self.results(e)
            return names[0] if names else None, generic
        if isinstance(e, Index) and isinstance(e.key, Str):
            return _clean(e.key.v), False
        return None, True

    # ------------------------------------------------ assigning

    def pick(self, sym, visible, base, numbered=False, free=()):
        """`free`: a global name that may be reused, because it is not needed any more."""
        fixed = sym.hint or (sym.name if self.keep else None)
        if fixed and not is_ident(fixed):
            fixed = None
        if fixed or not numbered:
            base = fixed or base
            name, i = base, 1
            while name in visible or (name in self.globals and name not in free) or name in KEYWORDS:
                i += 1
                name = "%s_%d" % (base, i) if base[-1].isdigit() else "%s%d" % (base, i)
        else:
            while True:
                self.counts[base] = self.counts.get(base, 0) + 1
                name = "%s%d" % (base, self.counts[base])
                if name not in visible and name not in self.globals:
                    break
        sym.name = name
        visible.add(name)

    def is_method(self, f, target):
        """Was `function t.name(p)` written as `function t:name()`?"""
        p, key = f.params[0], target.key
        if not isinstance(key, Str) or not is_ident(key.v):
            return False
        used = {n.name if isinstance(n, Method) else n.key.v for n in walk(f.body)
                if isinstance(n, (Index, Method)) and isinstance(n.obj, Name) and n.obj.sym is p
                and (isinstance(n, Method) or isinstance(n.key, Str))}
        if not used or key.v in self.dot and key.v not in self.colon:
            return False
        if key.v in self.colon:
            return True
        owner = target.obj.sym if isinstance(target.obj, Name) else None
        return owner in self.meta and key.v not in ("new", "create", "New", "Create") \
            or bool(used & self.members.get(owner, set()))

    def func(self, f, visible, target=None):
        vis = set(visible)
        params = f.params
        if params and isinstance(target, Index) and not params[0].hint and not self.keep \
                and self.is_method(f, target):
            params[0].hint = "self"
        n = 1
        for p in params:
            if self.keep or p.hint or p in self.use:
                self.pick(p, vis, self.use.get(p, "arg"))
                continue
            while "arg%d" % n in vis or "arg%d" % n in self.globals:
                n += 1
            self.pick(p, vis, "arg%d" % n)
        self.block(f.body, vis)

    def exprs(self, node, visible, target=None):
        if isinstance(node, list):
            for x in node:
                self.exprs(x, visible)
        elif isinstance(node, Func):
            self.func(node, visible, target)
        elif isinstance(node, Table) and target is not None:
            for it in node.items:
                if it.k is not None:
                    self.exprs(it.k, visible)
                self.exprs(it.v, visible, Index(target, it.k) if it.k is not None else None)
        elif isinstance(node, Node):
            for f in node.fields:
                v = getattr(node, f)
                if isinstance(v, (Node, list)):
                    self.exprs(v, visible)

    def local(self, s, vis, unused):
        for i, e in enumerate(s.exprs):
            self.exprs(e, vis, Name(s.syms[i]) if i < len(s.syms) else None)
        names, many = [], False
        for i, e in enumerate(s.exprs):
            if i == len(s.exprs) - 1 and isinstance(e, (Call, Method)) and len(s.syms) > len(s.exprs):
                r, many = self.results(e)
                names += [(x, many) for x in r]
            else:
                names.append(self.hint(e))
        for i, sym in enumerate(s.syms):
            e = s.exprs[i] if i < len(s.exprs) else None
            known = self.dotted(e) if e is not None else None
            if known:
                self.alias[sym] = known
            if isinstance(e, Global) and not self.keep and unused(e.name) and e.name not in vis:
                self.pick(sym, vis, e.name, free=(e.name,))       # local pairs = pairs
                continue
            h, generic = names[i] if i < len(names) else (None, True)
            if sym in self.use and (h is None or generic):
                h, generic = self.use[sym], False
            elif isinstance(e, Table) and sym in self.meta:
                h = "class"
            elif isinstance(e, Global):
                h, generic = e.name, False
            self.pick(sym, vis, h or "v", h is None or generic)

    def block(self, stmts, visible, until=None):
        vis = set(visible)
        last = None                    # global name -> last statement of this block using it

        def unused_after(k):
            def check(name):
                nonlocal last
                if last is None:
                    last = {}
                    for j, t in enumerate(stmts + ([until] if until is not None else [])):
                        for n in walk(t):
                            if isinstance(n, Global):
                                last[n.name] = j
                return last.get(name, -1) <= k
            return check

        for k, s in enumerate(stmts):
            if isinstance(s, Local):
                self.local(s, vis, unused_after(k))
            elif isinstance(s, LocalFunc):
                use = self.use.get(s.sym)
                self.pick(s.sym, vis, use or "fn", not use)
                self.func(s.func, vis)
            elif isinstance(s, FuncStat):
                self.exprs(s.target, vis)
                self.func(s.func, vis, s.target)
            elif isinstance(s, Assign):
                self.exprs(s.targets, vis)
                for i, e in enumerate(s.exprs):
                    self.exprs(e, vis, s.targets[i] if i < len(s.targets) else None)
            elif isinstance(s, If):
                for c in s.clauses:
                    self.exprs(c.cond, vis)
                    self.block(c.body, vis)
                if s.orelse:
                    self.block(s.orelse, vis)
            elif isinstance(s, While):
                self.exprs(s.cond, vis)
                self.block(s.body, vis)
            elif isinstance(s, Repeat):
                self.exprs(s.cond, self.block(s.body, vis, s.cond))
            elif isinstance(s, Do):
                self.block(s.body, vis)
            elif isinstance(s, ForNum):
                self.exprs([s.init, s.limit, s.step], vis)
                inner = set(vis)
                base = next((n for n in "ijklmn" if n not in vis and n not in self.globals), "i")
                self.pick(s.sym, inner, base)
                self.block(s.body, inner)
            elif isinstance(s, ForIn):
                self.exprs(s.exprs, vis)
                inner = set(vis)
                e = s.exprs[0] if s.exprs else None
                known = self.dotted(e.fn) if isinstance(e, Call) else None
                single = "k" if known in ("pairs", "next") else "v"
                bases = ("i" if known == "ipairs" else "k", "v")
                for j, sym in enumerate(s.syms):
                    self.pick(sym, inner, bases[j] if len(s.syms) > 1 and j < 2 else single)
                self.block(s.body, inner)
            else:
                self.exprs([getattr(s, f) for f in s.fields if isinstance(getattr(s, f), (Node, list))], vis)
        return vis


def is_concat(e):
    return isinstance(e, Bin) and e.op == ".." and (isinstance(e.l, Str) or isinstance(e.r, Str) or is_concat(e.r))


# ------------------------------------------------------------ printing

def fmt_num(v):
    if v != v:
        return "(0/0)"
    if v in (math.inf, -math.inf):
        return "1e999" if v > 0 else "-1e999"
    if v == int(v) and abs(v) < 1e15:
        return "-0" if v == 0 and math.copysign(1, v) < 0 else str(int(v))
    return repr(v)


ESCAPES = {"\n": "\\n", "\r": "\\r", "\t": "\\t", "\\": "\\\\", '"': '\\"'}


NEWLINE = "\ue000"       # stands for a line break inside a string while text is being re-indented


def fmt_str(s, block=False):
    if block and s.count("\n") > 1 and "]]" not in s and "[[" not in s and not s.endswith("]") and s.isascii() \
            and all(c.isprintable() or c in "\n\t" for c in s):
        return "[[" + NEWLINE + s.replace("\n", NEWLINE) + "]]"
    quote = "'" if '"' in s and "'" not in s else '"'
    raw = True
    if not s.isascii():
        try:
            s.encode("latin-1").decode("utf-8")
        except UnicodeDecodeError:
            raw = False
    out = []
    for i, c in enumerate(s):
        o = ord(c)
        if c == '"' and quote == "'":
            out.append(c)
        elif c in ESCAPES:
            out.append(ESCAPES[c])
        elif 32 <= o < 127 or (o >= 128 and raw):
            out.append(c)
        else:
            out.append("\\%03d" % o if s[i + 1:i + 2].isdigit() else "\\%d" % o)
    return quote + "".join(out) + quote


class Printer:
    def __init__(self, indent="    "):
        self.ind = indent
        self.out = []

    def e(self, e, prec=0):
        t = type(e)
        if t is Paren:
            # truncating parens only matter at the end of a value list, see last()
            return self.e(e.e, prec)
        if t is Num:
            s = fmt_num(e.v)
            return "(%s)" % s if s[0] == "-" and prec >= UNARY_PREC else s
        if t is Str:
            return fmt_str(e.v, True)
        if t is Name:
            return e.sym.name or "_unnamed"
        if t is Global:
            return e.name
        if t is Nil:
            return "nil"
        if t is Bool:
            return "true" if e.v else "false"
        if t is Vararg:
            return "..."
        if t is Index:
            o = self.prefix(e.obj)
            if isinstance(e.key, Str) and is_ident(e.key.v):
                return "%s.%s" % (o, e.key.v)
            return "%s[%s]" % (o, self.key(e.key))
        if t is Call:
            return "%s(%s)" % (self.prefix(e.fn), self.elist(e.args))
        if t is Method:
            return "%s:%s(%s)" % (self.prefix(e.obj), e.name, self.elist(e.args))
        if t is Bin:
            l, _ = BINARY[e.op]
            right_assoc = e.op in ("..", "^")
            ls = self.e(e.l, l + 1 if right_assoc else l)
            rs = self.e(e.r, l if right_assoc else l + 1)
            if e.op == "-" and rs[0] == "-":
                rs = "(%s)" % rs
            s = "%s %s %s" % (ls, e.op, rs)
            return "(%s)" % s if l < prec else s
        if t is Un:
            x = self.e(e.e, UNARY_PREC)
            if e.op == "-" and x[0] == "-":
                x = "(%s)" % x
            s = ("not " if e.op == "not" else e.op) + x
            return "(%s)" % s if UNARY_PREC < prec else s
        if t is Func:
            return self.func("function", e)
        if t is Table:
            return self.table(e)
        if t is IfExpr:
            s = "if %s then %s " % (self.e(e.cond), self.e(e.a))
            while isinstance(e.b, IfExpr):
                e = e.b
                s += "elseif %s then %s " % (self.e(e.cond), self.e(e.a))
            s += "else " + self.e(e.b)
            return "(%s)" % s if prec else s
        raise TypeError("cannot print %s" % t.__name__)

    def key(self, e):
        return fmt_str(e.v) if isinstance(e, Str) else self.e(e)

    def last(self, e):
        return "(%s)" % self.e(e.e) if isinstance(e, Paren) and isinstance(e.e, MULTI) else self.e(e)

    def elist(self, es):
        return ", ".join([self.e(x) for x in es[:-1]] + [self.last(x) for x in es[-1:]])

    def prefix(self, e):
        while isinstance(e, Paren):
            e = e.e
        s = self.e(e)
        return s if isinstance(e, (Name, Global, Index, Call, Method)) else "(%s)" % s

    def func(self, head, f):
        params = ", ".join([p.name for p in f.params] + (["..."] if f.vararg else []))
        if not f.body:
            return "%s(%s) end" % (head, params)
        sub = Printer(self.ind)
        sub.block(f.body, 1)
        return "%s(%s)\n%s\nend" % (head, params, "\n".join(sub.out))

    def table(self, t):
        if not t.items:
            return "{}"
        parts = []
        for i, it in enumerate(t.items):
            if it.k is None:
                parts.append(self.last(it.v) if i == len(t.items) - 1 else self.e(it.v))
            elif isinstance(it.k, Str) and is_ident(it.k.v):
                parts.append("%s = %s" % (it.k.v, self.e(it.v)))
            else:
                parts.append("[%s] = %s" % (self.key(it.k), self.e(it.v)))
        if sum(map(len, parts)) + 2 * len(parts) <= 90 and not any("\n" in p or NEWLINE in p for p in parts):
            return "{%s}" % ", ".join(parts)
        body = ",\n".join("\n".join(self.ind + x if x else x for x in p.split("\n")) for p in parts)
        return "{\n%s\n}" % body

    def simple(self, s):
        t = type(s)
        if t is Local:
            names = ", ".join(x.name for x in s.syms)
            return "local %s = %s" % (names, self.values(s.exprs, len(s.syms))) if s.exprs else "local " + names
        if t is Assign:
            return "%s = %s" % (", ".join(self.e(x) for x in s.targets), self.values(s.exprs, len(s.targets)))
        if t is Compound:
            return "%s %s= %s" % (self.e(s.target), s.op, self.e(s.e))
        if t is CallStat:
            return self.e(s.call)
        if t is LocalFunc:
            return self.func("local function " + s.sym.name, s.func)
        if t is FuncStat:
            f, t = s.func, s.target
            if isinstance(t, Index) and f.params and f.params[0].name == "self":
                return self.func("function %s:%s" % (self.e(t.obj), t.key.v), Func(f.params[1:], f.vararg, f.body))
            return self.func("function " + self.e(t), f)
        if t is Return:
            return ("return " + self.elist(s.exprs)) if s.exprs else "return"
        if t is Break:
            return "break"
        if t is Continue:
            return "continue"
        raise TypeError("cannot print %s" % t.__name__)

    def values(self, es, n):
        return self.elist(es) if len(es) < n else ", ".join(self.e(x) for x in es)

    def emit(self, text, d):
        # line breaks inside strings are still NEWLINE here, so re-indenting is safe
        self.out.extend(self.ind * d + x if x else x for x in text.split("\n"))

    def block(self, stmts, d):
        prev = None
        for i, s in enumerate(stmts):
            big = isinstance(s, (LocalFunc, FuncStat)) or (
                isinstance(s, (Local, Assign)) and any(isinstance(e, Func) and e.body for e in s.exprs))
            if prev is not None and (big or prev):
                self.out.append("")
            before = len(self.out)
            self.statement(s, d, i == len(stmts) - 1)
            # a line starting with "(" would otherwise be read as a call on the previous line
            if prev is not None and self.out[before].lstrip().startswith("("):
                self.out[before] = self.out[before].replace("(", ";(", 1)
            prev = big

    def statement(self, s, d, is_last):
        t = type(s)
        if t is If:
            for i, c in enumerate(s.clauses):
                self.emit("%s %s then" % ("elseif" if i else "if", self.e(c.cond)), d)
                self.block(c.body, d + 1)
            if s.orelse:
                self.emit("else", d)
                self.block(s.orelse, d + 1)
            self.emit("end", d)
        elif t is While:
            self.emit("while %s do" % self.e(s.cond), d)
            self.block(s.body, d + 1)
            self.emit("end", d)
        elif t is Repeat:
            self.emit("repeat", d)
            self.block(s.body, d + 1)
            self.emit("until %s" % self.e(s.cond), d)
        elif t is Do:
            self.emit("do", d)
            self.block(s.body, d + 1)
            self.emit("end", d)
        elif t is ForNum:
            head = "for %s = %s, %s" % (s.sym.name, self.e(s.init), self.e(s.limit))
            if not (isinstance(s.step, Num) and s.step.v == 1):
                head += ", " + self.e(s.step)
            self.emit(head + " do", d)
            self.block(s.body, d + 1)
            self.emit("end", d)
        elif t is ForIn:
            self.emit("for %s in %s do" % (", ".join(x.name for x in s.syms), self.elist(s.exprs)), d)
            self.block(s.body, d + 1)
            self.emit("end", d)
        else:
            text = self.simple(s)
            if t in (Return, Break, Continue) and not is_last:
                text = "do %s end" % text
            self.emit(text, d)


def to_source(chunk, keep_names=False):
    Namer(chunk, keep_names)
    p = Printer()
    p.block(chunk.body, 0)
    return "\n".join(p.out).replace(NEWLINE, "\n") + "\n"
