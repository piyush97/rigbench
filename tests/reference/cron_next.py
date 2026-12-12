import datetime
def _field(spec, lo, hi):
    vals = set()
    for part in spec.split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/"); step = int(s)
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            a, b = map(int, part.split("-"))
        else:
            a = b = int(part)
            if step != 1: b = hi
        vals.update(range(a, b + 1, step))
    return vals
def next_run(expr, after):
    mi, ho, dom, mo, dow = expr.split()
    M, H, D, MO, W = _field(mi,0,59), _field(ho,0,23), _field(dom,1,31), _field(mo,1,12), _field(dow,0,6)
    t = after.replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)
    for _ in range(60*24*366*5):
        wd = (t.weekday() + 1) % 7
        if dom != "*" and dow != "*": dm = t.day in D or wd in W
        else: dm = t.day in D and wd in W
        if t.month in MO and dm and t.hour in H and t.minute in M:
            return t
        t += datetime.timedelta(minutes=1)
