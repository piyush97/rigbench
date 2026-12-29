// rigbench dashboard. Reads data/runs.json (built by `python3 -m rigbench dashboard`) and,
// on demand, each run's results.jsonl and data/prompts.json. No dependencies.

import { h, seriesColor, hbars, stacked, dotPlot, scatter, stripPlot, wireTooltips } from "./charts.js";
import { renderReport } from "./report.js";
import { renderHarness } from "./harness.js";

const $ = (sel, root = document) => root.querySelector(sel);
const MAX_RUNS = 6;
const BOOT_N = 2000;
const VERDICT_KEY = "rigbench-verdicts";
const APPLY_KEY = "rigbench-apply-verdicts";
const pct = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1, minimumFractionDigits: 1 });
const pct0 = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 0 });
const pctAxis = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1 });
const num0 = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
const num1 = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const num2 = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2, minimumFractionDigits: 2 });
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

let DATA, RUNS, BY_ID;
const VIEW_KEY = "rigbench-view";
const state = { page: "report", harnessModel: null, selected: [], base: null, mode: "score", show: "all", suite: "", hard: false, q: "", apply: false,
  view: { suites: "chart", speed: "chart" }, xMetric: "wall", distMetric: "elapsed", ctx: true };
const sortState = new Map([["tasks", { key: "task", dir: "ascending" }]]); // table id -> { key, dir }; task ids group by suite
const fullRows = new Map();           // run id -> Promise<rows with answers>
let promptsP = null;

// a run keeps its colour for as long as it stays ticked, whichever run is the baseline
const colorOf = (id) => seriesColor(state.selected.indexOf(id));
const announce = (msg) => { $("#status").textContent = msg; };

// ---------- verdicts ----------
function localVerdicts() {
  try { return JSON.parse(localStorage.getItem(VERDICT_KEY) || "{}"); } catch { return {}; }
}
function allVerdicts() { return { ...(DATA.verdicts || {}), ...localVerdicts() }; }
function saveVerdict(key, v) {
  const local = localVerdicts();
  if (v) local[key] = v; else delete local[key];
  try { localStorage.setItem(VERDICT_KEY, JSON.stringify(local)); } catch {}
}
const vKey = (runId, task, seed) => `${runId}|${task}|${seed}`;

// ---------- scoring (mirrors rigbench/report.py) ----------
function rowsOf(run) {
  const verdicts = allVerdicts();
  return run.rows.map((r) => {
    const v = verdicts[vKey(run.id, r.task, r.seed)];
    const reviewed = !!(v && v.verdict);
    let score = r.score ?? 0;
    if (state.apply && v && (v.verdict === "pass" || v.verdict === "fail")) score = v.verdict === "pass" ? 1 : 0;
    return { ...r, score, reviewed, graderScore: r.score ?? 0 };
  });
}
function weighted(rows) {
  const by = {};
  for (const r of rows) (by[r.suite] ??= []).push(r.score);
  const suite = Object.fromEntries(Object.entries(by).map(([k, v]) => [k, v.reduce((a, b) => a + b, 0) / v.length]));
  let tw = 0, t = 0;
  for (const [k, v] of Object.entries(suite)) { const w = DATA.weights[k] ?? 1; t += v * w; tw += w; }
  return { total: tw ? t / tw : null, suite };
}
const mean = (xs) => xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null;
function median(xs) {
  const v = xs.filter((x) => x != null && Number.isFinite(x)).sort((a, b) => a - b);
  if (!v.length) return null;
  const m = v.length >> 1;
  return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2;
}
function mulberry32(a) {
  return () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
// Bootstrap B - A over shared (task, seed) pairs, stratified by suite like report.paired().
function paired(aRows, bRows) {
  const ka = new Map(aRows.map((r) => [`${r.task}|${r.seed}`, r]));
  const kb = new Map(bRows.map((r) => [`${r.task}|${r.seed}`, r]));
  const keys = [...ka.keys()].filter((k) => kb.has(k)).sort();
  if (!keys.length) return null;
  const bySuite = {};
  for (const k of keys) (bySuite[ka.get(k).suite] ??= []).push(k);
  const suites = Object.keys(bySuite).sort();
  const rnd = mulberry32(0);
  const diffs = [];
  for (let i = 0; i < BOOT_N; i++) {
    const A = [], B = [];
    for (const s of suites) {
      const ks = bySuite[s];
      for (let j = 0; j < ks.length; j++) { const k = ks[(rnd() * ks.length) | 0]; A.push(ka.get(k)); B.push(kb.get(k)); }
    }
    diffs.push(weighted(B).total - weighted(A).total);
  }
  diffs.sort((x, y) => x - y);
  const point = weighted(keys.map((k) => kb.get(k))).total - weighted(keys.map((k) => ka.get(k))).total;
  return { point, lo: diffs[Math.floor(0.025 * BOOT_N)], hi: diffs[Math.floor(0.975 * BOOT_N)], n: keys.length };
}

// ---------- runs and selection ----------
const label = (run) => run.meta.label || run.id;
const started = (run) => run.meta.started || "";
const isHarness = (run) => run.meta.kind === "harness";
function runFacts(run) {
  const m = run.meta, n = m.notes || {};
  const seeds = [...new Set(run.rows.map((r) => r.seed))].sort((a, b) => a - b);
  const engine = (n.engine || "").replace(/^basalt-/, "");
  if (isHarness(run)) {
    const ver = (m.harness_version || "").match(/\d+\.\d+(\.\d+)?/)?.[0];
    return [`${m.harness_title || m.harness}${ver ? " " + ver : ""}`, m.model, `${run.rows.length} attempts`, `seeds ${seeds.join(",")}`];
  }
  return [
    m.model,
    n.kv && `kv ${n.kv}`,
    n.budget && `budget ${num0.format(+n.budget / 1000)}K`,
    engine && `engine ${engine.slice(0, 10)}`,
    `${run.rows.length} attempts`,
    `seeds ${seeds.join(",")}`,
  ].filter(Boolean);
}
function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  // links from before the report view existed carry runs= and should land on the comparison
  state.page = p.get("view") === "compare" || (!p.has("view") && p.has("runs")) ? "compare"
    : p.get("view") === "harness" && RUNS.some(isHarness) ? "harness" : "report";
  state.harnessModel = p.get("model") || state.harnessModel;
  const sel = (p.get("runs") || "").split(",").filter((id) => BY_ID.has(id));
  if (sel.length) {
    state.selected = sel.slice(0, MAX_RUNS);
    state.base = BY_ID.has(p.get("base")) && sel.includes(p.get("base")) ? p.get("base") : sel[0];
    return true;
  }
  return false;
}
function writeHash() {
  const p = new URLSearchParams({ view: state.page });
  if (state.page === "harness" && state.harnessModel) p.set("model", state.harnessModel);
  p.set("runs", state.selected.join(","));
  p.set("base", state.base || "");
  if (dlgCtx && $("#attempt").open) p.set("attempt", `${dlgCtx.runId}|${dlgCtx.task}|${dlgCtx.seed}`);
  history.replaceState(null, "", "#" + p.toString());
}
function orderedSelection() {
  // baseline first, then the others newest-last so columns read left to right in time
  const others = state.selected.filter((id) => id !== state.base)
    .sort((a, b) => started(BY_ID.get(a)).localeCompare(started(BY_ID.get(b))));
  return state.base ? [state.base, ...others] : others;
}

function renderRunList() {
  const list = $("#run-list");
  list.replaceChildren();
  const groups = new Map();
  // model runs by day first; harness runs, which have their own tab, go last
  for (const run of [...RUNS.filter((r) => !isHarness(r)), ...RUNS.filter(isHarness)]) {
    const day = (isHarness(run) ? "Harnesses · " : "") + (started(run).slice(0, 10) || "undated");
    if (!groups.has(day)) groups.set(day, []);
    groups.get(day).push(run);
  }
  for (const [day, runs] of groups) {
    const g = h("div", { class: "run-group", role: "group", "aria-label": day }, h("h3", {}, day));
    for (const run of runs) {
      const cbId = `sel-${run.id}`;
      const checked = state.selected.includes(run.id);
      const full = !checked && state.selected.length >= MAX_RUNS;
      g.append(h("div", { class: "run", style: checked ? { "--c": colorOf(run.id) } : null },
        h("input", { type: "checkbox", id: cbId, checked, disabled: full, "data-run": run.id,
                     title: full ? `You can compare up to ${MAX_RUNS} runs` : null,
                     onchange: (e) => toggleRun(run.id, e.target.checked) }),
        h("label", { for: cbId, class: "name" }, label(run)),
        h("label", { class: "base", title: "Compare every other run against this one" },
          h("input", { type: "radio", name: "baseline", checked: state.base === run.id, disabled: !checked,
                       onchange: () => { state.base = run.id; update(); } }),
          "baseline"),
        h("div", { class: "facts" }, h("span", { class: "run-score", title: "Weighted score" }, pct.format(weighted(run.rows).total ?? 0)),
          runFacts(run).map((f) => h("span", {}, f)))));
    }
    list.append(g);
  }
}
function toggleRun(id, on) {
  if (on && !state.selected.includes(id)) state.selected.push(id);
  if (!on) state.selected = state.selected.filter((x) => x !== id);
  if (!state.selected.includes(state.base)) state.base = state.selected[0] ?? null;
  update();
}

// ---------- forest plot: Δ weighted score with 95% CI against the baseline ----------
function renderForest(sel, eff) {
  const box = $("#forest");
  box.replaceChildren();
  const base = BY_ID.get(state.base);
  $("#verdict-sub").textContent = base
    ? `Weighted score difference against ${label(base)}, with a 95% paired bootstrap interval over the tasks and seeds both runs share. If the interval crosses zero, the data can't tell the runs apart.`
    : "";
  const others = sel.filter((id) => id !== state.base);
  if (!others.length) {
    box.append(h("p", { class: "sub" }, "Tick a second run to compare it against the baseline."));
    return;
  }
  const stats = others.map((id) => ({ id, p: paired(eff.get(state.base), eff.get(id)) }));
  const valid = stats.filter((s) => s.p);
  const ext = Math.max(5, ...valid.map((s) => Math.max(Math.abs(s.p.lo), Math.abs(s.p.hi)) * 100));
  const step = [1, 2, 5, 10, 20, 25, 50].find((s) => ext / s <= 4) ?? 50;
  const lim = Math.ceil(ext / step) * step;

  const W = Math.max(640, (box.clientWidth || 900) - 34), L = Math.min(230, W * 0.28), R = 210, rowH = 44, top = 8, axisH = 26;
  const H = top + stats.length * rowH + axisH;
  const x = (v) => L + ((v + lim) / (2 * lim)) * (W - L - R);
  const svg = h("svg:svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img",
    "aria-label": "Difference in weighted score against the baseline, with 95% intervals" });
  for (let t = -lim; t <= lim + 1e-9; t += step) {
    svg.append(h("svg:line", { class: t === 0 ? "zero" : "grid-line", x1: x(t), x2: x(t), y1: top - 4, y2: H - axisH + 4 }));
    svg.append(h("svg:text", { class: "tick", x: x(t), y: H - 6, "text-anchor": "middle" },
      `${t > 0 ? "+" : t < 0 ? "−" : ""}${Math.abs(t)}${t === 0 ? " pts" : ""}`));
  }
  stats.forEach(({ id, p }, i) => {
    const cy = top + i * rowH + rowH / 2;
    const run = BY_ID.get(id);
    svg.append(h("svg:circle", { cx: 5, cy: cy - 7, r: 5, style: { fill: colorOf(id) } }));
    svg.append(h("svg:text", { class: "row-label", x: 16, y: cy - 3 }, trunc(label(run), Math.floor((L - 24) / 7))));
    if (!p) {
      svg.append(h("svg:text", { class: "row-meta", x: 0, y: cy + 14 }, "no shared tasks with the baseline"));
      return;
    }
    svg.append(h("svg:text", { class: "row-meta", x: 16, y: cy + 14 }, `${p.n} paired attempts`));
    const g = h("svg:g", { "data-tip": `${label(run)}\n${fmtPts(p.point)} pts against ${label(base)}\n95% interval ${fmtPts(p.lo)} to ${fmtPts(p.hi)} pts`,
                           tabindex: "0", style: { "--c": colorOf(id) } },
      h("svg:rect", { x: x(p.lo * 100) - 6, y: cy - 12, width: x(p.hi * 100) - x(p.lo * 100) + 12, height: 24, fill: "transparent" }),
      h("svg:line", { class: "ci", x1: x(p.lo * 100), x2: x(p.hi * 100), y1: cy, y2: cy }),
      h("svg:circle", { class: "pt", cx: x(p.point * 100), cy, r: 6.5 }));
    svg.append(g);
    const kind = p.lo > 0 ? "better" : p.hi < 0 ? "worse" : "same";
    const words = { better: "▲ Better", worse: "▼ Worse", same: "No clear difference" }[kind];
    svg.append(h("svg:text", { class: `verdict ${kind}`, x: W - R + 16, y: cy - 3 }, words));
    svg.append(h("svg:text", { class: "row-meta", x: W - R + 16, y: cy + 14 },
      `${fmtPts(p.point)}  [${fmtPts(p.lo)}, ${fmtPts(p.hi)}]`));
  });
  box.append(h("div", { class: "forest-box" }, svg,
    h("p", { class: "forest-note" }, state.apply ? "Scores include your verdicts where you overrode the grader." :
      "Scores are the grader's. Turn on “Apply my verdicts” to use your own where you disagreed.")));
}
const fmtPts = (d) => `${d >= 0 ? "+" : "−"}${num1.format(Math.abs(d * 100))}`;
const trunc = (s, n) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

// ---------- summary table ----------
function colHead(id) {
  const run = BY_ID.get(id);
  return h("div", { class: "col-run", style: { "--c": colorOf(id) } }, id === state.base ? h("span", { class: "is-base" }, "baseline") : null,
    h("span", { class: "col-name" }, h("i", { class: "sw", "aria-hidden": "true" }), label(run)));
}
function deltaEl(d, unit = "pts", lowerIsBetter = false) {
  if (d == null || !Number.isFinite(d)) return null;
  const txt = unit === "pts" ? `${fmtPts(d)} pts` : `${d >= 0 ? "+" : "−"}${num0.format(Math.abs(d * 100))}%`;
  const better = lowerIsBetter ? d < 0 : d > 0;
  const tiny = unit === "pts" ? Math.abs(d) < 0.005 : Math.abs(d) < 0.02;
  return h("span", { class: `delta ${tiny ? "flat" : better ? "up" : "down"}` }, txt);
}
function scoreCell(v, baseV, isBase) {
  if (v == null) return h("td", { class: "na" }, "–");
  return h("td", { "data-value": v },
    h("div", { class: "cell" },
      h("div", { class: "val" }, h("span", {}, pct.format(v)), isBase ? null : deltaEl(baseV == null ? null : v - baseV)),
      h("div", { class: "meter", "aria-hidden": "true" }, h("span", { style: { "--v": v } }))));
}
function renderSummary(sel, eff) {
  const t = $("#summary");
  t.replaceChildren();
  const hard = new Set(Object.entries(DATA.tasks).filter(([, x]) => x.tags.includes("hard")).map(([k]) => k));
  const w = new Map(sel.map((id) => [id, weighted(eff.get(id))]));
  const suites = [...new Set(sel.flatMap((id) => Object.keys(w.get(id).suite)))].sort();
  t.append(h("caption", { class: "sr-only" }, "Scores by suite for the selected runs"));
  t.append(h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Metric"),
    sel.map((id) => h("th", { scope: "col", class: "run-col" }, colHead(id))))));
  const tb = h("tbody");
  const baseOf = (f) => (state.base ? f(state.base) : null);
  const line = (name, f, strong = false) => tb.append(h("tr", {},
    h("th", { scope: "row", class: strong ? "strong" : null }, name),
    sel.map((id) => scoreCell(f(id), baseOf(f), id === state.base))));
  line("Weighted score", (id) => w.get(id).total, true);
  line("#hard tasks", (id) => mean(eff.get(id).filter((r) => hard.has(r.task)).map((r) => r.score)));
  tb.append(h("tr", { class: "row-group" }, h("th", { colspan: sel.length + 1, scope: "colgroup" }, "Suites")));
  for (const s of suites) line(`${s} (×${DATA.weights[s] ?? 1})`, (id) => w.get(id).suite[s] ?? null);
  t.append(tb);
}

// ---------- speed table ----------
function probe(run, name) { return (run.meta.speed || []).find((p) => p.probe === name) || {}; }
function speedMetrics(eff) {
  return [
    ["Short answer decode", "tok/s", (id) => probe(BY_ID.get(id), "short_answer").decode_tps, num0, false],
    ["Long code decode", "tok/s", (id) => probe(BY_ID.get(id), "long_code").decode_tps, num0, false],
    ["Prompt read, 16K tokens", "tok/s", (id) => probe(BY_ID.get(id), "prefill_16k").prefill_tps, num0, false],
    ["Time to first token, 16K", "s, lower is better", (id) => probe(BY_ID.get(id), "prefill_16k").ttft, num2, true],
    ["Prompt read, 64K tokens", "tok/s", (id) => probe(BY_ID.get(id), "prefill_64k").prefill_tps, num0, false],
    ["Decode in tasks (median)", "tok/s", (id) => median(eff.get(id).map((r) => r.decode_tps)), num0, false],
    ["Wall time per task (median)", "s, lower is better", (id) => median(eff.get(id).map((r) => r.elapsed)), num1, true],
    ["Thinking per task (median)", "tokens", (id) => median(eff.get(id).map((r) => r.reasoning_tokens)), num0, true],
    ...(lastSel?.some((id) => isHarness(BY_ID.get(id))) ? [
      ["Model requests per task (median)", "requests", (id) => median(eff.get(id).map((r) => r.turns)), num0, true],
      ["Harness overhead: first prompt (median)", "tokens", (id) => median(eff.get(id).map((r) => r.first_prompt_tokens)), num0, true],
      ["Prompt tokens per task (median)", "tokens", (id) => median(eff.get(id).map((r) => r.prompt_tokens)), num0, true],
      ["Prompt tokens served from cache", "%", (id) => {
        const rows = eff.get(id), p = rows.reduce((a, r) => a + (r.prompt_tokens || 0), 0);
        return p ? rows.reduce((a, r) => a + (r.cached_tokens || 0), 0) / p : null;
      }, { format: (v) => pct0.format(v) }, false],
    ] : []),
  ];
}
function renderSpeed(sel, eff) {
  const t = $("#speed");
  t.replaceChildren();
  const metrics = speedMetrics(eff);
  t.append(h("caption", { class: "sr-only" }, "Speed probes and medians for the selected runs"));
  t.append(h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Measure"),
    sel.map((id) => h("th", { scope: "col", class: "run-col num" }, colHead(id))))));
  const tb = h("tbody");
  for (const [name, unit, f, fmt, lower] of metrics) {
    const baseV = state.base ? f(state.base) : null;
    tb.append(h("tr", {},
      h("th", { scope: "row" }, name, h("span", { class: "muted" }, ` · ${unit}`)),
      sel.map((id) => {
        const v = f(id);
        if (v == null || !Number.isFinite(v)) return h("td", { class: "na num" }, "–");
        const d = id !== state.base && baseV ? v / baseV - 1 : null;
        return h("td", { class: "num", "data-value": v },
          h("div", { class: "val", style: { "justify-content": "flex-end", display: "flex", gap: "8px", "align-items": "baseline" } },
            d == null ? null : deltaEl(d, "%", lower), h("span", {}, fmt.format(v))));
      })));
  }
  t.append(tb);
}

// ---------- charts ----------
const HARD = () => (HARD.set ??= new Set(Object.entries(DATA.tasks).filter(([, x]) => x.tags.includes("hard")).map(([k]) => k)));
// model runs that ran (nearly) the whole task set; harness runs have their own view and task set
const fullTaskRuns = () => {
  const runs = RUNS.filter((r) => !isHarness(r));
  const n = (run) => new Set(run.rows.map((r) => r.task)).size;
  const most = Math.max(...runs.map(n));
  return runs.filter((r) => n(r) >= most * 0.9);
};

function renderKey(sel) {
  $("#run-key").replaceChildren(...state.selected.filter((id) => sel.includes(id)).map((id) =>
    h("li", { style: { "--c": colorOf(id) } }, h("i", { class: "sw", "aria-hidden": "true" }), label(BY_ID.get(id)),
      id === state.base ? h("span", { class: "is-base" }, "baseline") : null)));
}

function renderOverview(sel, eff) {
  const hard = HARD();
  const ranked = sel.map((id) => {
    const rows = eff.get(id);
    return { id, total: weighted(rows).total, hard: mean(rows.filter((r) => hard.has(r.task)).map((r) => r.score)), rows };
  }).sort((a, b) => (b.total ?? -1) - (a.total ?? -1));
  const baseTotal = state.base ? ranked.find((r) => r.id === state.base)?.total : null;
  $("#leader").replaceChildren(hbars(ranked.map((r, i) => ({
    label: `${i + 1}. ${label(BY_ID.get(r.id))}`, color: colorOf(r.id), value: r.total, second: r.hard,
    tip: `${label(BY_ID.get(r.id))}\nWeighted score ${pct.format(r.total)}\n#hard tasks ${r.hard == null ? "–" : pct.format(r.hard)}` +
      (r.id !== state.base && baseTotal != null ? `\n${fmtPts(r.total - baseTotal)} pts against the baseline` : ""),
    extra: r.id === state.base || baseTotal == null ? null : deltaEl(r.total - baseTotal),
  })), { max: 1, fmt: (v) => pct.format(v) }));

  const kinds = [{ key: "pass", name: "Full marks", color: "var(--good-fill)" },
                 { key: "part", name: "Partial", color: "var(--part-fill)" },
                 { key: "fail", name: "Zero", color: "var(--bad-fill)" }];
  $("#outcomes").replaceChildren(stacked(ranked.map((r) => {
    const pass = r.rows.filter((x) => x.score >= 1).length, fail = r.rows.filter((x) => x.score <= 0).length;
    const part = r.rows.length - pass - fail;
    return { label: label(BY_ID.get(r.id)), color: colorOf(r.id),
      parts: [{ key: "pass", n: pass }, { key: "part", n: part }, { key: "fail", n: fail }],
      tip: `${label(BY_ID.get(r.id))}\n${pass} full marks, ${part} partial, ${fail} zero\nof ${r.rows.length} attempts` };
  }), kinds));
}

const X_METRICS = {
  wall: { title: "Median wall time per task (s, log scale)", log: true, fmt: (v) => `${num0.format(v)} s`,
          get: (rows) => median(rows.map((r) => r.elapsed)), hint: "Better: up and to the left" },
  decode: { title: "Median decode speed in tasks (tok/s)", log: false, fmt: (v) => num0.format(v),
            get: (rows) => median(rows.map((r) => r.decode_tps)), hint: "Better: up and to the right" },
  think: { title: "Median thinking tokens per task (log scale)", log: true, fmt: (v) => (v >= 1000 ? `${num0.format(v / 1000)}K` : num0.format(v)),
           get: (rows) => median(rows.map((r) => r.reasoning_tokens)), hint: "Cheaper to the left" },
};
function renderScatter(sel, eff) {
  const box = $("#scatter");
  const m = X_METRICS[state.xMetric];
  const pool = state.ctx ? [...new Set([...fullTaskRuns().map((r) => r.id), ...sel])] : sel;
  const points = pool.map((id) => {
    const rows = eff.get(id) ?? rowsOf(BY_ID.get(id));
    const selected = sel.includes(id), run = BY_ID.get(id);
    const xv = m.get(rows), yv = weighted(rows).total;
    return { x: xv, y: yv, color: colorOf(id), label: label(run), selected,
      tip: `${label(run)}\nWeighted score ${pct.format(yv)}\n${m.title.replace(/ \(.*$/, "")}: ${xv == null ? "–" : m.fmt(xv)}` +
        (selected ? "" : state.selected.length < MAX_RUNS ? "\nClick to add to the comparison" : ""),
      onclick: selected || state.selected.length >= MAX_RUNS ? null : () => toggleRun(id, true) };
  });
  box.replaceChildren(scatter({ width: box.clientWidth, height: box.clientWidth < 560 ? 300 : 360, points, xLog: m.log,
    xFmt: m.fmt, yFmt: (v) => pctAxis.format(v), xTitle: m.title, yTitle: "Weighted score", hint: m.hint,
    label: `Weighted score against ${m.title}` }));
}

function renderSuiteDots(sel, eff) {
  const box = $("#suite-dots");
  if (!box.offsetParent) return;
  const w = new Map(sel.map((id) => [id, weighted(eff.get(id))]));
  const suites = [...new Set(sel.flatMap((id) => Object.keys(w.get(id).suite)))]
    .sort((a, b) => (DATA.weights[b] ?? 1) - (DATA.weights[a] ?? 1) || a.localeCompare(b));
  const order = state.selected.filter((id) => sel.includes(id));
  const mk = (name, sub, f) => ({ label: name, sub, values: order.map((id) => {
    const v = f(id);
    return { v, color: colorOf(id), tip: `${label(BY_ID.get(id))}\n${name}: ${v == null ? "–" : pct.format(v)}` };
  }) });
  const hard = HARD();
  const rows = [
    mk("Weighted score", "all suites", (id) => w.get(id).total),
    mk("#hard tasks", "tagged hard", (id) => mean(eff.get(id).filter((r) => hard.has(r.task)).map((r) => r.score))),
    ...suites.map((s) => mk(s, `weight ×${DATA.weights[s] ?? 1}`, (id) => w.get(id).suite[s] ?? null)),
  ];
  const lo = Math.min(...rows.flatMap((r) => r.values.map((v) => v.v)).filter((v) => v != null));
  const domain = [Math.max(0, Math.floor((lo - 0.02) * 10) / 10), 1];
  box.replaceChildren(dotPlot({ width: box.clientWidth, rows, domain, fmt: (v) => pct0.format(v),
    label: "Score per suite for each selected run" }));
}

function renderSpeedCharts(sel, eff) {
  const wrap = $("#speed-charts");
  if (wrap.hidden) return;
  const order = state.selected.filter((id) => sel.includes(id));
  wrap.replaceChildren(...speedMetrics(eff).map(([name, unit, f, fmt, lower]) => {
    const vals = order.map((id) => [id, f(id)]);
    const max = Math.max(0, ...vals.map(([, v]) => v ?? 0));
    const baseV = state.base ? f(state.base) : null;
    const best = lower ? Math.min(...vals.map(([, v]) => v ?? Infinity)) : max;
    return h("figure", { class: "panel small" },
      h("figcaption", {}, name, h("span", { class: "dir" }, lower ? "lower is better" : "higher is better")),
      hbars(vals.map(([id, v]) => ({
        label: label(BY_ID.get(id)), color: colorOf(id), value: v,
        tip: `${label(BY_ID.get(id))}\n${name}: ${v == null ? "–" : fmt.format(v)} ${unit.replace(/, lower is better/, "")}` + (v === best && v != null ? "\nBest of the selected runs" : ""),
        extra: id !== state.base && baseV && v != null ? deltaEl(v / baseV - 1, "%", lower) : null,
      })), { max, fmt: (v) => fmt.format(v), compact: true }));
  }));
}

const DIST = {
  elapsed: { name: "Wall time", fmt: (v) => (v >= 10 ? `${num0.format(v)} s` : `${new Intl.NumberFormat(undefined, { maximumSignificantDigits: 2 }).format(v)} s`) },
  reasoning_tokens: { name: "Thinking tokens", fmt: (v) => (v >= 1000 ? `${num1.format(v / 1000)}K` : num0.format(v)) },
  completion_tokens: { name: "Output tokens", fmt: (v) => (v >= 1000 ? `${num1.format(v / 1000)}K` : num0.format(v)) },
  decode_tps: { name: "Decode", fmt: (v) => `${num0.format(v)} tok/s` },
  prompt_tokens: { name: "Prompt tokens", fmt: (v) => (v >= 1000 ? `${num0.format(v / 1000)}K` : num0.format(v)) },
  turns: { name: "Model requests", fmt: (v) => num0.format(v) },
};
function renderStrip(sel, eff) {
  const box = $("#strip");
  const key = state.distMetric, m = DIST[key];
  const order = state.selected.filter((id) => sel.includes(id));
  const rows = order.map((id) => ({
    label: label(BY_ID.get(id)), color: colorOf(id),
    values: eff.get(id).map((r) => ({
      v: r[key], full: r.score >= 1,
      tip: `${DATA.tasks[r.task]?.title ?? r.task}\n${r.task} · seed ${r.seed}\n${m.name}: ${r[key] == null ? "–" : m.fmt(r[key])}\nScore ${pct0.format(r.score)}${r.detail ? ` · ${trunc(String(r.detail), 70)}` : ""}`,
      pick: () => openAttempt(id, r.task, r.seed),
    })),
  }));
  box.replaceChildren(...stripPlot({ width: box.clientWidth, rows, fmt: m.fmt, label: `${m.name} of every attempt, per run`,
    keyFull: "full marks", keyLost: "lost points" }));
}

function renderCharts(sel, eff) {
  renderForest(sel, eff);
  renderScatter(sel, eff);
  renderSuiteDots(sel, eff);
  renderStrip(sel, eff);
}

function applyViews() {
  for (const el of document.querySelectorAll("[data-for]")) el.hidden = state.view[el.dataset.for] !== el.dataset.show;
  for (const fs of document.querySelectorAll("fieldset.view")) {
    const inp = fs.querySelector(`input[value="${state.view[fs.dataset.view]}"]`);
    if (inp) inp.checked = true;
  }
}
function saveViews() {
  try { localStorage.setItem(VIEW_KEY, JSON.stringify({ view: state.view, xMetric: state.xMetric, distMetric: state.distMetric, ctx: state.ctx })); } catch {}
}
function wireCharts() {
  try { Object.assign(state, JSON.parse(localStorage.getItem(VIEW_KEY) || "{}")); } catch {}
  state.view = { suites: "chart", speed: "chart", ...state.view };
  if (!X_METRICS[state.xMetric]) state.xMetric = "wall";
  if (!DIST[state.distMetric]) state.distMetric = "elapsed";
  $(`input[name="x-metric"][value="${state.xMetric}"]`).checked = true;
  $(`input[name="dist-metric"][value="${state.distMetric}"]`).checked = true;
  $("#show-ctx").checked = state.ctx;
  applyViews();
  const redraw = (f) => () => { saveViews(); if (lastSel?.length) f(lastSel, lastEff); };
  $("#x-metric").addEventListener("change", (e) => { state.xMetric = e.target.value; redraw(renderScatter)(); });
  $("#show-ctx").addEventListener("change", (e) => { state.ctx = e.target.checked; redraw(renderScatter)(); });
  $("#dist-metric").addEventListener("change", (e) => { state.distMetric = e.target.value; redraw(renderStrip)(); });
  for (const fs of document.querySelectorAll("fieldset.view")) {
    fs.addEventListener("change", (e) => {
      state.view[fs.dataset.view] = e.target.value;
      applyViews();
      saveViews();
      if (lastSel?.length) render();
    });
  }
  // charts are drawn at the real pixel width, so redraw them when the column changes size
  let lastW = 0, raf = 0;
  new ResizeObserver(() => {
    const w = $("#main").clientWidth;
    if (Math.abs(w - lastW) < 4) return;
    lastW = w;
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => { if (lastSel?.length) renderCharts(lastSel, lastEff); });
  }).observe($("#main"));
}

// ---------- task heatmap ----------
function heatStyle(v, mode, isBase) {
  if (v == null) return {};
  if (mode === "delta" && !isBase) {
    const k = Math.min(1, Math.abs(v));
    const pole = v >= 0 ? "var(--pos)" : "var(--neg)";
    return { "--bg": `color-mix(in oklab, ${pole} ${Math.round(k * 100)}%, var(--mid))`,
             "--fg": k > 0.55 ? "#fff" : "var(--ink)" };
  }
  if (mode === "delta") return { "--bg": "var(--mid)" };
  // colour measures the shortfall, so a perfect score is a quiet cell and failures stand out
  const miss = 1 - v;
  if (miss < 0.005) return { "--bg": "transparent", "--fg": "var(--ink-3)" };
  return { "--bg": `color-mix(in oklab, var(--miss) ${Math.round(12 + miss * 88)}%, var(--surface))`,
           "--fg": miss > 0.55 ? "var(--on-miss)" : "var(--ink)" };
}
function taskMatrix(sel, eff) {
  const per = new Map(); // task -> Map(runId -> {mean, rows})
  for (const id of sel) {
    for (const r of eff.get(id)) {
      if (!per.has(r.task)) per.set(r.task, new Map());
      const m = per.get(r.task);
      if (!m.has(id)) m.set(id, []);
      m.get(id).push(r);
    }
  }
  return [...per.entries()].map(([task, m]) => {
    const scores = sel.map((id) => (m.has(id) ? mean(m.get(id).map((r) => r.score)) : null));
    const present = scores.filter((s) => s != null);
    const info = DATA.tasks[task] || { title: task, suite: task.split(".")[0], tags: [] };
    return { task, info, m, scores, spread: present.length > 1 ? Math.max(...present) - Math.min(...present) : 0,
             minScore: present.length ? Math.min(...present) : 1 };
  });
}
function renderTasks(sel, eff) {
  const t = $("#tasks");
  t.replaceChildren();
  const q = state.q.trim().toLowerCase();
  let rows = taskMatrix(sel, eff).filter((r) =>
    (!state.suite || r.info.suite === state.suite) &&
    (!state.hard || r.info.tags.includes("hard")) &&
    (state.show !== "diff" || r.spread > 0.05) &&
    (state.show !== "fail" || r.minScore < 1) &&
    (!q || r.task.toLowerCase().includes(q) || r.info.title.toLowerCase().includes(q) ||
      [...r.m.values()].flat().some((x) => String(x.detail || "").toLowerCase().includes(q))));
  const baseIdx = sel.indexOf(state.base);

  const cols = [
    { key: "task", label: "Task", type: "text" },
    { key: "suite", label: "Suite", type: "text" },
    ...sel.map((id, i) => ({ key: `r${i}`, label: colHead(id), type: "number", runIdx: i })),
    ...(sel.length > 1 ? [{ key: "spread", label: "Spread", type: "number" }] : []),
  ];
  t.append(h("caption", { class: "sr-only" }, "Per-task scores, mean over seeds"));
  const headRow = h("tr");
  for (const c of cols) {
    const th = h("th", { scope: "col", "data-key": c.key, "data-type": c.type, class: c.runIdx != null || c.key === "spread" ? "num run-col" : null },
      h("button", { type: "button", command: "--sort", commandfor: "tasks", "aria-description": "Sortable" },
        c.label, sortIcon()));
    headRow.append(th);
  }
  t.append(h("thead", {}, headRow));
  const tb = h("tbody");
  for (const r of rows) {
    const tr = h("tr", {},
      h("th", { scope: "row", class: "task-cell", "data-value": r.task },
        h("span", { class: "task-title" }, r.info.title, r.info.tags.includes("hard") ? h("span", { class: "tag" }, "hard") : null),
        h("span", { class: "task-id" }, r.task)),
      h("td", { "data-value": r.info.suite }, r.info.suite));
    sel.forEach((id, i) => {
      const s = r.scores[i];
      if (s == null) { tr.append(h("td", { class: "na", "data-value": -1 }, "–")); return; }
      const isBase = i === baseIdx;
      const d = baseIdx >= 0 && r.scores[baseIdx] != null && !isBase ? s - r.scores[baseIdx] : null;
      const shown = state.mode === "delta" && !isBase ? d : s;
      const rowsHere = r.m.get(id);
      const nRev = rowsHere.filter((x) => x.reviewed).length;
      const text = state.mode === "delta" && !isBase ? (d == null ? "–" : fmtPts(d)) : pct0.format(s);
      tr.append(h("td", { class: "hc", "data-value": state.mode === "delta" && !isBase ? (d ?? -9) : s },
        h("button", { type: "button", class: "hbtn", style: heatStyle(shown, state.mode, isBase),
          "aria-label": `${label(BY_ID.get(id))}, ${r.task}: ${pct0.format(s)}${d != null ? `, ${fmtPts(d)} points against the baseline` : ""}. Open attempts`,
          onclick: () => openAttempt(id, r.task) },
          nRev ? h("span", { class: "rev", title: `You reviewed ${nRev} attempt${nRev > 1 ? "s" : ""}` }, "R") : null,
          h("span", {}, text))));
    });
    if (sel.length > 1) tr.append(h("td", { class: "num", "data-value": r.spread }, r.spread ? pct0.format(r.spread) : "–"));
    tb.append(tr);
  }
  t.append(tb);
  if (!rows.length) tb.append(h("tr", {}, h("td", { colspan: cols.length, class: "na", style: { "text-align": "start" } }, "No tasks match these filters.")));
  applySort(t);
  $("#tasks-foot").textContent = `${rows.length} task${rows.length === 1 ? "" : "s"} shown`;
  renderLegend();
}
function renderLegend() {
  const lg = $("#heat-legend");
  lg.replaceChildren();
  if (state.mode === "delta") {
    lg.append(h("span", {}, "Worse"),
      h("span", { class: "ramp", style: { background: "linear-gradient(90deg, var(--neg), var(--mid), var(--pos))" } }),
      h("span", {}, "Better than baseline"));
  } else {
    lg.append(h("span", {}, "100%"),
      h("span", { class: "ramp", style: { background: "linear-gradient(90deg, var(--surface), color-mix(in oklab, var(--miss) 12%, var(--surface)), var(--miss))", border: "1px solid var(--rule)" } }),
      h("span", {}, "0%"), h("span", { class: "muted" }, "· the deeper the colour, the further below full marks · R marks attempts you reviewed"));
  }
}
function sortIcon() {
  return h("svg:svg", { class: "sort", viewBox: "0 0 10 10", width: 10, height: 10, "aria-hidden": "true" },
    h("svg:path", { d: "M5 2v6M2 5l3 3 3-3", fill: "none", stroke: "currentColor", "stroke-width": 1.5, "stroke-linecap": "round", "stroke-linejoin": "round" }));
}
function sortRows(rows, index, type, dir) {
  const f = dir === "ascending" ? 1 : -1;
  const val = (row) => row.cells[index]?.dataset.value ?? row.cells[index]?.textContent.trim() ?? "";
  const cache = new Map(rows.map((r) => [r, val(r)]));
  return rows.sort((a, b) => f * (type === "number" ? cache.get(a) - cache.get(b) : collator.compare(cache.get(a), cache.get(b))));
}
function reorder(tbody, rows) {
  for (const r of rows) (tbody.moveBefore ? tbody.moveBefore(r, null) : tbody.append(r));
}
function applySort(table) {
  const s = sortState.get(table.id);
  if (!s) return;
  const th = [...table.tHead.rows[0].cells].find((c) => c.dataset.key === s.key);
  if (!th) return;
  th.setAttribute("aria-sort", s.dir);
  reorder(table.tBodies[0], sortRows([...table.tBodies[0].rows], th.cellIndex, th.dataset.type, s.dir));
}
function onSort(button) {
  const th = button.closest("th");
  const table = th.closest("table");
  const dir = th.getAttribute("aria-sort") === "ascending" ? "descending" : "ascending";
  for (const c of table.tHead.rows[0].cells) c.removeAttribute("aria-sort");
  th.setAttribute("aria-sort", dir);
  sortState.set(table.id, { key: th.dataset.key, dir });
  const rows = sortRows([...table.tBodies[0].rows], th.cellIndex, th.dataset.type, dir);
  reorder(table.tBodies[0], rows);
  announce(`Sorted by ${button.textContent.trim()}, ${dir}, ${rows.length} rows`);
}
function wireSorting(table) {
  table.addEventListener("command", (e) => { if (e.command === "--sort") onSort(e.source); });
  if (!("commandForElement" in HTMLButtonElement.prototype)) {
    table.addEventListener("click", (e) => {
      const b = e.target.closest('button[command="--sort"]');
      if (b) onSort(b);
    });
  }
}

// ---------- attempt dialog ----------
function loadFull(runId) {
  if (!fullRows.has(runId)) {
    fullRows.set(runId, fetch(`../results/${encodeURIComponent(runId)}/results.jsonl`)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.text(); })
      .then((t) => t.split("\n").filter(Boolean).map((l) => JSON.parse(l))));
  }
  return fullRows.get(runId);
}
function loadPrompts() {
  promptsP ??= fetch("data/prompts.json").then((r) => (r.ok ? r.json() : {})).catch(() => ({}));
  return promptsP;
}
let dlgCtx = null;
async function openAttempt(runId, task, seed, peerIds = null) {
  const dlg = $("#attempt");
  const run = BY_ID.get(runId);
  const info = DATA.tasks[task] || { title: task, suite: task.split(".")[0], tags: [] };
  const slim = run.rows.filter((r) => r.task === task).sort((a, b) => a.seed - b.seed);
  seed ??= (slim.find((r) => (r.score ?? 0) < 1) || slim[0])?.seed;
  dlgCtx = { runId, task, seed, peerIds };
  queueMicrotask(writeHash);

  const candidates = peerIds?.length ? peerIds : orderedSelection();
  const others = [...new Set([runId, ...candidates])].filter((id) => BY_ID.get(id)?.rows.some((r) => r.task === task));
  const runPick = others.length > 1
    ? h("select", { "aria-label": "Run", class: "run-pick", onchange: (e) => openAttempt(e.target.value, task, seed, peerIds) },
        others.map((id) => h("option", { value: id, selected: id === runId }, label(BY_ID.get(id)))))
    : label(run);
  $("#attempt-run").replaceChildren(runPick);
  $("#attempt-title").textContent = info.title;
  $("#attempt-id").textContent = `${task} · ${info.suite}${info.tags.length ? " · #" + info.tags.join(" #") : ""}`;

  const tabs = $("#seed-tabs");
  tabs.replaceChildren(...slim.map((r) => h("button", { type: "button", role: "tab", "aria-selected": String(r.seed === seed),
    tabindex: r.seed === seed ? "0" : "-1", onclick: () => openAttempt(runId, task, r.seed, peerIds),
    onkeydown: (e) => {
      const i = slim.findIndex((x) => x.seed === r.seed);
      const j = e.key === "ArrowRight" ? i + 1 : e.key === "ArrowLeft" ? i - 1 : null;
      if (j != null && slim[j]) { e.preventDefault(); openAttempt(runId, task, slim[j].seed, peerIds).then(() => tabs.children[j]?.focus()); }
    } },
    `Seed ${r.seed}`, h("span", { class: "muted" }, pct0.format(r.score ?? 0)))));

  const body = $("#attempt-body");
  body.replaceChildren(h("p", { class: "loading" }, "Loading the answer…"));
  if (!dlg.open) dlg.showModal();

  let rows, prompts;
  try { [rows, prompts] = await Promise.all([loadFull(runId), loadPrompts()]); }
  catch (e) {
    body.replaceChildren(h("p", {}, `Couldn't load results/${runId}/results.jsonl (${e.message}). Serve the repo with `,
      h("code", {}, "python3 -m rigbench dashboard"), " rather than opening the file directly."));
    return;
  }
  if (dlgCtx.runId !== runId || dlgCtx.task !== task || dlgCtx.seed !== seed) return; // a newer click won
  const r = rows.find((x) => x.task === task && x.seed === seed);
  if (!r) { body.replaceChildren(h("p", {}, "No attempt for this seed.")); return; }
  body.replaceChildren(...attemptView(run, r, prompts[`${task}|${seed}`]));
}
function badge(score) {
  const kind = score >= 1 ? "pass" : score > 0 ? "part" : "fail";
  const word = { pass: "Pass", part: "Partial", fail: "Fail" }[kind];
  const icon = { pass: "M4 8.5l2.5 2.5L12 5.5", part: "M4 8h8", fail: "M5 5l6 6M11 5l-6 6" }[kind];
  return h("span", { class: `badge ${kind}` },
    h("svg:svg", { viewBox: "0 0 16 16", width: 14, height: 14, "aria-hidden": "true" },
      h("svg:path", { d: icon, fill: "none", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round" })),
    `${word} · ${pct0.format(score)}`);
}
function attemptView(run, r, prompt) {
  const key = vKey(run.id, r.task, r.seed);
  const v = allVerdicts()[key] || {};
  const stat = (k, val) => (val == null || val === "" ? null : h("div", {}, h("dt", {}, k), h("dd", {}, val)));
  const out = [
    h("div", { class: "result-line" }, badge(r.score ?? 0), h("span", { class: "detail-text" }, r.detail || "")),
    h("dl", { class: "stats" },
      stat("Thinking tokens", r.reasoning_tokens != null ? num0.format(r.reasoning_tokens) : null),
      stat("Output tokens", r.completion_tokens != null ? num0.format(r.completion_tokens) : null),
      stat("Prompt tokens", r.prompt_tokens != null ? num0.format(r.prompt_tokens) : null),
      stat("Wall time", r.elapsed != null ? `${num1.format(r.elapsed)} s` : null),
      stat("First token", r.ttft != null ? `${num2.format(r.ttft)} s` : null),
      stat("First answer token", r.ttfat != null ? `${num2.format(r.ttfat)} s` : null),
      stat("Decode", r.decode_tps != null ? `${num0.format(r.decode_tps)} tok/s` : null),
      stat("Finish", r.finish),
      stat(isHarness(run) ? "Model requests · tool calls" : "Turns · tool calls", r.turns != null ? `${r.turns} · ${r.tool_calls ?? 0}` : null),
      stat("Cached prompt tokens", r.cached_tokens != null ? num0.format(r.cached_tokens) : null),
      stat("First prompt (harness overhead)", r.first_prompt_tokens != null ? num0.format(r.first_prompt_tokens) : null),
      stat("Largest prompt", r.max_prompt_tokens != null ? num0.format(r.max_prompt_tokens) : null),
      stat("Failed requests", r.request_errors ? String(r.request_errors) : null)),
    reviewBlock(key, v, r.score ?? 0),
  ];
  const files = run.files?.[`${r.task}-s${r.seed}`];
  if (files?.["workspace.diff"]) out.push(lazyFile("What the harness changed", files["workspace.diff"], true));
  const shot = run.shots?.[`${r.task}-s${r.seed}`];
  if (shot) out.push(h("div", { class: "block" }, h("h3", {}, "Screenshot"),
    h("img", { class: "shot", src: `../${shot}`, alt: `Last frame of the page the model wrote for ${r.task}, seed ${r.seed}`, loading: "lazy" })));
  out.push(h("div", { class: "block" }, h("h3", {}, "Answer"), h("pre", { class: "text" }, r.answer || "(empty)")));
  if (r.reasoning) out.push(h("details", { class: "block" }, h("summary", {}, `Thinking (${num0.format(r.reasoning.length)} characters)`),
    h("pre", { class: "text" }, r.reasoning)));
  if (Array.isArray(r.trace) && r.trace.length) out.push(h("details", { class: "block" },
    h("summary", {}, `Tool calls (${r.trace.length})`),
    h("div", { class: "trace" }, r.trace.map((c) => h("div", { class: "call" },
      h("b", {}, `${c.turn != null ? `turn ${c.turn} · ` : ""}${c.tool}`), `(${JSON.stringify(c.args ?? {})})\n→ `,
      trunc(typeof c.result === "string" ? c.result : JSON.stringify(c.result), 2000))))));
  for (const [name, title] of [["stdout.txt", "Harness output (stdout)"], ["stderr.txt", "Harness log (stderr)"]])
    if (files?.[name]) out.push(lazyFile(title, files[name]));
  out.push(h("details", { class: "block" }, h("summary", {}, "Prompt"),
    h("p", { class: "muted", style: { "font-size": "12px", "margin-block-end": "6px" } },
      "Rebuilt from the current task code with this seed, so it can differ from what the model saw if the task changed since the run."),
    h("pre", { class: "text" }, prompt || "(not available; rebuild with python3 -m rigbench dashboard)")));
  return out;
}
// a <details> that fetches its file the first time it opens
function lazyFile(title, path, open = false) {
  const pre = h("pre", { class: "text" }, "Loading…");
  const d = h("details", { class: "block", open }, h("summary", {}, title), pre);
  const load = () => {
    if (d.dataset.loaded) return;
    d.dataset.loaded = "1";
    fetch(`../${path}`).then((res) => (res.ok ? res.text() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((t) => { pre.textContent = t.trim() ? (t.length > 200_000 ? t.slice(-200_000) : t) : "(empty)"; })
      .catch((e) => { pre.textContent = `Couldn't load ${path} (${e.message}).`; });
  };
  d.addEventListener("toggle", () => { if (d.open) load(); });
  if (open) load();
  return d;
}
function reviewBlock(key, v, graderScore) {
  const saved = h("span", { class: "saved", "aria-live": "polite" }, v.at ? `Saved ${new Date(v.at).toLocaleString()}` : "");
  const note = h("textarea", { "aria-label": "Note", placeholder: "Why? (optional)" });
  note.value = v.note || "";
  const save = () => {
    const verdict = form.querySelector('input[name="verdict"]:checked')?.value || "";
    const val = verdict || note.value.trim() ? { verdict, note: note.value.trim(), at: new Date().toISOString(), grader: graderScore } : null;
    saveVerdict(key, val);
    saved.textContent = val ? "Saved" : "Cleared";
    updateVerdictCount();
    if (state.apply) render();
  };
  const opt = (value, text) => h("label", {}, h("input", { type: "radio", name: "verdict", value, checked: (v.verdict || "") === value }), text);
  const form = h("form", { class: "review", onsubmit: (e) => e.preventDefault(), onchange: save },
    h("fieldset", {}, h("legend", {}, "Your verdict"),
      opt("agree", "Grader is right"), opt("pass", "Should pass"), opt("fail", "Should fail"), opt("", "No verdict")),
    note, saved);
  note.addEventListener("change", save);
  return form;
}
function updateVerdictCount() {
  const n = Object.values(allVerdicts()).filter((v) => v && v.verdict && v.verdict !== "agree").length;
  const all = Object.values(allVerdicts()).filter((v) => v && v.verdict).length;
  $("#verdict-count").textContent = all ? `(${n} override${n === 1 ? "" : "s"} of ${all})` : "";
}

// ---------- theme toggle (two-state: system or the opposite of what's showing) ----------
function wireTheme() {
  const meta = $('meta[name="color-scheme"]');
  const sysDark = matchMedia("(prefers-color-scheme: dark)");
  $("#theme").addEventListener("click", () => {
    const stored = (() => { try { return localStorage.getItem("color-scheme"); } catch { return null; } })();
    const showing = stored ?? (sysDark.matches ? "dark" : "light");
    const target = showing === "dark" ? "light" : "dark";
    const system = sysDark.matches ? "dark" : "light";
    try { target === system ? localStorage.removeItem("color-scheme") : localStorage.setItem("color-scheme", target); } catch {}
    meta.content = target === system ? "light dark" : target;
  });
  addEventListener("storage", (e) => { if (e.key === "color-scheme") meta.content = e.newValue ?? "light dark"; });
}

// ---------- export / import verdicts ----------
function wireVerdictIO() {
  $("#export-verdicts").addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(allVerdicts(), null, 2) + "\n"], { type: "application/json" });
    const a = h("a", { href: URL.createObjectURL(blob), download: "verdicts.json" });
    a.click();
    URL.revokeObjectURL(a.href);
    announce("Exported verdicts.json. Commit it as reviews/verdicts.json to keep it with the repo.");
  });
  $("#import-verdicts").addEventListener("click", () => $("#import-file").click());
  $("#import-file").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    try {
      const incoming = JSON.parse(await f.text());
      const local = { ...localVerdicts(), ...incoming };
      localStorage.setItem(VERDICT_KEY, JSON.stringify(local));
      announce(`Imported ${Object.keys(incoming).length} verdicts`);
      updateVerdictCount();
      render();
    } catch (err) { announce(`Couldn't read that file: ${err.message}`); }
    e.target.value = "";
  });
  const box = $("#apply-verdicts");
  try { state.apply = localStorage.getItem(APPLY_KEY) === "1"; } catch {}
  box.checked = state.apply;
  box.addEventListener("change", () => {
    state.apply = box.checked;
    try { localStorage.setItem(APPLY_KEY, state.apply ? "1" : "0"); } catch {}
    render();
  });
}

// ---------- filters ----------
function wireFilters() {
  const suites = [...new Set(Object.values(DATA.tasks).map((t) => t.suite))].sort();
  $("#f-suite").append(...suites.map((s) => h("option", { value: s }, s)));
  $("#filters").addEventListener("input", (e) => {
    const f = e.currentTarget;
    state.q = $("#f-search").value;
    state.suite = $("#f-suite").value;
    state.hard = $("#f-hard").checked;
    state.show = f.querySelector('input[name="f-show"]:checked').value;
    state.mode = f.querySelector('input[name="f-mode"]:checked').value;
    if (e.target.id === "f-search") { clearTimeout(wireFilters.t); wireFilters.t = setTimeout(renderTasksOnly, 120); }
    else renderTasksOnly();
  });
}
let lastEff = null, lastSel = null;
function renderTasksOnly() { if (lastSel?.length) renderTasks(lastSel, lastEff); }

// ---------- render ----------
function reportApi() {
  return { DATA, runs: fullTaskRuns(), allRuns: RUNS.filter((r) => !isHarness(r)), rowsOf, weighted, paired, mean, median,
    applied: state.apply, openCompare };
}
function harnessApi() {
  return {
    DATA, runs: RUNS.filter(isHarness), model: state.harnessModel,
    setModel: (m) => { state.harnessModel = m; writeHash(); render(); },
    rowsOf, mean, median, openAttempt, openCompare, rerender: render,
  };
}
// jump from the report into the comparison: the given runs (plus the leader, as baseline) and a task filter
function openCompare(ids, filter = {}, { leader: withLeader = true } = {}) {
  const leader = withLeader ? fullTaskRuns().map((r) => ({ id: r.id, t: weighted(rowsOf(r)).total }))
    .sort((a, b) => b.t - a.t)[0]?.id : null;
  const pick = [...new Set([leader, ...ids].filter(Boolean))].slice(0, MAX_RUNS);
  state.selected = pick;
  state.base = pick[0];
  state.suite = filter.suite ?? "";
  state.hard = !!filter.hard;
  state.show = "all";
  $("#f-suite").value = state.suite;
  $("#f-hard").checked = state.hard;
  $('input[name="f-show"][value="all"]').checked = true;
  state.page = "compare";
  update();
  requestAnimationFrame(() => $("#tasks-sec").scrollIntoView({ block: "start" }));
}
function applyPage() {
  $("#report").hidden = state.page !== "report";
  $("#harness").hidden = state.page !== "harness";
  $("#compare").hidden = state.page !== "compare";
  for (const a of document.querySelectorAll(".views a")) {
    if (a.dataset.view === state.page) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
}
function render() {
  applyPage();
  if (state.page === "report") { renderReport($("#report"), reportApi()); return; }
  if (state.page === "harness") { renderHarness($("#harness"), harnessApi()); return; }
  const sel = orderedSelection();
  const has = sel.length > 0;
  $("#empty").hidden = has;
  for (const s of document.querySelectorAll("#main > section, #main > .keybar")) s.hidden = !has;
  if (!has) return;
  const eff = new Map(sel.map((id) => [id, rowsOf(BY_ID.get(id))]));
  lastEff = eff; lastSel = sel;
  renderKey(sel);
  renderOverview(sel, eff);
  renderCharts(sel, eff);
  renderSummary(sel, eff);
  renderSpeed(sel, eff);
  renderSpeedCharts(sel, eff);
  renderTasks(sel, eff);
}
function update() {
  writeHash();
  renderRunList();
  render();
}

async function main() {
  let res;
  try { res = await fetch("data/runs.json"); } catch {}
  if (!res?.ok) {
    $("#main").replaceChildren(h("p", { class: "empty" }, "No data yet. From the repo root run ",
      h("code", {}, "python3 -m rigbench dashboard"), ", which builds dashboard/data and serves this page."));
    return;
  }
  DATA = await res.json();
  RUNS = [...DATA.runs].sort((a, b) => started(b).localeCompare(started(a)) || a.id.localeCompare(b.id));
  BY_ID = new Map(RUNS.map((r) => [r.id, r]));
  $("#profile-name").textContent = DATA.profile;

  const m = RUNS[0]?.meta.machine;
  if (m) {
    const [gpu, mib] = (m.gpu || "").split(",").map((x) => x.trim());
    const vram = mib && /MiB/.test(mib) ? `${Math.round(parseInt(mib) / 1024)} GB` : mib;
    $("#machine").textContent = [gpu?.replace(/^NVIDIA (GeForce )?/, ""), vram, m.ram_gib && `${Math.round(m.ram_gib)} GB RAM`]
      .filter(Boolean).join(" · ");
  }

  $("#tab-harness").hidden = !RUNS.some(isHarness);
  for (const a of document.querySelectorAll(".views a")) {
    a.addEventListener("click", (e) => {
      e.preventDefault();
      if (state.page === a.dataset.view) return;
      state.page = a.dataset.view;
      update();
      scrollTo({ top: 0 });
    });
  }
  if (!readHash()) {
    // default: the five newest runs that ran the full task set, the newest as the baseline
    const full = fullTaskRuns();
    const pick = (full.length >= 2 ? full : RUNS).slice(0, 5);
    state.selected = pick.map((r) => r.id);
    state.base = pick[0]?.id ?? null;
  }
  wireTooltips();
  wireCharts();
  wireTheme();
  wireVerdictIO();
  wireFilters();
  wireSorting($("#tasks"));
  updateVerdictCount();
  $("#attempt").addEventListener("close", () => { dlgCtx = null; writeHash(); });
  addEventListener("hashchange", () => { readHash(); renderRunList(); render(); });
  const deep = new URLSearchParams(location.hash.slice(1)).get("attempt");
  update();
  if (deep) {
    const [rid, task, seed] = deep.split("|");
    if (BY_ID.has(rid) && task) {
      if (state.page === "report") { state.page = "compare"; update(); }
      openAttempt(rid, task, seed ? Number(seed) : undefined);
    }
  }
}
main();
