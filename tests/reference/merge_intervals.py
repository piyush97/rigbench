import datetime as dt
def merge_windows(windows):
    p = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(dt.timezone.utc)
    xs = sorted((p(a), p(b)) for a, b in windows if p(b) > p(a))
    out = []
    for a, b in xs:
        if out and a <= out[-1][1]: out[-1][1] = max(out[-1][1], b)
        else: out.append([a, b])
    f = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
    return [(f(a), f(b)) for a, b in out]
