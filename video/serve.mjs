// serve.mjs: the console build on this computer, with the live data of the forge preview (2026-12-06).
//
//   node video/serve.mjs [--port 3130] [--preview http://100.93.123.48:3121]
//
// It serves dashboard/out (run `npm run build` in dashboard first) and forwards /api/* and /grafana/* to
// the preview (deploy/console-preview.sh), whose nginx allows GET only. So a page built here shows the
// live plant, the engine, the energy ledger and the preview's Grafana, and the preview stays as it is.
// The video recorder (record.mjs) opens the pages from here. VISR_PREVIEW also sets the preview.
import http from "node:http";
import { createReadStream, existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { extname, join, normalize, resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : d; };
const PORT = Number(arg("--port", 3130));
const PREVIEW = new URL(arg("--preview", process.env.VISR_PREVIEW || "http://100.93.123.48:3121"));
const OUT = resolve(dirname(fileURLToPath(import.meta.url)), "..", "dashboard", "out");
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
  ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf",
  ".glb": "model/gltf-binary", ".ico": "image/x-icon", ".txt": "text/plain" };

if (!existsSync(OUT)) { console.error(`no build in ${OUT}: run npm run build in dashboard`); process.exit(1); }

// The link to the preview can be slow (a Tailscale relay). So the server:
//   - keeps at most UP_SOCKETS connections to the preview and reuses them; a read (GET) whose reused
//     connection the preview had closed is sent once more on a new one
//   - keeps Grafana's application files (/grafana/public/, fixed per Grafana version) on disk in
//     video/.cache/, so seven embedded panels do not fetch the same scripts seven times
//   - rewrites the preview's origin to this one in Grafana's HTML (Grafana names its root URL there), so
//     the application files load from here
const UP_SOCKETS = 12;
const agent = new http.Agent({ keepAlive: true, maxSockets: UP_SOCKETS, maxFreeSockets: 4, timeout: 60000 });
const CACHE = resolve(dirname(fileURLToPath(import.meta.url)), ".cache");
const cacheable = (u) => u.startsWith("/grafana/public/") && !u.includes("?");
const cacheFile = (u) => join(CACHE, createHash("sha1").update(u).digest("hex"));

function forward(req, res, retry = true) {
  if (cacheable(req.url) && existsSync(cacheFile(req.url))) {
    const { type } = JSON.parse(readFileSync(`${cacheFile(req.url)}.json`, "utf8"));
    res.writeHead(200, { "content-type": type, "cache-control": "max-age=86400" });
    return createReadStream(cacheFile(req.url)).pipe(res);
  }
  const opt = { host: PREVIEW.hostname, port: PREVIEW.port || 80, method: req.method, path: req.url, agent,
    headers: { ...req.headers, host: PREVIEW.host, "accept-encoding": "identity", connection: "keep-alive" } };
  let got = false;
  const up = http.request(opt, (r) => {
    got = true;
    const html = req.url.startsWith("/grafana") && /text\/html/.test(r.headers["content-type"] || "");
    const keep = r.statusCode === 200 && cacheable(req.url);
    if (!html && !keep) { res.writeHead(r.statusCode, r.headers); return r.pipe(res); }
    const parts = [];
    r.on("data", (c) => parts.push(c));
    r.on("end", () => {
      let body = Buffer.concat(parts);
      if (html) body = Buffer.from(body.toString("utf8").split(PREVIEW.origin).join(`http://127.0.0.1:${PORT}`));
      if (keep) {
        mkdirSync(CACHE, { recursive: true });
        writeFileSync(cacheFile(req.url), body);
        writeFileSync(`${cacheFile(req.url)}.json`, JSON.stringify({ url: req.url, type: r.headers["content-type"] || "application/octet-stream" }));
      }
      res.writeHead(r.statusCode, { ...r.headers, "content-length": body.length }); res.end(body);
    });
  });
  up.on("error", (e) => {
    if (!got && retry && req.method === "GET" && !res.destroyed) return forward(req, res, false);
    console.error(`serve: ${req.url}: ${e.message}`);
    if (res.headersSent) res.destroy(); else if (!res.destroyed) { res.writeHead(502, { "content-type": "text/plain" }); res.end(`preview: ${e.message}
`); }
  });
  // a client that goes away (a page closed during a long request) ends the request upstream too
  res.on("close", () => { if (!res.writableFinished) up.destroy(); });
  if (req.method === "GET" || req.method === "HEAD") up.end(); else req.pipe(up);
}

function file(req, res) {
  let p = decodeURIComponent(new URL(req.url, "http://x").pathname);
  if (p.endsWith("/")) p += "index";
  const cands = [p, `${p}.html`, join(p, "index.html")].map((x) => normalize(join(OUT, x)));
  const f = cands.find((x) => x.startsWith(OUT) && existsSync(x) && statSync(x).isFile());
  if (!f) { res.writeHead(404, { "content-type": "text/plain" }); return res.end("not found\n"); }
  res.writeHead(200, { "content-type": TYPES[extname(f)] || "application/octet-stream", "cache-control": "no-store" });
  createReadStream(f).pipe(res);
}

// /card: the title card of the video (video/card.html), with its text in the query string
const CARD = resolve(dirname(fileURLToPath(import.meta.url)), "card.html");
const srv = http.createServer((req, res) => {
  if (req.url.startsWith("/api/") || req.url.startsWith("/grafana")) return forward(req, res);
  if (req.url === "/card" || req.url.startsWith("/card?")) { res.writeHead(200, { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" }); return createReadStream(CARD).pipe(res); }
  return file(req, res);
});
// Grafana's live updates use a websocket: pass the upgrade through
srv.on("upgrade", (req, sock, head) => {
  const up = http.request({ host: PREVIEW.hostname, port: PREVIEW.port || 80, path: req.url, method: "GET", headers: { ...req.headers, host: PREVIEW.host } });
  up.on("upgrade", (r, s2, h2) => {
    sock.write(`HTTP/1.1 101 Switching Protocols\r\n${Object.entries(r.headers).map(([k, v]) => `${k}: ${v}`).join("\r\n")}\r\n\r\n`);
    if (h2?.length) sock.write(h2); if (head?.length) s2.write(head);
    s2.pipe(sock); sock.pipe(s2);
  });
  up.on("error", () => sock.destroy());
  up.end();
});
process.on("uncaughtException", (e) => console.error(`serve: ${e.message}`));   // one bad request never stops the server
srv.listen(PORT, "127.0.0.1", () => console.log(`console build on http://127.0.0.1:${PORT}/ with the data of ${PREVIEW.origin}`));
