"use client";
// One clock for the console (LOG-120, LOG-122): plant time t advances, the replay gives the snapshot,
// the mock verdict overlay applies, every attached floor scene gets the snapshot each frame, and
// React gets the view-model twice a second. Acknowledged alarms are kept here.
//
// Two clocks:
//   server  the preview on forge answers /api/clock (deploy/preview/replay-exporter.mjs). The console
//           then plays the recording on the wall clock, with the server's anchor and speed:
//           t = t0 + ((now - anchor) * speed) mod (t1 - t0). Grafana draws the same values on the
//           same wall clock, so a panel and the console show the same moment. No pause, no speeds.
//   local   no /api/clock (the dev server): the browser replays at the chosen speed, with pause.
//   live    the live plant (2026-10-22, live/README.md): /api/live/plant is the plant service with its
//           floor recording, /api/live/engine the engine service. The console appends the plant's
//           new segments every second, shows the plant time of the newest sample, and takes the
//           verdict and the incidents from the engine. No pause, no speeds, no mock verdict.
// The replay moves forward only (an earlier t resets its event replay); the recording loops.
import { useEffect, useRef, useState } from "react";
import { Replay, loadReplay } from "../floor/replay";
import { PLANT_STALE_S, applyOverlay, createModel, liveVerdict } from "./data/model";

let _rep = null;
const getReplay = () => (_rep ||= loadReplay());
const getJSON = (u) => fetch(u, { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
const getClock = () => getJSON("/api/clock");
const LIVE = "/api/live";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// The time of day to show for plant time t: the wall clock when the server sets the clock (so the
// console matches the time axis of Grafana), else the plant time of the recording.
const C = { server: null, t: 0 };
const hms = (s) => [s / 3600, (s % 3600) / 60, s % 60].map((x) => String(Math.floor(x)).padStart(2, "0")).join(":");
export function timeOf(rep, t) {
  if (C.server) {
    const d = new Date(Date.now() - ((C.t - t) / C.server.speed) * 1000);
    return hms(d.getHours() * 3600 + d.getMinutes() * 60 + d.getSeconds());
  }
  return hms(((((rep?.meta?.t_day0_h ?? 0) * 3600 + t) % 86400) + 86400) % 86400);
}

// The live plant: wait for the first rows of the floor recording (the plant warms up first), then
// append a segment every second and read the engine every 2 s. Returns the cleanup.
// Audit CO-2 and CO-3 (2026-12-05): the console keeps LIVE_KEEP_S of plant time, says when no new plant
// rows came for PLANT_STALE_S, and starts a new session by itself when the plant service starts a new
// run (another seed, or its time went back) or its rows do not continue. Before, it kept every row and
// showed a stop page until a reload.
const LIVE_KEEP_S = 6 * 3600;        // project choice: the plant service keeps 4 h; 6 h covers it with margin
const RECONNECT_MS = 3000;
function startLive(R, { setModel, setError, setLive, alive }) {
  let timers = [], raf = 0, stopped = false, gen = 0;
  const stop = () => { timers.forEach(clearInterval); timers = []; cancelAnimationFrame(raf); };
  const restart = async (why) => {
    stop();
    const my = ++gen;
    setLive({ warming: true, reconnect: why });
    // the last model stays on screen, but its verdict must not stay "steady" while there is no data
    setModel((m) => (m ? { ...m, verdict: { state: "nodata", title: "No verdict: reconnecting to the live plant", text: `The console starts a new session: ${why}.`, affected: [], since: null }, focus: [] } : m));
    await sleep(RECONNECT_MS);
    if (alive() && !stopped && my === gen) session();
  };
  const session = () => (async () => {
    let seg = await getJSON(`${LIVE}/plant/floor`);
    while (alive() && !stopped && (!seg || !seg.values.rows.length)) {
      setLive({ warming: true });
      await sleep(2000);
      seg = await getJSON(`${LIVE}/plant/floor`);
    }
    if (!alive() || stopped) return;
    const rep = new Replay({ meta: seg.meta, states: seg.states, values: seg.values, events: seg.events, items: seg.items });
    R.rep = rep; R.model = createModel(rep, { mock: false });
    R.engine = null; R.engineAt = 0; R.plantAt = Date.now(); R.stale = false;
    R.clock = await getJSON(`${LIVE}/plant/clock`);
    const grafana = await fetch("/grafana/api/health").then((r) => r.ok).catch(() => false);
    if (!alive() || stopped) return;
    R.liveInfo = { seed: seg.meta.seed, grafana };
    setLive(R.liveInfo);
    let busy = false;
    const pull = async () => {
      if (busy) return; busy = true;
      try {
        const s = await getJSON(`${LIVE}/plant/floor?since=${rep.t1}`);
        if (s) {
          if (s.meta.seed !== rep.meta.seed || s.meta.t_end < rep.t1 - 1e-6) { restart("the plant service started a new run"); return; }
          const before = rep.rows.length;
          rep.append(s);                                   // throws when the rows do not continue
          if (rep.rows.length > before) R.plantAt = Date.now();
          rep.trim(LIVE_KEEP_S);
        }
      } catch (e) { restart(`the plant rows did not continue (${e?.message || e})`); return; }
      finally { busy = false; }
    };
    let n = 0;
    const engine = async () => {
      // keep the time of the last answer: a hung or dead engine shows as "no verdict", never as calm
      const s = await getJSON(`${LIVE}/engine/state`);
      if (s) { R.engine = s; R.engineAt = Date.now(); }
      if (n++ % 5 === 0) R.incidents = (await getJSON(`${LIVE}/engine/incidents`)) || R.incidents;
    };
    timers.push(setInterval(pull, 1000), setInterval(engine, 2000),
      setInterval(async () => { R.clock = (await getJSON(`${LIVE}/plant/clock`)) || R.clock; }, 5000));
    await engine();
    // catch up from the start of the recording, so that the event log and the items are right
    R.t = rep.t1;
    for (let t = rep.t0; t < R.t; t += 10) R.model.step(rep.snapshotAt(t), { acked: R.acked });
    let lastUi = 0;
    const tick = (now) => {
      raf = requestAnimationFrame(tick);
      const c = R.clock;
      const want = c?.anchor ? c.anchor_t + (Date.now() / 1000 - c.anchor) * c.speed : rep.t1;
      R.t = Math.max(R.t, Math.min(want, rep.t1));          // forward only, never past the newest sample
      const snap = rep.snapshotAt(R.t);
      for (const s of R.scenes) { s.timeScale = c?.speed || 1; s.setSnapshot(snap); }
      if (now - lastUi > 500 || R.force) {
        R.force = false; lastUi = now;
        const ageS = R.engineAt ? (Date.now() - R.engineAt) / 1000 : null;
        const plantAgeS = (Date.now() - R.plantAt) / 1000;
        const stale = plantAgeS > PLANT_STALE_S;
        if (stale !== R.stale) { R.stale = stale; setLive({ ...R.liveInfo, stale }); }
        setModel(R.model.step(snap, { acked: R.acked, verdict: liveVerdict(R.engine, rep, ageS, plantAgeS), incidents: R.incidents }));
      }
    };
    raf = requestAnimationFrame(tick);
  })().catch((e) => setError(String(e)));
  session();
  return () => { stopped = true; stop(); };
}

export default function useReplayModel({ mock = true, speed = 20, paused = false, startRel = 0 } = {}) {
  const [model, setModel] = useState(null);
  const [error, setError] = useState(null);
  const [server, setServer] = useState(null);
  const [live, setLive] = useState(null);
  const ref = useRef({ rep: null, model: null, t: null, scenes: new Set(), acked: new Set(), speed, paused });
  ref.current.speed = speed; ref.current.paused = paused;

  useEffect(() => {
    let raf = 0, alive = true, stopLive = null;
    // `?src=replay` (2026-12-05, the two-screen prototype) plays the recording with the mock verdict even
    // when the live plant answers, so a page can show the mock incident.
    const forceReplay = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("src") === "replay";
    (forceReplay ? Promise.resolve(null) : getJSON(`${LIVE}/plant/clock`)).then((lc) => {
      if (!alive) return null;
      if (lc) { stopLive = startLive(ref.current, { setModel, setError, setLive, alive: () => alive }); return null; }
      return Promise.all([getReplay(), getClock()]);
    }).then((got) => {
      if (!got || !alive) return;
      const [rep, clock] = got;
      if (!alive) return;
      const R = ref.current;
      const span = rep.t1 - rep.t0;
      const serverT = () => rep.t0 + ((((Date.now() / 1000 - clock.anchor) * clock.speed) % span) + span) % span;
      const useMock = clock ? clock.mock : mock;
      C.server = clock; setServer(clock);
      R.rep = rep; R.model = createModel(rep, { mock: useMock });
      R.t = clock ? serverT() : rep.t0 + startRel;
      // catch up from the start of the recording, so that cards and times are right after a jump
      for (let t = rep.t0; t < R.t; t += 10) R.model.step(applyOverlay(rep.snapshotAt(t), t - rep.t0, useMock), { acked: R.acked });
      let last = performance.now(), lastUi = 0;
      const tick = (now) => {
        raf = requestAnimationFrame(tick);
        const dt = Math.min(0.25, (now - last) / 1000); last = now;
        if (clock) R.t = serverT();
        else { if (!R.paused) R.t += dt * R.speed; if (R.t > rep.t1) R.t = rep.t0; }
        C.t = R.t;
        const snap = applyOverlay(rep.snapshotAt(R.t), R.t - rep.t0, useMock);
        const scale = clock ? clock.speed : R.paused ? 0 : R.speed;
        for (const s of R.scenes) { s.timeScale = scale; s.setSnapshot(snap); }
        if (now - lastUi > 500 || R.force) { R.force = false; lastUi = now; setModel(R.model.step(snap, { acked: R.acked })); }
      };
      raf = requestAnimationFrame(tick);
    }).catch((e) => setError(String(e)));
    return () => { alive = false; cancelAnimationFrame(raf); stopLive?.(); };
  }, [mock, startRel]);                                       // eslint-disable-line react-hooks/exhaustive-deps

  const api = {
    rep: ref.current.rep,
    server,
    live,
    attach: (scene) => { ref.current.scenes.add(scene); return () => ref.current.scenes.delete(scene); },
    seek: (tRel) => { const R = ref.current; if (R.rep) { R.t = R.rep.t0 + tRel; R.force = true; } },
    ack: (key) => { ref.current.acked.add(key); ref.current.force = true; },
  };
  return { model, error, ...api };
}
