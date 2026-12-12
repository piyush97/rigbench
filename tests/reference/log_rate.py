import re, datetime as dt
R = re.compile(r"^(\S+) \S+ ([\w@.-]+)(?:\[\d+\])?: (DEBUG|INFO|WARN|ERROR|FATAL) ")
def error_bursts(lines, threshold):
    c = {}
    for l in lines:
        m = R.match(l)
        if not m or m.group(3) not in ("ERROR", "FATAL"): continue
        try: t = dt.datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).astimezone(dt.timezone.utc)
        except ValueError: continue
        k = (m.group(2), t.strftime("%Y-%m-%dT%H:%MZ")); c[k] = c.get(k, 0) + 1
    return sorted([(s, mi, n) for (s, mi), n in c.items() if n >= threshold], key=lambda x: (x[1], x[0]))
