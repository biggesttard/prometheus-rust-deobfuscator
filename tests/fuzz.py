"""Random but deterministic, terminating Lua 5.1 programs. Every call leaves a trace, so
changes in evaluation order show up in the output."""
import random

PRELUDE = """local function T(n, ...) io.write(n, " ") return ... end
local function S(v)
  if type(v) == "table" then
    local o = {}
    for i = 1, 4 do o[i] = type(v[i]) == "table" and "t" or type(v[i]) == "function" and "f" or tostring(v[i]) end
    return "{" .. table.concat(o, ",") .. "}"
  end
  return type(v) == "function" and "fn" or tostring(v)
end
local function N(v) return type(v) == "number" and v == v and v < 1e6 and v > -1e6 and v or 3 end
local function B(v) return type(v) == "table" and v or { 7, 8 } end
"""


class Gen:
    def __init__(self, seed, luau=False):
        self.luau = luau
        self.r = random.Random(seed)
        self.n = 0
        self.out = []
        self.depth = 0
        self.vararg = [True]
        self.loops = 0
        self.budget = 60

    def id(self):
        self.n += 1
        return self.n

    def line(self, s):
        self.out.append("  " * self.depth + s)

    def num(self, sc, d):
        r = self.r
        k = r.randrange(9 if d > 0 else 3)
        if k == 0:
            return str(r.randrange(-3, 20))
        if k == 1:
            return "T(%d, %d)" % (self.id(), r.randrange(10))
        if k == 2:
            return "N(%s)" % self.var(sc)
        if k < 7:
            return "(%s %s %s)" % (self.num(sc, d - 1), r.choice("+-*+-"), self.num(sc, d - 1))
        if k == 7:
            return "-(%s)" % self.num(sc, d - 1)
        return "#%s" % self.tab(sc, d - 1)

    def var(self, sc):
        return self.r.choice(sc) if sc else "nil"

    def tab(self, sc, d):
        r = self.r
        if d <= 0 or r.random() < .4:
            return "B(%s)" % self.var(sc)
        items = []
        for _ in range(r.randrange(5)):
            k = r.randrange(5)
            v = self.expr(sc, d - 1)
            items.append("%s = %s" % (r.choice("xyz"), v) if k == 0 else "[%s] = %s" % (self.num(sc, 0), v) if k == 1 else v)
        if r.random() < .2:
            items.append(self.multi(sc, d - 1))
        t = "{ %s }" % ", ".join(items)
        return t if r.random() < .5 or not items else "B(%s)" % t

    def multi(self, sc, d):
        if self.vararg[-1] and self.r.random() < .4:
            return "..."
        return "T(%d%s)" % (self.id(), "".join(", " + self.expr(sc, d - 1) for _ in range(self.r.randrange(4))))

    def expr(self, sc, d):
        r = self.r
        if self.luau and d > 0 and r.random() < .1:
            return "(if %s then %s%s else %s)" % (self.expr(sc, d - 1), self.expr(sc, d - 1), " elseif %s then %s" % (
                self.expr(sc, 0), self.expr(sc, 0)) if r.random() < .3 else "", self.expr(sc, d - 1))
        k = r.randrange(14 if d > 0 else 5)
        if k == 0:
            return r.choice(["nil", "true", "false", '"s%d"' % r.randrange(5), str(r.randrange(30))])
        if k <= 2:
            return self.var(sc)
        if k == 3:
            return "T(%d, %s)" % (self.id(), self.expr(sc, d - 1) if d > 0 else r.choice(["nil", "false", "1"]))
        if k == 4:
            return self.num(sc, d)
        if k in (5, 6):
            return "(%s %s %s)" % (self.expr(sc, d - 1), r.choice(["and", "or"]), self.expr(sc, d - 1))
        if k == 7:
            return "not %s" % self.expr(sc, d - 1)
        if k == 8:
            return "(%s %s %s)" % (self.num(sc, d - 1), r.choice(["<", "<=", ">", ">=", "==", "~="]), self.num(sc, d - 1))
        if k == 9:
            return "(S(%s) .. %s)" % (self.expr(sc, d - 1), r.choice(['"!"', "T(%d, \"q\")" % self.id(), self.num(sc, 0)]))
        if k == 10:
            return self.tab(sc, d)
        if k == 11:
            return "B(%s)[%s]" % (self.expr(sc, d - 1), self.num(sc, 0))
        if k == 12:
            return "(%s)" % self.multi(sc, d)
        return self.func(sc)

    def func(self, sc):
        r = self.r
        if self.budget < 5:
            return "S"
        ps = ["p%d" % self.id() for _ in range(r.randrange(4))]
        va = r.random() < .3
        saved, self.out = self.out, []
        loops, self.loops = self.loops, 0
        self.vararg.append(va)
        self.depth += 1
        self.block(sc + ps, r.randrange(1, 4))
        self.depth -= 1
        self.vararg.pop()
        self.loops = loops
        body, self.out = self.out, saved
        return "function(%s)\n%s\n%send" % (", ".join(ps + ["..."] * va), "\n".join(body), "  " * self.depth)

    def target(self, sc, d):
        r = self.r
        k = r.randrange(6)
        if k <= 3 and sc:
            return self.var(sc)
        if k == 4:
            return "G%d" % r.randrange(3)
        return "B(%s)[%s]" % (self.var(sc), self.num(sc, d))

    def elist(self, sc, n, d):
        es = [self.expr(sc, d) for _ in range(n)]
        if self.r.random() < .3:
            es[-1] = self.multi(sc, d)
        return ", ".join(es)

    def block(self, sc, n):
        sc = list(sc)
        for _ in range(n):
            if self.budget <= 0:
                break
            self.budget -= 1
            if self.statement(sc):
                return

    def nested(self, sc, n=None):
        self.depth += 1
        self.block(sc, n or self.r.randrange(1, 4))
        self.depth -= 1

    def statement(self, sc):
        r = self.r
        k = r.randrange(20)
        d = r.randrange(1, 4)
        if self.luau and r.random() < .15:
            if self.loops and r.random() < .5:
                self.line("if %s then" % self.expr(sc, 1))
                self.nested(sc, 1)
                if self.out[-1].strip().split()[0] not in ("return", "break", "continue"):
                    self.line("  continue")
                self.line("end")
            elif r.random() < .5:
                t = self.target(sc, 1)
                self.line("%s = N(%s)" % ((t, t) if "[" not in t else ("G0", "G0")))
                self.line("%s %s= %s" % (t if "[" not in t else "B({ 1, 2 })[T(%d, 1)]" % self.id(), r.choice("+-*"), self.num(sc, 1)))
            else:
                v = "v%d" % self.id()
                self.line("local %s = { 1, 5 }" % v)
                self.line("%s[T(%d, %d)] %s= %s" % (v, self.id(), r.randrange(1, 3), r.choice("+-*"), self.num(sc, 2)))
                sc.append(v)
        elif k <= 4:
            m = r.choice([1, 1, 1, 2, 3])
            names = ["v%d" % self.id() for _ in range(m)]
            self.line("local %s%s" % (", ".join(names), " = " + self.elist(sc, r.randrange(1, m + 1), d) if r.random() < .9 else ""))
            sc += names
        elif k <= 7:
            m = r.choice([1, 1, 1, 2, 3])
            self.line("%s = %s" % (", ".join(self.target(sc, 1) for _ in range(m)), self.elist(sc, r.randrange(1, m + 1), d)))
        elif k == 8:
            self.line("print(%s)" % ", ".join("S(%s)" % self.expr(sc, d) for _ in range(r.randrange(1, 4))))
        elif k == 9:
            self.line("T(%d, %s)" % (self.id(), self.elist(sc, r.randrange(1, 5), d)))
        elif k <= 12:
            self.line("if %s then" % self.expr(sc, d))
            self.nested(sc)
            for _ in range(r.choice([0, 0, 1, 2])):
                self.line("elseif %s then" % self.expr(sc, d))
                self.nested(sc)
            if r.random() < .5:
                self.line("else")
                self.nested(sc)
            self.line("end")
        elif k == 13 and self.loops < 2:
            v = "i%d" % self.id()
            self.line("for %s = %s, %s%s do" % (v, r.choice(["1", "T(%d, 1)" % self.id()]), r.randrange(1, 4),
                                                r.choice(["", "", ", 1", ", 2"])))
            self.loop(sc + [v])
        elif k == 14 and self.loops < 2:
            vs = ["k%d" % self.id() for _ in range(r.randrange(1, 4))]
            self.line("for %s in %s do" % (", ".join(vs), r.choice(["ipairs(%s)" % self.tab(sc, 2), "next, { %s }" % self.num(sc, 1)])))
            self.loop(sc + vs)
        elif k == 15 and self.loops < 2:
            c = "c%d" % self.id()
            self.line("local %s = 0" % c)
            if r.random() < .5:
                self.line("while %s < %d and (%s or true) do" % (c, r.randrange(1, 4), self.expr(sc, 1)))
                self.depth += 1
                self.line("%s = %s + 1" % (c, c))
                self.depth -= 1
                self.loop(sc)
            else:
                self.line("repeat")
                self.depth += 1
                self.line("%s = %s + 1" % (c, c))
                if r.random() < .5:
                    w = "w%d" % self.id()
                    self.line("local %s = %s" % (w, self.expr(sc, 2)))
                    tail = "(S(%s) == \"1\" or %s > 2)" % (w, c)
                else:
                    tail = "%s >= %d" % (c, r.randrange(1, 4))
                self.depth -= 1
                self.loop(sc, "until " + tail, leave=False)
        elif k == 16:
            f = "f%d" % self.id()
            code = self.func(sc)
            if code[:8] == "function":
                self.line("local function %s%s" % (f, code[8:]))
            else:
                self.line("local %s = %s" % (f, code))
            sc.append(f)
            self.vararg.append(False)
            self.line("print(pcall(function() return S(%s(%s)) end))" % (f, self.elist(sc, r.randrange(1, 4), 1)))
            self.vararg.pop()
        elif k == 17:
            self.line("do")
            self.nested(sc)
            self.line("end")
        elif k == 18 and (self.loops or self.depth) and r.random() < .4:
            if self.loops and r.random() < .6:
                self.line("break")
            elif len(self.vararg) == 1 and r.random() < .8:
                return False
            else:
                self.line("return " + self.elist(sc, r.randrange(1, 5), d) if r.random() < .8 else "return")
            return True
        else:
            self.line("G%d = %s" % (r.randrange(3), self.expr(sc, d)))
        return False

    def loop(self, sc, end="end", leave=True):
        self.loops += 1
        n = len(self.out)
        self.nested(sc)
        if not leave and self.out[n:] and self.out[-1].strip().split()[0] in ("break", "return"):
            self.out[-1] = "  " * (self.depth + 1) + "do %s end" % self.out[-1].strip()
        self.loops -= 1
        self.line(end)


def program(seed, luau=False):
    g = Gen(seed, luau)
    while g.budget > 0:
        g.budget -= 1
        g.block([], 12)
    body = "\n".join("do\n%s\nend" % "\n".join(g.out[i:i + 10 ** 9]) for i in (0,))
    return PRELUDE + "G0, G1, G2 = 1, 'g', { 4 }\nlocal R = { pcall(function(...)\n%s\nend, 5, 6) }\nfor i = 1, 5 do print(S(R[i])) end\nprint(S(G0), S(G1), S(G2))\n" % body
