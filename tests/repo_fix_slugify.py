import re
import unicodedata


def slugify(title: str, max_len: int = 60) -> str:
    s = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).lower().strip("-")
    if len(s) > max_len:
        s = s[:max_len + 1]
        s = s[:s.rfind("-")] if "-" in s else s[:max_len]
    return s.strip("-")
