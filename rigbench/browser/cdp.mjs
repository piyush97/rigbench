// Drive headless Chromium over the DevTools protocol with no dependencies (Node >= 22 has WebSocket).
// Usage: node cdp.mjs '{"url": "...", "samples": [500, 1500], "expr": "JSON.stringify(...)", "shots": [1000, 2000], "outDir": "...", "width": 800, "height": 600, "waitMs": 6000}'
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync, existsSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const cfg = JSON.parse(process.argv[2]);
const chrome = process.env.RIGBENCH_CHROMIUM || "chromium";
const profile = mkdtempSync(join(tmpdir(), "rigbench-chrome-"));
const proc = spawn(chrome, [
  "--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run", "--no-default-browser-check",
  "--disable-gpu-sandbox", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist",
  "--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--mute-audio",
  `--window-size=${cfg.width || 800},${cfg.height || 600}`, "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const out = { errors: [], console: [], samples: [], shots: [], ok: false };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const finish = (code) => { try { proc.kill("SIGKILL"); } catch {} ; try { rmSync(profile, { recursive: true, force: true }); } catch {} ; process.stdout.write(JSON.stringify(out)); process.exit(code); };
setTimeout(() => { out.errors.push("harness timeout"); finish(0); }, (cfg.waitMs || 6000) + 20000);

let port = null;
for (let i = 0; i < 100 && !port; i++) {
  const f = join(profile, "DevToolsActivePort");
  if (existsSync(f)) port = readFileSync(f, "utf8").split("\n")[0];
  else await sleep(100);
}
if (!port) { out.errors.push("chromium did not start"); finish(0); }
const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
const page = targets.find((t) => t.type === "page");
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener("open", r));
let id = 0; const pending = new Map();
ws.addEventListener("message", (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); return; }
  if (m.method === "Runtime.exceptionThrown") out.errors.push((m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text || "").slice(0, 300));
  if (m.method === "Runtime.consoleAPICalled" && (m.params.type === "error" || m.params.type === "assert"))
    out.console.push(m.params.args.map((a) => a.value ?? a.description ?? "").join(" ").slice(0, 300));
  if (m.method === "Log.entryAdded" && m.params.entry.level === "error") out.console.push(m.params.entry.text.slice(0, 300));
});
const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
await send("Runtime.enable"); await send("Log.enable"); await send("Page.enable");
await send("Emulation.setDeviceMetricsOverride", { width: cfg.width || 800, height: cfg.height || 600, deviceScaleFactor: 1, mobile: false });
const t0 = Date.now();
await send("Page.navigate", { url: cfg.url });
const events = [...(cfg.samples || []).map((t) => ({ t, kind: "sample" })), ...(cfg.shots || []).map((t) => ({ t, kind: "shot" }))].sort((a, b) => a.t - b.t);
for (const ev of events) {
  const wait = ev.t - (Date.now() - t0);
  if (wait > 0) await sleep(wait);
  if (ev.kind === "sample") {
    const r = await send("Runtime.evaluate", { expression: cfg.expr, returnByValue: true, awaitPromise: true });
    out.samples.push({ t: Date.now() - t0, value: r.result?.result?.value ?? null, error: r.result?.exceptionDetails?.exception?.description?.slice(0, 200) ?? null });
  } else {
    const r = await send("Page.captureScreenshot", { format: "png" });
    const file = join(cfg.outDir || tmpdir(), `shot-${ev.t}.png`);
    writeFileSync(file, Buffer.from(r.result.data, "base64"));
    out.shots.push(file);
  }
}
out.ok = true;
finish(0);
