"""The plan: repairs, maintenance and upgrades, each with its cost, its saving a year, its CO2 and the
months to break even.

Every saving comes from the ledger's measurements, and every cost from the maintenance book
(data/maintenance.json) with its source. A year is the measured rate per hour times the site's operating
hours (book economics.hours_per_year). A kWh saved is worth the marginal rate (tariff.py, audit EN-7):
the energy charge of its time-of-day band in kVAh at the power factor, plus the FPPAS and the duty. No
measure claims a lower demand charge.

| Measure | When it shows | Saving | Cost |
|---|---|---|---|
| Repair a machine | its energy is above its accepted model at the alarm limit (health.py) | the excess kWh per hour | not known before the inspection: the plan gives the most a repair may cost and still pay back in 12 months |
| Fix air leaks | the plant takes more air than its users explain, at the alarm limit | the excess air x the compressor's kWh per m3 | a leak survey and repair (labour) |
| VSD compressor | compressor-1 runs unloaded | the unloaded energy, an upper bound | the new compressor, or the extra cost at the end of the old one's life |
| Stop idle machines | a hydraulic machine's energy in "ready" (ISO 14955) | the idle energy, an upper bound: only pauses long enough to stop the pump count | a PLC change (labour) |
| Move the washer heat into the night band | the time-of-day tariff is on | the heater energy of the peak hours at the off-peak price, an upper bound | none |
| Rooftop solar | the irradiance file exists | the PV energy of each hour at that hour's price, on operating days | Rs per kWp |
| Power factor | always | information: what the kVAh billing adds for the reactive power | none listed |

Break even: the cumulative money from the day of the spend, month by month, starts at minus the cost and
crosses 0 at the payback (simple, no discount). The NPV discounts the yearly saving at the book's rate
over the measure's life. The hours of a typical day come from the baseline's normal runs (baseline.usage)
when there is a baseline, else from the period itself.
"""
import csv
import math
import os

from . import carbon as C
from . import clock as CK
from . import ledger as L
from . import tariff as T

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
IDLE_MACHINES = ("press-1", "lmp-1", "pierce-1", "rivet-1")      # hydraulic units that idle at pressure
PAYBACK_REPAIR_MONTHS = 12.0


def _rate_hour(t, hour, pf, tod):
    """Rs per kWh at an hour of the day (the marginal rate of tariff.py for one hour)."""
    f = CK.tod_band(hour, t["tod"]["bands"])[1] if tod else 1.0
    pf = pf or 1.0
    return (t["energy_rs_per_kvah"] * f * (1.0 + t["fppas_pct"] / 100.0) + t["duty_rs_per_unit"]) / pf


def cashflow(capex, rs_year, months):
    """[(month, cumulative Rs)] from the day of the spend (month 0 = -capex)."""
    return [(k, round(-capex + rs_year * k / 12.0, 2)) for k in range(0, int(months) + 1)]


def npv(capex, rs_year, years, pct):
    r = pct / 100.0
    return -capex + sum(rs_year / (1.0 + r) ** y for y in range(1, int(years) + 1))


def _measure(mid, kind, title, asset, capex, kwh_year, rs_year, co2_kg_per_kwh, life, disc, basis, source,
             bound=False, capex_note=None, known_cost=True):
    pb = 12.0 * capex / rs_year if known_cost and rs_year and rs_year > 0 else None
    horizon = max(24.0, min(1.5 * pb, 12.0 * life)) if pb is not None else 24.0
    return {"id": mid, "kind": kind, "title": title, "asset": asset, "capex_rs": capex if known_cost else None,
            "capex_note": capex_note, "saving_kwh_year": kwh_year, "saving_rs_year": rs_year,
            "co2_t_year": kwh_year * co2_kg_per_kwh / 1000.0 if kwh_year else 0.0,
            "payback_months": pb, "life_years": life,
            "npv_rs": npv(capex, rs_year, life, disc) if known_cost and rs_year else None,
            "cashflow": cashflow(capex, rs_year, horizon) if known_cost and rs_year else None,
            "upper_bound": bound, "basis": basis, "source": source}


def _typical_day(base, blocks):
    """{hour: {"loads", "ready", "kwh", "pf"}} per block of 30 min: the baseline's usage, else the period."""
    if base and base.get("usage"):
        return {int(h): u for h, u in base["usage"].items()}
    by = {}
    for b in blocks:
        if not b.get("full"):
            continue
        h = int(b["hour"])
        d = by.setdefault(h, {"n": 0, "loads": {}, "ready": {}, "kwh": 0.0, "kvah": 0.0})
        d["n"] += 1
        for k, v in b["loads"].items():
            d["loads"][k] = d["loads"].get(k, 0.0) + v
        for k, st in b.get("states", {}).items():
            d["ready"][k] = d["ready"].get(k, 0.0) + st.get("ready", 0.0)
        d["kwh"] += b["incomer"]["kwh"]
        d["kvah"] += b["incomer"]["kvah"]
    out = {}
    for h, d in by.items():
        n = d["n"]
        out[h] = {"loads": {k: v / n for k, v in d["loads"].items()}, "ready": {k: v / n for k, v in d["ready"].items()},
                  "kwh": d["kwh"] / n, "pf": d["kwh"] / d["kvah"] if d["kvah"] else None}
    return out


def irradiance(path):
    """[(month, day, hour, GHI W/m2 (Wh/m2 in the hour), dry bulb C)] of the NASA POWER hourly file."""
    rows, body = [], False
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("-END HEADER-"):
                body = True
                continue
            if not body or line.startswith("YEAR"):
                continue
            r = next(csv.reader([line]))
            ghi, t = float(r[4]), float(r[5])
            if ghi < -900 or t < -900:
                continue
            rows.append((int(r[1]), int(r[2]), int(r[3]), ghi, t))
    return rows


def pv_kwh_per_kwp(rows, s):
    """{hour: kWh per kWp in a year} on the horizontal (module text of maintenance.json)."""
    out = {}
    for _mo, _dy, hr, ghi, t in rows:
        if ghi <= 0:
            continue
        tc = t + ghi * (s["noct_c"] - 20.0) / 800.0
        kwh = ghi / 1000.0 * (1.0 - s["losses_pct"] / 100.0) * s["inverter_eff"] * (1.0 + s["temp_coeff_per_c"] * (tc - 25.0))
        out[hr] = out.get(hr, 0.0) + max(0.0, kwh)
    return out


def build(blocks, health, book, tariff, tod, base=None, hours_per_year=None):
    """The ranked plan of a period (module text)."""
    hpy = hours_per_year or book["economics"]["hours_per_year"]
    disc = book["economics"]["discount_pct"]
    lab = book["labour"]["rs_per_h"]
    h = sum(b["covered_s"] for b in blocks) / 3600.0
    ms = book["measures"]
    rate = T.marginal_rs_per_kwh(blocks, tariff, tod) or _rate_hour(tariff, 12, None, tod)
    fy = CK.fiscal_year(blocks[-1]["start"]) if blocks else None
    grid = C.grid_factor(fy, C.load_factors())[0] if fy else 0.7
    day = _typical_day(base, blocks)
    out, notes = [], []
    # repairs: a machine whose energy is above its accepted model at the alarm limit
    for asset, m in sorted(health["machines"].items()):
        e = m.get("energy")
        if not e or not e.get("accepted") or e.get("z_adjusted") is None or e["z_adjusted"] < 3.0 or h <= 0:
            continue
        kwh = e["excess_kwh"] / h * hpy
        rs = kwh * rate
        out.append(_measure(f"repair:{asset}", "repair", f"Inspect and repair {asset}", asset, 0.0, kwh, rs, grid, 1.0,
                            disc, f"{e['excess_kwh']:.1f} kWh above the model in {h:.1f} h ({e['x_normal']:.3f} x normal)",
                            "baseline.py model; health.py alarm limit", known_cost=False,
                            capex_note=f"the repair pays back in {PAYBACK_REPAIR_MONTHS:.0f} months if it costs up to Rs {rs:,.0f}"))
    # air leaks
    air = None
    if base:
        from . import baseline as B
        air = B.assess(base, blocks, []).get("air")
    if air and air.get("accepted") and air.get("z") is not None and air["z"] >= 3.0 and h > 0:
        a = ms["air_leak_repair"]
        kwh = air["excess_kwh"] / h * hpy
        out.append(_measure("air_leaks", "repair", "Find and fix the compressed-air leaks", "compressor-1",
                            a["parts_rs"] + a["labour_h"] * lab, kwh, kwh * rate, grid, a["life_years"], disc,
                            f"{air['excess_m3']:.0f} m3 more air than the users explain in {h:.1f} h, "
                            f"{air['kwh_per_m3']:.3f} kWh per m3", a["source"]))
    # VSD compressor: the unloaded energy
    st = L.merge(blocks).get("states", {}).get("compressor-1", {}) if blocks else {}
    ready = st.get("ready", 0.0)
    if base and base.get("usage"):
        ready_day = sum(u.get("ready", {}).get("compressor-1", 0.0) for u in day.values()) * 2.0   # 2 blocks an hour
        ready_h = ready_day / 24.0 if len(day) == 24 else (ready / h if h else 0.0)
    else:
        ready_h = ready / h if h else 0.0
    if ready_h > 0:
        v = ms["vsd_compressor"]
        kwh = ready_h * hpy
        out.append(_measure("vsd_compressor", "upgrade", "Replace compressor-1 with a VSD compressor", "compressor-1",
                            v["capex_rs"], kwh, kwh * rate, grid, v["life_years"], disc,
                            f"compressor-1 draws {ready_h:.2f} kWh per hour unloaded", v["source"], bound=True,
                            capex_note=f"Rs {v['capex_at_replacement_rs']:,.0f} if done when the old compressor is due "
                                       f"(payback {12.0 * v['capex_at_replacement_rs'] / (kwh * rate):.0f} months)"
                            if kwh * rate > 0 else None))
    # idle hydraulic machines
    for asset in IDLE_MACHINES:
        if len(day) == 24 and base:
            r_h = sum(u.get("ready", {}).get(asset, 0.0) for u in day.values()) * 2.0 / 24.0
        else:
            r_h = L.merge(blocks).get("states", {}).get(asset, {}).get("ready", 0.0) / h if h else 0.0
        if r_h <= 0.05:
            continue
        kwh = r_h * hpy
        out.append(_measure(f"idle:{asset}", "schedule", f"Stop the {asset} pump in long pauses (ISO 14955)", asset,
                            8.0 * lab, kwh, kwh * rate, grid, 10.0, disc,
                            f"{asset} draws {r_h:.2f} kWh per hour while it waits (state 'ready')",
                            "states.py; ISO 14955-4 covers presses. Cost: 8 h of PLC work (project choice). Life: project choice.",
                            bound=True))
    # load shift of the washer heat into the night band
    if tod:
        sh = ms["load_shift"]
        bands = tariff["tod"]["bands"]
        off = next(b["factor"] for b in bands if b["name"] == "off-peak")
        kwh_day = rs_day = 0.0
        for hr in range(24):
            u = day.get(hr)
            if not u:
                continue
            f = CK.tod_band(hr + 0.5, bands)[1]
            if f <= 1.0:
                continue
            k = sum(u.get("loads", {}).get(ld, 0.0) for ld in sh["loads"]) * 2.0
            kwh_day += k
            rs_day += k / (u.get("pf") or 1.0) * tariff["energy_rs_per_kvah"] * (f - off) * (1.0 + tariff["fppas_pct"] / 100.0)
        if len(day) < 24:
            notes.append("The load shift counts only the hours the record holds.")
        if rs_day > 0:
            days = hpy / 24.0
            out.append(_measure("load_shift", "schedule", "Heat the washer tank in the night band", "washer-1", 0.0, 0.0,
                                rs_day * days, grid, 10.0, disc,
                                f"{kwh_day:.0f} kWh a day of washer heat in the peak band, moved to off-peak",
                                sh["source"], bound=True))
    # rooftop solar
    s = ms["rooftop_solar"]
    path = os.path.join(ROOT, s["irradiance_file"])
    if os.path.exists(path):
        day_kw = [u["kwh"] * 2.0 for hr, u in day.items() if 9 <= hr < 16 and u.get("kwh")]
        if day_kw:
            kwp = math.floor(min(day_kw) / 10.0) * 10.0
            prof = pv_kwh_per_kwp(irradiance(path), s)
            share = hpy / 8760.0                       # operating days take the energy, no export
            kwh = rs = 0.0
            for hr, k in prof.items():
                pf = (day.get(hr) or {}).get("pf")
                kwh += k * kwp * share
                rs += k * kwp * share * _rate_hour(tariff, hr + 0.5, pf, tod)
            if kwp > 0:
                out.append(_measure("solar", "solar", f"Rooftop solar, {kwp:.0f} kWp", "site", kwp * s["capex_rs_per_kwp"],
                                    kwh, rs, grid, s["life_years"], disc,
                                    f"{sum(prof.values()):.0f} kWh per kWp a year on the horizontal, sized to the lowest daytime "
                                    f"import ({min(day_kw):.0f} kW)", s["source"]))
        else:
            notes.append("Rooftop solar: no daytime blocks to size it.")
    else:
        notes.append(f"Rooftop solar: the irradiance file {s['irradiance_file']} is missing (NASA POWER, gitignored).")
    # power factor (information)
    if blocks:
        kwh = sum(b["incomer"]["kwh"] for b in blocks)
        kvah = sum(b["incomer"]["kvah"] for b in blocks)
        if kwh > 0 and kvah > kwh and h > 0:
            extra = (kvah - kwh) * tariff["energy_rs_per_kvah"] / h * hpy
            out.append({"id": "power_factor", "kind": "info", "title": "Reactive power under kVAh billing", "asset": "site",
                        "capex_rs": None, "capex_note": None, "saving_kwh_year": 0.0, "saving_rs_year": extra,
                        "co2_t_year": 0.0, "payback_months": None, "life_years": None, "npv_rs": None, "cashflow": None,
                        "upper_bound": True, "basis": f"power factor {kwh / kvah:.3f}: the kVAh above the kWh cost this much a year",
                        "source": "tariff.py (JSERC bills HTS in kVAh)"})

    def rank(m):
        if m["payback_months"] is not None:
            return (0, m["payback_months"])
        if m["kind"] == "repair":
            return (1, -(m["saving_rs_year"] or 0.0))
        return (2, -(m["saving_rs_year"] or 0.0))
    out.sort(key=rank)
    act = [m for m in out if m["kind"] != "info"]
    known = [m for m in act if m["capex_rs"] is not None]
    totals = {"steps": len(act), "capex_rs": sum(m["capex_rs"] for m in known),
              "saving_rs_year": sum(m["saving_rs_year"] or 0.0 for m in act),
              "saving_kwh_year": sum(m["saving_kwh_year"] or 0.0 for m in act),
              "co2_t_year": sum(m["co2_t_year"] for m in act),
              "note": "The savings of measures that act on the same load do not add (the VSD and the leak fix both cut "
                      "compressor energy): the total is an upper bound. Repairs with no known cost are in the saving, not in the spend."}
    return {"measures": out, "totals": totals, "marginal_rs_per_kwh": rate, "grid_kg_per_kwh": grid, "fy": fy,
            "hours_per_year": hpy, "notes": notes}
