// The report view: a one-page summary of every full run, laid out like a write-up. Everything
// here is derived from data/runs.json, so it stays current as runs are added.

import { h } from "./charts.js";

const pct1 = new Intl.NumberFormat(undefined, { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
const pct0 = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 0 });
const int = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
const num1 = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });

const SUITE_NAMES = {
  agentic: "Agentic tool use", code: "Write code", shell: "Shell one-liners", reasoning: "Reasoning puzzles",
  longctx: "Long context", instruct: "Following instructions", structured: "Structured output",
  creative: "Creative code", refusal: "Answers, doesn't refuse",
};
const suiteName = (s) => SUITE_NAMES[s] ?? s;
const PALETTE = 8;

// ---------- naming ----------
const QUANT_RE = /(?:^|[-_.\s@])(NVFP4|MXFP4|MXFP8|FP8|BF16|W4A8|IQ\d_?[A-Z]{1,3}|IQ\dR|STQ-[\d.]+bpw|Q\d_K(?:_[A-Z]{1,2})?|Q\d_\d)(?=$|[-_.\s@])/i;
function quantOf(meta) {
  for (const src of [meta.notes?.pack, meta.model, meta.label]) {
    const m = src && String(src).match(QUANT_RE);
    if (m) return m[1].replace(/^STQ-/i, "STQ ").replace(/^(nvfp4|mxfp4|mxfp8|fp8|bf16|w4a8)$/i, (x) => x.toUpperCase());
  }
  return "";
}
function modelName(meta) {
  return String(meta.model || meta.label || "?")
    .replace(/-(NVFP4|MXFP4|MXFP8|FP8|BF16|IQ\w+|Q\d\w*)$/i, "")
    .replace(/-/g, " ")
    .replace(/(\d+B) (A\d+B)/, "$1-$2");
}
function configBits(meta) {
  const n = meta.notes || {};
  const effort = n.effort || (meta.effort && meta.effort !== "server default" ? meta.effort : "");
  const k = (v) => `${num1.format(+v / 1000)}K`;
  return [
    effort && `effort ${effort}`,
    n.kv && `kv ${n.kv}`,
    n.budget && `think ${k(n.budget)}`,
    n.max_tokens && `cap ${k(n.max_tokens)}`,
  ].filter(Boolean);
}
const engineOf = (meta) => (meta.notes?.engine || "").replace(/^basalt-/, "");

// ---------- small formatters ----------
function dur(s) {
  if (s == null || !Number.isFinite(s)) return "–";
  s = Math.round(s);
  if (s < 600) return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}
const parseTime = (t) => (t ? Date.parse(String(t).replace(/([+-]\d\d)(\d\d)$/, "$1:$2")) : NaN);
const pts = (d) => `${num1.format(Math.abs(d * 100))} pt${Math.abs(d * 100) === 1 ? "" : "s"}`;
const listJoin = (xs) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`);
const sum = (xs) => xs.reduce((a, b) => a + (b || 0), 0);
const sw = (color) => h("i", { class: "sw", style: { "--c": color }, "aria-hidden": "true" });

function icon(kind) {
  const d = kind === "good" ? "M5 8.3l2 2L11 6" : "M8 4.6v4.2M8 11.2v.2";
  return h("svg:svg", { class: `rp-icon ${kind}`, viewBox: "0 0 16 16", width: 16, height: 16, "aria-hidden": "true" },
    h("svg:circle", { cx: 8, cy: 8, r: 7.5 }),
    h("svg:path", { d, fill: "none", stroke: "#fff", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round" }));
}

// ---------- model the runs ----------
function analyse(api) {
  const { DATA, runs, rowsOf, weighted, mean, median } = api;
  const hard = new Set(Object.entries(DATA.tasks).filter(([, t]) => t.tags.includes("hard")).map(([k]) => k));

  const R = runs.map((run) => {
    const rows = rowsOf(run);
    const w = weighted(rows);
    const byTask = new Map();
    for (const r of rows) (byTask.get(r.task) ?? byTask.set(r.task, []).get(r.task)).push(r);
    const taskScore = new Map([...byTask].map(([t, rs]) => [t, mean(rs.map((r) => r.score))]));
    const t0 = parseTime(run.meta.started), t1 = parseTime(run.meta.finished);
    return {
      run, id: run.id, meta: run.meta, rows, total: w.total, suite: w.suite, byTask, taskScore,
      hard: mean(rows.filter((r) => hard.has(r.task)).map((r) => r.score)),
      name: modelName(run.meta), quant: quantOf(run.meta), config: configBits(run.meta),
      tokens: sum(rows.map((r) => r.completion_tokens)),
      thinking: sum(rows.map((r) => r.reasoning_tokens)),
      wall: t1 > t0 ? (t1 - t0) / 1000 : sum(rows.map((r) => r.elapsed)) / (run.meta.concurrency || 1),
      conc: run.meta.concurrency || 1,
      medElapsed: median(rows.map((r) => r.elapsed)),
      medDecode: median(rows.map((r) => r.decode_tps)),
      truncated: rows.filter((r) => r.finish === "length").length,
      seeds: [...new Set(rows.map((r) => r.seed))].length,
    };
  }).sort((a, b) => (b.total ?? -1) - (a.total ?? -1));
  const maxSeeds = Math.max(1, ...R.map((r) => r.seeds));
  for (const r of R) {
    r.wallPerAttempt = r.rows.length ? r.wall / r.rows.length : r.wall;
    r.tokensPerAttempt = r.rows.length ? r.tokens / r.rows.length : r.tokens;
    if (r.seeds < maxSeeds) r.config.push(`${r.seeds} seed${r.seeds === 1 ? "" : "s"}`);
  }

  // runs that would read the same get their engine build to tell them apart
  const sig = (r) => `${r.name}|${r.quant}|${r.config.join(",")}`;
  const counts = new Map();
  for (const r of R) counts.set(sig(r), (counts.get(sig(r)) ?? 0) + 1);
  for (const r of R) if (counts.get(sig(r)) > 1 && engineOf(r.meta)) r.config.push(`engine ${engineOf(r.meta).slice(0, 7)}`);
  for (const r of R) r.sub = [r.quant, ...r.config].filter(Boolean).join(" · ");

  // models in order of their best run; runs of one model share a hue, darker or lighter per variant
  const groups = [];
  for (const r of R) {
    let g = groups.find((x) => x.name === r.name);
    if (!g) groups.push((g = { name: r.name, runs: [], hue: `var(--m${groups.length % PALETTE})` }));
    g.runs.push(r);
  }
  for (const g of groups) {
    g.runs.forEach((r, i) => {
      r.color = i === 0 ? g.hue
        : i % 2 ? `color-mix(in oklab, ${g.hue} ${Math.max(45, 78 - 12 * (i >> 1))}%, var(--ink))`
        : `color-mix(in oklab, ${g.hue} ${Math.max(40, 62 - 12 * ((i >> 1) - 1))}%, var(--surface))`;
      r.group = g;
    });
    g.best = g.runs[0];
    g.quants = [...new Set(g.runs.map((r) => r.quant).filter(Boolean))];
    // per task, the best this model managed in any run
    g.taskBest = new Map();
    for (const r of g.runs) for (const [t, s] of r.taskScore) g.taskBest.set(t, Math.max(g.taskBest.get(t) ?? 0, s ?? 0));
  }
  const suites = [...new Set(R.flatMap((r) => Object.keys(r.suite)))]
    .sort((a, b) => (DATA.weights[b] ?? 1) - (DATA.weights[a] ?? 1) || a.localeCompare(b));
  const tasksIn = (s) => Object.values(DATA.tasks).filter((t) => t.suite === s).length;
  return { R, groups, suites, hard, tasksIn };
}

// ---------- sections ----------
function headline(api, A) {
  const { DATA } = api;
  const nTasks = new Set(A.R.flatMap((r) => [...r.taskScore.keys()])).size;
  const minSeeds = Math.min(...A.R.map((r) => r.seeds)), maxSeeds = Math.max(...A.R.map((r) => r.seeds));
  const seedTxt = minSeeds === maxSeeds
    ? `${maxSeeds} seeded variant${maxSeeds === 1 ? "" : "s"} each`
    : `up to ${maxSeeds} seeded variants each`;
  const m = A.R[0]?.meta.machine || {};
  const [gpu, mib] = (m.gpu || "").split(",").map((x) => x.trim());
  const vram = mib && /MiB/.test(mib) ? `${Math.round(parseInt(mib) / 1024)} GB` : "";
  const rig = [gpu?.replace(/^NVIDIA (GeForce )?/, ""), vram].filter(Boolean).join(" ");
  return h("header", { class: "rp-head" },
    h("h1", {}, rig ? `Which local model should run on the ${rig}?` : "Which local model should run on this rig?"),
    h("p", {}, `${A.R.length} runs of ${A.groups.length} model${A.groups.length === 1 ? "" : "s"} on ${nTasks} tasks from real work, ` +
      `${seedTxt}: ${listJoin(A.suites.map((s) => suiteName(s).toLowerCase()))}.`),
    h("p", {}, "Every answer is graded by code: hidden tests, simulated environments, exact answers. No LLM judge." +
      (api.applied ? " Your own verdicts replace the grader's where you overrode it." : "")));
}

function heroAndRanking(api, A) {
  const [top, second] = A.R;
  const hero = h("div", { class: "rp-card rp-hero" },
    h("p", { class: "rp-label" }, "Best overall score"),
    h("p", { class: "rp-big" }, pct1.format(top.total)),
    h("p", { class: "rp-who" }, sw(top.color), h("span", {}, h("b", {}, `${top.name}`), top.sub ? ` · ${top.sub}` : "")));
  if (second) {
    const p = api.paired(top.rows, second.rows);
    const gap = top.total - second.total;
    const noise = p && p.lo <= 0 && p.hi >= 0;
    const speed = second.medElapsed && top.medElapsed ? second.medElapsed / top.medElapsed : null;
    const speedTxt = speed == null ? "" : speed >= 1.15 ? `, ${num1.format(speed)}× slower per task`
      : speed <= 1 / 1.15 ? `, ${num1.format(1 / speed)}× faster per task` : ", about as fast per task";
    hero.append(h("hr"),
      h("p", { class: "rp-mid" }, pct1.format(second.total)),
      h("p", { class: "rp-who small" }, sw(second.color),
        h("span", {}, `${second.name}${second.sub ? ` · ${second.sub}` : ""}: ${pts(gap)} behind` +
          (p ? (noise ? ", inside the noise" : ", a real gap") : "") + speedTxt)));
  }
  const rank = h("figure", { class: "rp-card rp-rank" },
    h("h2", {}, "Overall score"),
    h("p", { class: "rp-sub" }, `Weighted by the ${api.DATA.profile} profile: ${A.suites.map((s) => `${s} ×${api.DATA.weights[s] ?? 1}`).join(", ")}.`),
    h("ol", { class: "rp-bars" }, A.R.map((r, i) => h("li", {
        "data-tip": `${r.name}${r.sub ? ` · ${r.sub}` : ""}\nWeighted score ${pct1.format(r.total)}\nHard tier ${r.hard == null ? "–" : pct1.format(r.hard)}\n${r.run.id}`,
        tabindex: "0", style: { "--c": r.color } },
      h("span", { class: "rp-n" }, i + 1),
      h("span", { class: "rp-name" }, h("b", {}, r.name), r.sub ? h("span", {}, ` · ${r.sub}`) : null),
      h("span", { class: "rp-track" }, h("span", { class: "rp-fill", style: { "--v": Math.max(0, r.total ?? 0) } }),
        h("span", { class: "rp-val" }, pct1.format(r.total)))))));
  return h("section", { class: "rp-top", "aria-label": "Overall" }, hero, rank);
}

function heatmap(api, A) {
  const cols = [...A.suites.map((s) => ({ key: s, name: suiteName(s), sub: `${A.tasksIn(s)} tasks · ×${api.DATA.weights[s] ?? 1}`, get: (r) => r.suite[s] })),
    ...(A.hard.size ? [{ key: "#hard", name: "Hard tier", sub: `${A.hard.size} tasks`, get: (r) => r.hard }] : [])];
  const best = cols.map((c) => Math.max(...A.R.map((r) => c.get(r) ?? -1)));
  // the ramp spans the scores actually present, so 60% and 95% don't look alike when nothing scores below 50%
  const all = A.R.flatMap((r) => cols.map((c) => c.get(r))).filter((v) => v != null);
  const lo = Math.min(0.5, Math.floor(Math.min(...all) * 10) / 10);
  const cell = (v) => (v == null ? {} : {
    "--bg": `color-mix(in oklab, var(--heat) ${Math.round(8 + Math.max(0, (v - lo) / (1 - lo)) * 70)}%, var(--surface))` });
  const weakest = (r, suite) => {
    const ts = [...r.taskScore].filter(([t]) => (suite === "#hard" ? A.hard.has(t) : api.DATA.tasks[t]?.suite === suite))
      .sort((a, b) => a[1] - b[1]);
    return ts.filter(([, s]) => s < 1).slice(0, 3).map(([t, s]) => `${api.DATA.tasks[t]?.title ?? t}: ${pct0.format(s)}`);
  };
  const table = h("table", { class: "rp-heat" },
    h("caption", { class: "sr-only" }, "Mean score per suite for every run; the best in each column is outlined"),
    h("thead", {}, h("tr", {}, h("th", { scope: "col" }, h("span", { class: "sr-only" }, "Run")),
      cols.map((c) => h("th", { scope: "col" }, h("span", { class: "rp-col" }, c.name), h("span", { class: "rp-colsub" }, c.sub))))),
    h("tbody", {}, A.R.map((r) => h("tr", {},
      h("th", { scope: "row" }, h("span", { class: "rp-name" }, sw(r.color), h("span", {}, h("b", {}, r.name), r.sub ? h("span", {}, ` · ${r.sub}`) : null))),
      cols.map((c, j) => {
        const v = c.get(r);
        if (v == null) return h("td", { class: "na" }, "–");
        const isBest = v >= best[j] - 0.0005;
        const weak = weakest(r, c.key);
        return h("td", {}, h("button", {
          type: "button", class: `rp-cell${isBest ? " best" : ""}`, style: cell(v),
          "data-tip": `${r.name}${r.sub ? ` · ${r.sub}` : ""}\n${c.name}: ${pct1.format(v)}${isBest ? " (best)" : ""}\n` +
            (weak.length ? `Lost points on:\n${weak.join("\n")}` : "Full marks on every task") + "\nClick to open these tasks in Compare",
          "aria-label": `${r.name} ${r.sub}, ${c.name}: ${pct0.format(v)}${isBest ? ", best in column" : ""}. Open in Compare`,
          onclick: () => api.openCompare([r.id], c.key === "#hard" ? { hard: true } : { suite: c.key }),
        }, pct0.format(v)));
      })))));
  return h("section", { class: "rp-card", "aria-labelledby": "rp-heat-title" },
    h("h2", { id: "rp-heat-title" }, "Score by suite"),
    h("p", { class: "rp-sub" }, "Darker is higher. Outlined is the best in the suite. Click a cell to read those answers."),
    h("div", { class: "rp-scroll", role: "region", "aria-labelledby": "rp-heat-title", tabindex: "0" }, table));
}

function modelCards(api, A) {
  const { DATA, median } = api;
  const others = (g) => A.groups.filter((x) => x !== g);
  const fieldMed = Object.fromEntries(A.suites.map((s) => [s, median(A.groups.map((g) => g.best.suite[s]))]));
  const fieldBest = Object.fromEntries(A.suites.map((s) => [s, Math.max(...A.R.map((r) => r.suite[s] ?? 0))]));
  const fastestWall = Math.min(...A.groups.map((g) => Math.min(...g.runs.map((r) => r.wallPerAttempt))));
  const slowestWall = Math.max(...A.groups.map((g) => Math.max(...g.runs.map((r) => r.wallPerAttempt))));
  const fieldMedElapsed = median(A.R.map((r) => r.medElapsed));
  const bestDecode = Math.max(...A.R.map((r) => r.medDecode ?? 0));
  const bestHard = Math.max(...A.R.map((r) => r.hard ?? 0));
  const title = (t) => DATA.tasks[t]?.title ?? t;
  const titles = (ts, n = 2) => ts.slice(0, n).map(title).join("; ") + (ts.length > n ? ` and ${ts.length - n} more` : "");

  return A.groups.map((g) => {
    const b = g.best, good = [], bad = [];
    const lead = A.suites.filter((s) => (b.suite[s] ?? 0) >= fieldBest[s] - 0.0005);
    if (lead.length) good.push(`Best in field on ${listJoin(lead.slice(0, 3).map((s) => `${suiteName(s).toLowerCase()} (${pct0.format(b.suite[s])})`))}${lead.length > 3 ? ` and ${lead.length - 3} more` : ""}`);
    const strong = A.suites.filter((s) => !lead.includes(s) && (b.suite[s] ?? 0) - fieldMed[s] >= 0.05)
      .sort((x, y) => (b.suite[y] - fieldMed[y]) - (b.suite[x] - fieldMed[x]));
    for (const s of strong.slice(0, lead.length ? 1 : 2)) good.push(`Strong on ${suiteName(s).toLowerCase()}: ${pct0.format(b.suite[s])} against a field median of ${pct0.format(fieldMed[s])}`);
    if (b.hard != null && b.hard >= bestHard - 0.0005 && A.groups.length > 1) good.push(`Top hard-tier score (${pct0.format(b.hard)})`);
    const unique = [...g.taskBest].filter(([t, s]) => s >= 1 && others(g).every((o) => (o.taskBest.get(t) ?? 0) < 1)).map(([t]) => t);
    if (unique.length && A.groups.length > 1) good.push(`Only model to fully solve ${titles(unique)}`);
    const gFast = g.runs.reduce((a, r) => (r.wallPerAttempt < a.wallPerAttempt ? r : a), g.runs[0]);
    if (gFast.wallPerAttempt <= fastestWall + 1e-6 && A.groups.length > 1) good.push(`Fastest throughput: ${num1.format(gFast.wallPerAttempt)} s/attempt (${dur(gFast.wall)} over ${gFast.rows.length})`);
    else if (b.medDecode && b.medDecode >= bestDecode && A.groups.length > 1) good.push(`Fastest decode in tasks: ${int.format(b.medDecode)} tok/s median`);

    const weak = A.suites.filter((s) => (b.suite[s] ?? 1) - fieldMed[s] <= -0.05)
      .sort((x, y) => (b.suite[x] - fieldMed[x]) - (b.suite[y] - fieldMed[y]));
    for (const s of weak.slice(0, 2)) bad.push(`Weak on ${suiteName(s).toLowerCase()}: ${pct0.format(b.suite[s])} against a field median of ${pct0.format(fieldMed[s])}`);
    const misses = [...g.taskBest].filter(([t, s]) => s <= 0 && others(g).length &&
      others(g).filter((o) => (o.taskBest.get(t) ?? 0) >= 1).length >= Math.max(1, Math.ceil(others(g).length * 0.6))).map(([t]) => t);
    if (misses.length) bad.push(`Scores zero on ${titles(misses)}, which most other models solve`);
    const trunc = sum(g.runs.map((r) => r.truncated)), att = sum(g.runs.map((r) => r.rows.length));
    if (trunc) bad.push(`${trunc} of ${att} attempts hit the output limit before answering`);
    const flaky = [...b.byTask.values()].filter((rs) => rs.length > 1 && Math.max(...rs.map((r) => r.score)) >= 1 && Math.min(...rs.map((r) => r.score)) <= 0.5).length;
    if (flaky >= 4) bad.push(`Inconsistent across seeds: ${flaky} tasks pass on one variant and fail another`);
    const gSlow = g.runs.reduce((a, r) => (r.wallPerAttempt > a.wallPerAttempt ? r : a), g.runs[0]);
    if (gSlow.wallPerAttempt >= slowestWall - 1e-6 && A.groups.length > 1) bad.push(`Slowest throughput: ${num1.format(gSlow.wallPerAttempt)} s/attempt (${dur(gSlow.wall)} over ${gSlow.rows.length})`);
    else if (b.medElapsed && fieldMedElapsed && b.medElapsed >= 2 * fieldMedElapsed) bad.push(`Slow: median ${num1.format(b.medElapsed)} s per task, ${num1.format(b.medElapsed / fieldMedElapsed)}× the field`);
    if (g.runs.length > 1) {
      const lo = Math.min(...g.runs.map((r) => r.total)), hi = Math.max(...g.runs.map((r) => r.total));
      if (hi - lo >= 0.02) bad.push(`Its ${g.runs.length} configs land ${pts(hi - lo)} apart (${pct1.format(lo)} to ${pct1.format(hi)})`);
    }
    if (!good.length) good.push(`Overall ${pct1.format(b.total)}, without leading the field in any suite`);
    if (!bad.length) bad.push("No suite more than 5 points under the field median");

    const list = (items) => h("ul", {}, items.slice(0, 4).map((t) => h("li", {}, t)));
    return h("article", { class: "rp-card rp-model" },
      h("h3", {}, h("span", { class: "rp-sws" }, g.runs.map((r) => sw(r.color))),
        h("span", {}, g.name, g.quants.length ? ` · ${g.quants.join(" / ")}` : "")),
      h("h4", { class: "good" }, icon("good"), "Strengths"), list(good),
      h("h4", { class: "bad" }, icon("bad"), "Watch out for"), list(bad));
  });
}

function costCharts(api, A) {
  const chart = (id, title, sub, val, fmt, tip) => {
    const max = Math.max(...A.R.map(val));
    return h("figure", { class: "rp-card", "aria-labelledby": id },
      h("h2", { id }, title), h("p", { class: "rp-sub" }, sub),
      h("ol", { class: "rp-bars small" }, A.R.map((r) => h("li", { style: { "--c": r.color }, tabindex: "0",
          "data-tip": `${r.name}${r.sub ? ` · ${r.sub}` : ""}\n${title}: ${fmt(val(r), r)}${tip ? `\n${tip(r)}` : ""}` },
        h("span", { class: "rp-name" }, h("b", {}, r.name), r.sub ? h("span", {}, ` · ${r.sub}`) : null),
        h("span", { class: "rp-track" }, h("span", { class: "rp-fill", style: { "--v": max ? val(r) / max : 0 } }),
          h("span", { class: "rp-val" }, fmt(val(r), r)))))));
  };
  return h("section", { class: "rp-duo", "aria-label": "Cost" },
    chart("rp-tok", "Output tokens per attempt", "Mean completion tokens per attempt, thinking included (normalized across seed counts).",
      (r) => r.tokensPerAttempt, (v) => int.format(v), (r) => `${int.format(r.tokens)} total across ${r.rows.length} attempts`),
    chart("rp-time", "Wall time per attempt", "Mean wall clock per attempt at each run's concurrency (×).",
      (r) => r.wallPerAttempt, (v, r) => `${num1.format(v)} s · ${r.conc}×`, (r) => `${dur(r.wall)} total across ${r.rows.length} attempts`));
}

function modelsTested(api, A) {
  const ctx = (v) => (v ? `${int.format(+v / 1024)}K context` : null);
  return h("section", { class: "rp-card", "aria-labelledby": "rp-models-title" },
    h("h2", { id: "rp-models-title" }, "Models tested"),
    h("div", { class: "rp-models" }, A.groups.map((g) => h("div", { class: "rp-mt" },
      h("h3", {}, h("span", { class: "rp-sws" }, g.runs.map((r) => sw(r.color))), h("span", {}, g.name, g.quants.length ? ` · ${g.quants.join(" / ")}` : "")),
      g.runs.map((r) => {
        const n = r.meta.notes || {};
        return h("div", { class: "rp-mt-run" },
          h("p", { class: "rp-mono" }, n.pack || r.meta.model),
          h("p", {}, [engineOf(r.meta) && `engine ${engineOf(r.meta).slice(0, 10)}`, n.kv && `kv ${n.kv}`, ctx(n.ctx),
            ...r.config.filter((c) => !c.startsWith("kv ") && !c.startsWith("engine ")), `${r.conc} concurrent`].filter(Boolean).join(" · ")),
          h("p", { class: "rp-faint" }, r.run.id));
      })))));
}

function method(api, A) {
  const m = A.R[0]?.meta.machine || {};
  const [gpu, mib] = (m.gpu || "").split(",").map((x) => x.trim());
  const vram = mib && /MiB/.test(mib) ? `${Math.round(parseInt(mib) / 1024)} GB` : "";
  const rig = [[gpu, vram].filter(Boolean).join(" "), m.ram_gib && `${Math.round(m.ram_gib)} GB RAM`].filter(Boolean).join(" with ");
  const partial = api.allRuns.length - A.R.length;
  return h("footer", { class: "rp-foot" },
    h("p", {}, `Run on ${rig || "one machine"}. Each run sends the same seeded prompts with each server's default sampling and no system prompt. ` +
      "Code runs against hidden tests in a sandbox, shell commands run on fixture files, agentic tasks are graded on the end state of a simulated environment, " +
      "and creative pages run in headless Chromium. Suite scores are the mean over tasks and seeds; the overall score weights suites by the profile above. " +
      "Times are wall clock at the concurrency shown, not single-request speed, and include any pauses if a run was resumed. " +
      `A gap of a few points is often noise: the Compare tab puts a 95% interval on every difference.` +
      (partial ? ` ${partial} partial run${partial === 1 ? " is" : "s are"} left out here and can be opened in Compare.` : "")));
}

export function renderReport(root, api) {
  if (!api.runs.length) {
    root.replaceChildren(h("p", { class: "empty" }, "No complete runs yet. Run python3 -m rigbench run, then rebuild the dashboard."));
    return;
  }
  const A = analyse(api);
  root.replaceChildren(
    headline(api, A),
    heroAndRanking(api, A),
    heatmap(api, A),
    h("section", { class: "rp-cards", "aria-label": "Strengths and weaknesses by model" }, modelCards(api, A)),
    costCharts(api, A),
    modelsTested(api, A),
    method(api, A));
}
