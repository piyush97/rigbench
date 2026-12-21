// The harness view: one model, many agent harnesses (Pi, Claude Code, OpenCode ...), on the same workspace tasks.
// Everything comes from the harness runs in data/runs.json (meta.kind === "harness").

import { h } from "./charts.js";

const pct0 = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 0 });
const pct1 = new Intl.NumberFormat(undefined, { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
const int = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
const num1 = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const tok = (v) => (v == null ? "–" : v >= 10_000 ? `${int.format(v / 1000)}K` : v >= 1000 ? `${num1.format(v / 1000)}K` : int.format(v));
const secs = (v) => (v == null ? "–" : v >= 100 ? `${int.format(v)} s` : `${num1.format(v)} s`);
const sum = (xs) => xs.reduce((a, b) => a + (b || 0), 0);
const listJoin = (xs) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`);
const sw = (color) => h("i", { class: "sw", style: { "--c": color }, "aria-hidden": "true" });

// a fixed hue per harness, so colours don't move when runs are added
const ORDER = ["pi", "claude", "opencode", "freehand", "muse", "codex", "crush", "qwen", "hermes", "t3"];
const colorFor = (name) => {
  const i = ORDER.includes(name) ? ORDER.indexOf(name) : ORDER.length + [...name].reduce((a, c) => a + c.charCodeAt(0), 0);
  return i < 8 ? `var(--m${i})` : i === 8 ? "var(--ink-3)" : `color-mix(in oklab, var(--m${i % 8}) 55%, var(--ink))`;
};
const version = (m) => (m.harness_version || "").match(/\d+\.\d+(?:\.\d+)?(?:-[\w.]+)?/)?.[0] ?? "";
const modelName = (m) => String(m.model || "?").replace(/-local$/, "").split("-")
  .map((w) => (/^\d+(\.\d+)?[bm]$/i.test(w) ? w.toUpperCase() : /^a\d+b$/i.test(w) ? w.toUpperCase() : w[0].toUpperCase() + w.slice(1)))
  .join(" ").replace(/(\d+B) (A\d+B)/, "$1-$2");

function icon(kind) {
  const d = kind === "good" ? "M5 8.3l2 2L11 6" : "M8 4.6v4.2M8 11.2v.2";
  return h("svg:svg", { class: `rp-icon ${kind}`, viewBox: "0 0 16 16", width: 16, height: 16, "aria-hidden": "true" },
    h("svg:circle", { cx: 8, cy: 8, r: 7.5 }),
    h("svg:path", { d, fill: "none", stroke: "#fff", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round" }));
}

let chosenModel = null;     // which model's harness runs are on screen
let cellMetric = null;      // what the task grid shows; by default score, or time when every score ties

// ---------- model the runs ----------
function analyse(api, runs) {
  const { mean, median, rowsOf } = api;
  // newest run per harness (runs arrive newest first)
  const latest = new Map();
  for (const run of runs) if (!latest.has(run.meta.harness)) latest.set(run.meta.harness, run);
  const H = [...latest.values()].map((run) => {
    const rows = rowsOf(run);
    const byTask = new Map();
    for (const r of rows) (byTask.get(r.task) ?? byTask.set(r.task, []).get(r.task)).push(r);
    const prompt = sum(rows.map((r) => r.prompt_tokens)), cached = sum(rows.map((r) => r.cached_tokens));
    const m = run.meta;
    return {
      run, id: run.id, meta: m, rows, byTask, name: m.harness_title || m.harness, key: m.harness, ver: version(m),
      color: colorFor(m.harness), wire: m.wire,
      score: mean(rows.map((r) => r.score)),
      time: median(rows.map((r) => r.elapsed)),
      prompt: median(rows.map((r) => r.prompt_tokens)),
      cacheShare: prompt ? cached / prompt : null,
      overhead: median(rows.map((r) => r.first_prompt_tokens)),
      requests: median(rows.map((r) => r.turns)),
      tools: median(rows.map((r) => r.tool_calls)),
      output: median(rows.map((r) => r.completion_tokens)),
      thinking: median(rows.map((r) => r.reasoning_tokens)),
      decode: median(rows.map((r) => r.decode_tps)),
      failedReq: sum(rows.map((r) => r.request_errors)),
      broke: rows.filter((r) => r.finish && r.finish !== "ok").length,
      lost: [...byTask].filter(([, rs]) => mean(rs.map((r) => r.score)) < 1).map(([t]) => t),
      seeds: new Set(rows.map((r) => r.seed)).size,
    };
  });
  // score first; at equal scores the quicker harness ranks higher
  H.sort((a, b) => {
    const d = (b.score ?? -1) - (a.score ?? -1);
    return Math.abs(d) > 0.0005 ? d : (a.time ?? Infinity) - (b.time ?? Infinity);
  });
  const tasks = [...new Set(H.flatMap((x) => [...x.byTask.keys()]))]
    .sort((a, b) => (api.DATA.tasks[a]?.title ?? a).localeCompare(api.DATA.tasks[b]?.title ?? b));
  const field = (k) => median(H.map((x) => x[k]));
  return { H, tasks, field };
}

// ---------- sections ----------
function header(api, A, models) {
  const m = A.H[0].meta, seeds = Math.max(...A.H.map((x) => x.seeds));
  const machine = m.machine || {};
  const gpu = (machine.gpu || "").split(",")[0].replace(/^NVIDIA (GeForce )?/, "");
  const head = h("header", { class: "rp-head" },
    h("h1", {}, `Which agent harness gets the most out of ${modelName(m)}?`),
    h("p", {}, `${A.H.length} harnesses ran the same ${A.tasks.length} tasks in a real workspace, ${seeds} seeded variant${seeds === 1 ? "" : "s"} each, ` +
      `all on ${modelName(m)}${gpu ? ` served from the ${gpu}` : ""}: fixing and extending code, a package-wide rename, a crash traced through logs, and three homelab incidents.`),
    h("p", {}, "Graded on what each harness leaves behind: hidden tests, file checks and the simulated homelab's own log. " +
      "Every request goes through the same metering proxy, so tokens and requests are counted the same way for all of them."));
  if (models.length > 1) {
    head.append(h("fieldset", { class: "seg hn-model" }, h("legend", {}, "Model"),
      models.map((name) => h("label", {}, h("input", { type: "radio", name: "hn-model", value: name, checked: name === chosenModel,
        onchange: () => { chosenModel = name; api.rerender(); } }), modelName({ model: name })))));
  }
  return head;
}

function top(api, A) {
  const best = A.H[0];
  const tied = A.H.filter((x) => Math.abs(x.score - best.score) < 0.0005);
  const hero = h("div", { class: "rp-card rp-hero" });
  if (tied.length === A.H.length && A.H.length > 1) {
    hero.append(h("p", { class: "rp-label" }, best.score >= 1 ? "Every harness solved every task" : "Every harness scored the same"),
      h("p", { class: "rp-big" }, pct0.format(best.score)),
      h("p", { class: "rp-who" }, h("span", {}, "The score doesn't separate them here; time and tokens do.")));
  } else {
    hero.append(h("p", { class: "rp-label" }, "Best score"),
      h("p", { class: "rp-big" }, pct1.format(best.score)),
      h("p", { class: "rp-who" }, sw(best.color), h("span", {}, h("b", {}, best.name), tied.length > 1 ? `, tied with ${listJoin(tied.slice(1).map((x) => x.name))}` : "")));
  }
  const quick = [...tied].sort((a, b) => a.time - b.time)[0];
  const lean = [...tied].sort((a, b) => a.prompt - b.prompt)[0];
  hero.append(h("hr"),
    h("p", { class: "rp-mid" }, secs(quick.time)),
    h("p", { class: "rp-who small" }, sw(quick.color), h("span", {}, h("b", {}, quick.name), ` is the quickest at that score: median time per task, ${num1.format(A.field("time") / quick.time)}× faster than the field median`)));
  if (lean !== quick) {
    hero.append(h("p", { class: "rp-mid" }, tok(lean.prompt)),
      h("p", { class: "rp-who small" }, sw(lean.color), h("span", {}, h("b", {}, lean.name), " reads the fewest prompt tokens per task")));
  } else {
    hero.append(h("p", { class: "rp-who small" }, h("span", {}, `It also reads the fewest prompt tokens: ${tok(lean.prompt)} per task against a field median of ${tok(A.field("prompt"))}.`)));
  }

  const maxT = Math.max(...A.H.map((x) => x.time ?? 0));
  const rank = h("figure", { class: "rp-card rp-rank" },
    h("h2", {}, "Ranking"),
    h("p", { class: "rp-sub" }, "By score, then by median time per task. The bar is time per task: shorter is better."),
    h("ol", { class: "rp-bars hn-rank" }, A.H.map((x, i) => h("li", {
        tabindex: "0", style: { "--c": x.color },
        "data-tip": `${x.name} ${x.ver}\nScore ${pct1.format(x.score)}${x.lost.length ? ` (lost points on ${x.lost.length} task${x.lost.length === 1 ? "" : "s"})` : ""}\n` +
          `Median ${secs(x.time)} per task, ${int.format(x.requests)} model requests\n${x.id}` },
      h("span", { class: "rp-n" }, i + 1),
      h("span", { class: "rp-name" }, h("b", {}, x.name), h("span", {}, ` ${x.ver}`)),
      h("span", { class: `hn-score${x.score >= 1 ? " full" : ""}` }, pct0.format(x.score)),
      h("span", { class: "rp-track" }, h("span", { class: "rp-fill", style: { "--v": maxT ? x.time / maxT : 0 } }),
        h("span", { class: "rp-val" }, secs(x.time)))))));
  return h("section", { class: "rp-top", "aria-label": "Overall" }, hero, rank);
}

function costCharts(api, A) {
  const n = A.H[0].rows.length;
  // `part` draws the first share of the bar lighter (used for prompt tokens served from cache)
  const chart = (id, title, sub, val, fmt, { part, tip } = {}) => {
    const max = Math.max(...A.H.map((x) => val(x) ?? 0));
    return h("figure", { class: "rp-card", "aria-labelledby": id },
      h("h2", { id }, title), h("p", { class: "rp-sub" }, sub),
      h("ol", { class: "rp-bars small" }, A.H.map((x) => h("li", { style: { "--c": x.color }, tabindex: "0",
          "data-tip": `${x.name}\n${title}: ${fmt(val(x))}${tip ? `\n${tip(x)}` : ""}` },
        h("span", { class: "rp-name" }, h("b", {}, x.name)),
        h("span", { class: "rp-track" },
          h("span", { class: `rp-fill${part ? " split" : ""}`, style: { "--v": max && val(x) != null ? val(x) / max : 0, "--p": part ? part(x) ?? 0 : 0 } }),
          h("span", { class: "rp-val" }, fmt(val(x))))))));
  };
  return [
    h("h2", { class: "hn-h" }, "Where the time and tokens go"),
    h("section", { class: "rp-duo", "aria-label": "Cost per task" },
      chart("hn-prompt", "Prompt tokens per task", "Median over tasks. The lighter part was served from the prompt cache.",
        (x) => x.prompt, tok, { part: (x) => x.cacheShare, tip: (x) => `${pct0.format(x.cacheShare ?? 0)} from cache` }),
      chart("hn-over", "Harness overhead", "The first agent request: system prompt, tool definitions and the task. Paid again on every request unless it's cached.",
        (x) => x.overhead, (v) => `${tok(v)} tokens`),
      chart("hn-req", "Model requests per task", "Median. Each request resends the whole conversation so far.", (x) => x.requests, int.format,
        { tip: (x) => `${int.format(x.tools)} tool calls per task` }),
      chart("hn-tools", "Tool calls per task", "Median number of tool calls the model asked for.", (x) => x.tools, int.format),
      chart("hn-out", "Output tokens per task", "Median completion tokens, thinking included.", (x) => x.output, tok,
        { tip: (x) => x.wire === "anthropic" ? "Anthropic messages don't report thinking separately" : `${tok(x.thinking)} of it thinking` }),
      chart("hn-dec", "Decode speed in tasks", `Median tokens per second while generating, over ${n} attempts. The same server, so gaps come from request shape.`,
        (x) => x.decode, (v) => (v == null ? "–" : `${int.format(v)} tok/s`))),
  ];
}

function taskGrid(api, A) {
  const { mean, median, DATA } = api;
  const METRICS = {
    score: { name: "Score", get: (rs) => mean(rs.map((r) => r.score)), fmt: pct0.format, higher: true },
    time: { name: "Time", get: (rs) => median(rs.map((r) => r.elapsed)), fmt: secs },
    prompt: { name: "Prompt tokens", get: (rs) => median(rs.map((r) => r.prompt_tokens)), fmt: tok },
    requests: { name: "Requests", get: (rs) => median(rs.map((r) => r.turns)), fmt: int.format },
  };
  const M = METRICS[cellMetric];
  const vals = A.H.map((x) => A.tasks.map((t) => (x.byTask.has(t) ? M.get(x.byTask.get(t)) : null)));
  const col = (j) => vals.map((row) => row[j]).filter((v) => v != null);
  const best = A.tasks.map((_, j) => (M.higher ? Math.max(...col(j)) : Math.min(...col(j))));
  const max = A.tasks.map((_, j) => Math.max(...col(j)));
  const shade = (v, j) => {
    const f = M.higher ? Math.max(0, (v - 0.5) / 0.5) : max[j] ? v / max[j] : 0;
    return { "--bg": `color-mix(in oklab, var(--heat) ${Math.round(8 + f * 62)}%, var(--surface))` };
  };
  const table = h("table", { class: "rp-heat hn-grid" },
    h("caption", { class: "sr-only" }, `${M.name} per task for every harness; the best in each column is outlined`),
    h("thead", {}, h("tr", {}, h("th", { scope: "col" }, h("span", { class: "sr-only" }, "Harness")),
      A.tasks.map((t) => h("th", { scope: "col" }, h("span", { class: "rp-col" }, DATA.tasks[t]?.title ?? t),
        h("span", { class: "rp-colsub" }, t.replace(/^ws\./, "")))))),
    h("tbody", {}, A.H.map((x, i) => h("tr", {},
      h("th", { scope: "row" }, h("span", { class: "rp-name" }, sw(x.color), h("span", {}, h("b", {}, x.name)))),
      A.tasks.map((t, j) => {
        const v = vals[i][j], rs = x.byTask.get(t);
        if (v == null) return h("td", { class: "na" }, "–");
        // outline the best only where it stands out: when every harness ties, nothing is outlined
        const r = rs[0], isBest = Math.abs(v - best[j]) < 1e-9 && col(j).some((c) => Math.abs(c - best[j]) >= 1e-9);
        return h("td", {}, h("button", {
          type: "button", class: `rp-cell${isBest ? " best" : ""}`, style: shade(v, j),
          "data-tip": `${x.name} · ${DATA.tasks[t]?.title ?? t}\nScore ${pct0.format(METRICS.score.get(rs))} · ${secs(METRICS.time.get(rs))} · ` +
            `${int.format(METRICS.requests.get(rs))} requests · ${tok(METRICS.prompt.get(rs))} prompt tokens\n${(r.detail || "").slice(0, 140)}\nClick for the diff, logs and answer`,
          "aria-label": `${x.name}, ${DATA.tasks[t]?.title ?? t}: ${M.fmt(v)}. Open the attempt`,
          onclick: () => api.openAttempt(x.id, t, r.seed),
        }, M.fmt(v)));
      })))));
  const seg = h("fieldset", { class: "seg" }, h("legend", { class: "sr-only" }, "Show"),
    Object.entries(METRICS).map(([k, m]) => h("label", {}, h("input", { type: "radio", name: "hn-metric", value: k, checked: k === cellMetric,
      onchange: () => { cellMetric = k; const fresh = taskGrid(api, A); sec.replaceWith(fresh); fresh.querySelector(`input[value="${k}"]`)?.focus(); } }), m.name)));
  const sec = h("section", { class: "rp-card", "aria-labelledby": "hn-grid-title" },
    h("div", { class: "hn-gridhead" }, h("div", {}, h("h2", { id: "hn-grid-title" }, "Every attempt"),
      h("p", { class: "rp-sub" }, M.higher ? "Darker is higher. Outlined is the best on the task. Click a cell for what the harness changed, its logs and its answer."
        : "Darker costs more. Outlined is the cheapest on the task. Click a cell for what the harness changed, its logs and its answer.")), seg),
    h("div", { class: "rp-scroll", role: "region", "aria-labelledby": "hn-grid-title", tabindex: "0" }, table));
  return sec;
}

function cards(api, A) {
  const { DATA } = api;
  const n = A.H.length;
  const title = (t) => DATA.tasks[t]?.title ?? t;
  const min = (k) => Math.min(...A.H.map((x) => x[k] ?? Infinity));
  const max = (k) => Math.max(...A.H.map((x) => x[k] ?? -Infinity));
  return A.H.map((x) => {
    const good = [], bad = [];
    if (!x.lost.length && A.H.some((o) => o.lost.length)) good.push("Full marks on every task");
    if (n > 1 && x.time <= min("time")) good.push(`Quickest: ${secs(x.time)} per task, median`);
    if (n > 1 && x.prompt <= min("prompt")) good.push(`Fewest prompt tokens: ${tok(x.prompt)} per task against a field median of ${tok(A.field("prompt"))}`);
    if (n > 1 && x.overhead <= min("overhead")) good.push(`Smallest overhead: a ${tok(x.overhead)}-token first request`);
    if (n > 1 && x.requests <= min("requests")) good.push(`Fewest model requests: ${int.format(x.requests)} per task`);
    if (n > 1 && x.cacheShare != null && x.cacheShare >= max("cacheShare") - 0.005) good.push(`Best prompt-cache use: ${pct0.format(x.cacheShare)} of prompt tokens`);
    if (!x.failedReq && !x.broke && good.length < 2) good.push("No failed requests, timeouts or crashes");
    if (x.time > 0 && x.time <= 0.75 * A.field("time") && !good.some((g) => g.startsWith("Quickest"))) good.push(`Quick: ${secs(x.time)} per task against a field median of ${secs(A.field("time"))}`);

    if (x.lost.length) bad.push(`Lost points on ${listJoin(x.lost.slice(0, 3).map(title))}${x.lost.length > 3 ? ` and ${x.lost.length - 3} more` : ""}`);
    if (x.broke) bad.push(`${x.broke} attempt${x.broke === 1 ? "" : "s"} timed out or crashed`);
    if (x.failedReq) bad.push(`${x.failedReq} model request${x.failedReq === 1 ? "" : "s"} failed`);
    if (n > 1 && x.time >= max("time")) bad.push(`Slowest: ${secs(x.time)} per task, ${num1.format(x.time / A.field("time"))}× the field median`);
    else if (x.time >= 1.5 * A.field("time")) bad.push(`Slow: ${secs(x.time)} per task, ${num1.format(x.time / A.field("time"))}× the field median`);
    if (n > 1 && x.overhead >= max("overhead")) bad.push(`Largest overhead: a ${tok(x.overhead)}-token first request`);
    if (x.prompt >= 1.5 * A.field("prompt")) bad.push(`Reads ${num1.format(x.prompt / A.field("prompt"))}× the field median in prompt tokens (${tok(x.prompt)} per task)`);
    if (n > 1 && x.requests >= max("requests") && x.requests > A.field("requests")) bad.push(`Most model requests: ${int.format(x.requests)} per task`);
    if (x.wire === "anthropic") bad.push("Speaks Anthropic messages, which don't report thinking tokens, so its output can't be split");
    if (!bad.length) bad.push("Nothing stands out against the field");

    const list = (items) => h("ul", {}, items.slice(0, 4).map((t) => h("li", {}, t)));
    return h("article", { class: "rp-card rp-model" },
      h("h3", {}, h("span", { class: "rp-sws" }, sw(x.color)), h("span", {}, x.name, x.ver ? ` ${x.ver}` : "")),
      h("p", { class: "rp-faint" }, `${x.wire} · ${x.rows.length} attempts · ${x.id}`),
      h("h4", { class: "good" }, icon("good"), "Strengths"), list(good),
      h("h4", { class: "bad" }, icon("bad"), "Watch out for"), list(bad),
      h("p", { class: "hn-open" }, h("button", { type: "button", class: "quiet", onclick: () => api.openCompare([x.id], {}, { leader: false }) }, "Open in Compare")));
  });
}

function method(A) {
  const effort = A.H[0].meta.effort;
  return h("footer", { class: "rp-foot" },
    h("p", {}, "Each attempt starts in a fresh git repo holding the task's files, and the harness runs headless in it with its own tools and prompts. " +
      "Every harness gets a throwaway home directory, so no personal settings, skills, AGENTS.md, MCP servers or memory leak in, and a dummy API key: " +
      "a local proxy adds the real key, pins the model (side calls such as session titles use the model under test too) and records every request. " +
      `Reasoning effort: ${effort || "each harness's default"}. ` +
      "Overhead is the prompt of the first request that offers tools, so title and summary side calls don't count. " +
      "Times are wall clock per attempt with one attempt at a time, so they include tool execution and the harness's own start-up. " +
      "With one seed, a single slow attempt can move a median; add seeds with python3 -m rigbench harness --stamp."));
}

export function renderHarness(root, api) {
  const all = api.runs;
  if (!all.length) {
    root.replaceChildren(h("p", { class: "empty" }, "No harness runs yet. Run python3 -m rigbench harness --harness all --model <model>, then rebuild the dashboard."));
    return;
  }
  const models = [...new Set(all.map((r) => r.meta.model))];
  if (!models.includes(chosenModel)) chosenModel = models[0];
  const A = analyse(api, all.filter((r) => r.meta.model === chosenModel));
  cellMetric ??= A.H.every((x) => Math.abs(x.score - A.H[0].score) < 0.0005) ? "time" : "score";
  root.replaceChildren(
    header(api, A, models),
    top(api, A),
    ...costCharts(api, A),
    taskGrid(api, A),
    h("h2", { class: "hn-h" }, "Harness by harness"),
    h("section", { class: "rp-cards", "aria-label": "Strengths and weaknesses by harness" }, cards(api, A)),
    method(A));
}
