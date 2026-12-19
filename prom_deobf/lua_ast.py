"""Lua 5.1 / Luau syntax tree, lexer and scope-resolving parser.

Source text is handled as latin-1 so every byte of a string literal survives.
"""
import re


class LuaSyntaxError(Exception):
    pass


class Sym:
    """One local variable. Identity, not name, decides what a Name refers to."""
    __slots__ = ("name", "hint")

    def __init__(self, name=None, hint=None):
        self.name = name
        self.hint = hint

    def __repr__(self):
        return "Sym(%s)" % (self.name or self.hint)


class Node:
    __slots__ = ()
    fields = ()

    def __repr__(self):
        return "%s(%s)" % (type(self).__name__, ", ".join(repr(getattr(self, f)) for f in self.fields))


def _node(name, fields):
    names = tuple(fields.split())

    def __init__(self, *args):
        for i, f in enumerate(names):
            setattr(self, f, args[i] if i < len(args) else None)

    return type(name, (Node,), {"__slots__": names, "fields": names, "__init__": __init__})


# expressions
Nil = _node("Nil", "")
Bool = _node("Bool", "v")
Num = _node("Num", "v")
Str = _node("Str", "v")
Vararg = _node("Vararg", "")
Name = _node("Name", "sym")
Global = _node("Global", "name")
Index = _node("Index", "obj key")
Call = _node("Call", "fn args")
Method = _node("Method", "obj name args")
Func = _node("Func", "params vararg body")
Bin = _node("Bin", "op l r")
Un = _node("Un", "op e")
Paren = _node("Paren", "e")          # kept only where it truncates a value list
Item = _node("Item", "k v")          # table entry, k is None when positional
Table = _node("Table", "items")
IfExpr = _node("IfExpr", "cond a b")
# statements
Local = _node("Local", "syms exprs")
LocalFunc = _node("LocalFunc", "sym func")
Assign = _node("Assign", "targets exprs")
Compound = _node("Compound", "op target e")
CallStat = _node("CallStat", "call")
Do = _node("Do", "body")
While = _node("While", "cond body")
Repeat = _node("Repeat", "body cond")
Clause = _node("Clause", "cond body")
If = _node("If", "clauses orelse")
ForNum = _node("ForNum", "sym init limit step body")
ForIn = _node("ForIn", "syms exprs body")
FuncStat = _node("FuncStat", "target func")
Return = _node("Return", "exprs")
Break = _node("Break", "")
Continue = _node("Continue", "")
Chunk = _node("Chunk", "body")

LITERALS = (Nil, Bool, Num, Str)
MULTI = (Call, Method, Vararg)


KIDS = {}                              # node class -> fields that hold nodes, last one first
PLAIN = {"Num": ("v",), "Str": ("v",), "Bool": ("v",), "Name": ("sym",), "Global": ("name",),
         "Bin": ("op",), "Un": ("op",), "Method": ("name",), "Func": ("params", "vararg"), "Local": ("syms",)}


def walk(node):
    """Yield every node below (and including) a node or list of nodes."""
    stack = [node]
    while stack:
        n = stack.pop()
        t = type(n)
        if t is list:
            stack.extend(n[::-1])
            continue
        kids = KIDS.get(t)
        if kids is None:
            if not isinstance(n, Node):
                continue               # a symbol, a string, nil
            kids = KIDS[t] = tuple(f for f in reversed(n.fields) if f not in PLAIN.get(t.__name__, ()))
        yield n
        for f in kids:
            v = getattr(n, f)
            if v is not None:
                stack.append(v)


def rewrite(node, fn):
    """Bottom-up rewrite in place. fn returns a node, a list to splice, or None to delete."""
    if isinstance(node, list):
        out = []
        for x in node:
            if isinstance(x, Node):
                x = rewrite(x, fn)
                if x is None:
                    continue
                if isinstance(x, list):
                    out.extend(x)
                    continue
            out.append(x)
        node[:] = out
        return node
    for f in node.fields:
        v = getattr(node, f)
        if type(v) is list:
            rewrite(v, fn)
        elif isinstance(v, Node):
            setattr(node, f, rewrite(v, fn))
    return fn(node)


# ---------------------------------------------------------------- lexer

KEYWORDS = frozenset("and break do else elseif end false for function if in local nil not or "
                     "repeat return then true until while".split())
TOKEN = re.compile(r"""
    (?P<ws>[ \t\r\n\f\v]+)
  | (?P<com>--(?:\[(?P<ceq>=*)\[[\s\S]*?\](?P=ceq)\]|[^\n]*))
  | (?P<num>0[xX][0-9a-fA-F_]+|0[bB][01_]+|(?:[0-9][0-9_]*\.?[0-9_]*|\.[0-9][0-9_]*)(?:[eE][+-]?[0-9_]+)?)
  | (?P<id>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<long>\[(?P<leq>=*)\[[\s\S]*?\](?P=leq)\])
  | (?P<str>"(?:[^"\\\n]|\\[\s\S])*"|'(?:[^'\\\n]|\\[\s\S])*')
  | (?P<op>\.\.\.|\.\.=|//=|\.\.|==|~=|<=|>=|\+=|-=|\*=|/=|%=|\^=|//|::|->|[-+*/%^\#<>=(){}\[\];:,.?|&@])
""", re.X)
ESC = re.compile(r"\\(z\s*|x[0-9a-fA-F]{2}|u\{[0-9a-fA-F]+\}|[0-9]{1,3}|\r\n|[\s\S])")
SIMPLE = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}


def _escape(m):
    s = m.group(1)
    c = s[0]
    if c == "z":
        return ""
    if c == "x" and len(s) == 3:
        return chr(int(s[1:], 16))
    if c == "u" and len(s) > 1:
        return chr(int(s[2:-1], 16)).encode("utf-8", "surrogatepass").decode("latin-1")
    if c.isdigit():
        return chr(int(s) & 255)
    if s == "\r\n":
        return "\n"
    return SIMPLE.get(c, c)


def parse_number(t):
    t = t.replace("_", "")
    p = t[:2].lower()
    if p == "0x":
        return float(int(t[2:], 16))
    if p == "0b":
        return float(int(t[2:], 2))
    return float(t)


def tokenize(src):
    toks = []
    pos, n = 0, len(src)
    if src.startswith("#"):
        pos = src.find("\n") if "\n" in src else n
    match = TOKEN.match
    while pos < n:
        m = match(src, pos)
        if not m:
            raise LuaSyntaxError("line %d: unexpected %r" % (src.count("\n", 0, pos) + 1, src[pos:pos + 12]))
        kind = m.lastgroup
        text = m.group(kind)
        start = pos
        pos = m.end()
        if kind in ("ws", "com"):
            continue
        if kind == "num":
            toks.append(("num", parse_number(text), start))
        elif kind == "id":
            toks.append((text if text in KEYWORDS else "id", text, start))
        elif kind == "str":
            toks.append(("str", ESC.sub(_escape, text[1:-1]) if "\\" in text else text[1:-1], start))
        elif kind == "long":
            k = len(m.group("leq")) + 2
            body = re.sub("\r\n?|\n\r?", "\n", text[k:-k])     # what Lua itself does
            toks.append(("str", body[1:] if body.startswith("\n") else body, start))
        else:
            toks.append((text, text, start))
    toks.append(("eof", "<eof>", n))
    return toks


# --------------------------------------------------------------- parser

# operator -> (left binding power, limit used while parsing the right operand)
BINARY = {"or": (1, 1), "and": (2, 2), "<": (3, 3), ">": (3, 3), "<=": (3, 3), ">=": (3, 3), "~=": (3, 3),
          "==": (3, 3), "..": (5, 4), "+": (6, 6), "-": (6, 6), "*": (7, 7), "/": (7, 7), "//": (7, 7),
          "%": (7, 7), "^": (10, 9)}
UNARY_PREC = 8
COMPOUND = {"+=", "-=", "*=", "/=", "//=", "%=", "^=", "..="}


class Parser:
    def __init__(self, src):
        self.src = src
        self.toks = tokenize(src)
        self.i = 0
        self.t = self.toks[0][0]
        self.scope = {}

    def fail(self, msg):
        _, v, p = self.toks[self.i]
        raise LuaSyntaxError("line %d: %s near %r" % (self.src.count("\n", 0, p) + 1, msg, v))

    def next(self):
        tok = self.toks[self.i]
        if self.i < len(self.toks) - 1:
            self.i += 1
        self.t = self.toks[self.i][0]
        return tok

    def accept(self, k):
        if self.t == k:
            self.next()
            return True
        return False

    def expect(self, k):
        if self.t != k:
            self.fail("%r expected" % k)
        return self.next()[1]

    def chunk(self):
        body = self.block(("eof",))
        return Chunk(body)

    def block(self, stop, binds=(), keep_scope=False):
        saved = self.scope
        self.scope = dict(saved)
        for s in binds:
            self.scope[s.name] = s
        out = []
        while self.t not in stop:
            if self.t == "eof":
                self.fail("unexpected end of file")
            if self.accept(";"):
                continue
            out.append(self.statement())
        if not keep_scope:
            self.scope = saved
        return out

    def declare(self, name):
        s = Sym(name)
        self.scope[name] = s
        return s

    def statement(self):
        t = self.t
        fn = getattr(self, "s_" + t, None) if t in KEYWORDS else None
        if fn:
            return fn()
        if t == "id" and self.toks[self.i][1] == "continue":
            follow = self.toks[self.i + 1][0]
            if follow not in ("=", "(", ".", "[", ":", ",", "str", "{") and follow not in COMPOUND:
                self.next()
                return Continue()
        e = self.suffixed()
        if self.t in ("=", ","):
            targets = [e]
            while self.accept(","):
                targets.append(self.suffixed())
            self.expect("=")
            return Assign(targets, self.exprlist())
        if self.t in COMPOUND:
            op = self.next()[0][:-1]
            return Compound(op, e, self.expr())
        if not isinstance(e, (Call, Method)):
            self.fail("syntax error")
        return CallStat(e)

    def s_local(self):
        self.next()
        if self.accept("function"):
            s = self.declare(self.expect("id"))
            return LocalFunc(s, self.funcbody())
        names = [self.expect("id")]
        while self.accept(","):
            names.append(self.expect("id"))
        exprs = self.exprlist() if self.accept("=") else []
        return Local([self.declare(n) for n in names], exprs)

    def s_if(self):
        clauses, orelse = [], None
        self.next()
        while True:
            c = self.expr()
            self.expect("then")
            clauses.append(Clause(c, self.block(("elseif", "else", "end"))))
            if self.accept("elseif"):
                continue
            if self.accept("else"):
                orelse = self.block(("end",))
            self.expect("end")
            return If(clauses, orelse)

    def s_while(self):
        self.next()
        c = self.expr()
        self.expect("do")
        b = self.block(("end",))
        self.next()
        return While(c, b)

    def s_do(self):
        self.next()
        b = self.block(("end",))
        self.next()
        return Do(b)

    def s_repeat(self):
        self.next()
        saved = self.scope
        b = self.block(("until",), keep_scope=True)
        self.next()
        c = self.expr()
        self.scope = saved
        return Repeat(b, c)

    def s_for(self):
        self.next()
        names = [self.expect("id")]
        if self.accept("="):
            init = self.expr()
            self.expect(",")
            limit = self.expr()
            step = self.expr() if self.accept(",") else Num(1.0)
            self.expect("do")
            s = Sym(names[0])
            b = self.block(("end",), (s,))
            self.next()
            return ForNum(s, init, limit, step, b)
        while self.accept(","):
            names.append(self.expect("id"))
        self.expect("in")
        exprs = self.exprlist()
        self.expect("do")
        syms = [Sym(n) for n in names]
        b = self.block(("end",), syms)
        self.next()
        return ForIn(syms, exprs, b)

    def s_function(self):
        self.next()
        target = self.ref(self.expect("id"))
        method = False
        while self.t in (".", ":"):
            method = self.next()[0] == ":"
            target = Index(target, Str(self.expect("id")))
            if method:
                break
        return FuncStat(target, self.funcbody(method))

    def s_return(self):
        self.next()
        exprs = []
        if self.t not in ("end", "else", "elseif", "until", "eof", ";"):
            exprs = self.exprlist()
        self.accept(";")
        return Return(exprs)

    def s_break(self):
        self.next()
        return Break()

    def funcbody(self, method=False):
        self.expect("(")
        params, va = [Sym("self")] if method else [], False
        while self.t != ")":
            if self.accept("..."):
                va = True
                break
            params.append(Sym(self.expect("id")))
            if not self.accept(","):
                break
        self.expect(")")
        b = self.block(("end",), params)
        self.next()
        return Func(params, va, b)

    def exprlist(self):
        out = [self.expr()]
        while self.accept(","):
            out.append(self.expr())
        return out

    def ref(self, name):
        s = self.scope.get(name)
        return Name(s) if s else Global(name)

    def suffixed(self):
        if self.accept("("):
            e = self.expr()
            self.expect(")")
            if isinstance(e, MULTI):
                e = Paren(e)
        elif self.t == "id":
            e = self.ref(self.next()[1])
        else:
            self.fail("unexpected symbol")
        while True:
            t = self.t
            if t == ".":
                self.next()
                e = Index(e, Str(self.expect("id")))
            elif t == "[":
                self.next()
                k = self.expr()
                self.expect("]")
                e = Index(e, k)
            elif t == ":":
                self.next()
                n = self.expect("id")
                e = Method(e, n, self.callargs())
            elif t in ("(", "str", "{"):
                e = Call(e, self.callargs())
            else:
                return e

    def callargs(self):
        if self.t == "str":
            return [Str(self.next()[1])]
        if self.t == "{":
            return [self.table()]
        self.expect("(")
        args = [] if self.t == ")" else self.exprlist()
        self.expect(")")
        return args

    def table(self):
        self.expect("{")
        items = []
        while self.t != "}":
            if self.accept("["):
                k = self.expr()
                self.expect("]")
                self.expect("=")
                items.append(Item(k, self.expr()))
            elif self.t == "id" and self.toks[self.i + 1][0] == "=":
                k = Str(self.next()[1])
                self.next()
                items.append(Item(k, self.expr()))
            else:
                items.append(Item(None, self.expr()))
            if not (self.accept(",") or self.accept(";")):
                break
        self.expect("}")
        return Table(items)

    def ifexpr(self):
        c = self.expr()
        self.expect("then")
        a = self.expr()
        if self.accept("elseif"):
            return IfExpr(c, a, self.ifexpr())
        self.expect("else")
        return IfExpr(c, a, self.expr())

    def simple(self):
        t = self.t
        if t == "num":
            return Num(self.next()[1])
        if t == "str":
            return Str(self.next()[1])
        if t == "nil":
            self.next()
            return Nil()
        if t in ("true", "false"):
            self.next()
            return Bool(t == "true")
        if t == "...":
            self.next()
            return Vararg()
        if t == "{":
            return self.table()
        if t == "function":
            self.next()
            return self.funcbody()
        if t == "if":
            self.next()
            return self.ifexpr()
        return self.suffixed()

    def expr(self, limit=0):
        if self.t in ("not", "-", "#"):
            op = self.next()[0]
            e = self.expr(UNARY_PREC)
            left = Num(-e.v) if op == "-" and isinstance(e, Num) else Un(op, e)
        else:
            left = self.simple()
        while True:
            op = self.t
            p = BINARY.get(op)
            if not p or p[0] <= limit:
                return left
            self.next()
            left = Bin(op, left, self.expr(p[1]))


def parse(src):
    return Parser(src).chunk()
