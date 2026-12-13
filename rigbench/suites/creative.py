"""Things you can look at: physics toys, three.js scenes, SVG drawings, a GIF written byte by byte, a game that plays itself.

Inspired by the informal tests people run on new models (Simon Willison's pelican on a bicycle, the balls in a spinning
heptagon, "make a three.js solar system"), but graded by code: each page exposes `window.__rig()`, the harness samples it
in headless Chromium while the page runs, and checks the physics or geometry it reports. Screenshots are kept for a human look.
"""
from __future__ import annotations

import math
import os
import re
import tempfile

from .. import browser
from ..grading import FENCE, code_block, run_python
from ..registry import Case, task

HTML_RULES = ("\n\nReply with one complete ```html code block: a single self-contained page, no external assets or CDNs except "
              "`import * as THREE from 'three'` and `three/addons/...` where three.js is needed (an import map is provided). "
              "Define `window.__rig` exactly as specified; the page is tested automatically in a headless browser.")


def html_of(text: str) -> str | None:
    blocks = [(l.lower(), b) for l, b in FENCE.findall(text)]
    for l, b in reversed(blocks):
        if l in ("html", "htm") or "<html" in b.lower() or "<canvas" in b.lower() or "<script" in b.lower():
            return b
    return None


def artifacts(st: dict) -> str:
    return st.get("_artifacts") or tempfile.mkdtemp(prefix="rigbench-art-")


def run_page(reply_text, st, samples, shots, width=800, height=600, extra_files=None):
    ok, why = browser.available()
    if not ok:
        return None, why
    html = html_of(reply_text)
    if not html:
        return None, "no html block"
    out = artifacts(st)
    os.makedirs(out, exist_ok=True)
    page = browser.prepare_html(html)
    with open(os.path.join(out, "index.html"), "w") as f:
        f.write(page)
    files = {"index.html": page, **(extra_files or {})}
    res = browser.render(files, "index.html", "JSON.stringify(typeof window.__rig === 'function' ? window.__rig() : null)",
                         samples, shots, out, width, height)
    return res, ""


def scored(checks: list[tuple[bool, str]]):
    passed = sum(1 for ok, _ in checks if ok)
    failed = [lab for ok, lab in checks if not ok]
    return passed / len(checks), ("failed: " + "; ".join(failed)) if failed else "all checks passed"


def not_blank(res):
    try:
        st = browser.png_stats(res["shots"][-1])
        return st["dominant_share"] < 0.995 and st["distinct"] >= 3, f"screenshot {st}"
    except Exception as e:
        return False, f"screenshot: {e}"


def values(res):
    return [s["value"] for s in res.get("samples", []) if isinstance(s.get("value"), dict)]


# ------------------------------------------------------------------ balls in a spinning heptagon

@task("creative.heptagon", "20 balls bouncing inside a spinning heptagon (canvas physics)", tags=("creative", "browser"))
def heptagon(rng):
    period = rng.choice([4, 5, 6])
    n = rng.choice([16, 20])
    p = (f"Make an HTML canvas animation: {n} balls numbered 1-{n}, each with a different colour and the same radius, drop from "
         f"the centre of a regular heptagon that spins clockwise once every {period} seconds. Gravity pulls them down; they bounce "
         "off the rotating walls realistically (the wall's own velocity matters), collide with each other, lose a little energy to "
         "friction, and each ball spins visibly (draw its number rotating with it). The balls must never leave the heptagon. "
         "Write the physics yourself (no libraries). Expose `window.__rig = () => ({cx, cy, R, angle, balls: [{x, y, r}]})` in "
         "canvas pixels, where R is the circumradius and angle the heptagon's current rotation in radians (unwrapped, keep counting "
         "past 2π).")

    def grade(r, trace, st):
        res, why = run_page(r.content, st, [600, 1400, 2200, 3000, 3800, 4600, 5400, 6200], [3000, 6200])
        if res is None:
            return 0.0, why
        vs = values(res)
        checks = [(not res["errors"], f"errors {res['errors'][:1]}"), (len(vs) >= 6, f"__rig samples {len(vs)}")]
        if len(vs) >= 6:
            bs = [v.get("balls") or [] for v in vs]
            checks.append((all(len(b) == n for b in bs), f"{n} balls"))
            # rotation speed: 2π per period, either direction accepted, ±15%
            t = [s["t"] for s in res["samples"] if isinstance(s.get("value"), dict)]
            ang = [float(v.get("angle", 0)) for v in vs]
            w = abs(ang[-1] - ang[0]) / max((t[-1] - t[0]) / 1000, 1e-6)
            checks.append((abs(w - 2 * math.pi / period) / (2 * math.pi / period) < 0.15, f"spin {w:.2f} rad/s"))
            inside = moving = overlaps = pairs = 0
            total = 0
            for v in vs:
                cx, cy, R = (float(v.get(k, 0)) for k in ("cx", "cy", "R"))
                for b in v.get("balls") or []:
                    total += 1
                    inside += math.hypot(float(b["x"]) - cx, float(b["y"]) - cy) + float(b.get("r", 0)) <= R * 1.02 + 2
                bl = v.get("balls") or []
                for j in range(len(bl)):
                    for k in range(j + 1, len(bl)):
                        pairs += 1
                        d = math.hypot(bl[j]["x"] - bl[k]["x"], bl[j]["y"] - bl[k]["y"])
                        overlaps += d < (bl[j]["r"] + bl[k]["r"]) * 0.8
            for b0, b1 in zip(bs[2], bs[-1]):
                moving += math.hypot(b0["x"] - b1["x"], b0["y"] - b1["y"]) > 1
            checks.append((total and inside / total >= 0.98, f"inside {inside}/{total}"))
            checks.append((pairs and overlaps / pairs <= 0.01, f"overlapping pairs {overlaps}/{pairs}"))
            checks.append((moving >= n // 2, f"moving balls {moving}"))
        checks.append(not_blank(res) if res.get("shots") else (False, "no screenshot"))
        return scored(checks)
    return Case([{"role": "user", "content": p + HTML_RULES}], grade, max_tokens=32000)


# ------------------------------------------------------------------ three.js orrery

@task("creative.three_orrery", "A three.js solar system with physically ordered orbits", tags=("creative", "browser", "three"))
def orrery(rng):
    names = rng.sample(["Mercury", "Venus", "Earth", "Mars", "Jupiter", "Saturn"], 4)
    p = ("Build a three.js scene: a glowing sun at the origin (emissive material plus a PointLight that casts shadows), and the "
         f"planets {', '.join(names)} on circular orbits in the XZ plane, in that order from the inside out. Orbital speeds must "
         "follow Kepler's third law (period proportional to radius^1.5). Give the second planet a moon orbiting it. Add a starfield, "
         "orbit rings, OrbitControls, and shadows enabled on the renderer. Animate with real elapsed time so the innermost planet "
         "completes an orbit in 4 seconds. Expose `window.__rig = () => ({sun: [x,y,z], planets: [{name, pos: [x,y,z]}], "
         "moon: [x,y,z], shadows: renderer.shadowMap.enabled, triangles: renderer.info.render.triangles})` with world positions.")

    def grade(r, trace, st):
        res, why = run_page(r.content, st, [500, 1000, 1500, 2000, 2500, 3000, 3500, 4000], [2500])
        if res is None:
            return 0.0, why
        vs = values(res)
        checks = [(not res["errors"], f"errors {res['errors'][:1]}"), (len(vs) >= 6, f"__rig samples {len(vs)}")]
        if len(vs) >= 6:
            pl = [v.get("planets") or [] for v in vs]
            checks.append((all(len(x) == 4 for x in pl), "4 planets"))
            checks.append((bool(vs[-1].get("shadows")), "shadows on"))
            checks.append((float(vs[-1].get("triangles") or 0) > 100, f"triangles {vs[-1].get('triangles')}"))
            if all(len(x) == 4 for x in pl):
                t = [s["t"] / 1000 for s in res["samples"] if isinstance(s.get("value"), dict)]
                radii, speeds, planar = [], [], True
                for i in range(4):
                    rs = [math.hypot(x[i]["pos"][0], x[i]["pos"][2]) for x in pl]
                    planar &= all(abs(x[i]["pos"][1]) < 0.05 * max(rs[0], 1e-6) + 0.01 for x in pl)
                    angs = [math.atan2(x[i]["pos"][2], x[i]["pos"][0]) for x in pl]
                    unwrapped = [angs[0]]
                    for a in angs[1:]:
                        d = (a - unwrapped[-1] + math.pi) % (2 * math.pi) - math.pi
                        unwrapped.append(unwrapped[-1] + d)
                    radii.append(sum(rs) / len(rs))
                    speeds.append(abs(unwrapped[-1] - unwrapped[0]) / (t[-1] - t[0]))
                    checks.append((max(rs) - min(rs) <= 0.05 * radii[-1], f"{names[i]} circular"))
                checks.append((planar, "orbits in XZ plane"))
                checks.append((radii == sorted(radii), f"radii ordered {[round(x, 2) for x in radii]}"))
                # Kepler: w ∝ r^-1.5, compare each planet against the innermost within 15%
                kep = all(abs(speeds[i] / speeds[0] - (radii[i] / radii[0]) ** -1.5) <= 0.15 * (radii[i] / radii[0]) ** -1.5 + 0.02
                          for i in range(1, 4))
                checks.append((kep, f"Kepler speeds {[round(s, 3) for s in speeds]}"))
                checks.append((abs(speeds[0] - 2 * math.pi / 4) <= 0.15 * 2 * math.pi / 4, f"inner period {2 * math.pi / max(speeds[0], 1e-9):.2f}s"))
                moon = [v.get("moon") for v in vs]
                if all(isinstance(m, list) and len(m) == 3 for m in moon):
                    d = [math.dist(m, x[1]["pos"]) for m, x in zip(moon, pl)]
                    ok = max(d) - min(d) <= 0.1 * (sum(d) / len(d)) and sum(d) / len(d) < 0.5 * (radii[1] - radii[0] + radii[2] - radii[1])
                    checks.append((ok, "moon orbits planet 2"))
                else:
                    checks.append((False, "moon position"))
        checks.append(not_blank(res) if res.get("shots") else (False, "no screenshot"))
        return scored(checks)
    return Case([{"role": "user", "content": p + HTML_RULES}], grade, max_tokens=32000)


# ------------------------------------------------------------------ pelican on a bicycle, with composition checks

@task("creative.svg_pelican", "SVG: a pelican riding a bicycle (with geometry checks)", tags=("creative", "browser"))
def svg_pelican(rng):
    p = ("Draw an SVG of a pelican riding a bicycle, side view, 800x600 viewBox. Use groups with these ids: `bicycle`, "
         "`front-wheel`, `back-wheel` (inside bicycle), `pelican`, `beak`, `pouch`, `wing`, `legs`. The pelican's feet must reach the "
         "pedals, its body must sit above the seat, the beak should be long with a visible throat pouch, and the wheels need spokes. "
         "Reply with an ```html block whose body contains only the inline <svg>, and define `window.__rig = () => ({...})` returning "
         "for each of those ids its getBBox() as {x, y, w, h} in SVG coordinates plus `elements`: the total number of shapes.")

    def grade(r, trace, st):
        res, why = run_page(r.content, st, [800, 1200], [1200])
        if res is None:
            return 0.0, why
        vs = values(res)
        checks = [(not res["errors"], f"errors {res['errors'][:1]}"), (bool(vs), "__rig")]
        if vs:
            v = vs[-1]
            ids = ["bicycle", "front-wheel", "back-wheel", "pelican", "beak", "pouch", "wing", "legs"]
            box = {k: v.get(k) for k in ids if isinstance(v.get(k), dict)}
            checks.append((len(box) == len(ids), f"groups {sorted(box)}"))
            if len(box) == len(ids):
                fw, bw, bike, pel, legs, beak = (box[k] for k in ("front-wheel", "back-wheel", "bicycle", "pelican", "legs", "beak"))
                round_ = lambda b: 0.8 < b["w"] / max(b["h"], 1e-6) < 1.25
                checks.append((round_(fw) and round_(bw), "wheels are round"))
                checks.append((abs((fw["y"] + fw["h"]) - (bw["y"] + bw["h"])) < 0.1 * fw["h"], "wheels on the same ground"))
                checks.append((abs((fw["x"] + fw["w"] / 2) - (bw["x"] + bw["w"] / 2)) > fw["w"], "wheels apart"))
                body_bottom = pel["y"] + pel["h"]
                checks.append((pel["y"] < fw["y"], "pelican above the wheels"))
                checks.append((legs["y"] + legs["h"] > bike["y"] + 0.3 * bike["h"], "legs reach down to the pedals"))
                overlap_x = min(pel["x"] + pel["w"], bike["x"] + bike["w"]) - max(pel["x"], bike["x"])
                checks.append((overlap_x > 0.3 * bike["w"], "pelican is on the bicycle"))
                checks.append((beak["w"] > 1.5 * beak["h"] or beak["h"] > 1.5 * beak["w"], "long beak"))
            checks.append((int(v.get("elements") or 0) >= 25, f"detail ({v.get('elements')} shapes)"))
        checks.append(not_blank(res) if res.get("shots") else (False, "no screenshot"))
        return scored(checks)
    return Case([{"role": "user", "content": p}], grade, max_tokens=32000)


# ------------------------------------------------------------------ a self-playing snake game

@task("creative.snake_autopilot", "Snake that plays itself well (canvas game + AI)", tags=("creative", "browser"))
def snake(rng):
    size = rng.choice([16, 20])
    p = (f"Make a Snake game on a {size}x{size} grid in a canvas, with an autopilot that plays it: it should eat food steadily "
         "and avoid dying (a simple BFS to the food with a fallback of following its tail is enough to do well). Run the game at "
         "30 moves per second, restart automatically on death, and keep score on screen. Expose `window.__rig = () => ({length, "
         "deaths, moves, food: [x, y], head: [x, y], body: [[x, y], ...]})` in grid cells.")

    def grade(r, trace, st):
        res, why = run_page(r.content, st, [2000, 5000, 8000, 11000], [8000])
        if res is None:
            return 0.0, why
        vs = values(res)
        checks = [(not res["errors"], f"errors {res['errors'][:1]}"), (len(vs) >= 3, f"__rig samples {len(vs)}")]
        if len(vs) >= 3:
            last = vs[-1]
            mv = (int(last.get("moves") or 0) - int(vs[0].get("moves") or 0)) / ((res["samples"][-1]["t"] - res["samples"][0]["t"]) / 1000)
            checks.append((20 <= mv <= 40, f"{mv:.0f} moves/s"))
            checks.append((int(last.get("length") or 0) >= 15 or int(last.get("deaths") or 0) == 0 and int(last.get("length") or 0) >= 10,
                           f"length {last.get('length')}"))
            checks.append((int(last.get("deaths") or 0) <= 1, f"deaths {last.get('deaths')}"))
            body = last.get("body") or []
            checks.append((len({tuple(b) for b in body}) == len(body) and all(0 <= b[0] < size and 0 <= b[1] < size for b in body),
                           "valid body"))
        checks.append(not_blank(res) if res.get("shots") else (False, "no screenshot"))
        return scored(checks)
    return Case([{"role": "user", "content": p + HTML_RULES}], grade, max_tokens=32000)


# ------------------------------------------------------------------ an animated GIF, written byte by byte

GIF_CHECK = r'''
import struct, sys
data = open("rig.gif", "rb").read()
assert data[:6] == b"GIF89a", "not GIF89a"
w, h, flags = struct.unpack("<HHB", data[6:11])
assert (w, h) == (W, H), f"size {w}x{h}"
bg_idx = data[11]  # logical screen descriptor's background colour index (byte 10 counting from 0)
pos = 13 + (3 * 2 ** ((flags & 7) + 1) if flags & 0x80 else 0)
gct = data[13:pos] if flags & 0x80 else b""
bg = tuple(gct[3 * bg_idx:3 * bg_idx + 3]) if flags & 0x80 and 3 * bg_idx + 2 < len(gct) else (0, 0, 0)
frames, loop, delays = [], False, []

def lzw(min_size, sub):
    bits = 0; buf = 0; out = []; clear = 1 << min_size; end = clear + 1
    size = min_size + 1; table = [[i] for i in range(clear)] + [[], []]; prev = None
    for byte in sub:
        buf |= byte << bits; bits += 8
        while bits >= size:
            code = buf & ((1 << size) - 1); buf >>= size; bits -= size
            if code == clear:
                size = min_size + 1; table = [[i] for i in range(clear)] + [[], []]; prev = None; continue
            if code == end:
                return out
            if prev is None:
                entry = table[code]
            elif code < len(table):
                entry = table[code]; table.append(prev + entry[:1])
            else:
                entry = prev + prev[:1]; table.append(entry)
            out.extend(entry); prev = entry
            if len(table) == (1 << size) and size < 12:
                size += 1
    return out

canvas = None
pending = None  # (disposal, rect, pre-frame canvas copy) of the frame just rendered
dispose, transp = 0, None
while pos < len(data):
    b = data[pos]
    if b == 0x3B: break
    if b == 0x21:
        label = data[pos + 1]; pos += 2
        if label == 0xF9:
            # after 21 F9 the next byte is the payload size (04), so pos points at it:
            # packed = pos+1, delay = pos+2..pos+4, transparent index = pos+4
            delays.append(struct.unpack("<H", data[pos + 2:pos + 4])[0])
            packed = data[pos + 1]
            dispose = (packed >> 2) & 3
            transp = data[pos + 4] if packed & 1 else None
        while data[pos]:
            if label == 0xFF and data[pos + 1:pos + 12] == b"NETSCAPE2.0": loop = True
            pos += data[pos] + 1
        pos += 1; continue
    if b == 0x2C:
        x, y, fw, fh, fl = struct.unpack("<HHHHB", data[pos + 1:pos + 10]); pos += 10
        pal = gct
        if fl & 0x80:
            n = 3 * 2 ** ((fl & 7) + 1); pal = data[pos:pos + n]; pos += n
        min_size = data[pos]; pos += 1; sub = bytearray()
        while data[pos]:
            sub += data[pos + 1:pos + 1 + data[pos]]; pos += data[pos] + 1
        pos += 1
        idx = lzw(min_size, sub)
        assert len(idx) >= fw * fh, f"frame {len(frames)} short {len(idx)} < {fw*fh}"
        if canvas is None: canvas = [[bg] * W for _ in range(H)]
        if pending is not None:  # dispose the previous frame's rect before painting this one
            pd, (px, py, pw, ph), snap = pending; pending = None
            if pd == 2:
                for j in range(py, py + ph):
                    for i in range(px, px + pw): canvas[j][i] = bg
            elif pd == 3 and snap is not None:
                # disposal 3 = restore to previous: snap is the exact pre-frame canvas copy, so this is exact, not an approximation
                for j in range(py, py + ph):
                    for i in range(px, px + pw): canvas[j][i] = snap[j][i]
            # disposal 0 (unspecified) / 1 (leave as is): do nothing
        snap = [row[:] for row in canvas] if dispose == 3 else None
        for j in range(fh):
            for i in range(fw):
                c = idx[j * fw + i]
                if c == transp: continue  # transparent pixels do not overwrite the canvas
                canvas[y + j][x + i] = tuple(pal[3 * c:3 * c + 3])
        frames.append([row[:] for row in canvas])
        pending = (dispose, (x, y, fw, fh), snap)
        dispose, transp = 0, None  # frames without a GCE fall back to the defaults
        continue
    raise AssertionError(f"bad block 0x{b:02x} at {pos}")
assert len(frames) >= N, f"{len(frames)} frames"
assert loop, "no NETSCAPE loop"
def centroid(f):
    pts = [(i, j) for j in range(H) for i in range(W) if f[j][i] != bg]
    assert pts, "empty frame"
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
ys = [centroid(f)[1] for f in frames]
assert max(ys) - min(ys) > H / 4, f"ball barely moves {min(ys):.1f}..{max(ys):.1f}"
# a bounce is a change of vertical direction (plateaus allowed), counting the loop back to frame 0
steps = [b - a for a, b in zip(ys, ys[1:] + ys[:1]) if abs(b - a) > 0.05]
turns = sum(1 for a, b in zip(steps, steps[1:]) if a * b < 0)
assert turns >= 1, "never changes direction"
colors = {px for f in frames for row in f for px in row}
assert len(colors) >= 3, f"{len(colors)} colours"
'''


@task("creative.gif_from_scratch", "Write an animated GIF encoder from scratch (stdlib only)", tags=("creative", "hard"))
def gif(rng):
    w = h = rng.choice([48, 64, 80])
    n = rng.choice([16, 20, 24])
    p = (f"Write a Python 3 program using only the standard library (no PIL, no imageio) that writes `rig.gif`: an animated GIF89a, "
         f"{w}x{h} pixels, at least {n} frames, looping forever, of a coloured ball bouncing up and down on a floor line against a "
         "plain background, with at least 3 colours in the palette. Implement the GIF LZW compression yourself (variable code width, "
         "clear codes when the table fills). Reply with one ```python code block; it will be run in an empty directory.")

    def grade(r, trace, st):
        code = code_block(r.content)
        if not code:
            return 0.0, "no code block"
        check = f"W, H, N = {w}, {h}, {n}\n" + GIF_CHECK
        ok, detail = run_python(code, check, timeout=90)
        return (1.0 if ok else 0.0), detail
    return Case([{"role": "user", "content": p}], grade, max_tokens=32000)
