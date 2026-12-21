// Chart building blocks for the dashboard: a DOM helper, scales, a shared tooltip and the
// SVG/HTML charts. No dependencies. Charts are drawn at the container's real pixel width so
// text stays at its CSS size; app.js redraws them when the page is resized.

const SVG_NS = "http://www.w3.org/2000/svg";
const HTML_NS = "http://www.w3.org/1999/xhtml";

// Text is always set as text, never parsed as HTML. "svg:" tags go into the SVG namespace.
export function h(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(tag.startsWith("svg:") ? SVG_NS : HTML_NS, tag.replace(/^svg:/, ""));
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "style" && typeof v === "object") for (const [p, val] of Object.entries(v)) el.style.setProperty(p, val);
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) if (k != null && k !== false) el.append(k instanceof Node ? k : String(k));
  return el;
}

export const SERIES = 6;
export const seriesColor = (i) => (i < 0 ? "var(--ink-3)" : `var(--s${i % SERIES})`);

// ---------- scales and ticks ----------
export function scaleLinear([d0, d1], [r0, r1]) {
  const k = d1 === d0 ? 0 : (r1 - r0) / (d1 - d0);
  return (v) => r0 + (v - d0) * k;
}
export function scaleLog([d0, d1], [r0, r1]) {
  const a = Math.log10(d0), b = Math.log10(d1), k = b === a ? 0 : (r1 - r0) / (b - a);
  return (v) => r0 + (Math.log10(Math.max(v, d0)) - a) * k;
}
function niceStep(span, n) {
  const raw = span / n, p = 10 ** Math.floor(Math.log10(raw)), m = raw / p;
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10) * p;
}
export function linearTicks(lo, hi, n = 5) {
  const s = niceStep(hi - lo || 1, n), out = [];
  for (let v = Math.ceil(lo / s - 1e-9) * s; v <= hi + 1e-9; v += s) out.push(+v.toFixed(10));
  return out;
}
export function niceDomain(lo, hi, n = 5) {
  const s = niceStep(hi - lo || Math.abs(hi) || 1, n);
  return [Math.floor(lo / s) * s, Math.ceil(hi / s) * s];
}
const STEPS125 = [1, 2, 5];
export function logDomain(values) {
  const v = values.filter((x) => x > 0 && Number.isFinite(x));
  if (!v.length) return [1, 10];
  const lo = Math.min(...v), hi = Math.max(...v);
  const below = (x) => { const p = 10 ** Math.floor(Math.log10(x)); return p * [...STEPS125].reverse().find((m) => m * p <= x * (1 + 1e-9)); };
  const above = (x) => { const p = 10 ** Math.floor(Math.log10(x)); const m = STEPS125.find((m) => m * p >= x * (1 - 1e-9)); return m ? m * p : 10 * p; };
  const d = [below(lo), above(hi)];
  return d[0] === d[1] ? [d[0], d[0] * 10] : d;
}
export function logTicks([lo, hi]) {
  const all = [];
  for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e++)
    for (const m of STEPS125) { const v = m * 10 ** e; if (v >= lo * (1 - 1e-9) && v <= hi * (1 + 1e-9)) all.push(v); }
  return all.length > 9 ? all.filter((v) => Math.abs(Math.log10(v) % 1) < 1e-9) : all;
}
export function quantile(sorted, q) {
  if (!sorted.length) return null;
  const i = (sorted.length - 1) * q, a = Math.floor(i), b = Math.ceil(i);
  return sorted[a] + (sorted[b] - sorted[a]) * (i - a);
}
// stable pseudo-random jitter in [0, 1) from an integer
const jitter = (i) => { const x = Math.sin(i * 12.9898 + 78.233) * 43758.5453; return x - Math.floor(x); };

// ---------- tooltip: any element with data-tip="first line (bold)\nmore lines" ----------
let tip = null, tipFor = null;
export function wireTooltips() {
  tip = h("div", { class: "tip", role: "tooltip", hidden: true });
  document.body.append(tip);
  const show = (el) => {
    const lines = el.dataset.tip.split("\n");
    tip.replaceChildren(h("strong", {}, lines[0]), ...lines.slice(1).map((l) => h("span", {}, l)));
    tip.hidden = false;
    tipFor = el;
  };
  const place = (x, y) => {
    const r = tip.getBoundingClientRect();
    let left = x + 14, top = y + 16;
    if (left + r.width > innerWidth - 8) left = x - r.width - 14;
    if (top + r.height > innerHeight - 8) top = y - r.height - 14;
    tip.style.translate = `${Math.max(8, left)}px ${Math.max(8, top)}px`;
  };
  const hide = () => { tip.hidden = true; tipFor = null; };
  document.addEventListener("pointerover", (e) => {
    const el = e.target.closest?.("[data-tip]");
    if (!el) return hide();
    if (el !== tipFor) show(el);
    place(e.clientX, e.clientY);
  });
  document.addEventListener("pointermove", (e) => { if (tipFor) place(e.clientX, e.clientY); });
  document.addEventListener("pointerout", (e) => { if (!e.relatedTarget?.closest?.("[data-tip]")) hide(); });
  document.addEventListener("focusin", (e) => {
    const el = e.target.closest?.("[data-tip]");
    if (!el) return hide();
    show(el);
    const r = el.getBoundingClientRect();
    place(r.right, r.top + r.height / 2);
  });
  document.addEventListener("focusout", hide);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
  addEventListener("scroll", hide, { passive: true, capture: true });
}

// ---------- HTML horizontal bars ----------
// rows: [{ label, color, value, second?, tip, extra?: Node, onclick? }]; values are 0..max
export function hbars(rows, { max, fmt, compact = false }) {
  return h("div", { class: `hbars${compact ? " compact" : ""}` }, rows.map((r) => {
    const frac = (v) => (max > 0 && v != null ? Math.max(0, Math.min(1, v / max)) : 0);
    return h("div", { class: "hbar", "data-tip": r.tip, tabindex: r.tip ? "0" : null, style: { "--c": r.color } },
      h("span", { class: "hbar-label" }, h("i", { class: "sw", "aria-hidden": "true" }), h("span", { class: "hbar-name" }, r.label)),
      h("span", { class: "hbar-track", "aria-hidden": "true" },
        h("span", { class: "hbar-fill", style: { "--v": frac(r.value) } }),
        r.second != null ? h("span", { class: "hbar-fill second", style: { "--v": frac(r.second) } }) : null),
      h("span", { class: "hbar-val" }, r.value == null ? "–" : fmt(r.value), r.extra ?? null));
  }));
}

// rows: [{ label, color, parts: [{ key, n }], tip }]; kinds: [{ key, name, color }]
export function stacked(rows, kinds) {
  return h("div", { class: "stack" },
    h("div", { class: "stack-key", "aria-hidden": "true" },
      kinds.map((k) => h("span", {}, h("i", { class: "sw", style: { "--c": k.color } }), k.name))),
    rows.map((r) => {
      const total = r.parts.reduce((a, p) => a + p.n, 0) || 1;
      return h("div", { class: "stack-row", "data-tip": r.tip, tabindex: "0", style: { "--c": r.color } },
        h("span", { class: "hbar-label" }, h("i", { class: "sw", "aria-hidden": "true" }), h("span", { class: "hbar-name" }, r.label)),
        h("span", { class: "stack-bar", "aria-hidden": "true" }, r.parts.map((p) => {
          const k = kinds.find((x) => x.key === p.key);
          const share = p.n / total;
          return p.n ? h("span", { class: "seg-part", style: { "flex-grow": p.n, "--c": k.color } },
            share >= 0.08 ? String(p.n) : "") : null;
        })),
        h("span", { class: "hbar-val" }, `${Math.round((r.parts[0].n / total) * 100)}% full`));
    }));
}

// ---------- SVG helpers ----------
function svgRoot(width, height, label) {
  return h("svg:svg", { viewBox: `0 0 ${width} ${height}`, width, height, role: "img", "aria-label": label, class: "chart" });
}
function xAxis(svg, ticks, x, y0, y1, fmt) {
  for (const t of ticks) {
    svg.append(h("svg:line", { class: "grid-line", x1: x(t), x2: x(t), y1: y0, y2: y1 }));
    svg.append(h("svg:text", { class: "tick", x: x(t), y: y1 + 16, "text-anchor": "middle" }, fmt(t)));
  }
}
function fitText(s, px, charW = 7) {
  const n = Math.max(4, Math.floor(px / charW));
  return s.length > n ? s.slice(0, n - 1) + "…" : s;
}

// ---------- dot plot: one row per category, one dot per series ----------
// rows: [{ label, sub, values: [{ v, color, tip }] }]
export function dotPlot({ width, rows, domain, fmt, label }) {
  const labelW = Math.min(190, Math.max(120, width * 0.22)), R = 18, rowH = 34, top = 6, axisH = 30;
  const H = top + rows.length * rowH + axisH;
  const x = scaleLinear(domain, [labelW, width - R]);
  const svg = svgRoot(width, H, label);
  xAxis(svg, linearTicks(domain[0], domain[1], width < 560 ? 4 : 8), x, top, H - axisH + 2, fmt);
  rows.forEach((row, i) => {
    const cy = top + i * rowH + rowH / 2;
    if (i % 2 === 0) svg.prepend(h("svg:rect", { class: "band", x: 0, y: cy - rowH / 2, width, height: rowH }));
    svg.append(h("svg:text", { class: "row-label", x: 0, y: cy + (row.sub ? -2 : 4) }, fitText(row.label, labelW - 10)));
    if (row.sub) svg.append(h("svg:text", { class: "row-meta", x: 0, y: cy + 12 }, row.sub));
    const vs = row.values.filter((p) => p.v != null);
    if (vs.length > 1) {
      const lo = Math.min(...vs.map((p) => p.v)), hi = Math.max(...vs.map((p) => p.v));
      svg.append(h("svg:line", { class: "range", x1: x(lo), x2: x(hi), y1: cy, y2: cy }));
    }
    const n = row.values.length, gap = Math.min(5, 20 / Math.max(1, n));
    row.values.forEach((p, j) => {
      if (p.v == null) return;
      svg.append(h("svg:circle", { class: "dot", cx: x(p.v), cy: cy + (j - (n - 1) / 2) * gap, r: 6,
        style: { fill: p.color }, "data-tip": p.tip }));
    });
  });
  return svg;
}

// ---------- scatter: quality against a speed/cost measure ----------
// points: [{ x, y, color, label, tip, selected, onclick }]
export function scatter({ width, height = 340, points, xLog, xFmt, yFmt, xTitle, yTitle, hint, label }) {
  const M = { l: 56, r: 24, t: 26, b: 48 };
  const ok = points.filter((p) => p.x > 0 && Number.isFinite(p.x) && p.y != null);
  const svg = svgRoot(width, height, label);
  if (!ok.length) return svg;
  const xd = xLog ? logDomain(ok.map((p) => p.x)) : niceDomain(0, Math.max(...ok.map((p) => p.x)) * 1.05);
  const ys = ok.map((p) => p.y);
  const yd = niceDomain(Math.max(0, Math.min(...ys) - 0.02), Math.min(1, Math.max(...ys) + 0.02), 5);
  yd[1] = Math.min(1, yd[1]);
  const x = (xLog ? scaleLog : scaleLinear)(xd, [M.l, width - M.r]);
  const y = scaleLinear(yd, [height - M.b, M.t]);
  const xt = xLog ? logTicks(xd) : linearTicks(xd[0], xd[1], width < 560 ? 4 : 7);
  xAxis(svg, xt, x, M.t, height - M.b, xFmt);
  for (const t of linearTicks(yd[0], yd[1], 5)) {
    svg.append(h("svg:line", { class: "grid-line", x1: M.l, x2: width - M.r, y1: y(t), y2: y(t) }));
    svg.append(h("svg:text", { class: "tick", x: M.l - 8, y: y(t) + 4, "text-anchor": "end" }, yFmt(t)));
  }
  svg.append(h("svg:text", { class: "axis-title", x: (M.l + width - M.r) / 2, y: height - 8, "text-anchor": "middle" }, xTitle));
  svg.append(h("svg:text", { class: "axis-title", x: 14, y: (M.t + height - M.b) / 2, "text-anchor": "middle",
    transform: `rotate(-90 14 ${(M.t + height - M.b) / 2})` }, yTitle));
  if (hint) svg.append(h("svg:text", { class: "hint", x: width - M.r, y: 14, "text-anchor": "end" }, hint));

  const ctx = ok.filter((p) => !p.selected), sel = ok.filter((p) => p.selected);
  for (const p of ctx) {
    svg.append(h("svg:circle", { class: "ctx", cx: x(p.x), cy: y(p.y), r: 5, "data-tip": p.tip,
      tabindex: p.onclick ? "0" : null, role: p.onclick ? "button" : null, "aria-label": p.onclick ? `Add ${p.label} to the comparison` : null,
      onclick: p.onclick, onkeydown: p.onclick ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); p.onclick(); } } : null }));
  }
  // labels for the selected runs: each goes beside its point, then moves down until its box
  // clears every label already placed
  const placed = sel.map((p) => {
    const cx = x(p.x), cy = y(p.y), text = fitText(p.label, 160), w = text.length * 7.2;
    const right = cx + 11 + w < width - M.r;
    const x0 = right ? cx + 11 : cx - 11 - w;
    return { p, cx, cy, text, right, x0, x1: x0 + w, ly: cy };
  }).sort((a, b) => a.cy - b.cy);
  // obstacles: labels already placed, and every selected point other than the label's own
  const dots = placed.map((q) => ({ x0: q.cx - 9, x1: q.cx + 9, ly: q.cy, h: 15, q }));
  placed.forEach((cur, i) => {
    const obstacles = [...placed.slice(0, i).map((o) => ({ x0: o.x0, x1: o.x1, ly: o.ly, h: 16 })), ...dots.filter((d) => d.q !== cur)];
    for (let moved = true, guard = 0; moved && guard < 30; guard++) {
      moved = false;
      for (const o of obstacles) {
        if (cur.x0 < o.x1 + 4 && o.x0 < cur.x1 + 4 && Math.abs(cur.ly - o.ly) < o.h) { cur.ly = o.ly + o.h; moved = true; }
      }
    }
  });
  for (const q of placed) {
    if (Math.abs(q.ly - q.cy) > 6) svg.append(h("svg:line", { class: "leader", x1: q.cx, y1: q.cy, x2: q.right ? q.x0 - 3 : q.x1 + 3, y2: q.ly, style: { stroke: q.p.color } }));
    svg.append(h("svg:text", { class: "pt-label", x: q.right ? q.x0 : q.x1, y: q.ly + 4, "text-anchor": q.right ? "start" : "end",
      style: { fill: q.p.color } }, q.text));
  }
  for (const q of placed) svg.append(h("svg:circle", { class: "pt", cx: q.cx, cy: q.cy, r: 7, style: { fill: q.p.color }, "data-tip": q.p.tip, tabindex: "0" }));
  return svg;
}

// ---------- strip + box plot: every attempt as a dot, one row per series ----------
// rows: [{ label, color, values: [{ v, full, tip, pick }] }]
export function stripPlot({ width, rows, fmt, label, keyFull, keyLost }) {
  const labelW = Math.min(190, Math.max(110, width * 0.2)), R = 104, rowH = 54, top = 6, axisH = 30;
  const H = top + rows.length * rowH + axisH;
  // the axis starts at the 1st percentile: a few near-instant failures shouldn't squash the rest;
  // anything below sits on the left edge
  const all = rows.flatMap((r) => r.values.map((v) => v.v)).filter((v) => v > 0 && Number.isFinite(v)).sort((a, b) => a - b);
  const d = logDomain([quantile(all, 0.01) ?? 1, all.at(-1) ?? 10]);
  const x = scaleLog(d, [labelW, width - R]);
  const svg = svgRoot(width, H, label);
  xAxis(svg, logTicks(d), x, top, H - axisH + 2, fmt);
  let k = 0;
  rows.forEach((row, i) => {
    const cy = top + i * rowH + rowH / 2;
    if (i % 2 === 0) svg.prepend(h("svg:rect", { class: "band", x: 0, y: cy - rowH / 2, width, height: rowH }));
    svg.append(h("svg:text", { class: "row-label", x: 0, y: cy + 4, style: { fill: row.color } }, fitText(row.label, labelW - 10)));
    const vals = row.values.filter((p) => p.v > 0 && Number.isFinite(p.v));
    const s = vals.map((p) => p.v).sort((a, b) => a - b);
    if (!s.length) return;
    const [p10, q1, med, q3, p90] = [0.1, 0.25, 0.5, 0.75, 0.9].map((q) => quantile(s, q));
    svg.append(h("svg:line", { class: "whisker", x1: x(p10), x2: x(p90), y1: cy, y2: cy, style: { stroke: row.color } }));
    svg.append(h("svg:rect", { class: "box", x: x(q1), y: cy - 9, width: Math.max(1, x(q3) - x(q1)), height: 18, rx: 3,
      style: { fill: `color-mix(in oklab, ${row.color} 16%, transparent)`, stroke: row.color } }));
    for (const p of vals) {
      const cyj = cy + (jitter(k++) - 0.5) * (rowH - 14);
      svg.append(h("svg:circle", { class: `att${p.full ? "" : " lost"}`, cx: x(p.v), cy: cyj, r: 3,
        style: p.full ? { fill: row.color } : { stroke: row.color }, "data-tip": p.tip, onclick: p.pick }));
    }
    svg.append(h("svg:line", { class: "median", x1: x(med), x2: x(med), y1: cy - 12, y2: cy + 12 }));
    svg.append(h("svg:text", { class: "row-meta", x: width - R + 14, y: cy - 2 }, `median ${fmt(med)}`));
    svg.append(h("svg:text", { class: "row-meta faint", x: width - R + 14, y: cy + 13 }, `${s.length} attempts`));
  });
  const key = h("div", { class: "strip-key", "aria-hidden": "true" },
    h("span", {}, h("i", { class: "dot-key" }), keyFull), h("span", {}, h("i", { class: "dot-key lost" }), keyLost),
    h("span", {}, h("i", { class: "box-key" }), "box: middle half, line: median, whisker: 10th to 90th percentile"));
  return [svg, key];
}
