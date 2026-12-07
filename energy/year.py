"""The monthly carbon and cost report: the metered months of the record, and a projected year.

The metered part groups the ledger's blocks by calendar month: energy, the bill of the month's blocks
(the demand charge pro rata, tariff.py), and Scope 1 and 2 (carbon.py). A record of a few hours fills
part of one month.

The projected year feeds the baseline's models (baseline.py) with every 30 min block of the weather
year: the dry bulb of the site weather file (NASA POWER, 2025), the office share of the block, and the
cycles of each load at that hour of the day as the normal runs made them (baseline.usage). The site
energy is the sum of the loads less the export, plus the losses at the baseline's loss ratio, as in
baseline.assess. kVAh use the normal runs' power factor at that hour. The demand charge of a month takes
the highest projected 30 min kVA of the month. The gas and the diesel take their normal rate at that
hour. The plant model runs every day, so each month is scaled to the site's operating hours (book
economics.hours_per_year over 8,760 h). The projection is a model, not a meter reading: the report marks
each month "projected" or "metered", and a metered month replaces its projected one only when the record
covers the whole month.

The GHG Protocol CSV has one row per month, scope and source: the activity, its unit, the factor, the
factor's version and kg CO2.
"""
import calendar
import csv
import io
import os

from . import baseline as B
from . import carbon as C
from . import clock as CK
from . import tariff as T

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WEATHER = os.path.join(ROOT, "data", "weather", "nasa_power_jamshedpur_2025_hourly.csv")


def weather_hours(path=WEATHER):
    """[(month, day, hour, dry bulb C)] of the NASA POWER file, or [] without it."""
    if not os.path.exists(path):
        return []
    out, body = [], False
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("-END HEADER-"):
                body = True
                continue
            if not body or line.startswith("YEAR"):
                continue
            r = next(csv.reader([line]))
            t = float(r[4])
            if t > -900:
                out.append((int(r[1]), int(r[2]), int(r[3]), t))
    return out


def metered(blocks, tariff, contract_kva, tod, policy="reported"):
    """{month "YYYY-MM": {...}} of the record's blocks."""
    by = {}
    for b in blocks:
        d = CK.when(b["start"])
        by.setdefault(f"{d.year}-{d.month:02d}", []).append(b)
    out = {}
    for k, bl in sorted(by.items()):
        bill, _ = T.bill(bl, tariff, contract_kva, tod=tod)
        em = C.emissions(bl, policy=policy)
        y, mo = map(int, k.split("-"))
        hours = sum(b["covered_s"] for b in bl) / 3600.0
        out[k] = {"basis": "metered", "hours": hours, "month_hours": calendar.monthrange(y, mo)[1] * 24.0,
                  "kwh": bill["kwh"], "kvah": bill["kvah"], "bill_rs": bill["total"],
                  "scope2_kg": em["scope2_location_kg"], "scope1_kg": em["scope1_kg"],
                  "gas_scm": em["gas_scm"], "diesel_l": em["diesel_l"], "factors": em["factors"]}
    return out


def projected(base, tariff, contract_kva, tod, book_econ, policy="reported", wx=None):
    """{month "YYYY-MM": {...}} of the projected year (module text), or {} without a baseline or weather."""
    wx = weather_hours() if wx is None else wx
    use = base.get("usage") if base else None
    if not wx or not use:
        return {}
    doc = C.load_factors()
    share = book_econ["hours_per_year"] / 8760.0
    months = {}
    for mo, dy, hr, t in wx:
        u = use.get(str(hr)) or use.get(str(min(use, key=lambda h: abs(int(h) - hr))))
        doy = (CK.dt.date(CK.YEAR, mo, dy) - CK.dt.date(CK.YEAR, 1, 1)).days
        for half in (0, 1):
            start = doy * 86400.0 + hr * 3600.0 + half * 1800.0
            bk = {"start": start, "end": start + 1800.0, "covered_s": 1800.0, "dry_bulb_c": t,
                  "counts": u["counts"], "loads": {m: 0.0 for m in base["machines"]}}
            load = sum(B.expected_machine(base, m, bk) or 0.0 for m in base["machines"])
            exp = sum(u["exports"].values())
            kwh = max(0.0, (load - exp) * (1.0 + base.get("loss_ratio", 0.0)))
            pf = u.get("pf") or 1.0
            f = T.block_factor({"hour": hr + half * 0.5}, tariff, tod)
            k = f"{CK.YEAR}-{mo:02d}"
            m = months.setdefault(k, {"basis": "projected", "kwh": 0.0, "kvah": 0.0, "energy_rs": 0.0, "kva_max": 0.0,
                                      "gas_scm": 0.0, "diesel_l": 0.0, "scope2_kg": 0.0, "fy": set()})
            kvah = kwh / pf
            m["kwh"] += kwh * share
            m["kvah"] += kvah * share
            m["energy_rs"] += kvah * share * tariff["energy_rs_per_kvah"] * f
            m["kva_max"] = max(m["kva_max"], kvah * 2.0)
            m["gas_scm"] += u["gas_m3"] * share
            m["diesel_l"] += u["diesel_l"] * share
            fy = CK.fiscal_year(start)
            m["scope2_kg"] += kwh * share * C.grid_factor(fy, doc, policy)[0]
            m["fy"].add(fy)
    kg_gas, kg_dsl = C.gas_kg_per_scm(doc), C.diesel_kg_per_l(doc)
    out = {}
    for k, m in sorted(months.items()):
        y, mo = map(int, k.split("-"))
        frac = calendar.monthrange(y, mo)[1] * 24.0 / tariff["hours_per_month"]
        dem = T.demand_charge(m["kva_max"], contract_kva, tariff) * frac
        fp = tariff["fppas_pct"] / 100.0 * m["energy_rs"]
        lf = T.load_factor_pct(m["kvah"], contract_kva, calendar.monthrange(y, mo)[1] * 24.0)
        reb = T.rebate_pct(lf, tariff) / 100.0 * m["energy_rs"]
        bill = m["energy_rs"] + dem + fp - reb + tariff["duty_rs_per_unit"] * m["kvah"]
        s1 = m["gas_scm"] * kg_gas + m["diesel_l"] * kg_dsl
        out[k] = {"basis": "projected", "kwh": m["kwh"], "kvah": m["kvah"], "bill_rs": bill, "md_kva": m["kva_max"],
                  "scope2_kg": m["scope2_kg"], "scope1_kg": s1, "gas_scm": m["gas_scm"], "diesel_l": m["diesel_l"],
                  "fy": sorted(m["fy"])}
    return out


def report(blocks, base, tariff, contract_kva, tod, book_econ, policy="reported", proj=None):
    """The months of the report: projected months, with a metered month in place of its projection when
    the record covers it whole, plus the metered part of the record on its own. proj: a projection made
    before (the live service keeps one per baseline)."""
    met = metered(blocks, tariff, contract_kva, tod, policy) if blocks else {}
    proj = projected(base, tariff, contract_kva, tod, book_econ, policy) if proj is None else proj
    months = dict(proj)
    for k, v in met.items():
        if v["hours"] >= v["month_hours"] - 1.0:
            months[k] = v
    tot = {"kwh": sum(v["kwh"] for v in months.values()), "bill_rs": sum(v["bill_rs"] for v in months.values()),
           "scope1_t": sum(v["scope1_kg"] for v in months.values()) / 1000.0,
           "scope2_t": sum(v["scope2_kg"] for v in months.values()) / 1000.0}
    notes = []
    if not proj:
        notes.append("No projected year: it needs a baseline (campaign.json) and the weather file.")
    else:
        notes.append(f"Projected months scale the model plant (it runs every day) to {book_econ['hours_per_year']:.0f} "
                     "operating hours a year. The demand charge takes the highest projected 30 min kVA of the month.")
    return {"months": months, "metered": met, "year": tot, "notes": notes}


def ghg_csv(rep, policy="reported"):
    """The GHG Protocol rows of the report as CSV text (module text)."""
    doc = C.load_factors()
    kg_gas, kg_dsl = C.gas_kg_per_scm(doc), C.diesel_kg_per_l(doc)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["month", "basis", "scope", "source", "activity", "unit", "factor_kg_per_unit", "factor_note", "kg_co2"])
    for k, v in sorted(rep["months"].items()):
        kwh = v["kwh"]
        f = v["scope2_kg"] / kwh if kwh else 0.0
        w.writerow([k, v["basis"], "2", "grid electricity, location-based", f"{kwh:.1f}", "kWh", f"{f:.4f}",
                    "CEA weighted average of the financial year", f"{v['scope2_kg']:.1f}"])
        w.writerow([k, v["basis"], "1", "natural gas", f"{v['gas_scm']:.2f}", "scm", f"{kg_gas:.4f}",
                    "IPCC 2006, GCV from the invoice", f"{v['gas_scm'] * kg_gas:.1f}"])
        w.writerow([k, v["basis"], "1", "diesel (hot-1 engine test)", f"{v['diesel_l']:.2f}", "l", f"{kg_dsl:.4f}",
                    "IPCC 2006", f"{v['diesel_l'] * kg_dsl:.1f}"])
    return buf.getvalue()
