"""Render model-made pages in headless Chromium: serve them locally with three.js, sample their state, take screenshots."""
from __future__ import annotations

import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import urllib.request

THREE_VERSION = "0.187.0"
CACHE = os.path.expanduser(os.environ.get("RIGBENCH_CACHE", "~/.cache/rigbench"))
CDP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "browser", "cdp.mjs")
IMPORTMAP = ('<script type="importmap">{"imports": {"three": "/three/build/three.module.js", '
             '"three/addons/": "/three/addons/"}}</script>')


def three_dir() -> str:
    """three.js from the npm tarball, fetched once into the cache."""
    d = os.path.join(CACHE, f"three-{THREE_VERSION}")
    if os.path.exists(os.path.join(d, "build", "three.module.js")):
        return d
    os.makedirs(CACHE, exist_ok=True)
    url = f"https://registry.npmjs.org/three/-/three-{THREE_VERSION}.tgz"
    with tempfile.TemporaryDirectory() as tmp:
        tgz = os.path.join(tmp, "three.tgz")
        urllib.request.urlretrieve(url, tgz)
        with tarfile.open(tgz) as t:
            t.extractall(tmp, filter="data")
        os.makedirs(d, exist_ok=True)
        shutil.copytree(os.path.join(tmp, "package", "build"), os.path.join(d, "build"), dirs_exist_ok=True)
        shutil.copytree(os.path.join(tmp, "package", "examples", "jsm"), os.path.join(d, "addons"), dirs_exist_ok=True)
    return d


def available() -> tuple[bool, str]:
    if not shutil.which(os.environ.get("RIGBENCH_CHROMIUM", "chromium")):
        return False, "no chromium (set RIGBENCH_CHROMIUM)"
    if not shutil.which("node"):
        return False, "no node (>= 22)"
    return True, ""


def prepare_html(html: str) -> str:
    """Point any CDN copy of three.js at the local one and make sure the import map is there."""
    html = re.sub(r"https?://[^\"'\s]*three(?:@[\w.]+)?/build/three\.module(?:\.min)?\.js", "/three/build/three.module.js", html)
    html = re.sub(r"https?://[^\"'\s]*three(?:@[\w.]+)?/examples/jsm/", "/three/addons/", html)
    html = re.sub(r'<script type="importmap">.*?</script>', "", html, flags=re.S)
    if re.search(r"<head[^>]*>", html, re.I):
        return re.sub(r"(<head[^>]*>)", r"\1" + IMPORTMAP, html, count=1, flags=re.I)
    return IMPORTMAP + html


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def render(files: dict[str, str | bytes], entry: str, expr: str, samples: list[int], shots: list[int], out_dir: str,
           width: int = 800, height: int = 600) -> dict:
    """Serve `files` (plus /three/) over HTTP, open `entry`, evaluate `expr` at each sample time (ms) and screenshot at `shots`."""
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rigbench-web-") as root:
        for name, body in files.items():
            p = os.path.join(root, name)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(body.encode() if isinstance(body, str) else body)
        os.symlink(three_dir(), os.path.join(root, "three"))
        with open(os.path.join(root, "favicon.ico"), "wb") as f:
            f.write(b"")
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=root))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            cfg = {"url": f"http://127.0.0.1:{srv.server_address[1]}/{entry}", "samples": samples, "shots": shots,
                   "expr": expr, "outDir": out_dir, "width": width, "height": height,
                   "waitMs": max(samples + shots + [0]) + 500}
            p = subprocess.run(["node", CDP, json.dumps(cfg)], capture_output=True, text=True, timeout=cfg["waitMs"] / 1000 + 40)
            try:
                res = json.loads(p.stdout or "{}")
            except json.JSONDecodeError:
                res = {"errors": ["driver output: " + (p.stdout + p.stderr)[-300:]], "samples": [], "shots": []}
        finally:
            srv.shutdown()
    for s in res.get("samples", []):
        try:
            s["value"] = json.loads(s["value"]) if isinstance(s.get("value"), str) else s.get("value")
        except (json.JSONDecodeError, TypeError):
            pass
    return res


def png_stats(path: str) -> dict:
    """Width, height and colour spread of a PNG (stdlib zlib decoder; enough to tell a blank page from a drawing)."""
    import struct
    import zlib
    data = open(path, "rb").read()
    pos, w, h, ctype, chunks = 8, 0, 0, 0, []
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if kind == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", body[:10])
        elif kind == b"IDAT":
            chunks.append(body)
        pos += 12 + n
    raw = zlib.decompress(b"".join(chunks))
    bpp = {2: 3, 6: 4}.get(ctype, 4)
    stride = w * bpp
    prev = bytearray(stride)
    colors, i = {}, 0
    for y in range(h):
        f = raw[i]; line = bytearray(raw[i + 1:i + 1 + stride]); i += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b = prev[x]; c = prev[x - bpp] if x >= bpp else 0
            if f == 1: line[x] = (line[x] + a) & 255
            elif f == 2: line[x] = (line[x] + b) & 255
            elif f == 3: line[x] = (line[x] + (a + b) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        prev = line
        if y % 4 == 0:
            for x in range(0, w, 4):
                px = bytes(line[x * bpp:x * bpp + 3]) 
                key = bytes(v >> 4 for v in px)
                colors[key] = colors.get(key, 0) + 1
    total = sum(colors.values()) or 1
    top = max(colors.values()) if colors else total
    return {"w": w, "h": h, "distinct": len(colors), "dominant_share": round(top / total, 3)}
