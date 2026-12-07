"use client";
// The plant map, screen 1 of the two-screen prototype (2026-12-05, private UI study v2 section 3.2).
//
// A fixed overview: every item stays in its place, nothing navigates, no drawer covers the map. It holds
// the verdict, the alarms, the functional map (layout M1 lines or M2 areas, layouts.js), the plant-wide
// values, the next 60 min (the demand block, the tariff band, the waste now, maintenance) and a fixed set
// of Grafana trends. Each stop shows its value as a qualitative shape (S1 track or S2 bullet): the normal
// band, the alarm limits, the present value and where it goes in 5 min at the present rate (the ASM
// functional overview, Tharanathan and others 2010; the trend vector of a flight display).
// A click on a stop selects the machine on both screens (sync.js). The workspace (screen 2) shows it.
//
// The view-model is the console's (useReplayModel, model.js), so the map and the workspace read the same
// plant, the same bands and the same verdict.
import { useEffect, useMemo, useRef, useState } from "react";
import Glyph from "../ui/Glyph";
import useReplayModel, { timeOf } from "../ui/useReplayModel";
import { VITAL, bandLevel, fmt, series, unitOf, vitalLabel } from "../ui/data/model";
import { openWorkspace, useScreens } from "../ui/sync";
import { isDemo, pageQuery, pageTarget, useKeys } from "../ui/keys";
import GoTo from "../ui/GoTo";
import { LAYOUTS } from "./layouts";

const MAP_W = 1440, MAP_H = 620;   // the design box of the map drawing (layouts.js)
const PROJ_MIN = 5;                 // project choice: the trend mark shows the value in 5 min at the present rate
const RATE_S = 120;                 // the rate is taken over the last 2 min of rows
const SHIFT_H = 8;                  // project choice: maintenance due within 8 h shows on the map
// The time-of-day bands of the Jharkhand HTS tariff (energy/data/tariffs/jharkhand.json, JSERC FY 2026-27)
const TOD = [{ name: "off-peak", from: 22, to: 6, f: 0.85 }, { name: "peak", from: 6, to: 10, f: 1.2 },
  { name: "normal", from: 10, to: 18, f: 1.0 }, { name: "peak", from: 18, to: 22, f: 1.2 }];

const q = () => new URLSearchParams(window.location.search);
const getJSON = (u) => fetch(u, { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
const ago = (s) => (s < 90 ? `${Math.max(0, Math.round(s))} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const mean = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
const hourOf = (hms) => { const [h, m, s] = hms.split(":").map(Number); return h + m / 60 + s / 3600; };
const hm = (h) => `${String(Math.floor(((h % 24) + 24) % 24)).padStart(2, "0")}:${String(Math.round((h % 1) * 60) % 60).padStart(2, "0")}`;

// the value of a tag and where it goes: the rate per minute over the last RATE_S
function rateOf(rep, tag, t, mock) {
  if (!rep) return 0;
  const xs = series(rep, tag, t, RATE_S, mock).filter((x) => x != null);
  if (xs.length < 12) return 0;
  const a = mean(xs.slice(0, 5)), b = mean(xs.slice(-5));
  return (b - a) / (((xs.length - 5) * rep.vDt) / 60);
}
// the scale of a shape: the band in the middle, the alarm limits one band width outside it (model.js,
// bandLevel), and a quarter band width beyond them
function scaleOf(b) {
  const w = b.hi - b.lo;
  return { lo: b.lo, hi: b.hi, alo: b.lo - w, ahi: b.hi + w, min: b.lo - 1.25 * w, max: b.hi + 1.25 * w };
}

// ── the stop shapes ──────────────────────────────────────────────────────────────────────────────
// S1: a vertical track (the analog indicator of the high performance HMI practice)
function ShapeTrack({ b, v, rate, level, k = 1 }) {
  const s = scaleOf(b), Hh = 34 * k, Ww = 8 * k;
  const y = (x) => Hh * (1 - (Math.max(s.min, Math.min(s.max, x)) - s.min) / (s.max - s.min));
  const p = v == null ? null : y(v), f = v == null ? null : y(v + rate * PROJ_MIN);
  const col = level === "alarm" ? "var(--alarm)" : level === "warn" ? "var(--warn)" : "var(--ink-strong)";
  return (
    <g>
      <rect x={-Ww / 2} y={0} width={Ww} height={Hh} fill="var(--track)" />
      <rect x={-Ww / 2} y={y(s.hi)} width={Ww} height={y(s.lo) - y(s.hi)} fill="var(--band-fill)" />
      {[s.alo, s.ahi].map((a) => <line key={a} x1={-Ww / 2 - 3 * k} x2={Ww / 2 + 3 * k} y1={y(a)} y2={y(a)} stroke="var(--ink-muted)" strokeWidth={1} />)}
      {p != null && Math.abs(f - p) > 1.5 && <line x1={-Ww / 2 - 4 * k} x2={-Ww / 2 - 4 * k} y1={p} y2={f} stroke="var(--ink-muted)" strokeWidth={2 * k} markerEnd="url(#tip)" />}
      {p != null && <path d={`M${Ww / 2 + 1} ${p} l${6 * k} ${-4 * k} v${8 * k} z`} fill={col} stroke="var(--glyph-outline)" strokeWidth={level ? 1 : 0} />}
    </g>
  );
}
// S2: a horizontal bullet graph (Few)
function ShapeBullet({ b, v, rate, level, k = 1 }) {
  const s = scaleOf(b), Ww = 56 * k, Hh = 8 * k;
  const x = (z) => -Ww / 2 + Ww * (Math.max(s.min, Math.min(s.max, z)) - s.min) / (s.max - s.min);
  const p = v == null ? null : x(v), f = v == null ? null : x(v + rate * PROJ_MIN);
  const col = level === "alarm" ? "var(--alarm)" : level === "warn" ? "var(--warn)" : "var(--ink-strong)";
  return (
    <g>
      <rect x={-Ww / 2} y={0} width={Ww} height={Hh} fill="var(--track)" />
      <rect x={x(s.lo)} y={0} width={x(s.hi) - x(s.lo)} height={Hh} fill="var(--band-fill)" />
      {[s.alo, s.ahi].map((a) => <line key={a} x1={x(a)} x2={x(a)} y1={-3 * k} y2={Hh + 3 * k} stroke="var(--ink-muted)" strokeWidth={1} />)}
      {p != null && Math.abs(f - p) > 1.5 && <line x1={p} x2={f} y1={-5 * k} y2={-5 * k} stroke="var(--ink-muted)" strokeWidth={2 * k} markerEnd="url(#tip)" />}
      {p != null && <rect x={p - 1.5 * k} y={-3 * k} width={3 * k} height={Hh + 6 * k} fill={col} stroke="var(--glyph-outline)" strokeWidth={level ? 1 : 0} />}
    </g>
  );
}
function Shape({ kind, ...p }) { return kind === "s2" ? <ShapeBullet {...p} /> : <ShapeTrack {...p} />; }

// a status glyph inside the map's SVG (the same shapes as Glyph.jsx)
function MapGlyph({ st, size = 12, blink }) {
  const r = size / 2;
  const cls = blink ? "blink" : undefined;
  if (st === "alarm") return <rect className={cls} x={-r} y={-r} width={size} height={size} fill="var(--alarm)" stroke="var(--glyph-outline)" strokeWidth="1.5" />;
  if (st === "warn") return <path className={cls} d={`M0 ${-r * 1.1} L${r * 1.1} ${r * 0.9} H${-r * 1.1} Z`} fill="var(--warn)" stroke="var(--glyph-outline)" strokeWidth="1.5" strokeLinejoin="round" />;
  if (st === "recover") return <circle r={r * 0.85} fill="var(--map-bg)" stroke="var(--ink-strong)" strokeWidth="2.4" />;
  if (st === "busy") return <circle r={r * 0.75} fill="var(--map-bg)" stroke="var(--ink)" strokeWidth="2" strokeDasharray="3 2" />;
  if (st === "ok") return <circle r={r * 0.75} fill="var(--ink)" stroke="var(--map-bg)" strokeWidth="1.5" />;
  return <circle r={r * 0.75} fill="var(--map-bg)" stroke="var(--ink)" strokeWidth="2" />;
}

// ── one stop ─────────────────────────────────────────────────────────────────────────────────────
function Stop({ s, m, rep, shape, mock, sel, onPick, blinkSet, recoverSet }) {
  const st = m.stations[s.name];
  const tag = s.tag || VITAL[s.name]?.tag || null;
  const v = tag ? m.values[tag] : null;
  const band = tag ? m.bands[tag] : null;
  const bl = bandLevel(band, v);
  const level = (st?.level && (!s.tag || s.tag === VITAL[s.name]?.tag) ? st.level : null) || bl || st?.level || null;
  const glyph = recoverSet.has(s.name) && !level ? "recover" : level || st?.glyph || "ok";
  const rate = band ? rateOf(rep, tag, m.t, mock) : 0;
  const unit = tag ? unitOf(tag) : "";
  const vtxt = v == null ? (st ? st.text : "") : `${fmt(v, tag)} ${unit}`.trim();
  const big = level === "alarm" || level === "warn";
  return (
    <g className="stop" transform={`translate(${s.x},${s.y})`} onClick={() => onPick(s.name)}>
      <rect x={-46} y={-30} width={92} height={band ? 84 : 62} fill="transparent" />
      {sel === s.name && [[-44, -30, 1, 1], [44, -30, -1, 1], [-44, band ? 54 : 32, 1, -1], [44, band ? 54 : 32, -1, -1]].map(([x, y, dx, dy], i) => (
        <path key={i} d={`M${x} ${y + 10 * dy} V${y} H${x + 10 * dx}`} fill="none" stroke="var(--select)" strokeWidth="2" />))}
      <MapGlyph st={glyph} size={big ? 20 : 13} blink={blinkSet.has(s.name)} />
      <text className={`sn${big ? " ab" : ""}`} y={-15} textAnchor="middle">{s.name}</text>
      {band ? (
        <g transform={shape === "s2" ? "translate(0,16)" : "translate(0,13)"}>
          <Shape kind={shape} b={band} v={v} rate={rate} level={bl} />
          <text className={`sv ${bl || ""}`} x={shape === "s2" ? 32 : 12} y={shape === "s2" ? 8 : 22} textAnchor="start">{vtxt}</text>
        </g>
      ) : (
        <text className="sv plain" y={26} textAnchor="middle">{vtxt}</text>
      )}
    </g>
  );
}

// ── the map ──────────────────────────────────────────────────────────────────────────────────────
function lineD(l) {
  const pts = [...(l.from ? [l.from] : []), ...(l.via0 || []), ...l.stops.map((s) => [s.x, s.y]), ...(l.via || []), ...(l.end ? [[l.end.x - 34, l.stops[0].y]] : [])];
  return pts.map((p, i) => `${i ? "L" : "M"}${p[0]} ${p[1]}`).join(" ");
}
function pathOf(l, roots, affected) {
  const ix = (n) => l.stops.findIndex((s) => s.name === n);
  const out = [];
  for (const r of roots) {
    const i = ix(r); if (i < 0) continue;
    for (const a of affected) {
      const j = ix(a); if (j < 0 || j === i) continue;
      const [lo, hi] = i < j ? [i, j] : [j, i];
      out.push(l.stops.slice(lo, hi + 1).map((s, k) => `${k ? "L" : "M"}${s.x} ${s.y}`).join(" "));
    }
  }
  return out;
}

function PlantMap({ L, m, rep, shape, mock, sel, onPick, ledger }) {
  const v = m.verdict;
  // the paths of every open incident (verdict.incidents in live mode; the mock verdict has one)
  const incs = v.incidents || (v.state === "incident" || v.state === "recovering" ? [v] : []);
  const roots = incs.flatMap((x) => x.candidates || [x.root]);
  const affected = incs.flatMap((x) => x.affected);
  const blinkSet = new Set(m.cards.filter((c) => c.blink).map((c) => c.station));
  const recoverSet = new Set(m.cards.filter((c) => c.state === "recover").map((c) => c.station));
  const shipped = { frames: m.plant.find((p) => p.k === "frames")?.value, engines: m.plant.find((p) => p.k === "engines")?.value };
  return (
    <div className="map">
      <svg viewBox="0 0 1440 620" width={1440} height={620}>
        <defs>
          <marker id="tip" viewBox="0 0 8 8" refX="6" refY="4" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0 0 L8 4 L0 8 z" fill="var(--ink-muted)" /></marker>
          <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0 0 L10 5 L0 10 z" fill="var(--line-util)" /></marker>
        </defs>
        {L.sections.map((s) => (
          <g key={s.text}><text className="sec" x={20} y={s.y}>{s.text}</text><line x1={110} x2={1060} y1={s.y - 4} y2={s.y - 4} stroke="var(--hairline)" /></g>))}
        {L.blocks.map((b) => (
          <g key={b.title}><rect x={b.x} y={b.y} width={b.w} height={b.h} fill="none" stroke="var(--block)" /><text className="bt" x={b.x + 10} y={b.y + 18}>{b.title}</text></g>))}
        {L.arrows.map(([a, b], i) => <line key={i} x1={a[0]} y1={a[1]} x2={b[0] - 4} y2={b[1]} stroke="var(--line-util)" strokeWidth="2" markerEnd="url(#arr)" />)}
        {L.lines.map((l) => (
          <g key={l.id}>
            {l.title && <text className={`lt ${l.kind}`} x={l.tx} y={l.ty}>{l.title}</text>}
            {(l.stops.length > 1 || l.from || l.via) && <path d={lineD(l)} className={`ln ${l.kind}`} />}
            {l.mid && <text className="mid" x={(l.stops[0].x + l.stops.at(-1).x) / 2} y={l.stops[0].y - 8} textAnchor="middle">{l.mid}</text>}
            {l.end && (<g><line x1={l.end.x - 34} x2={l.end.x - 34} y1={l.stops[0].y - 9} y2={l.stops[0].y + 9} className="term" />
              <text className="endt" x={l.end.x - 24} y={l.stops[0].y + 5}>{shipped[l.end.count] ?? "—"} {l.end.text} shipped</text></g>)}
            {pathOf(l, roots, affected).map((d, i) => <path key={i} d={d} className="fpath" />)}
          </g>
        ))}
        {L.lines.flatMap((l) => l.stops.map((s, i) => (
          <Stop key={`${l.id}-${i}`} s={s} m={m} rep={rep} shape={shape} mock={mock} sel={sel} onPick={onPick} blinkSet={blinkSet} recoverSet={recoverSet} />)))}
      </svg>
      <PlantWide P={L.plantWide} m={m} rep={rep} shape={shape} mock={mock} ledger={ledger} />
    </div>
  );
}

// ── the plant-wide values, larger shapes ─────────────────────────────────────────────────────────
function demandOf(m, rep) {
  const now = m.values["incomer-1.p_kw"] / (m.values["incomer-1.pf"] || 1);
  const h = hourOf(timeOf(rep, m.t));
  const minOfDay = h * 60, start = Math.floor(minOfDay / 30) * 30, e = Math.max(0.5, minOfDay - start);
  const p = series(rep, "incomer-1.p_kw", m.t, e * 60, false), f = series(rep, "incomer-1.pf", m.t, e * 60, false);
  const kva = p.map((x, i) => (x != null && f[i] ? x / f[i] : null)).filter((x) => x != null);
  const avg = mean(kva) ?? now;
  return { now, proj: (avg * e + now * (30 - e)) / 30, from: start / 60, to: (start + 30) / 60, left: 30 - e };
}
function Bullet({ value, limit, w = 300, k = 1 }) {
  const max = limit * 1.25, x = (z) => w * Math.max(0, Math.min(1, z / max));
  const lvl = value > 1.1 * limit ? "alarm" : value > limit ? "warn" : null;
  return (
    <svg width={w} height={22 * k} className="bul">
      <rect x={0} y={5} width={w} height={10} fill="var(--track)" />
      <rect x={0} y={5} width={x(limit)} height={10} fill="var(--band-fill)" />
      <line x1={x(limit)} x2={x(limit)} y1={1} y2={19} stroke="var(--ink-strong)" strokeWidth="2" />
      <line x1={x(1.1 * limit)} x2={x(1.1 * limit)} y1={1} y2={19} stroke="var(--ink-muted)" strokeWidth="1" />
      <rect x={0} y={8} width={x(value)} height={4} fill={lvl === "alarm" ? "var(--alarm)" : lvl === "warn" ? "var(--warn)" : "var(--ink-strong)"} />
    </svg>
  );
}
function PlantWide({ P, m, rep, shape, mock, ledger }) {
  const contract = ledger.today?.summary?.bill?.contract_kva ?? null;
  const d = rep ? demandOf(m, rep) : null;
  const items = [["compressor-1.pressure_barg", "Air header"], ["cool-1.supply_c", "Cooling supply"]];
  return (
    <div className="pw" style={{ left: P.x, top: P.y, width: P.w, height: P.h }}>
      <div className="pwt">Plant-wide</div>
      {items.map(([tag, name]) => {
        const v = m.values[tag], b = m.bands[tag], lvl = bandLevel(b, v);
        return (
          <div key={tag} className="pwi">
            <div className="pwl">{lvl && <Glyph st={lvl} size={14} />}<span>{name}</span><b className={lvl || ""}>{fmt(v, tag)}</b><span className="u">{unitOf(tag)}</span></div>
            {b && <svg width={250} height={shape === "s2" ? 46 : 70} className="pws">
              <g transform={shape === "s2" ? "translate(110,12)" : "translate(16,2)"}><Shape kind={shape} b={b} v={v} rate={rateOf(rep, tag, m.t, mock)} level={lvl} k={shape === "s2" ? 3.0 : 1.9} /></g>
              {shape !== "s2" && <text className="pwn" x={44} y={28}>normal {fmt(b.lo, tag)} to {fmt(b.hi, tag)}</text>}
            </svg>}
            {shape === "s2" && b && <div className="pwn2">normal {fmt(b.lo, tag)} to {fmt(b.hi, tag)} {unitOf(tag)}</div>}
          </div>
        );
      })}
      <div className="pwi">
        <div className="pwl"><span>Site demand</span><b>{d ? fmt(d.now) : "—"}</b><span className="u">kVA</span></div>
        {contract && d ? <><Bullet value={d.now} limit={contract} w={250} /><div className="pwn2">contract {fmt(contract)} kVA</div></> : null}
      </div>
      <div className="pwi">
        <div className="pwl"><span>Power factor</span><b>{fmt(m.values["incomer-1.pf"], "x.pf")}</b></div>
      </div>
    </div>
  );
}

// ── the windows ──────────────────────────────────────────────────────────────────────────────────
function VerdictWin({ m, rep, sinceCalm, ack }) {
  const v = m.verdict;
  const card = m.cards.find((c) => c.station === v.root && c.needsAck);
  if (v.state === "steady") {
    return (
      <div className="win verdict calm" data-spot>
        <Glyph st="ok" size={18} /><b className="big">All stations normal</b>
        {sinceCalm != null && <span className="muted">{ago(Math.max(0, m.t - sinceCalm))}</span>}
      </div>
    );
  }
  if (v.state === "incident" || v.state === "recovering") {
    const path = [...(v.candidates || [v.root]), ...(v.medium ? [v.medium] : []), ...v.affected].join(" → ");
    return (
      <div className="win verdict" data-spot>
        <div className="vr1">
          <Glyph st={v.state === "incident" ? "alarm" : "recover"} size={22} blink={!!card?.blink} />
          <span className="muted">{v.state === "incident" ? "Root cause" : "Recovering"}</span>
          <b className="who">{(v.candidates || [v.root]).join(" or ")}</b>
          <span className="path">{path}</span>
          <span className="sp" />
          {v.strength != null && <span className="muted">strength {Math.round(v.strength * 100)} %</span>}
          {v.opened != null && <span className="muted">opened {timeOf(rep, rep.t0 + v.opened)}</span>}
          {card && <button className="btn" data-key="a" onClick={() => ack(card)}>Acknowledge</button>}
        </div>
        {v.state === "incident" && v.todo && <div className="vr3"><b>First action:</b> {v.todo}</div>}
        {v.others?.length > 0 && v.others.map((o) => (
          <div key={o.id ?? o.root} className="vr4">
            <Glyph st={o.state === "incident" ? "alarm" : "recover"} size={16} />
            <span className="muted">{o.state === "incident" ? "Also open, root cause" : "Also open, recovering"}</span>
            <b className="who2">{(o.candidates || [o.root]).join(" or ")}</b>
            <span className="path">{[...(o.candidates || [o.root]), ...(o.medium ? [o.medium] : []), ...o.affected].join(" → ")}</span>
            <span className="muted">opened {timeOf(rep, rep.t0 + o.opened)}</span>
            {o.state === "incident" && <span className="todo"><b>First action:</b> {o.todo}</span>}
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="win verdict" data-spot>
      <div className="vr1"><Glyph st={v.state === "unnamed" ? "alarm" : "warn"} size={20} /><b className="big">{v.title}</b></div>
      <div className="vr2"><span>{v.text}</span></div>
    </div>
  );
}

function AlarmWin({ m, ack, onPick }) {
  const cards = m.cards.filter((c) => !c.leaving);
  const recent = cards.filter((c) => c.state === "active" && m.t - c.since <= 600).length;
  const flood = recent > 10;
  return (
    <div className="win alarms" data-spot>
      <div className="wh">Alarms<span className="meta">{cards.filter((c) => c.state === "active").length} active{flood ? `, flood: ${recent} new in 10 min` : ""}</span></div>
      <div className="wb">
        {!cards.length && <p className="muted">No alarms</p>}
        {cards.map((c) => (
          <div key={c.key} className="al">
            <Glyph st={c.state === "recover" ? "recover" : c.level} size={14} blink={c.blink} />
            <div className="alb">
              <div><b className="name" onClick={() => onPick(c.station)}>{c.station}</b> <span className="muted">{ago(m.t - c.since)}</span></div>
              <div className="alr">{c.state === "recover" ? "Recovering" : c.reasons[0]}</div>
            </div>
            {c.needsAck && <button className="btn" data-key="a" onClick={() => ack(c)}>Acknowledge</button>}
          </div>
        ))}
      </div>
    </div>
  );
}

function NextWin({ m, rep, ledger, replay }) {
  const h = hourOf(timeOf(rep, m.t));
  const d = demandOf(m, rep);
  const contract = ledger.today?.summary?.bill?.contract_kva ?? null;
  const band = TOD.find((b) => (b.from < b.to ? h >= b.from && h < b.to : h >= b.from || h < b.to));
  const nextB = TOD.find((b) => b.from === band.to);
  const toNext = ((band.to - h + 24) % 24);
  const waste = Object.entries(ledger.today?.waste_rs_per_h || {}).sort((a, b) => b[1] - a[1]).slice(0, 3);
  const parts = (ledger.maint?.parts || []).filter((p) => p.data && p.hours_to_due != null).sort((a, b) => a.hours_to_due - b.hours_to_due);
  const due = parts.filter((p) => p.hours_to_due <= SHIFT_H);
  const noLedger = "No ledger data";
  return (
    <div className="win next" data-spot>
      <div className="wh">The next 60 min</div>
      <div className="wb">
        <section>
          <div className="nl"><span>Demand block {hm(d.from)} to {hm(d.to)}</span><span className="muted">{Math.round(d.left)} min left</span></div>
          {contract ? <>
            <Bullet value={d.proj} limit={contract} w={300} />
            <div className="muted small">→ {fmt(d.proj)} kVA, {Math.round((100 * d.proj) / contract)} % of contract</div>
          </> : <div className="muted small">→ {fmt(d.proj)} kVA</div>}
        </section>
        <section>
          <div className="nl"><span>Tariff band: <b>{band.name}</b> (x {band.f.toFixed(2)})</span></div>
          <div className="muted small">{nextB ? `next: ${nextB.name} (x ${nextB.f.toFixed(2)}) at ${hm(band.to)}` : ""}</div>
        </section>
        <section>
          <div className="nl"><span>Waste now</span></div>
          {!ledger.today ? <div className="muted small">{noLedger}</div>
            : waste.length ? waste.map(([k, rs]) => <div key={k} className="kv"><span>{k}</span><b>Rs {fmt(rs)} /h</b></div>)
              : <div className="muted small">None</div>}
        </section>
        <section>
          <div className="nl"><span>Maintenance</span></div>
          {!ledger.maint ? <div className="muted small">{noLedger}</div>
            : due.length ? due.slice(0, 2).map((p) => <div key={p.asset + p.part} className="kv"><span>{p.asset}: {p.part}</span><b>in {p.hours_to_due.toFixed(1)} h</b></div>)
              : parts[0] ? <div className="kv"><span>{parts[0].asset}: {parts[0].part.split(":")[0]}</span><b>{Math.round(parts[0].days_to_due)} d</b></div> : null}
        </section>
      </div>
    </div>
  );
}

function GrafanaFrame({ tag, title, minutes = 30, theme, on }) {
  if (!on) return <div className="gf-off">Grafana not reachable</div>;
  const src = `/grafana/d-solo/visr-console/visr-console?orgId=1&panelId=1&var-tag=${encodeURIComponent(tag)}&var-title=${encodeURIComponent(title)}&from=now-${minutes}m&to=now&refresh=5s&theme=${theme}`;
  return <iframe className="gf" src={src} title={`${title}, Grafana`} />;
}
function Trends({ m, theme, gfOn }) {
  const v = m.verdict;
  const rootTag = (v.state === "incident" || v.state === "recovering") ? VITAL[v.root]?.tag : null;
  const slots = [
    { tag: "incomer-1.p_kw", title: "Site power, kW" },
    { tag: "compressor-1.pressure_barg", title: "Air header, barg" },
    { tag: "cool-1.supply_c", title: "Cooling supply, °C" },
  ];
  return (
    <div className="trends">
      {slots.map((s) => (
        <div key={s.tag} className="win trend" data-spot>
          <div className="wh">{s.title}</div>
          <GrafanaFrame tag={s.tag} title={s.title} theme={theme} on={gfOn} />
        </div>
      ))}
      <div className="win trend">
        <div className="wh">{rootTag ? `Root: ${v.root}, ${vitalLabel(rootTag)}` : "Incident trend"}</div>
        {rootTag ? <GrafanaFrame tag={rootTag} title={`${v.root}: ${vitalLabel(rootTag)}`} theme={theme} on={gfOn} />
          : <div className="gf-off">No incident</div>}
      </div>
    </div>
  );
}

// the map cell: the 1440 x 620 design box, scaled to fit the cell and centered in it
function MapFit({ children }) {
  const cell = useRef(null);
  const [fit, setFit] = useState({ k: 1, x: 0, y: 0 });
  useEffect(() => {
    const el = cell.current;
    if (!el) return undefined;
    const f = () => {
      const w = el.clientWidth, h = el.clientHeight;
      const k = Math.max(0.2, Math.min(w / MAP_W, h / MAP_H));
      setFit({ k, x: Math.max(0, (w - MAP_W * k) / 2), y: Math.max(0, (h - MAP_H * k) / 2) });
    };
    f();
    const ro = new ResizeObserver(f);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return (
    <div className="mapcell" ref={cell} data-spot>
      <div className="mapfit" style={{ transform: `translate(${fit.x}px, ${fit.y}px) scale(${fit.k})` }}>{children}</div>
    </div>
  );
}

// ── the page ─────────────────────────────────────────────────────────────────────────────────────
export default function MapApp() {
  const u = useMemo(q, []);
  const replay = u.get("src") === "replay";
  const [layout, setLayout] = useState(u.get("layout") === "m2" ? "m2" : "m1");
  const [shape, setShape] = useState(u.get("shape") === "s2" ? "s2" : "s1");
  const [theme, setTheme] = useState(u.get("theme") === "dark" ? "dark" : "light");
  const [sel, setSel] = useState(u.get("sel") || null);
  const [gfOn, setGfOn] = useState(false);
  const [ledger, setLedger] = useState({ today: null, maint: null, at: null });
  const D = useReplayModel({ mock: true, speed: Number(u.get("speed") || 20), startRel: Number(u.get("t") || 0) });
  const m = D.model, rep = D.rep;
  const mockOn = !D.live && (D.server ? D.server.mock : true);
  const calm = useRef(null);

  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    p.set("layout", layout); p.set("shape", shape); p.set("theme", theme);
    window.history.replaceState(null, "", `?${p}`);
  }, [layout, shape, theme]);
  useEffect(() => { fetch("/grafana/api/health").then((r) => setGfOn(r.ok)).catch(() => setGfOn(false)); }, []);
  useEffect(() => {
    if (replay) return undefined;
    let alive = true;
    const f = async () => {
      const [today, maint] = await Promise.all([getJSON("/api/live/energy/today"), getJSON("/api/live/energy/maintenance")]);
      if (alive) setLedger({ today, maint, at: today ? Date.now() : null });
    };
    f(); const id = setInterval(f, 30000);
    return () => { alive = false; clearInterval(id); };
  }, [replay]);

  const send = useScreens((msg) => {
    if (msg.type === "select") setSel(msg.name || null);
    if (msg.type === "ack" && m) for (const c of m.cards) if (c.station === msg.station && c.needsAck) D.ack(c.key);
  });
  const onPick = (name) => { const n = name === sel ? null : name; setSel(n); send({ type: "select", name: n }); };
  // keys (ui/keys.js, 2026-12-06): / goes to a machine, t switches the theme, Esc clears the selection;
  // a acknowledges, w opens the workspace, e energy and maintenance ([data-key] controls)
  const demo = useMemo(isDemo, []);
  const proto = u.get("proto") === "1";               // the layout and shape choices of the prototype: ?proto=1
  useKeys((k) => {
    if (k === "t") { setTheme((x) => (x === "dark" ? "light" : "dark")); return true; }
    if (k === "Escape") { setSel(null); send({ type: "select", name: null }); return true; }
    return false;
  });
  const ack = (c) => { D.ack(c.key); send({ type: "ack", station: c.station }); };

  // "normal since": the start of the rows held when the page opens on a calm plant, else the moment the
  // verdict went back to steady
  const first = useRef(true);
  if (m) {
    if (m.verdict.state !== "steady") calm.current = null;
    else if (calm.current == null) calm.current = first.current && rep ? rep.t0 : m.t;
    first.current = false;
  }
  const L = LAYOUTS[layout];
  const source = D.live ? `Live plant, day ${D.live.seed}` : D.server ? "Recording on the server clock" : "Recording with the mock incident (an air header loss at compressor-1)";

  return (
    <div className="mapapp">
        <div className="win top">
          <span className="brand">VISR</span><span>Plant map</span>
          {(!D.live || D.live.stale || (!replay && !ledger.at)) && <span className="muted src" title={source}>{!D.live ? "Recording" : D.live.stale ? "No new plant data" : "No ledger data"}</span>}
          <span className="sp" />
          {proto && !demo && <>
            <span className="muted proto">Prototype:</span>
            <span className="choice"><button className={layout === "m1" ? "on" : ""} onClick={() => setLayout("m1")}>M1 lines</button><button className={layout === "m2" ? "on" : ""} onClick={() => setLayout("m2")}>M2 areas</button></span>
            <span className="choice"><button className={shape === "s1" ? "on" : ""} onClick={() => setShape("s1")}>S1 track</button><button className={shape === "s2" ? "on" : ""} onClick={() => setShape("s2")}>S2 bullet</button></span>
          </>}
          <span className="choice"><button className={theme === "light" ? "on" : ""} onClick={() => setTheme("light")}>Light</button><button className={theme === "dark" ? "on" : ""} onClick={() => setTheme("dark")}>Dark</button></span>
          <button className="cmd" data-key="w" onClick={() => (demo ? window.location.assign(`/workspace${window.location.search}`) : openWorkspace(window.location.search))}>Open the workspace</button>
          <a className="cmd" href={`/energy${pageQuery(theme)}`} target={pageTarget("visr-energy")} data-key="e">Energy and maintenance</a>
          <b className="clock">{m && rep ? timeOf(rep, m.t) : "--:--:--"}</b>
        </div>
        <GoTo names={L.lines.flatMap((l) => l.stops.map((x) => x.name)).filter((x, i, a) => a.indexOf(x) === i)} onGo={(n) => { setSel(n); send({ type: "select", name: n }); }} />
        {!m && <div className="wait">{D.error ? `No plant data: ${D.error}` : D.live?.warming ? "The live plant warms up." : "Loading the plant."}</div>}
        {m && rep && (
          <div className="mbody">
            <VerdictWin m={m} rep={rep} sinceCalm={calm.current} ack={ack} />
            <MapFit><PlantMap L={L} m={m} rep={rep} shape={shape} mock={mockOn} sel={sel} onPick={onPick} ledger={ledger} /></MapFit>
            <div className="key"><span><Glyph st="alarm" />alarm</span><span><Glyph st="warn" />warning</span><span><Glyph st="recover" />recovering</span><span><Glyph st="ok" />running</span><span><Glyph st="idle" />idle</span>
              </div>
            <Trends m={m} theme={theme} gfOn={gfOn} />
            <div className="side">
              <AlarmWin m={m} ack={ack} onPick={onPick} />
              <NextWin m={m} rep={rep} ledger={ledger} replay={replay || !D.live} />
            </div>
          </div>
        )}
    </div>
  );
}
