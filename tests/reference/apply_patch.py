import re
class PatchError(Exception): pass
def apply_patch(original, diff):
    nl = "\r\n" if "\r\n" in original else "\n"
    lines = original.split(nl)
    trailing = original.endswith(nl)
    if trailing: lines = lines[:-1]
    hunks, cur = [], None
    dl = diff.split("\n")
    for i, l in enumerate(dl):
        m = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", l)
        if m: cur = {"start": int(m[1]), "lines": []}; hunks.append(cur); continue
        if cur is None or l.startswith(("---", "+++")) and not cur["lines"] and cur is None: continue
        if l.startswith("\\"):
            cur["lines"][-1] = (cur["lines"][-1][0], cur["lines"][-1][1], True); continue
        if l[:1] in (" ", "-", "+"): cur["lines"].append((l[0], l[1:], False))
        elif l == "" and i < len(dl) - 1: cur["lines"].append((" ", "", False))
    offset, out_noeol = 0, None
    for h in hunks:
        old = [t for k, t, _ in h["lines"] if k in " -"]; new = [t for k, t, _ in h["lines"] if k in " +"]
        want = max(h["start"] - 1, 0) + offset
        if not old: pos = want
        else:
            pos = None
            for d in range(0, len(lines) + 1):
                for p in (want - d, want + d):
                    if 0 <= p <= len(lines) - len(old) and lines[p:p + len(old)] == old: pos = p; break
                if pos is not None: break
            if pos is None: raise PatchError("hunk failed")
        lines[pos:pos + len(old)] = new
        offset = pos - (h["start"] - 1) + len(new) - len(old) + offset - offset
        offset = pos - (h["start"] - 1) if old else offset
        offset += len(new) - len(old)
        plus = [x for x in h["lines"] if x[0] in " +"]
        if plus and plus[-1][2]: out_noeol = True
        elif plus and pos + len(new) == len(lines): out_noeol = False
    text = nl.join(lines)
    if out_noeol is True: return text
    if out_noeol is False or trailing: return text + nl
    return text
