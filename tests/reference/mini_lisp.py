import re
class LispError(Exception): pass
class Sym(str): pass
def parse(src):
    toks = re.findall(r"'|\(|\)|[^\s()']+", re.sub(r";[^\n]*", "", src))
    pos = 0
    def read():
        nonlocal pos
        t = toks[pos]; pos += 1
        if t == "'": return [Sym("quote"), read()]
        if t == "(":
            out = []
            while toks[pos] != ")": out.append(read())
            pos += 1; return out
        if t == "#t": return True
        if t == "#f": return False
        if re.fullmatch(r"-?\d+", t): return int(t)
        return Sym(t)
    exprs = []
    while pos < len(toks): exprs.append(read())
    return exprs
class Env(dict):
    def __init__(s, params=(), args=(), outer=None):
        super().__init__(zip(params, args)); s.outer = outer
    def find(s, k):
        e = s
        while e is not None:
            if k in e: return e
            e = e.outer
        raise LispError("unbound " + k)
class Proc:
    def __init__(s, params, body, env): s.params, s.body, s.env = params, body, env
def chk(f, n, lo, hi=None):
    if n < lo or (hi is not None and n > hi): raise LispError(f"arity {f}")
G = Env()
def mk(name, fn, lo, hi=None):
    def f(*a): chk(name, len(a), lo, hi); return fn(*a)
    G[name] = f
mk("+", lambda *a: sum(a), 0); mk("*", lambda *a: __import__("math").prod(a), 0)
mk("-", lambda a, *r: -a if not r else a - sum(r), 1)
mk("<", lambda a, b: a < b, 2, 2); mk(">", lambda a, b: a > b, 2, 2); mk("=", lambda a, b: a == b, 2, 2)
mk("quotient", lambda a, b: int(a / b), 2, 2); mk("remainder", lambda a, b: a - b * int(a / b), 2, 2)
mk("list", lambda *a: list(a), 0); mk("car", lambda x: x[0], 1, 1); mk("cdr", lambda x: x[1:], 1, 1)
mk("cons", lambda a, b: [a] + b, 2, 2); mk("null?", lambda x: x == [], 1, 1)
def ev(x, env):
    while True:
        if isinstance(x, Sym): return env.find(x)[x]
        if not isinstance(x, list): return x
        if not x: return []
        op = x[0]
        if op == "quote": return x[1]
        if op == "if":
            x = x[2] if ev(x[1], env) is not False else x[3]; continue
        if op == "define":
            if isinstance(x[1], list): env[x[1][0]] = Proc(x[1][1:], x[2:], env)
            else: env[x[1]] = ev(x[2], env)
            return None
        if op == "set!": env.find(x[1])[x[1]] = ev(x[2], env); return None
        if op == "lambda": return Proc(x[1], x[2:], env)
        if op == "begin":
            for e in x[1:-1]: ev(e, env)
            x = x[-1]; continue
        if op == "let":
            env = Env([b[0] for b in x[1]], [ev(b[1], env) for b in x[1]], env)
            for e in x[2:-1]: ev(e, env)
            x = x[-1]; continue
        f = ev(op, env); args = [ev(a, env) for a in x[1:]]
        if isinstance(f, Proc):
            if len(args) != len(f.params): raise LispError("arity")
            env = Env(f.params, args, f.env)
            for e in f.body[:-1]: ev(e, env)
            x = f.body[-1]; continue
        if callable(f): return f(*args)
        raise LispError("not a function")
def run(src):
    env = Env(outer=G); v = None
    for e in parse(src): v = ev(e, env)
    return v
