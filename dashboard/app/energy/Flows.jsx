"use client";
// Where the electricity goes (2026-12-06): a flow diagram of the ledger's period, for the owner. The grid
// import and the engine-test dyno's feed-back feed the site network. The network feeds the groups of
// loads (energy/report.py) and the losses, and each group its five largest loads. The width of a band is
// its energy (kWh) or its share of the bill (Rs, the ledger's cost shares).
//
// "With the plan" applies the plan's measures (energy/plan.py): a measure's yearly saving cuts its load
// by the same share of the load's yearly energy, solar takes part of the grid import, and the cut shows
// as a band to "saved by the plan". The savings are upper bounds, as in the plan. The bands move from one
// state to the other (CSS transitions of the path geometry), so the shift is visible.
//
// This is a diagram of one period, like the plant map, not a graph over time: the graphs of the page
// stay Grafana panels (the "Comparisons" view).
import { useMemo } from "react";
import { flowsOf } from "./compare";

const VW = 1300, VH = 860, PT = 46, PB = 14, NW = 14;   // PT: room above the columns for the network's label
const COL_X = [190, 450, 720, 990];             // the node columns; labels left of column 0, right of 1 to 3
const GAP = [18, 0, 14, 6];
const LABEL_H = 36;                               // two lines of label

const n0 = (x) => Math.round(x).toLocaleString("en-IN");
const fmtV = (v, money) => (money ? `Rs ${n0(v)}` : `${n0(v)} kWh`);

// one layout for the union of the nodes of both states, so a node that only one state has grows from
// zero height and every band moves smoothly between the states
function layout(cur, other) {
  const ids = [], seen = new Set();
  for (const f of [cur, other]) for (const n of f.nodes) if (!seen.has(n.id)) { seen.add(n.id); ids.push(n); }
  const byId = Object.fromEntries(cur.nodes.map((n) => [n.id, n]));
  const cols = [0, 1, 2, 3].map((c) => ids.filter((n) => n.col === c).map((n) => ({ ...n, value: byId[n.id]?.value || 0, label: byId[n.id]?.label || n.label })));
  // column order: sources as given, groups then losses, loads in the order of their group, saved last
  const groupOrder = cols[2].map((n) => n.id);
  const parentOf = Object.fromEntries([...cur.links, ...other.links].filter((l) => l.to && l.from).map((l) => [l.to, l.from]));
  cols[3].sort((a, b) => (a.id === "saved") - (b.id === "saved") || groupOrder.indexOf(parentOf[a.id]) - groupOrder.indexOf(parentOf[b.id]));
  const k = Math.min(...cols.map((c, i) => {
    const total = c.reduce((a, n) => a + n.value, 0), gaps = Math.max(0, c.filter((n) => n.value > 0).length - 1) * GAP[i];
    return total > 0 ? (VH - PT - PB - gaps) / total : Infinity;
  }));
  const pos = {};
  cols.forEach((c, i) => {
    const total = c.reduce((a, n) => a + n.value * k, 0) + Math.max(0, c.filter((n) => n.value > 0).length - 1) * GAP[i];
    let y = PT + Math.max(0, (VH - PT - PB - total) / 2);
    for (const n of c) {
      const h = n.value * k;
      pos[n.id] = { ...n, x: COL_X[i], y, h };
      if (n.value > 0) y += h + GAP[i];
    }
  });
  // the bands: at each node, the outgoing bands in the order of their targets, the incoming in the order
  // of their sources
  const keyOf = (l) => `${l.from}>${l.to}`;
  const curL = Object.fromEntries(cur.links.map((l) => [keyOf(l), l]));
  const allL = [], lseen = new Set();
  for (const f of [cur, other]) for (const l of f.links) if (!lseen.has(keyOf(l))) { lseen.add(keyOf(l)); allL.push(l); }
  const outY = {}, inY = {};
  const sorted = (xs, f) => [...xs].sort((a, b) => pos[f(a)].y - pos[f(b)].y);
  const bands = [];
  for (const id of Object.keys(pos)) {
    let y = pos[id].y;
    for (const l of sorted(allL.filter((x) => x.from === id), (x) => x.to)) { const v = (curL[keyOf(l)]?.value || 0) * k; outY[keyOf(l)] = [y, v]; y += v; }
    y = pos[id].y;
    for (const l of sorted(allL.filter((x) => x.to === id), (x) => x.from)) { const v = (curL[keyOf(l)]?.value || 0) * k; inY[keyOf(l)] = y; y += v; }
  }
  for (const l of allL) {
    const [y0, h] = outY[keyOf(l)], y1 = inY[keyOf(l)];
    const x0 = pos[l.from].x + NW, x1 = pos[l.to].x, xm = (x0 + x1) / 2;
    const d = `M${x0} ${y0} C${xm} ${y0} ${xm} ${y1} ${x1} ${y1} L${x1} ${y1 + h} C${xm} ${y1 + h} ${xm} ${y0 + h} ${x0} ${y0 + h} Z`;
    bands.push({ key: keyOf(l), d, kind: l.kind, value: curL[keyOf(l)]?.value || 0, from: l.from, to: l.to });
  }
  // labels: a node shows its label when it is tall enough and its label keeps LABEL_H from the label
  // above it in the same column (the hover title still names every band)
  const nodes = Object.values(pos);
  for (const x of COL_X) {
    let last = -Infinity;
    for (const n of nodes.filter((m) => m.x === x).sort((a, b) => a.y - b.y)) {
      const c = n.y + n.h / 2;
      n.show = n.value > 0 && n.h >= 4 && c - last >= LABEL_H;
      if (n.show) last = c;
    }
  }
  return { nodes, bands };
}

export default function Flows({ summary, plan, money, withPlan, hoursPerYear }) {
  const L = useMemo(() => {
    const base = flowsOf(summary, { money, hoursPerYear });
    const planned = plan ? flowsOf(summary, { money, plan, hoursPerYear }) : null;
    if (!base) return null;
    return layout(withPlan && planned ? planned : base, planned || base);
  }, [summary, plan, money, withPlan, hoursPerYear]);
  if (!L) return <p className="muted">The ledger holds no closed block yet.</p>;
  const busV = L.nodes.find((n) => n.id === "bus")?.value || 1;
  return (
    <svg className="flows" viewBox={`0 0 ${VW} ${VH}`} preserveAspectRatio="xMidYMid meet" role="img" aria-label="Where the electricity goes">
      {L.bands.map((b) => (
        <path key={b.key} className={`band ${b.kind || ""}${b.value > 0 ? "" : " zero"}`} style={{ d: `path("${b.d}")` }} d={b.d}>
          <title>{`${b.from} to ${b.to}: ${fmtV(b.value, money)}`}</title>
        </path>
      ))}
      {L.nodes.map((n) => {
        const left = n.x === COL_X[0], bus = n.id === "bus";
        const show = bus || n.show;
        const ty = bus ? n.y - 30 : n.y + n.h / 2;     // the network's label stands above it
        return (
          <g key={n.id} className={`node ${n.id === "saved" || n.id === "planned" ? "plan" : ""}`}>
            <rect style={{ y: n.y, height: Math.max(n.value > 0 ? 1 : 0, n.h) }} x={n.x} y={n.y} width={NW} height={Math.max(0, n.h)} />
            <g className="lbl" style={{ transform: `translate(${left ? n.x - 10 : bus ? n.x + NW / 2 : n.x + NW + 8}px, ${ty}px)`, opacity: show ? 1 : 0 }}>
              <text textAnchor={left ? "end" : bus ? "middle" : "start"} dy="-0.15em" className="nl">{n.label}</text>
              <text textAnchor={left ? "end" : bus ? "middle" : "start"} dy="1.05em" className="nv">{fmtV(n.value, money)}{n.id !== "bus" ? `, ${Math.round((100 * n.value) / busV)} %` : ""}</text>
            </g>
          </g>
        );
      })}
    </svg>
  );
}
