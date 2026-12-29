// The harness view: one model, many agent harnesses (Pi, Claude Code, OpenCode ...), on the same workspace tasks.
// Everything comes from the harness runs in data/runs.json (meta.kind === "harness").

import { h } from "./charts.js";

const pct0 = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 0 });
const pct1 = new Intl.NumberFormat(undefined, { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
const int = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
const num1 = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const tok = (v) => (v == null ? "–" : v >= 10_000 ? `${int.format(v / 1000)}K` : v >= 1000 ? `${num1.format(v / 1000)}K` : int.format(v));
const secs = (v) => (v == null ? "–" : v >= 100 ? `${int.format(v)} s` : `${num1.format(v)} s`);
const fmtScore = (s) => (s == null ? "–" : s >= 1 ? "100%" : s <= 0 ? "0%" : pct1.format(s));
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
const shortError = (detail) => {
  const raw = String(detail || "").split("||")[0].trim();
  return raw.replace(/^no model requests \(exit \d+\):\s*/i, "").trim();
};

function icon(kind) {
  const d = kind === "good" ? "M5 8.3l2 2L11 6" : "M8 4.6v4.2M8 11.2v.2";
  return h("svg:svg", { class: `rp-icon ${kind}`, viewBox: "0 0 16 16", width: 16, height: 16, "aria-hidden": "true" },
    h("svg:circle", { cx: 8, cy: 8, r: 7.5 }),
    h("svg:path", { d, fill: "none", stroke: "#fff", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round" }));
}

let userMetric = null;      // explicit metric picked in the task grid; null picks score vs time automatically

// ---------- model the runs ----------
function analyse(api, runs) {
  const { mean, median, rowsOf } = api;
  // newest full-task run per harness (runs arrive newest first); ignore 1-task smoke tests if a full run exists
  const maxTasks = Math.max(0, ...runs.map((r) => new Set(r.rows.map((x) => x.task)).size));
  const latest = new Map();
  for (const run of runs) {
    const tCount = new Set(run.rows.map((x) => x.task)).size;
    if (tCount < maxTasks * 0.9) continue;
    if (!latest.has(run.meta.harness)) latest.set(run.meta.harness, run);
  }
  for (const run of runs) if (!latest.has(run.meta.harness)) latest.set(run.meta.harness, run);

  const H = [...latest.values()].map((run) => {
    const rows = rowsOf(run);
    const byTask = new Map();
    for (const r of rows) (byTask.get(r.task) ?? byTask.set(r.task, []).get(r.task)).push(r);
    const worked = rows.some((r) => (r.turns || 0) > 0);
    const runRows = worked ? rows.filter((r) => (r.turns || 0) > 0) : [];
    const prompt = sum(runRows.map((r) => r.prompt_tokens)), cached = sum(runRows.map((r) => r.cached_tokens));
    const m = run.meta;
    return {
      run, id: run.id, meta: m, rows, byTask, worked, name: m.harness_title || m.harness, key: m.harness, ver: version(m),
      color: colorFor(m.harness), wire: m.wire,
      score: mean(rows.map((r) => r.score)),
      time: worked ? median(runRows.map((r) => r.elapsed)) : null,
      prompt: worked ? median(runRows.map((r) => r.prompt_tokens)) : null,
      cacheShare: worked && prompt ? cached / prompt : null,
      overhead: worked ? median(runRows.map((r) => r.first_prompt_tokens)) : null,
      requests: worked ? median(runRows.map((r) => r.turns)) : null,
      tools: worked ? median(runRows.map((r) => r.tool_calls)) : null,
      output: worked ? median(runRows.map((r) => r.completion_tokens)) : null,
      thinking: worked ? median(runRows.map((r) => r.reasoning_tokens)) : null,
      decode: worked ? median(runRows.map((r) => r.decode_tps)) : null,
      failedReq: sum(rows.map((r) => r.request_errors)),
      broke: rows.filter((r) => r.finish && r.finish !== "ok").length,
      errDetail: !worked ? shortError(rows.find((r) => r.detail)?.detail) : "",
      lost: [...byTask].filter(([, rs]) => mean(rs.map((r) => r.score)) < 1).map(([t]) => t),
      seeds: new Set(rows.map((r) => r.seed)).size,
    };
  });
  // working harnesses ahead of crashed ones, then score, then quicker time
  H.sort((a, b) => {
    if (a.worked !== b.worked) return a.worked ? -1 : 1;
    const d = (b.score ?? -1) - (a.score ?? -1);
    return Math.abs(d) > 0.0005 ? d : (a.time ?? Infinity) - (b.time ?? Infinity);
  });
  const active = H.filter((x) => x.worked);
  const pool = active.length ? active : H;
  const tasks = [...new Set(H.flatMap((x) => [...x.byTask.keys()]))]
    .sort((a, b) => (api.DATA.tasks[a]?.title ?? a).localeCompare(api.DATA.tasks[b]?.title ?? b));
  const field = (k) => median(pool.map((x) => x[k]));
  return { H, active, tasks, field };
}

// ---------- sections ----------
function header(api, A, models, chosenModel) {
  const m = A.H[0].meta;
  const minSeeds = Math.min(...A.H.map((x) => x.seeds)), maxSeeds = Math.max(...A.H.map((x) => x.seeds));
  const seedTxt = minSeeds === maxSeeds
    ? `${maxSeeds} seeded variant${maxSeeds === 1 ? "" : "s"} each`
    : `up to ${maxSeeds} seeded variants each`;
  const machine = m.machine || {};
  const gpu = (machine.gpu || "").split(",")[0].replace(/^NVIDIA (GeForce )?/, "");
  const head = h("header", { class: "rp-head" },
    h("h1", {}, `Which agent harness gets the most out of ${modelName(m)}?`),
    h("p", {}, `${A.H.length} harnesses ran the same ${A.tasks.length} tasks in a real workspace, ${seedTxt}, ` +
      `all on ${modelName(m)}${gpu ? ` served from the ${gpu}` : ""}: fixing and extending code, a package-wide rename, a crash traced through logs, and three homelab incidents.`),
    h("p", {}, "Graded on what each harness leaves behind: hidden tests, file checks and the simulated homelab's own log. " +
      "Every request goes through the same metering proxy, so tokens and requests are counted the same way for all of them."));
  if (models.length > 1) {
    head.append(h("fieldset", { class: "seg hn-model" }, h("legend", {}, "Model"),
      models.map((name) => h("label", {}, h("input", { type: "radio", name: "hn-model", value: name, checked: name === chosenModel,
        onchange: () => api.setModel(name) }), modelName({ model: name })))));
  }
  return head;
}

function top(api, A) {
  const pool = A.active.length ? A.active : A.H;
  const best = pool[0];
  const tied = pool.filter((x) => Math.abs(x.score - best.score) < 0.0005);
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
  const quick = [...tied].filter((x) => x.time != null).sort((a, b) => a.time - b.time)[0];
  const lean = [...tied].filter((x) => x.prompt != null).sort((a, b) => a.prompt - b.prompt)[0];
  const medTime = A.field("time"), medPrompt = A.field("prompt");
  if (quick) {
    const ratio = medTime && quick.time ? medTime / quick.time : null;
    const speedNote = ratio && ratio >= 1.15 ? `, ${num1.format(ratio)}× faster than the field median` : "";
    hero.append(h("hr"),
      h("p", { class: "rp-mid" }, secs(quick.time)),
      h("p", { class: "rp-who small" }, sw(quick.color), h("span", {}, h("b", {}, quick.name), ` is the quickest at that score: median time per task${speedNote}`)));
  }
  if (lean && lean !== quick) {
    hero.append(h("p", { class: "rp-mid" }, tok(lean.prompt)),
      h("p", { class: "rp-who small" }, sw(lean.color), h("span", {}, h("b", {}, lean.name), ` reads the fewest prompt tokens at that score${medPrompt ? ` (field median ${tok(medPrompt)})` : ""}`)));
  } else if (lean) {
    hero.append(h("p", { class: "rp-who small" }, h("span", {}, `It also reads the fewest prompt tokens: ${tok(lean.prompt)} per task against a field median of ${tok(medPrompt)}.`)));
  }

  const maxT = Math.max(0, ...A.H.map((x) => x.time ?? 0));
  const rank = h("figure", { class: "rp-card rp-rank" },
    h("h2", {}, "Ranking"),
    h("p", { class: "rp-sub" }, "By score, then by median time per task. The bar is time per task: shorter is better."),
    h("ol", { class: "rp-bars hn-rank" }, A.H.map((x, i) => h("li", {
        tabindex: "0", style: { "--c": x.color },
        "data-tip": x.worked
          ? `${x.name} ${x.ver}\nScore ${pct1.format(x.score)}${x.lost.length ? ` (lost points on ${x.lost.length} task${x.lost.length === 1 ? "" : "s"})` : ""}\n` +
            `Median ${secs(x.time)} per task, ${int.format(x.requests)} model requests\n${x.id}`
          : `${x.name} ${x.ver}\nScore ${pct1.format(x.score)} (0 model requests completed)\n${x.errDetail || "Every attempt crashed"}\n${x.id}` },
      h("span", { class: "rp-n" }, i + 1),
      h("span", { class: "rp-name" }, h("b", {}, x.name), h("span", {}, ` ${x.ver}`)),
      h("span", { class: `hn-score${x.score >= 1 ? " full" : !x.worked ? " bad" : ""}` }, fmtScore(x.score)),
      x.worked
        ? h("span", { class: "rp-track" }, h("span", { class: "rp-fill", style: { "--v": maxT ? x.time / maxT : 0 } }),
            h("span", { class: "rp-val" }, secs(x.time)))
        : h("span", { class: "rp-track" }, h("span", { class: "rp-val muted" }, "0 requests"))))));
  return h("section", { class: "rp-top", "aria-label": "Overall" }, hero, rank);
}

function costCharts(api, A) {
  // `part` draws the first share of the bar lighter (used for prompt tokens served from cache)
  const chart = (id, title, sub, val, fmt, { part, tip } = {}) => {
    const max = Math.max(0, ...A.H.map((x) => val(x) ?? 0));
    return h("figure", { class: "rp-card", "aria-labelledby": id },
      h("h2", { id }, title), h("p", { class: "rp-sub" }, sub),
      h("ol", { class: "rp-bars small" }, A.H.map((x) => {
        const v = val(x);
        const label = v == null ? "–" : fmt(v);
        return h("li", { style: { "--c": x.color }, tabindex: "0",
            "data-tip": x.worked
              ? `${x.name}\n${title}: ${label}${tip ? `\n${tip(x)}` : ""}`
              : `${x.name}\nNo model requests completed${x.errDetail ? `\n${x.errDetail}` : ""}` },
          h("span", { class: "rp-name" }, h("b", {}, x.name)),
          h("span", { class: "rp-track" },
            v != null ? h("span", { class: `rp-fill${part ? " split" : ""}`, style: { "--v": max ? v / max : 0, "--p": part ? part(x) ?? 0 : 0 } }) : null,
            h("span", { class: `rp-val${v == null ? " muted" : ""}` }, label)));
      })));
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
      chart("hn-dec", "Decode speed in tasks", "Median tokens per second while generating. The same server, so gaps come from request shape.",
        (x) => x.decode, (v) => `${int.format(v)} tok/s`)),
  ];
}

function taskGrid(api, A, activeMetric) {
  const { mean, median, DATA } = api;
  const ranRows = (rs) => rs.filter((r) => (r.turns || 0) > 0);
  const METRICS = {
    score: { name: "Score", get: (rs) => mean(rs.map((r) => r.score)), fmt: pct0.format, higher: true },
    time: { name: "Time", get: (rs) => { const w = ranRows(rs); return w.length ? median(w.map((r) => r.elapsed)) : null; }, fmt: secs },
    prompt: { name: "Prompt tokens", get: (rs) => { const w = ranRows(rs); return w.length ? median(w.map((r) => r.prompt_tokens)) : null; }, fmt: tok },
    requests: { name: "Requests", get: (rs) => { const w = ranRows(rs); return w.length ? median(w.map((r) => r.turns)) : null; }, fmt: int.format },
  };
  const M = METRICS[activeMetric];
  const peerIds = A.H.map((x) => x.id);
  const vals = A.H.map((x) => A.tasks.map((t) => (x.byTask.has(t) ? M.get(x.byTask.get(t)) : null)));
  const col = (j) => vals.map((row) => row[j]).filter((v) => v != null);
  const best = A.tasks.map((_, j) => {
    const c = col(j);
    return c.length ? (M.higher ? Math.max(...c) : Math.min(...c)) : null;
  });
  const max = A.tasks.map((_, j) => {
    const c = col(j);
    return c.length ? Math.max(...c) : 0;
  });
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
        if (!rs) return h("td", { class: "na" }, "–");
        const r = rs.find((a) => (a.score ?? 0) < 1) || rs[0];
        if (v == null) {
          return h("td", {}, h("button", {
            type: "button", class: "rp-cell muted",
            "data-tip": `${x.name} · ${DATA.tasks[t]?.title ?? t}\nNo model requests completed (score ${pct0.format(METRICS.score.get(rs))})\n${(r.detail || "").slice(0, 140)}\nClick for logs`,
            "aria-label": `${x.name}, ${DATA.tasks[t]?.title ?? t}: no requests. Open the attempt`,
            onclick: () => api.openAttempt(x.id, t, r.seed, peerIds),
          }, "–"));
        }
        // outline the best only where it stands out: when every harness ties, nothing is outlined
        const isBest = best[j] != null && Math.abs(v - best[j]) < 1e-9 && col(j).some((c) => Math.abs(c - best[j]) >= 1e-9);
        const timeV = METRICS.time.get(rs), reqV = METRICS.requests.get(rs), promptV = METRICS.prompt.get(rs);
        return h("td", {}, h("button", {
          type: "button", class: `rp-cell${isBest ? " best" : ""}`, style: shade(v, j),
          "data-tip": `${x.name} · ${DATA.tasks[t]?.title ?? t}\nScore ${pct0.format(METRICS.score.get(rs))}` +
            (timeV != null ? ` · ${secs(timeV)} · ${int.format(reqV)} requests · ${tok(promptV)} prompt tokens` : " · 0 model requests") +
            `\n${(r.detail || "").slice(0, 140)}\nClick for the diff, logs and answer`,
          "aria-label": `${x.name}, ${DATA.tasks[t]?.title ?? t}: ${M.fmt(v)}. Open the attempt`,
          onclick: () => api.openAttempt(x.id, t, r.seed, peerIds),
        }, M.fmt(v)));
      })))));
  const seg = h("fieldset", { class: "seg" }, h("legend", { class: "sr-only" }, "Show"),
    Object.entries(METRICS).map(([k, m]) => h("label", {}, h("input", { type: "radio", name: "hn-metric", value: k, checked: k === activeMetric,
      onchange: () => { userMetric = k; const fresh = taskGrid(api, A, k); sec.replaceWith(fresh); fresh.querySelector(`input[value="${k}"]`)?.focus(); } }), m.name)));
  const sec = h("section", { class: "rp-card", "aria-labelledby": "hn-grid-title" },
    h("div", { class: "hn-gridhead" }, h("div", {}, h("h2", { id: "hn-grid-title" }, "Every attempt"),
      h("p", { class: "rp-sub" }, M.higher ? "Darker is higher. Outlined is the best on the task. Click a cell for what the harness changed, its logs and its answer."
        : "Darker costs more. Outlined is the cheapest on the task. Click a cell for what the harness changed, its logs and its answer.")), seg),
    h("div", { class: "rp-scroll", role: "region", "aria-labelledby": "hn-grid-title", tabindex: "0" }, table));
  return sec;
}

function cards(api, A) {
  const { DATA } = api;
  const active = A.active;
  const n = active.length;
  const title = (t) => DATA.tasks[t]?.title ?? t;
  const min = (k) => {
    const vs = active.map((x) => x[k]).filter((v) => v != null && Number.isFinite(v));
    return vs.length ? Math.min(...vs) : Infinity;
  };
  const max = (k) => {
    const vs = active.map((x) => x[k]).filter((v) => v != null && Number.isFinite(v));
    return vs.length ? Math.max(...vs) : -Infinity;
  };
  const medTime = A.field("time"), medPrompt = A.field("prompt"), medReq = A.field("requests");

  return A.H.map((x) => {
    const good = [], bad = [];
    if (x.worked) {
      if (!x.lost.length && A.H.some((o) => o.lost.length)) good.push("Full marks on every task");
      if (n > 1 && x.time != null && x.time <= min("time")) good.push(`Quickest: ${secs(x.time)} per task, median`);
      if (n > 1 && x.prompt != null && x.prompt <= min("prompt")) good.push(`Fewest prompt tokens: ${tok(x.prompt)} per task against a field median of ${tok(medPrompt)}`);
      if (n > 1 && x.overhead != null && x.overhead <= min("overhead")) good.push(`Smallest overhead: a ${tok(x.overhead)}-token first request`);
      if (n > 1 && x.requests != null && x.requests <= min("requests")) good.push(`Fewest model requests: ${int.format(x.requests)} per task`);
      if (n > 1 && x.cacheShare != null && x.cacheShare >= max("cacheShare") - 0.005) good.push(`Best prompt-cache use: ${pct0.format(x.cacheShare)} of prompt tokens`);
      if (!x.failedReq && !x.broke && good.length < 2) good.push("No failed requests, timeouts or crashes");
      if (medTime && x.time != null && x.time > 0 && x.time <= 0.75 * medTime && !good.some((g) => g.startsWith("Quickest"))) {
        good.push(`Quick: ${secs(x.time)} per task against a field median of ${secs(medTime)}`);
      }

      if (x.lost.length) bad.push(`Lost points on ${listJoin(x.lost.slice(0, 3).map(title))}${x.lost.length > 3 ? ` and ${x.lost.length - 3} more` : ""}`);
      if (x.broke) bad.push(`${x.broke} attempt${x.broke === 1 ? "" : "s"} timed out or crashed`);
      if (x.failedReq) bad.push(`${x.failedReq} model request${x.failedReq === 1 ? "" : "s"} failed`);
      if (n > 1 && medTime && x.time != null && x.time >= max("time") && x.time > medTime * 1.1) bad.push(`Slowest: ${secs(x.time)} per task, ${num1.format(x.time / medTime)}× the field median`);
      else if (medTime && x.time != null && x.time >= 1.5 * medTime) bad.push(`Slow: ${secs(x.time)} per task, ${num1.format(x.time / medTime)}× the field median`);
      if (n > 1 && x.overhead != null && x.overhead >= max("overhead")) bad.push(`Largest overhead: a ${tok(x.overhead)}-token first request`);
      if (medPrompt && x.prompt != null && x.prompt >= 1.5 * medPrompt) bad.push(`Reads ${num1.format(x.prompt / medPrompt)}× the field median in prompt tokens (${tok(x.prompt)} per task)`);
      if (n > 1 && medReq != null && x.requests != null && x.requests >= max("requests") && x.requests > medReq) bad.push(`Most model requests: ${int.format(x.requests)} per task`);
      if (x.wire === "anthropic") bad.push("Speaks Anthropic messages, which don't report thinking tokens, so its output can't be split");
      if (!bad.length) bad.push("Nothing stands out against the field");
    } else {
      bad.push(`0 model requests completed across all ${x.rows.length} attempts`);
      if (x.errDetail) bad.push(x.errDetail);
      if (x.broke) bad.push(`${x.broke} attempt${x.broke === 1 ? "" : "s"} timed out or crashed`);
    }

    const list = (items) => h("ul", {}, items.slice(0, 4).map((t) => h("li", {}, t)));
    const compareIds = [x.id, ...active.filter((o) => o.id !== x.id).map((o) => o.id)].slice(0, 6);
    return h("article", { class: "rp-card rp-model" },
      h("h3", {}, h("span", { class: "rp-sws" }, sw(x.color)), h("span", {}, x.name, x.ver ? ` ${x.ver}` : "")),
      h("p", { class: "rp-faint" }, `${x.wire} · ${x.rows.length} attempts · ${x.id}`),
      good.length ? h("h4", { class: "good" }, icon("good"), "Strengths") : null,
      good.length ? list(good) : null,
      h("h4", { class: "bad" }, icon("bad"), "Watch out for"), list(bad),
      h("p", { class: "hn-open" }, h("button", { type: "button", class: "quiet", onclick: () => api.openCompare(compareIds, {}, { leader: false }) }, "Open in Compare")));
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
      "Harnesses that crash before making any model requests are excluded from speed and token medians. " +
      "With one seed, a single slow attempt can move a median; add seeds with python3 -m rigbench harness --stamp."));
}

export function renderHarness(root, api) {
  const all = api.runs;
  if (!all.length) {
    root.replaceChildren(h("p", { class: "empty" }, "No harness runs yet. Run python3 -m rigbench harness --harness all --model <model>, then rebuild the dashboard."));
    return;
  }
  const models = [...new Set(all.map((r) => r.meta.model))];
  const chosenModel = models.includes(api.model) ? api.model : models[0];
  const A = analyse(api, all.filter((r) => r.meta.model === chosenModel));
  const pool = A.active.length ? A.active : A.H;
  const defaultMetric = pool.every((x) => Math.abs(x.score - pool[0].score) < 0.0005) ? "time" : "score";
  const activeMetric = userMetric ?? defaultMetric;
  root.replaceChildren(
    header(api, A, models, chosenModel),
    top(api, A),
    ...costCharts(api, A),
    taskGrid(api, A, activeMetric),
    h("h2", { class: "hn-h" }, "Harness by harness"),
    h("section", { class: "rp-cards", "aria-label": "Strengths and weaknesses by harness" }, cards(api, A)),
    method(A));
}
