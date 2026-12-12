import re
def parse_duration(s):
    if re.fullmatch(r"\d+", s or ""): return int(s)
    m = re.fullmatch(r"\s*(?:(\d+)w)?\s*(?:(\d+)d)?\s*(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+)s)?\s*", s or "")
    if not m or not any(m.groups()): raise ValueError(s)
    return sum(int(v or 0) * k for v, k in zip(m.groups(), (604800, 86400, 3600, 60, 1)))
