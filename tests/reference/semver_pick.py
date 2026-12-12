import re
def _p(v):
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?", v); return (int(m[1]), int(m[2]), int(m[3])), m[4]
def _key(v):
    core, pre = _p(v)
    if pre is None: return core, (1,)
    ids = tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre.split("."))
    return core, (0, ids)
def _cmp(a, b):
    ka, kb = _key(a), _key(b); return (ka > kb) - (ka < kb)
def best_match(versions, spec):
    cons = spec.split()
    def ok(v):
        core, pre = _p(v)
        if pre and not any(_p(re.sub(r"^[<>=^~]+", "", c))[0] == core and _p(re.sub(r"^[<>=^~]+", "", c))[1] for c in cons): return False
        for c in cons:
            op, x = re.match(r"([<>=^~]*)(.*)", c).groups(); xc, _ = _p(x); r = _cmp(v, x)
            if op == ">=" and r < 0: return False
            if op == ">" and r <= 0: return False
            if op == "<=" and r > 0: return False
            if op == "<" and r >= 0: return False
            if op in ("=", "") and r != 0: return False
            if op == "^":
                hi = (xc[0] + 1, 0, 0) if xc[0] else (0, xc[1] + 1, 0)
                if r < 0 or _cmp(v, "%d.%d.%d-0" % hi) >= 0: return False
            if op == "~":
                if r < 0 or _cmp(v, "%d.%d.0-0" % (xc[0], xc[1] + 1)) >= 0: return False
        return True
    m = [v for v in versions if ok(v)]
    if not m: return None
    import functools
    return max(m, key=functools.cmp_to_key(_cmp))
