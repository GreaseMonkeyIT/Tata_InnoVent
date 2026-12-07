// record.mjs: record console snippets from a shot list, with no mouse, no window focus and no screen grab
// (2026-12-06).
//
//   node video/record.mjs <shots.json> [--only S01,S04] [--list] [--headed] [--fps 30] [--replace]
//
// It starts Chrome for Testing (headless) with the DevTools protocol, opens each shot's page at a fixed viewport (default
// 1920 x 1080), sends the shot's key presses and text to the page (the console runs from keys alone:
// dashboard/app/ui/keys.js), and encodes the page's own frames (Page.startScreencast) with ffmpeg at a
// constant frame rate. A frame that does not change is repeated, so the video keeps the real time and the
// subtitle times stay right. The MP4 is fragmented, so a take stays playable when a run stops early. Each shot gives <out>/<id>.mp4 and <id>.srt (its subtitles), and every run
// appends to <out>/cues.log (the time of each step in each take). An existing take is kept: the new take
// gets the suffix -2, -3 and so on. --replace overwrites it instead. --headed shows the browser window
// (it still needs no focus); the default is a headless browser.
//
// The shot list (JSON):
//   { "base": "http://127.0.0.1:3130", "viewport": [1920, 1080], "out": "takes", "gap": 2.5,
//     "shots": [ { "id": "S01", "title": "...", "url": "/map?theme=light&demo=1", "settle": 8,
//                  "before": [steps, not recorded], "steps": [steps, recorded], "tail": 2 } ] }
//   A shot with "card": { "t": title, "s": subtitle, "l": "line|line", "f": footer } instead of "url" records
//   the title card of serve.mjs (/card).
// A step is one of:
//   { "cap": "subtitle", "for": 6 }      a subtitle from now for 6 s; the shot waits that long (add
//                                        "hold": false to go on at once)
//   { "key": "/" }                       one key press (a character, Enter, Escape, ArrowDown ...), then
//                                        the gap (default 2.5 s; "gap": n per step)
//   { "type": "compressor" }             text, one character every 0.12 s, then the gap
//   { "wait": 4 }                        seconds
//   { "until": "<js expression>", "timeout": 300, "every": 1 }   wait until the page says true (the
//                                        expression may be a promise, for example a fetch)
//   { "goto": "/energy?view=flows" }     open another page of the base (or a full URL), then "settle"
//   { "click": "<css selector>" }        a mouse click at the centre of the first match (no key needed)
//   { "scroll": "<css selector>", "by": 400 }   scroll an element
//   { "shell": "ssh forge ..." }         a command on this computer (for example a fault for the plant)
//   { "mark": "name" }                   a line in cues.log only
// Requires: Chrome for Testing in video/.browser (see browserPath), ffmpeg (on PATH or FFMPEG=<path>) and
// Node 22 or later (WebSocket).
import { spawn, execSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync, appendFileSync, readdirSync, rmSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import os from "node:os";

const argv = process.argv.slice(2);
const flag = (k) => argv.includes(k);
const opt = (k, d) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d; };
const file = argv.find((a) => a.endsWith(".json"));
if (!file) { console.error("usage: node video/record.mjs <shots.json> [--only S01,S02] [--list] [--headed] [--fps 30] [--replace]"); process.exit(2); }
const SPEC = JSON.parse(readFileSync(file, "utf8"));
const ROOT = dirname(resolve(file));
const OUT = resolve(ROOT, SPEC.out || "takes");
const FPS = Number(opt("--fps", SPEC.fps || 30));
const [VW, VH] = SPEC.viewport || [1920, 1080];
const GAP = SPEC.gap ?? 2.5;
const only = opt("--only", "") ? opt("--only").split(",").map((s) => s.trim()) : null;
const shots = SPEC.shots.filter((s) => !only || only.includes(s.id));
if (flag("--list")) { for (const s of SPEC.shots) console.log(`${s.id}  ${s.title || ""}`); process.exit(0); }

const sleep = (s) => new Promise((r) => setTimeout(r, s * 1000));
// The browser: Chrome for Testing in video/.browser (install: npx @puppeteer/browsers install chrome@stable
// --path video/.browser), or BROWSER=<path>. Not the operator's Edge or Chrome: those tie every new
// profile to the Windows account and start a sign-in and a sync (2026-12-06, it disturbed the operator's
// browser). Chrome for Testing has no account link. The headless mode also needs no window.
function browserPath() {
  if (process.env.BROWSER) return process.env.BROWSER;
  const base = join(dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1")), ".browser", "chrome");
  const builds = existsSync(base) ? readdirSync(base).sort().reverse() : [];
  for (const b of builds) for (const exe of ["chrome-win64/chrome.exe", "chrome-linux64/chrome"]) if (existsSync(join(base, b, exe))) return join(base, b, exe);
  throw new Error("no Chrome for Testing: run npx @puppeteer/browsers install chrome@stable --path video/.browser, or set BROWSER");
}
function ffmpegPath() {
  if (process.env.FFMPEG) return process.env.FFMPEG;
  try { execSync("ffmpeg -version", { stdio: "ignore" }); return "ffmpeg"; } catch { /* not on PATH */ }
  const base = join(os.homedir(), "AppData/Local/Microsoft/WinGet/Packages");
  for (const d of existsSync(base) ? readdirSync(base).filter((x) => x.startsWith("Gyan.FFmpeg")) : []) {
    for (const v of readdirSync(join(base, d))) { const p = join(base, d, v, "bin", "ffmpeg.exe"); if (existsSync(p)) return p; }
  }
  throw new Error("ffmpeg not found: install it (winget install Gyan.FFmpeg) or set FFMPEG");
}

// ── the DevTools protocol over a WebSocket ────────────────────────────────────────────────────────
class CDP {
  constructor(url) { this.url = url; this.id = 0; this.wait = new Map(); this.on = new Map(); }
  open() {
    return new Promise((ok, bad) => {
      this.ws = new WebSocket(this.url);
      this.ws.onopen = () => ok(this);
      this.ws.onerror = (e) => bad(new Error(`DevTools: ${e.message || "socket error"}`));
      this.ws.onmessage = (m) => {
        const msg = JSON.parse(m.data);
        if (msg.id && this.wait.has(msg.id)) { const [r, j] = this.wait.get(msg.id); this.wait.delete(msg.id); msg.error ? j(new Error(msg.error.message)) : r(msg.result); }
        else if (msg.method) for (const f of this.on.get(msg.method) || []) f(msg.params);
      };
    });
  }
  send(method, params = {}) { const id = ++this.id; this.ws.send(JSON.stringify({ id, method, params })); return new Promise((r, j) => this.wait.set(id, [r, j])); }
  listen(method, f) { if (!this.on.has(method)) this.on.set(method, []); this.on.get(method).push(f); }
  async eval(expr) { const r = await this.send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true }); return r.result?.value; }
}

async function startBrowser() {
  const port = 9300 + Math.floor(Math.random() * 500);
  const profile = join(os.tmpdir(), `visr-video-chrome-${port}`);
  const args = [`--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, "--no-first-run", "--no-default-browser-check",
    "--disable-sync", "--password-store=basic", "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling", "--disable-features=CalculateNativeWinOcclusion,Translate", "--hide-scrollbars",
    "--mute-audio", "--force-device-scale-factor=1", `--window-size=${VW},${VH}`, "--window-position=0,0"];
  if (!flag("--headed")) args.push("--headless=new");
  args.push("about:blank");
  const p = spawn(browserPath(), args, { stdio: "ignore" });
  process.on("exit", () => { try { rmSync(profile, { recursive: true, force: true }); } catch { /* the browser still holds a file */ } });
  for (let i = 0; i < 60; i++) {
    try { const v = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); const t = v.find((x) => x.type === "page"); if (t) return { p, port, ws: t.webSocketDebuggerUrl }; } catch { /* not up yet */ }
    await sleep(0.5);
  }
  throw new Error("the browser did not start with the DevTools port");
}

// ── keys ──────────────────────────────────────────────────────────────────────────────────────────
const SPECIAL = { Enter: [13, "Enter", "\r"], Escape: [27, "Escape"], Tab: [9, "Tab"], Backspace: [8, "Backspace"], ArrowDown: [40, "ArrowDown"],
  ArrowUp: [38, "ArrowUp"], ArrowLeft: [37, "ArrowLeft"], ArrowRight: [39, "ArrowRight"], " ": [32, "Space", " "], PageDown: [34, "PageDown"], PageUp: [33, "PageUp"] };
const PUNCT = { "/": [191, "Slash"], "[": [219, "BracketLeft"], "]": [221, "BracketRight"], "-": [189, "Minus"], ".": [190, "Period"] };
async function press(c, key) {
  let vk, code, text;
  if (SPECIAL[key]) [vk, code, text] = SPECIAL[key];
  else if (PUNCT[key]) { [vk, code] = PUNCT[key]; text = key; }
  else if (/^[a-z]$/i.test(key)) { vk = key.toUpperCase().charCodeAt(0); code = `Key${key.toUpperCase()}`; text = key; }
  else if (/^[0-9]$/.test(key)) { vk = key.charCodeAt(0); code = `Digit${key}`; text = key; }
  else { vk = 0; code = ""; text = key; }
  await c.send("Input.dispatchKeyEvent", { type: text ? "keyDown" : "rawKeyDown", key, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk, ...(text ? { text, unmodifiedText: text } : {}) });
  await c.send("Input.dispatchKeyEvent", { type: "keyUp", key, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk });
}

// ── the recording: screencast frames to ffmpeg at a constant rate ────────────────────────────────
function recorder(c, out) {
  const ff = spawn(ffmpegPath(), ["-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", String(FPS), "-i", "-",
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+frag_keyframe+empty_moov+default_base_moof", out], { stdio: ["pipe", "inherit", "inherit"] });
  let written = 0, t0 = 0, timer = null, frames0 = 0;
  const pump = () => {
    const last = c.frame;
    if (!last) return;
    const want = Math.floor(((performance.now() - t0) / 1000) * FPS);
    while (written < want) { ff.stdin.write(last); written++; }
  };
  return {
    async start() {
      // the screencast runs for the whole session (main): a take samples its newest frame
      for (let i = 0; i < 20 && !c.frame; i++) await sleep(0.1);
      if (!c.frame) c.frame = Buffer.from((await c.send("Page.captureScreenshot", { format: "jpeg", quality: 90 })).data, "base64");   // a page that does not change sends none
      t0 = performance.now(); written = 0; frames0 = c.frames;
      timer = setInterval(pump, 1000 / FPS / 2);
      return t0;
    },
    elapsed: () => (performance.now() - t0) / 1000,
    async stop() {
      pump(); clearInterval(timer);
      const secs = written / FPS, fps = (c.frames - frames0) / Math.max(0.001, (performance.now() - t0) / 1000);
      await new Promise((r) => { ff.on("close", r); ff.stdin.end(); });
      return { secs, fps };
    },
  };
}

const srtTime = (s) => { const ms = Math.max(0, Math.round(s * 1000)); const h = Math.floor(ms / 3600000), m = Math.floor(ms / 60000) % 60, ss = Math.floor(ms / 1000) % 60; return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(ss).padStart(2, "0")},${String(ms % 1000).padStart(3, "0")}`; };

async function waitLoad(c, settle) {
  for (let i = 0; i < 60; i++) { if ((await c.eval("document.readyState").catch(() => "")) === "complete") break; await sleep(0.25); }
  await sleep(settle ?? 6);
}
const urlOf = (u) => (/^[a-z]+:/i.test(u) ? u : `${SPEC.base}${u}`);

async function run(c, step, ctx) {
  const t = ctx.rec ? ctx.rec.elapsed() : -1;
  const log = (what) => { if (ctx.rec) appendFileSync(join(OUT, "cues.log"), `${ctx.take}\t${t.toFixed(2)}\t${what}\n`); };
  if (step.cap != null) {
    const d = step.for ?? 5;
    ctx.caps.push({ t, d, text: step.cap }); log(`cap ${step.cap}`);
    if (step.hold !== false) await sleep(d);
  } else if (step.key != null) { log(`key ${step.key}`); await press(c, step.key); await sleep(step.gap ?? GAP); }
  else if (step.type != null) { log(`type ${step.type}`); for (const ch of step.type) { await c.send("Input.insertText", { text: ch }); await sleep(0.12); } await sleep(step.gap ?? GAP); }
  else if (step.wait != null) { await sleep(step.wait); }
  else if (step.until != null) {
    const end = Date.now() + (step.timeout ?? 300) * 1000; let ok = false;
    while (Date.now() < end) { if (await c.eval(`(async () => !!(await (${step.until})))()`).catch(() => false)) { ok = true; break; } await sleep(step.every ?? 1); }
    log(`until ${ok ? "met" : "TIMEOUT"} ${step.until}`);
    if (!ok) console.warn(`  until timed out: ${step.until}`);
    await sleep(step.gap ?? 0);
  } else if (step.goto != null) { log(`goto ${step.goto}`); await c.send("Page.navigate", { url: urlOf(step.goto) }); await waitLoad(c, step.settle); }
  else if (step.click != null) {
    const r = await c.eval(`(() => { const e = document.querySelector(${JSON.stringify(step.click)}); if (!e) return null; const b = e.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; })()`);
    log(`click ${step.click}${r ? "" : " NOT FOUND"}`);
    if (r) for (const type of ["mouseMoved", "mousePressed", "mouseReleased"]) await c.send("Input.dispatchMouseEvent", { type, x: r[0], y: r[1], button: "left", clickCount: 1 });
    await sleep(step.gap ?? GAP);
  } else if (step.scroll != null) {
    log(`scroll ${step.scroll}`);
    await c.eval(`document.querySelector(${JSON.stringify(step.scroll)})?.scrollBy({ top: ${Number(step.by || 400)}, behavior: "smooth" })`);
    await sleep(step.gap ?? GAP);
  } else if (step.shell != null) { log(`shell ${step.shell}`); try { console.log(`  $ ${step.shell}\n  ${execSync(step.shell, { encoding: "utf8", timeout: 60000 }).trim().slice(0, 300)}`); } catch (e) { console.warn(`  shell failed: ${e.message}`); } }
  else if (step.mark != null) { log(`mark ${step.mark}`); }
}

function takeName(id) {
  if (flag("--replace") || !existsSync(join(OUT, `${id}.mp4`))) return id;
  for (let i = 2; ; i++) if (!existsSync(join(OUT, `${id}-${i}.mp4`))) return `${id}-${i}`;
}

async function main() {
  mkdirSync(OUT, { recursive: true });
  const edge = await startBrowser();
  const c = await new CDP(edge.ws).open();
  await c.send("Page.enable"); await c.send("Runtime.enable");
  // one listener for the screencast: the newest frame, acknowledged at once (the browser sends the next
  // frame only after the acknowledgement)
  c.frame = null; c.frames = 0;
  c.listen("Page.screencastFrame", (p) => { c.frame = Buffer.from(p.data, "base64"); c.frames++; c.send("Page.screencastFrameAck", { sessionId: p.sessionId }).catch(() => {}); });
  // one screencast for the session: stopping and starting it between takes left later takes without frames
  await c.send("Page.startScreencast", { format: "jpeg", quality: 90, maxWidth: VW, maxHeight: VH, everyNthFrame: 1 });
  await c.send("Emulation.setDeviceMetricsOverride", { width: VW, height: VH, deviceScaleFactor: 1, mobile: false });
  try {
    for (const s of shots) {
      const take = takeName(s.id);
      console.log(`${take}: ${s.title || ""}`);
      const ctx = { rec: null, caps: [], take };
      const url = s.card ? `/card?${new URLSearchParams(s.card)}` : s.url;     // a title card: video/card.html
      await c.send("Page.navigate", { url: urlOf(url) });
      await waitLoad(c, s.settle);
      for (const st of s.before || []) await run(c, st, ctx);
      ctx.rec = recorder(c, join(OUT, `${take}.mp4`));
      await ctx.rec.start();
      appendFileSync(join(OUT, "cues.log"), `${take}\t0.00\tstart ${new Date().toISOString()} ${s.title || ""}\n`);
      for (const st of s.steps || []) await run(c, st, ctx);
      await sleep(s.tail ?? 2);
      const { secs, fps } = await ctx.rec.stop();
      const srt = ctx.caps.map((k, i) => `${i + 1}\n${srtTime(k.t)} --> ${srtTime(Math.min(secs, k.t + k.d))}\n${k.text}\n`).join("\n");
      writeFileSync(join(OUT, `${take}.srt`), srt, "utf8");
      console.log(`  ${secs.toFixed(1)} s, ${fps.toFixed(1)} new page frames per second, ${ctx.caps.length} subtitles`);
    }
  } finally {
    await c.send("Browser.close").catch(() => {});
    setTimeout(() => { try { edge.p.kill(); } catch { /* gone */ } process.exit(0); }, 1500);
  }
}
main().catch((e) => { console.error(e); process.exit(1); });
