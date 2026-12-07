"""The owner's view of a period: what the Schneider Yuva Yodha Challenge 04 brief asks the plant to show.

One call (`view`) gives, for the blocks of a period:

| Part | Module | What |
|---|---|---|
| energy, cost, carbon of the period | report.py | the energy review, the bill, Scope 1 and 2 |
| energy per unit | allocate.py, health.py | kWh per frame and per engine, direct and with the shared uses allocated; Rs per cycle of each machine |
| health | health.py | each part's health, the machine's condition (normal, watch, alarm) with its reasons |
| maintenance | health.py | the next service of each part, its days, its cost, the yearly maintenance cost |
| operating cost | health.py | Rs per hour of each machine: energy plus maintenance |
| plan and break even | plan.py | repairs, upgrades, schedule changes and solar ranked by payback, each with a monthly break-even line |
| carbon report | year.py | the months of a year, metered or projected, and the GHG Protocol CSV |
| savings check | mv.py | the smallest saving each load model can claim (ASHRAE Guideline 14) |

Every part works with or without a fault, a trip, a gap in the readings or a refused model: a missing
signal leaves its row marked "no data", never a guessed number. With no baseline, the view has no
condition from energy, no projected year and no savings check, and says so.
"""
from . import allocate as AL
from . import condition as CD
from . import health as H
from . import mv as MV
from . import plan as PL
from . import report as RP
from . import year as Y


def view(blocks, topo, tariff, contract_kva, tod=False, base=None, book=None, register=None, factory=0,
         policy="reported", hours_per_year=None, with_year=True, proj=None):
    book = book or CD.load_book()
    register = register if register is not None else H.demo_register(book, factory)
    if not blocks:
        return {"waiting": True}
    s = RP.summarize(blocks, topo, tariff, contract_kva, tod=tod, policy=policy)
    hl = H.assess(blocks, book, register, tariff, contract_kva, tod=tod, base=base, hours_per_year=hours_per_year)
    pl = PL.build(blocks, hl, book, tariff, tod, base=base, hours_per_year=hours_per_year)
    yr = Y.report(blocks, base, tariff, contract_kva, tod, book["economics"], policy, proj=proj) if with_year else None
    hpy = hl["hours_per_year"]
    mvt = MV.table(base, hpy * 2.0) if base else None
    notes = []
    if not base:
        notes.append("No baseline: no condition from energy, no projected year, no savings check. "
                     "Give a campaign.json (python -m energy campaign).")
    al = AL.allocate(blocks, topo, base)
    return {"summary": s, "allocation": al, "health": hl, "plan": pl, "year": yr, "mv": mvt, "notes": notes,
            "missing_prices": sorted({f"{p['asset']}: {p['cost_missing']}" for p in hl["parts"] if p.get("cost_missing")}),
            "assumed_prices": sorted({f"{p['asset']}: {p['cost_assumed']}" for p in hl["parts"] if p.get("cost_assumed")})}


def _f(x, nd=0):
    return "n/a" if x is None else f"{x:,.{nd}f}"


def due(days, hours_per_day):
    """A due time for a reader: hours under a day, else days."""
    if days is None:
        return "n/a"
    if days < 1.0:
        return f"{days * hours_per_day:.1f} h"
    return f"{days:,.0f} days"


def markdown(v, title):
    if v.get("waiting"):
        return f"# {title}\n\nNo blocks yet.\n"
    s, hl, pl, yr = v["summary"], v["health"], v["plan"], v["year"]
    hpd = hl["hours_per_year"] / 365.0
    out = [f"# {title}", "",
           f"Period: {s['hours']:.2f} h, {s['blocks']} blocks of 30 min ({s['gap_blocks']} with a gap). "
           f"A year here is {hl['hours_per_year']:.0f} operating hours.", ""]
    out += [f"- {n}" for n in v["notes"]] + ([""] if v["notes"] else [])
    b = s["bill"]
    out += ["## Energy, cost and carbon of the period", "",
            "| Quantity | Value |", "|---|---|",
            f"| Import | {_f(s['incomer']['kwh'], 1)} kWh ({_f(s['incomer']['kvah'], 1)} kVAh, power factor {_f(s['pf'], 3)}) |",
            f"| Bill, pro rata | Rs {_f(b['total'])} ({_f(b['rs_per_kwh'], 2)} Rs per kWh; an extra kWh costs {_f(b['marginal_rs_per_kwh'], 2)} Rs) |",
            f"| Carbon | {_f(s['carbon']['total_kg'], 1)} kg CO2 (Scope 2 {_f(s['carbon']['scope2_location_kg'], 1)}, Scope 1 {_f(s['carbon']['scope1_kg'], 1)}) |",
            f"| Frames, engines | {_f(s['units']['frames'])}, {_f(s['units']['engines'])} |"]
    al = v.get("allocation")
    if al:
        for ln, pu in al["per_unit"].items():
            fb = "" if not al["lines"][ln]["fed_back"] else f"; less the energy fed back {_f(pu['net_kwh_per_unit'], 1)}"
            out.append(f"| {ln}, kWh per unit (direct; with utilities, building and losses{fb and '; net'}) | "
                       f"{_f(pu['direct_kwh_per_unit'], 1)}; {_f(pu['total_kwh_per_unit'], 1)}{fb} ({_f(pu['units'])} units) |")
        out += ["", "Allocation of the shared uses (allocate.py): " + "; ".join(
            f"{ln}: direct {_f(x['direct'])}, utilities {_f(x['utilities'])}, building {_f(x['building'])}, "
            f"losses {_f(x['losses'])}, total {_f(x['total'])} kWh"
            + (f", fed back {_f(-x['fed_back'])} kWh" if x["fed_back"] else "") for ln, x in al["lines"].items())
            + f". Plasma share of the air {_f(100 * al['plasma_air_share'], 1)} %."]
    out += ["", "## Machine health and condition", "",
            "Health: the lowest health of the machine's wear parts. Condition: energy against its model, measured "
            "indicators and fault states (health.py).", "",
            "| Machine | Status | Health | Limiting part | Condition | Next maintenance | Operating cost Rs/h (energy + maintenance) | Rs per cycle |",
            "|---|---|---|---|---|---|---|---|"]
    order = {"alarm": 0, "due": 1, "plan": 2, "watch": 3, "ok": 4}
    for a, m in sorted(hl["machines"].items(), key=lambda x: (order[x[1]["status"]], x[0])):
        nm = m["next_maintenance"]
        nxt = f"{nm['part']} in {due(nm['days'], hpd)}" if nm and nm["days"] is not None else "n/a"
        why = "; ".join(m["reasons"][:2]) or "normal"
        out.append(f"| {a} | {m['status']} | {_f(m['health_pct'])}{' %' if m['health_pct'] is not None else ''} | "
                   f"{m['limiting_part'] or 'no wear part in the book'} | {why} | {nxt} | "
                   f"{_f(m['operating_rs_per_h'], 1)} ({_f(m['energy_rs_per_h'], 1)} + {_f(m['maintenance_rs_per_h'], 2)}) | "
                   f"{_f(m['rs_per_cycle'], 2)} |")
    out += ["", "## Maintenance schedule", "",
            "| Machine | Part | Health | Evidence | Due in | Cost Rs | Downtime h | Status |", "|---|---|---|---|---|---|---|---|"]
    for p in sorted(hl["parts"], key=lambda p: (p["days_to_due"] is None, p["days_to_due"] or 0)):
        cost = _f(p["event_cost_rs"]) + (" + price missing" if p.get("cost_missing") else "") + (
            " (assumed)" if p.get("cost_assumed") else "")
        out.append(f"| {p['asset']} | {p['part']} | {_f(p['health_pct'])}{' %' if p['health_pct'] is not None else ''} | "
                   f"{p['evidence'] if p['data'] else 'no data in this period'} | {due(p['days_to_due'], hpd)} | {cost} | "
                   f"{_f(p['downtime_h'], 1)} | {p['status']} |")
    out += ["", f"Yearly cost at this rate: energy Rs {_f(hl['year']['energy_rs'])}, maintenance Rs {_f(hl['year']['maintenance_rs'])} "
            "(parts with a price; the labour of the others).", ""]
    if v["missing_prices"]:
        out += ["Prices to enter in data/maintenance.json:", ""] + [f"- {x}" for x in v["missing_prices"]] + [""]
    if v.get("assumed_prices"):
        out += ["Prices built partly on an assumption (replace them with quotes in data/maintenance.json):", ""] + [
            f"- {x}" for x in v["assumed_prices"]] + [""]
    out += ["## Plan, ranked by payback", "",
            f"A kWh is worth {_f(pl['marginal_rs_per_kwh'], 2)} Rs (the marginal rate) and {_f(pl['grid_kg_per_kwh'], 3)} kg CO2 (FY {pl['fy']}).", "",
            "| Step | Kind | Cost Rs | Saving Rs a year | kWh a year | t CO2 a year | Payback (months) | NPV Rs | Basis |",
            "|---|---|---|---|---|---|---|---|---|"]
    for m in pl["measures"]:
        cost = _f(m["capex_rs"]) if m["capex_rs"] is not None else (m["capex_note"] or "n/a")
        pb = _f(m["payback_months"], 1) if m["payback_months"] is not None else "n/a"
        ub = " (upper bound)" if m["upper_bound"] else ""
        out.append(f"| {m['title']} | {m['kind']} | {cost} | {_f(m['saving_rs_year'])}{ub} | {_f(m['saving_kwh_year'])} | "
                   f"{_f(m['co2_t_year'], 1)} | {pb} | {_f(m['npv_rs'])} | {m['basis']} |")
    t = pl["totals"]
    out += ["", f"Totals: {t['steps']} steps, spend Rs {_f(t['capex_rs'])}, saving Rs {_f(t['saving_rs_year'])} a year, "
            f"{_f(t['co2_t_year'], 1)} t CO2 a year. {t['note']}", ""]
    out += [f"- {n}" for n in pl["notes"]]
    if yr:
        out += ["", "## Carbon and cost by month", "",
                "| Month | Basis | kWh | Bill Rs | Scope 2 t | Scope 1 t |", "|---|---|---|---|---|---|"]
        for k, mth in sorted(yr["months"].items()):
            out.append(f"| {k} | {mth['basis']} | {_f(mth['kwh'])} | {_f(mth['bill_rs'])} | {_f(mth['scope2_kg'] / 1000, 2)} | "
                       f"{_f(mth['scope1_kg'] / 1000, 2)} |")
        y = yr["year"]
        out += ["", f"Year: {_f(y['kwh'])} kWh, Rs {_f(y['bill_rs'])}, Scope 2 {_f(y['scope2_t'], 1)} t, Scope 1 {_f(y['scope1_t'], 1)} t.", ""]
        out += [f"- {n}" for n in yr["notes"]]
        if yr["metered"]:
            out += ["", "Metered part of the record:", ""]
            out += [f"- {k}: {_f(mm['hours'], 1)} h, {_f(mm['kwh'])} kWh, Rs {_f(mm['bill_rs'])}, "
                    f"{_f((mm['scope1_kg'] + mm['scope2_kg']) / 1000, 2)} t CO2" for k, mm in yr["metered"].items()]
    if v["mv"]:
        out += ["", "## Savings check (IPMVP Option B, ASHRAE Guideline 14)", "",
                "The smallest saving share each load model can claim at 68 % confidence (uncertainty at most half the "
                "saving), over a month and a year of blocks. A lower bound (mv.py).", "",
                "| Load | Model accepted | CV(RMSE) | rho | A month | A year |", "|---|---|---|---|---|---|"]
        for ld, r in sorted(v["mv"].items(), key=lambda x: (x[1]["year"] or 9)):
            out.append(f"| {ld} | {'yes' if r['accepted'] else 'no'} | {_f(100 * (r['cv_rmse'] or 0), 1)} % | {_f(r['rho'], 2)} | "
                       f"{_f(100 * r['month'], 1) if r['month'] is not None else 'n/a'} % | {_f(100 * r['year'], 1) if r['year'] is not None else 'n/a'} % |")
    return "\n".join(out) + "\n"
