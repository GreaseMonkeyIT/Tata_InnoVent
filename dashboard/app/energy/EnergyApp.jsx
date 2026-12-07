"use client";
// Energy and maintenance (2026-12-05): the dedicated section of the energy ledger and the owner's view
// (energy/README.md, "The owner's view"). Utilitarian: numbers in tables, every graph a Grafana panel of
// the dashboard "VISR energy". It reads the live ledger on the plant service:
//   /api/live/energy/today   today so far: energy, demand, the bill, carbon, the energy ratio of each load, waste now
//   /api/live/energy/owner   health, maintenance, operating cost, the plan, the months, the savings check
// Three views (2026-12-06), keys 1 to 3: "Today" (the windows below), "Flows" (where the
// electricity goes, Flows.jsx) and "Comparisons" (this month and this year against earlier periods,
// compare.js; the graphs are Grafana panels 9 to 15 of "VISR energy").
// Color follows the console rules: only an abnormal value (a load above its 3-sigma limit, a machine in
// watch or alarm, a part due within a shift) takes a glyph and the status color.
import { useEffect, useMemo, useState } from "react";
import Glyph from "../ui/Glyph";
import { isDemo, pageQuery, pageTarget, ring, useKeys } from "../ui/keys";
import Flows from "./Flows";
import { comparisons } from "./compare";

const getJSON = (u) => fetch(u, { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
const SHIFT_H = 8;                  // project choice: a part due within 8 h is "due this shift"

// numbers: Indian grouping for rupees and large energies, fixed decimals for small values
const n0 = (x) => (x == null || Number.isNaN(x) ? "—" : Math.round(x).toLocaleString("en-IN"));
const n1 = (x) => (x == null || Number.isNaN(x) ? "—" : Number(x).toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 }));
const n2 = (x) => (x == null || Number.isNaN(x) ? "—" : Number(x).toFixed(2));
const nk = (x) => (x == null ? "—" : Math.abs(x) >= 100 ? n0(x) : Math.abs(x) >= 10 ? n1(x) : n2(x));
const rs = (x) => (x == null ? "—" : `Rs ${n0(x)}`);
const lakh = (x) => (x == null ? "—" : Math.abs(x) >= 1e5 ? `Rs ${(x / 1e5).toLocaleString("en-IN", { maximumFractionDigits: 2 })} lakh` : rs(x));
const pct = (x) => (x == null ? "—" : `${Math.round(x)} %`);
const days = (d) => (d == null ? "—" : d < 1 ? `${(d * 24).toFixed(1)} h` : d < 60 ? `${d.toFixed(1)} d` : `${Math.round(d)} d`);

function useLedger() {
  const [S, setS] = useState({ today: null, owner: null, todayAt: null, ownerAt: null });
  useEffect(() => {
    let alive = true;
    const t = async () => { const today = await getJSON("/api/live/energy/today"); if (alive && today) setS((s) => ({ ...s, today, todayAt: Date.now() })); };
    const o = async () => { const owner = await getJSON("/api/live/energy/owner"); if (alive && owner) setS((s) => ({ ...s, owner, ownerAt: Date.now() })); };
    t(); o();
    const a = setInterval(t, 10000), b = setInterval(o, 30000);
    return () => { alive = false; clearInterval(a); clearInterval(b); };
  }, []);
  return S;
}

function Win({ title, meta, className = "", children }) {
  return (
    <section className={`win ew ${className}`} data-spot>
      <div className="wh">{title}{meta && <span className="meta">{meta}</span>}</div>
      <div className="wb">{children}</div>
    </section>
  );
}

function Gf({ id, title, theme, on, refresh = "10s" }) {
  if (!on) return <div className="gf-off">Grafana not reachable</div>;
  return <iframe className="gf" title={`${title}, Grafana`} src={`/grafana/d-solo/visr-energy/visr-energy?orgId=1&panelId=${id}&from=now-6h&to=now&refresh=${refresh}&theme=${theme}`} />;
}

// ── small visual cues (2026-12-06): they replace explanatory text. The meaning is part of the operator's
// training: an arrow is the direction against the model, green is better and red is worse than expected,
// a bar is a share (health, contract demand), a dimmed row is projected or has no accepted model.
// level: colour the arrow by a condition (alarm, warn) in place of better / worse
function Trend({ ratio, z, level }) {
  if (ratio == null) return <span className="muted">—</span>;
  const up = ratio > 1, strong = z != null && Math.abs(z) >= 2;
  const cls = !strong ? "flat" : level ? `${level}-t` : up ? "worse" : "better";
  const txt = Math.abs(ratio - 1) < 0.01 ? ratio.toFixed(3) : n2(ratio);   // 1.003, not a rounded 1.00 beside an arrow
  return <span className={`trend ${cls}`} title={z == null ? "" : `z ${z.toFixed(1)}`}>{strong ? (up ? "▲" : "▼") : ""} {txt}</span>;
}
function Bar({ pct: p, level, w = 56 }) {
  if (p == null) return <span className="muted">—</span>;
  const v = Math.max(0, Math.min(100, p));
  return <span className={`hbar ${level || ""}`} title={`${Math.round(p)} %`} style={{ width: w }}><i style={{ width: `${v}%` }} /></span>;
}
const healthLevel = (h) => (h == null ? null : h < 20 ? "alarm" : h < 50 ? "warn" : null);

// ── flows: where the electricity goes ────────────────────────────────────────────────────────────
function FlowsView({ today, owner, money, setMoney, withPlan, setWithPlan, period, setPeriod }) {
  const S = period === "today" ? today?.summary : owner?.summary;
  const P = owner?.plan;
  const hpy = P?.hours_per_year || 7200;
  const bal = S?.balance;
  const choice = (label, items, value, set, key) => (
    <div className="frow"><span className="muted">{label}</span>
      <span className="choice" aria-label={label.toLowerCase()}>{items.map(([k, name]) => <button key={String(k)} className={value === k ? "on" : ""} aria-pressed={value === k} onClick={() => set(k)}>{name}</button>)}</span><span className="kk">{key}</span></div>
  );
  return (
    <main className="fgrid">
      <section className="win ew g-flow" data-spot>
        <div className="wh">Where the electricity goes{S && <span className="meta">{n1(S.hours)} h</span>}</div>
        <div className="wb flow-wb">{S ? <Flows summary={S} plan={P} money={money} withPlan={withPlan} hoursPerYear={hpy} /> : <p className="muted">No ledger data.</p>}</div>
      </section>
      <section className="win ew g-fside" data-spot>
        <div className="wh">View</div>
        <div className="wb">
          {choice("Measure", [[false, "kWh"], [true, "Rs"]], money, setMoney, "U")}
          {choice("Period", [["today", "Today"], ["held", "Since start"]], period === "today" ? "today" : "held", setPeriod, "D")}
          {choice("Plan", [[false, "Metered"], [true, "With plan"]], withPlan, setWithPlan, "P")}
          <div className="flegend">
            <span><i className="sw grid" />grid</span><span><i className="sw fed" />fed back, solar</span>
            <span><i className="sw loss" />losses</span><span><i className="sw saved" />saved by the plan</span>
          </div>
          {bal && (
            <table className="et compact">
              <tbody>
                <tr><td>Grid import</td><td className="r">{n0(bal.incomer_kwh)} kWh</td></tr>
                <tr><td>Fed back</td><td className="r">{n0(bal.export_kwh)} kWh</td></tr>
                <tr><td>Losses</td><td className="r">{n0((bal.transformer_loss_kwh || 0) + (bal.cable_loss_kwh || 0) + Math.max(0, bal.rest_kwh || 0))} kWh</td></tr>
                <tr><td>Metered</td><td className="r">{pct(100 * (bal.metered_share || 0))}</td></tr>
                <tr><td>Gas, diesel</td><td className="r">{n0(S.gas_scm)} scm, {n0(S.diesel_l)} l</td></tr>
              </tbody>
            </table>
          )}
        </div>
      </section>
    </main>
  );
}

// ── comparisons: this month and this year against earlier periods ───────────────────────────────
function CompareView({ owner, theme, gfOn }) {
  const C = useMemo(() => comparisons(owner), [owner]);
  const panel = (id, title, cls = "") => (
    <section key={id} className={`win ew gfw ${cls}`} data-spot>
      <div className="wh">{title}</div>
      <Gf id={id} title={title} theme={theme} on={gfOn} refresh="60s" />
    </section>
  );
  const base = C?.month?.[1]?.v;
  return (
    <main className="cgrid">
      {panel(9, "Month by month, MWh", "c-months")}
      <section className="win ew c-table" data-spot>
        <div className="wh">Periods</div>
        <div className="wb">
          {!C ? <p className="muted">No metered month yet.</p> : (
            <table className="et compact">
              <thead><tr><th /><th className="r">MWh</th><th className="r">Rs lakh</th><th className="r">t CO2</th></tr></thead>
              <tbody>
                {["month", "year"].map((sc) => C[sc].map((r, i) => (
                  <tr key={sc + r.period} className={`${i === 0 ? "first" : ""} ${/projected|baseline|Baseline/.test(r.period) ? "dim" : ""}`} title={r.note}>
                    <td>{r.period}</td><td className="r">{n1(r.v.mwh)}</td><td className="r">{n2(r.v.lakh)}</td><td className="r">{n0(r.v.co2)}</td>
                  </tr>
                )))}
              </tbody>
            </table>
          )}
          {C && base && <p className="cmpnote">This month against the baseline: <Trend ratio={C.month[0].v.mwh / base.mwh} z={Math.abs(C.month[0].v.mwh / base.mwh - 1) > 0.02 ? (C.month[0].v.mwh > base.mwh ? 3 : -3) : 0} /></p>}
        </div>
      </section>
      {panel(10, "This month vs earlier, MWh")}
      {panel(11, "This month vs earlier, Rs lakh")}
      {panel(12, "This month vs earlier, t CO2")}
      {panel(13, "Year, MWh")}
      {panel(14, "Year, Rs lakh")}
      {panel(15, "Year, t CO2")}
    </main>
  );
}

// ── today ────────────────────────────────────────────────────────────────────────────────────────
function Today({ today, owner }) {
  const s = today?.summary, b = s?.bill, c = s?.carbon;
  const waste = Object.values(today?.waste_rs_per_h || {}).reduce((a, x) => a + x, 0);
  const pu = owner?.allocation?.per_unit || {};
  const md = b?.md_kva, cd = b?.contract_kva;
  const mdLevel = md && cd ? (md > 1.1 * cd ? "alarm" : md > cd ? "warn" : null) : null;
  const unitName = () => "kWh";
  const cells = [
    ["Import", nk(s?.incomer?.kwh), "kWh"],
    ["Billed", nk(s?.incomer?.kvah), "kVAh"],
    ["Peak demand", md ? n0(md) : "—", "kVA", mdLevel, md && cd ? <Bar pct={(100 * md) / cd} level={mdLevel} w={70} /> : null, cd ? `contract ${n0(cd)} kVA` : ""],
    ["PF", n2(s?.pf), ""],
    ["Load factor", b ? n1(b.load_factor_pct) : "—", "%"],
    ["Bill", b ? n0(b.total) : "—", "Rs"],
    ["Rate", b ? n2(b.rs_per_kwh) : "—", "Rs/kWh", null, null, b ? `marginal ${n2(b.marginal_rs_per_kwh)} Rs/kWh` : ""],
    ["CO2", c ? n0(c.total_kg) : "—", "kg", null, null, c ? `scope 2 ${n0(c.scope2_location_kg)} kg, scope 1 ${n0(c.scope1_kg)} kg` : ""],
    ["Waste", n0(waste), "Rs/h", waste > 0 ? "warn" : null],
    ...Object.entries(pu).map(([line, v]) => [line.startsWith("frame") ? "Per frame" : line.startsWith("engine") ? "Per engine" : line, n1(v.total_kwh_per_unit), unitName(line), null, null, `direct ${n1(v.direct_kwh_per_unit)}, with shared uses ${n1(v.total_kwh_per_unit)}`]),
  ];
  return (
    <div className="kpis">
      {cells.map(([l, v, u, lvl, extra, tip]) => (
        <div key={l} className="kpi" title={tip || ""}>
          <div className="kl">{l}</div>
          <div className="kv">{lvl && <Glyph st={lvl} size={14} />}<b className={lvl || ""}>{v}</b><span className="u">{u}</span>{extra}</div>
        </div>
      ))}
    </div>
  );
}

// ── against the baseline: the plan's effect on the energy and the carbon per unit ───────────────────
// The baseline is the projected year of the ledger (owner.year). The efficiency measures of the plan (every
// measure with a kWh saving, except solar) cut the energy that the same output takes. Solar cuts the grid
// import and scope 2, not the use. The plan's savings are upper bounds (energy/README.md), so these are too.
function Baseline({ owner }) {
  const P = owner?.plan, Y = owner?.year?.year;
  if (!P?.measures?.length || !Y?.kwh) return <p className="muted">No baseline yet.</p>;
  const eff = P.measures.filter((m) => m.kind !== "solar" && m.saving_kwh_year > 0);
  const effKwh = eff.reduce((a, m) => a + m.saving_kwh_year, 0);
  const solar = P.measures.find((m) => m.kind === "solar");
  const co2 = Y.scope1_t + Y.scope2_t;
  const co2Cut = P.measures.reduce((a, m) => a + (m.co2_t_year || 0), 0);
  const rsCut = P.totals?.saving_rs_year ?? 0;
  const rows = [
    ["kWh per unit", 100 * effKwh / Y.kwh, `${n0(effKwh / 1000)} of ${n0(Y.kwh / 1000)} MWh a year, ${eff.length} measures`],
    ["CO2 per unit", 100 * co2Cut / co2, `${n0(co2Cut)} of ${n0(co2)} t a year`],
    ["Grid import", 100 * (effKwh + (solar?.saving_kwh_year || 0)) / Y.kwh, solar ? `with ${solar.title}` : ""],
    ["Bill", 100 * rsCut / Y.bill_rs, `${lakh(rsCut)} of ${lakh(Y.bill_rs)} a year`],
  ];
  return (
    <table className="et compact base" title={`Baseline: the projected year${P.fy ? ` (FY ${P.fy})` : ""}. Same output. Upper bounds.`}>
      <tbody>{rows.map(([l, v, d]) => <tr key={l} title={d}><td>{l}</td><td className="r"><b className="trend better">▼ {n1(v)} %</b></td></tr>)}</tbody>
    </table>
  );
}

// ── loads against their baselines ────────────────────────────────────────────────────────────────
function Loads({ today }) {
  const A = today?.assessment?.machines || {};
  const W = today?.waste_rs_per_h || {};
  const kwh = today?.summary?.loads_kwh || {};
  const rows = Object.entries(A).map(([k, a]) => ({ k, ...a, waste: W[k] ?? null, kwh: kwh[k] ?? a.actual_kwh }))
    .sort((x, y) => (y.waste ?? -1) - (x.waste ?? -1) || Math.abs(y.z ?? 0) * (y.accepted ? 1 : 0) - Math.abs(x.z ?? 0) * (x.accepted ? 1 : 0));
  if (!rows.length) return <p className="muted">No baseline yet.</p>;
  return (
    <table className="et">
      <thead><tr><th>Load</th><th className="r">kWh</th><th className="r">Expected</th><th className="r">Ratio</th><th className="r">Waste Rs/h</th></tr></thead>
      <tbody>
        {rows.map((r) => {
          const lvl = r.waste != null ? "warn" : null;
          return (
            <tr key={r.k} className={r.accepted ? "" : "dim"} title={r.accepted ? "" : `no accepted model (CV ${pct(100 * r.cv_rmse)})`}>
              <td>{lvl && <Glyph st={lvl} size={12} />} {r.k}</td>
              <td className="r">{nk(r.kwh)}</td>
              <td className="r">{nk(r.expected_kwh)}</td>
              <td className="r">{r.accepted ? <Trend ratio={r.x_normal} z={r.z} /> : n2(r.x_normal)}</td>
              <td className={`r ${lvl ? "warn-t" : ""}`}>{r.waste == null ? "" : n0(r.waste)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

// ── maintenance ──────────────────────────────────────────────────────────────────────────────────
function Maintenance({ owner }) {
  const parts = [...(owner?.health?.parts || [])].sort((a, b) => (a.hours_to_due ?? 1e12) - (b.hours_to_due ?? 1e12));
  if (!parts.length) return <p className="muted">No maintenance record yet.</p>;
  const assumed = owner?.assumed_prices || [];
  return (
    <table className="et">
      <thead><tr><th>Machine</th><th>Part</th><th>Health</th><th className="r">Due in</th><th className="r">Cost</th><th className="r">Down</th></tr></thead>
      <tbody>
        {parts.map((p) => {
          const lvl = p.hours_to_due != null && p.hours_to_due <= SHIFT_H ? "warn" : p.status && p.status !== "ok" ? "warn" : null;
          const why = assumed.find((x) => x.startsWith(`${p.asset}:`));
          return (
            <tr key={p.asset + p.part} className={p.data ? "" : "dim"} title={`${p.evidence || ""}\nSource: ${p.source || ""}`}>
              <td>{lvl && <Glyph st={lvl} size={12} />} {p.asset}</td>
              <td className="wrap">{p.part.split(":")[0]}</td>
              <td><Bar pct={p.health_pct} level={healthLevel(p.health_pct)} /></td>
              <td className={`r ${lvl ? "warn-t" : ""}`}>{days(p.days_to_due)}</td>
              <td className="r" title={why || ""}>{p.event_cost_rs == null ? "—" : `${n0(p.event_cost_rs)}${p.cost_assumed ? "*" : ""}`}</td>
              <td className="r">{p.downtime_h == null ? "—" : `${n1(p.downtime_h)} h`}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

// the ledger writes "energy 0.988 x normal, below its model (z -5.6): a deviation, not a waste"; the
// table shows the direction as an arrow and keeps the sentence for the tooltip
const conditionCue = (m) => {
  const r = (m.reasons || [])[0] || "";
  const ratio = /energy ([\d.]+) x normal/.exec(r);
  const z = /z ([+-]?[\d.]+)/.exec(r);
  const level = m.condition === "alarm" ? "alarm" : "warn";
  if (ratio) return <Trend ratio={Number(ratio[1])} z={z ? Number(z[1]) : 3} level={level} />;
  return r ? <span>{r.replace(new RegExp(`^${m.condition}:\\s*`), "").split(":")[0]}</span> : null;
};

// ── machines: condition, health, operating cost ──────────────────────────────────────────────────
function Machines({ owner }) {
  const M = owner?.health?.machines || {};
  const rank = { alarm: 0, watch: 1, normal: 2 };
  const rows = Object.entries(M).filter(([, m]) => m.kwh || m.health_pct != null || m.condition !== "normal")
    .sort((a, b) => (rank[a[1].condition] ?? 3) - (rank[b[1].condition] ?? 3) || (b[1].operating_rs_per_h ?? 0) - (a[1].operating_rs_per_h ?? 0));
  return (
    <table className="et">
      <thead><tr><th>Machine</th><th>Energy</th><th>Health</th><th className="r">Rs/h</th><th className="r">Rs/cycle</th><th>Idle</th></tr></thead>
      <tbody>
        {rows.map(([k, m]) => {
          const lvl = m.condition === "alarm" ? "alarm" : m.condition === "watch" ? "warn" : null;
          return (
            <tr key={k} title={(m.reasons || []).join("\n")}>
              <td>{lvl && <Glyph st={lvl} size={12} />} {k}</td>
              <td>{lvl ? conditionCue(m) : ""}</td>
              <td><Bar pct={m.health_pct} level={healthLevel(m.health_pct)} /></td>
              <td className="r">{nk(m.operating_rs_per_h)}</td>
              <td className="r">{m.rs_per_cycle == null ? "" : n2(m.rs_per_cycle)}</td>
              <td>{m.idle_share_of_kwh ? <Bar pct={100 * m.idle_share_of_kwh} w={40} /> : ""}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

// ── the bill and carbon ──────────────────────────────────────────────────────────────────────────
function Bill({ today }) {
  const b = today?.summary?.bill, c = today?.summary?.carbon;
  if (!b) return <p className="muted">No bill yet.</p>;
  const rows = [
    ["Energy (kVAh)", b.energy_charge], ["Demand", b.demand_charge], ["Load factor rebate", b.rebate ? -b.rebate : 0],
    ["Fuel adjustment", b.fppas], ["Duty", b.duty],
  ];
  return (
    <>
      <table className="et compact" title={`${b.licensee}, ${b.order}. Time of day ${b.tod_opted_in ? "on" : "off"}. Contract ${n0(b.contract_kva)} kVA, billing demand ${n0(b.billing_demand_kva)} kVA.`}>
        <tbody>
          {rows.map(([l, v]) => <tr key={l}><td>{l}</td><td className="r">{n0(v)}</td></tr>)}
          <tr className="tot"><td>Total Rs{b.excess_demand ? " (excess demand)" : ""}</td><td className="r">{n0(b.total)}</td></tr>
        </tbody>
      </table>
      {c && (
        <table className="et compact" title={(c.notes || []).join(" ")}>
          <tbody>
            <tr><td>Scope 2, grid</td><td className="r">{n0(c.scope2_location_kg)} kg</td></tr>
            <tr><td>Scope 1, gas</td><td className="r">{n0(c.scope1_gas_kg)} kg</td></tr>
            <tr><td>Scope 1, diesel</td><td className="r">{n0(c.scope1_diesel_kg)} kg</td></tr>
            <tr className="tot"><td>CO2</td><td className="r">{n0(c.total_kg)} kg</td></tr>
          </tbody>
        </table>
      )}
    </>
  );
}

// ── the plan ─────────────────────────────────────────────────────────────────────────────────────
// Ranked by payback: the rank is the row order. "≤" marks a saving that is an upper bound.
function Plan({ owner }) {
  const P = owner?.plan;
  const ms = [...(P?.measures || [])].sort((a, b) => (a.payback_months ?? 1e9) - (b.payback_months ?? 1e9));
  if (!ms.length) return <p className="muted">No measure in the plan.</p>;
  const pay = (m) => (m.payback_months == null ? "—" : m.payback_months < 1 ? "< 1 mo" : `${n1(m.payback_months)} mo`);
  const payCls = (m) => (m.payback_months == null ? "" : m.payback_months <= 12 ? "trend better" : m.payback_months > 60 ? "muted" : "");
  return (
    <table className="et">
      <thead><tr><th>#</th><th>Measure</th><th className="r">Capex</th><th className="r">Saving / yr</th><th className="r">CO2 t/yr</th><th className="r">Payback</th><th className="r">NPV</th></tr></thead>
      <tbody>
        {ms.map((m, i) => (
          <tr key={m.id} title={`${m.basis || ""}\nSource: ${m.source || ""}${P.totals?.note ? `\n${P.totals.note}` : ""}`}>
            <td className="muted">{i + 1}</td>
            <td className="wrap">{m.title.replace(/ \(ISO 14955\)/, "")}</td>
            <td className="r">{m.capex_rs == null ? "—" : lakh(m.capex_rs)}</td>
            <td className="r">{m.upper_bound ? "≤ " : ""}{lakh(m.saving_rs_year)}</td>
            <td className="r">{n1(m.co2_t_year)}</td>
            <td className={`r ${payCls(m)}`}>{pay(m)}</td>
            <td className={`r ${m.npv_rs != null && m.npv_rs < 0 ? "trend worse" : ""}`}>{lakh(m.npv_rs)}</td>
          </tr>
        ))}
        {P.totals && <tr className="tot"><td /><td>All {P.totals.steps}</td><td className="r">{lakh(P.totals.capex_rs)}</td><td className="r">{lakh(P.totals.saving_rs_year)}</td><td className="r">{n1(P.totals.co2_t_year)}</td><td colSpan={2} /></tr>}
      </tbody>
    </table>
  );
}

// ── the months ───────────────────────────────────────────────────────────────────────────────────
// A metered month is bold, a projected month is dimmed.
function Months({ owner }) {
  const Y = owner?.year;
  const months = Object.entries(Y?.months || {});
  if (!months.length) return <p className="muted">No monthly report yet.</p>;
  const metered = Y?.metered || {};
  return (
    <table className="et">
      <thead><tr><th>Month</th><th className="r">MWh</th><th className="r">Bill</th><th className="r">Max kVA</th><th className="r">CO2 t</th></tr></thead>
      <tbody>
        {months.map(([k, m]) => (
          <tr key={k} className={metered[k] ? "met" : "dim"} title={metered[k] ? `metered, ${n1(metered[k].hours)} h held` : "projected"}>
            <td>{k}</td><td className="r">{n1(m.kwh / 1000)}</td><td className="r">{lakh(m.bill_rs)}</td>
            <td className="r">{n0(m.md_kva)}</td><td className="r">{n0((m.scope1_kg + m.scope2_kg) / 1000)}</td>
          </tr>
        ))}
        {Y.year && <tr className="tot"><td>Year</td><td className="r">{n0(Y.year.kwh / 1000)}</td><td className="r">{lakh(Y.year.bill_rs)}</td><td /><td className="r">{n0(Y.year.scope1_t + Y.year.scope2_t)}</td></tr>}
      </tbody>
    </table>
  );
}

// ── the page ─────────────────────────────────────────────────────────────────────────────────────
export default function EnergyApp() {
  const u = useMemo(() => new URLSearchParams(window.location.search), []);
  const [theme, setTheme] = useState(u.get("theme") === "dark" ? "dark" : "light");
  const [view, setView] = useState(["flows", "compare"].includes(u.get("view")) ? u.get("view") : "today");
  const [money, setMoney] = useState(u.get("units") === "rs");
  const [withPlan, setWithPlan] = useState(u.get("plan") === "1");
  const [period, setPeriod] = useState(u.get("period") === "today" ? "today" : "held");
  const [gfOn, setGfOn] = useState(false);
  // keys (ui/keys.js): 1 to 3 the views, t the theme; in Flows u the measure, p the plan, d the period;
  // m the plant map, w the workspace ([data-key] links)
  const flip = (set, label) => { set((x) => (typeof x === "boolean" ? !x : x === "today" ? "held" : "today")); if (isDemo()) setTimeout(() => ring(document.querySelector(`[aria-label="${label}"] button[aria-pressed="true"]`)), 60); };
  useKeys((k) => {
    if (k === "t") { setTheme((x) => (x === "dark" ? "light" : "dark")); return true; }
    if (view === "flows" && k === "u") { flip(setMoney, "measure"); return true; }
    if (view === "flows" && k === "p") { flip(setWithPlan, "plan"); return true; }
    if (view === "flows" && k === "d") { flip(setPeriod, "period"); return true; }
    return false;
  });
  useEffect(() => { const p = new URLSearchParams(window.location.search); p.set("view", view); window.history.replaceState(null, "", `?${p}`); }, [view]);
  const [clock, setClock] = useState(null);
  const L = useLedger();
  useEffect(() => { document.documentElement.dataset.theme = theme; const p = new URLSearchParams(window.location.search); p.set("theme", theme); window.history.replaceState(null, "", `?${p}`); }, [theme]);
  useEffect(() => { fetch("/grafana/api/health").then((r) => setGfOn(r.ok)).catch(() => setGfOn(false)); }, []);
  useEffect(() => { const f = async () => setClock(await getJSON("/api/live/plant/clock")); f(); const id = setInterval(f, 5000); return () => clearInterval(id); }, []);
  const t = L.today, o = L.owner;
  const hh = clock?.t_day_h != null ? `${String(Math.floor(clock.t_day_h)).padStart(2, "0")}:${String(Math.floor((clock.t_day_h % 1) * 60)).padStart(2, "0")}` : "--:--";
  const held = o?.summary ? `${n1(o.summary.hours)} h held, ${o.summary.blocks} blocks (${o.summary.full_blocks} full)` : "";

  return (
    <div className="eapp">
      <header className="win top">
        <span className="brand">VISR</span><span>Energy and maintenance</span>
        <span className="muted" title={held}>{t ? t.date : ""}</span>
        {L.todayAt == null && <span className="stale"><Glyph st="warn" size={14} /> no ledger data</span>}
        <span className="sp" />
        <span className="choice" aria-label="view">
          {[["today", "Today", "1"], ["flows", "Flows", "2"], ["compare", "Comparisons", "3"]].map(([k, name, key]) => (
            <button key={k} className={view === k ? "on" : ""} aria-pressed={view === k} data-key={key} onClick={() => setView(k)}>{name}<sup>{key}</sup></button>))}
        </span>
        <a className="cmd" href={`/map${pageQuery(theme)}`} data-key="m">Plant map</a>
        <a className="cmd" href={`/workspace${pageQuery(theme)}`} target={pageTarget(undefined)} data-key="w">Workspace</a>
        <span className="choice"><button className={theme === "light" ? "on" : ""} onClick={() => setTheme("light")}>Light</button><button className={theme === "dark" ? "on" : ""} onClick={() => setTheme("dark")}>Dark</button></span>
        <b className="clock">{hh}</b>
      </header>
      {view === "flows" && <FlowsView today={t} owner={o} money={money} setMoney={setMoney} withPlan={withPlan} setWithPlan={setWithPlan} period={period} setPeriod={setPeriod} />}
      {view === "compare" && <CompareView owner={o} theme={theme} gfOn={gfOn} />}
      {view === "today" && <main className="egrid">
        <Win title="Today" className="g-today"><Today today={t} owner={o} /></Win>
        <Win title="Plan effect" className="g-base"><Baseline owner={o} /></Win>
        <Win title="Loads vs model" className="g-loads"><Loads today={t} /></Win>
        <Win title="Maintenance" className="g-maint"><Maintenance owner={o} /></Win>
        <Win title="Machines" className="g-mach"><Machines owner={o} /></Win>
        <Win title="Bill and carbon" className="g-bill"><Bill today={t} /></Win>
        <Win title="Plan" className="g-plan"><Plan owner={o} /></Win>
        <Win title="Months" meta={<a className="cmd" href="/api/live/energy/carbon.csv">CSV</a>} className="g-months"><Months owner={o} /></Win>
        <section className="win ew g-gf" data-spot>
          <div className="gfrow">
            {[[1, "Import, kWh"], [2, "Bill, Rs"], [3, "Waste, Rs/h"], [8, "CO2, kg"]].map(([id, title]) => (
              <div key={id} className="gfc"><div className="wh">{title}</div><Gf id={id} title={title} theme={theme} on={gfOn} /></div>
            ))}
          </div>
        </section>
      </main>}
    </div>
  );
}
