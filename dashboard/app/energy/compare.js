// The owner's comparisons (2026-12-06): this month and this year against earlier periods, from the
// energy ledger's owner view (GET /owner of energy/service.py). Pure functions with no browser or Node
// API, so the energy page and the preview's replay exporter (deploy/preview/replay-exporter.mjs) read
// the same numbers.
//
// The periods:
//   metered month   a month that the ledger has held (owner.year.metered). Its values are scaled from
//                   the hours held to the operating hours of the whole month ("at the present rate").
//   projected month a month of the baseline year (owner.year.months): the accepted load models at the
//                   site weather, scaled to the operating hours of the year (energy/year.py).
// A month that is metered replaces the projected one. Until the ledger has held a month, "last month"
// and "last year" are the baseline year's projection of that calendar month, and the labels say so.
// The plan's savings (owner.plan.totals) are upper bounds (energy/plan.py), so "with the plan" is too.

const HOURS_YEAR = 8760;

export const monthName = (ym) => ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"][Number(ym.slice(5, 7)) - 1];
const daysIn = (ym) => new Date(Date.UTC(Number(ym.slice(0, 4)), Number(ym.slice(5, 7)), 0)).getUTCDate();
const prevMonth = (ym) => {
  const y = Number(ym.slice(0, 4)), m = Number(ym.slice(5, 7));
  return m === 1 ? `${y - 1}-12` : `${y}-${String(m - 1).padStart(2, "0")}`;
};
const co2t = (m) => ((m.scope1_kg || 0) + (m.scope2_kg || 0)) / 1000;

// one month in common units: MWh, bill in Rs lakh, t CO2 (scope 1 + 2)
function unitsOf(m, scale = 1) {
  return { mwh: (m.kwh * scale) / 1000, lakh: (m.bill_rs * scale) / 1e5, co2: co2t(m) * scale };
}

// the metered month at the present rate: the hours held, scaled to the operating hours of the month
// (the share of the year's hours that the plant operates, as the projected months use)
function meteredScale(m, opHours) {
  const monthH = m.month_hours || 24 * 30;
  return m.hours > 0 ? (monthH * (opHours / HOURS_YEAR)) / m.hours : 0;
}

// The months of the owner's year: the projected baseline year, with each metered month beside it.
export function monthsOf(owner) {
  const Y = owner?.year;
  if (!Y?.months) return null;
  const op = owner?.plan?.hours_per_year || owner?.health?.hours_per_year || 7200;
  const metered = Y.metered || {};
  const keys = Object.keys(Y.months).sort();
  const rows = keys.map((k) => ({ month: k, projected: unitsOf(Y.months[k]), metered: null }));
  for (const [k, m] of Object.entries(metered)) {
    const r = rows.find((x) => x.month === k) || rows.find((x) => x.month.slice(5) === k.slice(5));
    const v = { ...unitsOf(m, meteredScale(m, op)), hours: m.hours };
    if (r) r.metered = v; else rows.push({ month: k, projected: null, metered: v });
  }
  const current = Object.keys(metered).sort().at(-1) || null;
  return { rows, current, op };
}

// the value of calendar month ym: metered if the ledger holds it, else the baseline year's projection
// of the same calendar month (the baseline year may be another year)
function valueOf(M, ym) {
  const r = M.rows.find((x) => x.month === ym && x.metered) || M.rows.find((x) => x.month === ym);
  if (r?.metered) return { v: r.metered, basis: "metered" };
  const p = M.rows.find((x) => x.month.slice(5) === ym.slice(5) && x.projected);
  return p ? { v: p.projected, basis: "projected" } : null;
}

// The comparisons. scope "month": this month at the present rate against the same month of the baseline
// year, last month and the average month of the baseline year. scope "year": the baseline year, this
// year as forecast (metered months + projected rest), and this year with the plan.
export function comparisons(owner) {
  const M = monthsOf(owner);
  if (!M || !M.current) return null;
  const cur = M.rows.find((x) => x.month === M.current);
  const same = M.rows.find((x) => x.month.slice(5) === M.current.slice(5) && x.projected)?.projected;
  const last = valueOf(M, prevMonth(M.current));
  const proj = M.rows.filter((x) => x.projected).map((x) => x.projected);
  const avg = proj.length ? { mwh: proj.reduce((a, x) => a + x.mwh, 0) / proj.length, lakh: proj.reduce((a, x) => a + x.lakh, 0) / proj.length, co2: proj.reduce((a, x) => a + x.co2, 0) / proj.length } : null;
  const month = [
    { period: `${monthName(M.current)}, metered`, v: cur.metered, note: `${cur.metered.hours.toFixed(1)} h held, scaled to the month` },
    same && { period: `${monthName(M.current)}, baseline`, v: same, note: "the same month of the baseline year, projected" },
    last && { period: `${monthName(prevMonth(M.current))}, ${last.basis}`, v: last.v, note: last.basis === "metered" ? "last month, metered" : "last month, projected from the baseline" },
    avg && { period: "Baseline average month", v: avg, note: "the mean month of the baseline year" },
  ].filter(Boolean);

  const Yt = owner.year.year;
  const base = Yt ? { mwh: Yt.kwh / 1000, lakh: Yt.bill_rs / 1e5, co2: (Yt.scope1_t || 0) + (Yt.scope2_t || 0) } : null;
  const fc = { mwh: 0, lakh: 0, co2: 0 };
  for (const r of M.rows) { const v = r.metered || r.projected; if (v) { fc.mwh += v.mwh; fc.lakh += v.lakh; fc.co2 += v.co2; } }
  const T = owner.plan?.totals;
  const withPlan = T ? { mwh: fc.mwh - (T.saving_kwh_year || 0) / 1000, lakh: fc.lakh - (T.saving_rs_year || 0) / 1e5, co2: fc.co2 - (T.co2_t_year || 0) } : null;
  const year = [
    base && { period: "Baseline year", v: base, note: "projected from the accepted load models" },
    { period: "This year, forecast", v: fc, note: "metered months at the present rate, projected rest" },
    withPlan && { period: "This year, with the plan", v: withPlan, note: "the forecast less the plan's savings (upper bounds)" },
  ].filter(Boolean);
  return { current: M.current, month, year, months: M.rows };
}

// The comparisons as Prometheus text, for the replay exporter. One gauge per unit, labels scope, period
// and order (Grafana sorts the bars by order).
export function promText(owner) {
  const C = comparisons(owner);
  if (!C) return "";
  const esc = (s) => String(s).replace(/\\/g, "\\\\").replace(/"/g, '\\"');
  const out = [];
  const units = [["mwh", "visr_energy_cmp_mwh"], ["lakh", "visr_energy_cmp_bill_lakh"], ["co2", "visr_energy_cmp_co2_t"]];
  for (const scope of ["month", "year"]) {
    C[scope].forEach((r, i) => {
      for (const [k, name] of units) out.push(`${name}{scope="${scope}",period="${esc(r.period)}",order="${i + 1}"} ${r.v[k]}`);
    });
  }
  for (const r of C.months) {
    if (r.projected) out.push(`visr_energy_month_mwh{month="${r.month}",basis="baseline year, projected"} ${r.projected.mwh}`);
    if (r.metered) out.push(`visr_energy_month_mwh{month="${r.month}",basis="metered, at the present rate"} ${r.metered.mwh}`);
  }
  return `${out.join("\n")}\n`;
}

// ── the flow of electricity (the "Where the electricity goes" diagram of the energy page) ──────────
// The groups of loads of energy/report.py (groups(), from the plant's network). The diagram checks each
// group's sum against the ledger's groups_kwh: a load not listed here goes to "other loads".
export const GROUP_OF = {
  "press-1": "frame line", "press-2": "frame line", "pierce-1": "frame line", "lmp-1": "frame line", "conveyor-1": "frame line",
  "plasma-1": "frame line", "qa-scanner-1": "frame line", "rivet-1": "frame line", "weld-1": "frame line", "weld-2": "frame line",
  "crane-1": "frame line", "crane-2": "frame line", "fume-weld-1": "frame line", "fume-weld-2": "frame line", "blast-1": "frame line",
  "ced-1": "frame line", "chiller-1": "frame line",
  "pallet-1": "engine line", "washer-1": "engine line", "cold-1": "engine line", "hot-1": "engine line", "tight-1": "engine line", "tight-2": "engine line",
  "compressor-1": "utilities", "cool-1-pump": "utilities", "cool-1-tower": "utilities",
  "lights-asm": "building", "vent-asm": "building", "airwash-asm": "building", "lights-office": "building", "aircon-office": "building",
  "plug-office": "building", "lights-fab": "building", "vent-fab": "building", "airwash-fab": "building",
  "apfc-1": "power factor correction", "apfc-2": "power factor correction",
};
export const GROUPS = ["frame line", "engine line", "utilities", "building", "power factor correction"];
const TOP = 5;                       // project choice: the five largest loads of a group show by name

// The flows of a ledger summary (today or the period held), in kWh or in Rs (the cost shares of the
// bill). plan: the plan's measures; with it, each measure's yearly saving cuts its load by the same
// share of the load's yearly energy (upper bounds), solar adds a source, and the cut goes to "saved".
// Returns { nodes: [{id, col, label, value}], links: [{from, to, value, kind}] }.
export function flowsOf(summary, { money = false, plan = null, hoursPerYear = 7200 } = {}) {
  if (!summary?.loads_kwh || !summary?.balance) return null;
  const bal = summary.balance, loads = summary.loads_kwh;
  const rate = money ? (summary.bill?.total && bal.incomer_kwh ? summary.bill.total / bal.incomer_kwh : 0) : 1;
  const val = (ld) => (money ? Math.max(0, summary.cost_shares?.[ld] ?? loads[ld] * rate) : loads[ld]);
  const scaleYear = summary.hours > 0 ? hoursPerYear / summary.hours : 0;
  const cut = {};                    // load -> share saved by the plan
  let solarShare = 0;
  if (plan?.measures) {
    for (const m of plan.measures) {
      if (m.kind === "solar") { solarShare += scaleYear && bal.incomer_kwh ? m.saving_kwh_year / (bal.incomer_kwh * scaleYear) : 0; continue; }
      if (!m.asset || !loads[m.asset] || !(m.saving_kwh_year > 0)) continue;
      const yearKwh = loads[m.asset] * scaleYear;
      cut[m.asset] = Math.min(0.9, (cut[m.asset] || 0) + m.saving_kwh_year / yearKwh);
    }
    solarShare = Math.min(0.9, solarShare);
  }
  const nodes = new Map(), links = [];
  const node = (id, col, label) => { if (!nodes.has(id)) nodes.set(id, { id, col, label, value: 0 }); return nodes.get(id); };
  const link = (from, to, value, kind = "") => { if (value > 0) links.push({ from, to, value, kind }); };

  // loads by group: the top loads by name, the rest as "other <group>"
  const byGroup = {};
  for (const ld of Object.keys(loads)) { const g = GROUP_OF[ld] || "other loads"; (byGroup[g] ||= []).push(ld); }
  let saved = 0, used = 0;
  for (const g of [...GROUPS, "other loads"]) {
    const list = (byGroup[g] || []).filter((ld) => val(ld) > 0).sort((a, b) => val(b) - val(a));
    if (!list.length) continue;
    node(g, 2, g);
    const top = list.slice(0, TOP), rest = list.slice(TOP);
    for (const ld of top) {
      const v = val(ld), s = v * (cut[ld] || 0);
      node(ld, 3, ld); link(g, ld, v - s); saved += s; used += v;
      if (s > 0) { node("saved", 3, "saved by the plan"); link(g, "saved", s, "saved"); }
    }
    if (rest.length) {
      const v = rest.reduce((a, ld) => a + val(ld), 0), s = rest.reduce((a, ld) => a + val(ld) * (cut[ld] || 0), 0);
      node(`other ${g}`, 3, `${rest.length} more`); link(g, `other ${g}`, v - s); saved += s; used += v;
      if (s > 0) { node("saved", 3, "saved by the plan"); link(g, "saved", s, "saved"); }
    }
  }
  const losses = (bal.transformer_loss_kwh || 0) + (bal.cable_loss_kwh || 0) + Math.max(0, bal.rest_kwh || 0);
  const lossV = money ? Math.max(0, summary.cost_shares?.["losses and unmetered"] ?? losses * rate) : losses;
  // the site bus: what the loads use plus the losses; it is fed by the grid import, the dyno's feed-back
  // (hot-1 turns engine-test diesel into electricity) and, with the plan, solar
  const bus = node("bus", 1, "site network");
  // in Rs, the dyno's feed-back is the credit of hot-1 in the cost shares (its net is negative)
  const fed = money ? Math.max(0, -(summary.cost_shares?.["hot-1"] ?? 0)) : bal.export_kwh || 0;
  const need = used + lossV;
  const solar = (need - fed) * solarShare;
  const grid = Math.max(0, need - fed - solar - saved);
  node("grid", 0, money ? "electricity bill" : "grid import"); link("grid", "bus", grid);
  if (fed > 0) { node("dyno", 0, money ? "dyno credit" : "dyno feed-back"); link("dyno", "bus", fed, "fed"); }
  if (solar > 0) { node("solar", 0, "rooftop solar (plan)"); link("solar", "bus", solar, "solar"); }
  if (saved > 0) { node("planned", 0, "avoided by the plan"); link("planned", "bus", saved, "saved"); }
  node("losses", 2, "losses"); link("bus", "losses", lossV, "loss");
  for (const g of [...GROUPS, "other loads"]) {
    if (!nodes.has(g)) continue;
    link("bus", g, links.filter((l) => l.from === g).reduce((a, l) => a + l.value, 0));
  }
  for (const l of links) { nodes.get(l.from).out = (nodes.get(l.from).out || 0) + l.value; nodes.get(l.to).in = (nodes.get(l.to).in || 0) + l.value; }
  for (const n of nodes.values()) n.value = Math.max(n.in || 0, n.out || 0);
  bus.value = Math.max(bus.in || 0, bus.out || 0);
  return { nodes: [...nodes.values()], links, saved, money };
}
