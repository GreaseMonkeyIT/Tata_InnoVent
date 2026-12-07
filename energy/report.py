"""The ledger of a period as numbers and as a short report.

The energy review (ISO 50001:2018 clause 6.3) ranks the loads by energy. The ledger calls the loads that
together make 80 % of the metered load energy the significant energy uses (SEUs, project choice of the
80 % cut; ISO 50001 leaves the criteria to the organization). Each SEU gets its EnPI from baseline.py.

The groups of loads, from the plant's network (energy/meters.topology) and its process:

| Group | Loads |
|---|---|
| frame line | the loads of psu-a, blast-1, ced-1 and chiller-1 (it cools the CED bath) |
| engine line | the loads of psu-c |
| utilities | compressor-1, the cool-1 pump and the cool-1 tower |
| building | the loads of psu-d, and lights-fab, vent-fab and airwash-fab |
| power factor correction | apfc-1, apfc-2 |

The groups and the SEU ranking use each meter's import. The hot-1 dyno feeds back energy that comes from
the diesel of the engine under test. The report gives that export on its own line, and the cost shares
credit it to hot-1 (its net). A line's EnPI here is its direct energy per unit (frames, engines). The utilities, the building and the
losses are not allocated to the lines yet (ideas.md 21.3 step 6), and the report says so.
"""
from . import carbon as C
from . import ledger as L
from . import tariff as T

FRAME_EXTRA = ("blast-1", "ced-1", "chiller-1")
UTILITIES = ("compressor-1", "cool-1-pump", "cool-1-tower")
BUILDING_EXTRA = ("lights-fab", "vent-fab", "airwash-fab")
SEU_CUT = 0.80


def groups(topo):
    b = topo["buses"]
    g = {}
    for ld in b.get("psu-a", []) + list(FRAME_EXTRA):
        g[ld] = "frame line"
    for ld in b.get("psu-c", []):
        g[ld] = "engine line"
    for ld in UTILITIES:
        g[ld] = "utilities"
    for ld in b.get("psu-d", []) + list(BUILDING_EXTRA):
        g[ld] = "building"
    for lv in topo["lv_mains"].values():
        for ld in b.get(lv, []):
            g[ld] = "power factor correction"
    return g


def summarize(blocks, topo, tariff, contract_kva, tod=False, policy="reported", gcv_kcal=None):
    m = L.merge(blocks)
    bal = L.balance(m, topo)
    gross = dict(m["loads"])                 # import of each load meter
    net = {ld: kwh - m["exports"].get(ld, 0.0) for ld, kwh in gross.items()}
    load_sum = sum(gross.values())
    ranked = sorted(((v, ld) for ld, v in gross.items()), reverse=True)
    seus, cum = [], 0.0
    for v, ld in ranked:
        if v <= 0 or cum >= SEU_CUT * load_sum:
            break
        cum += v
        seus.append(ld)
    grp = groups(topo)
    by_group = {}
    for ld, v in gross.items():
        by_group[grp.get(ld, "other")] = by_group.get(grp.get(ld, "other"), 0.0) + v
    states = {}
    for ld, st in m["states"].items():
        tot = sum(st.values())
        if tot > 0 and any(c in st for c in ("processing", "ready")):
            states[ld] = {"kwh": tot, **{c: v for c, v in st.items()}, "ready_share": st.get("ready", 0.0) / tot}
    frames, engines = m["counts"].get("frames", 0.0), m["counts"].get("engines", 0.0)
    lines, shares = T.bill(blocks, tariff, contract_kva, tod=tod)
    em = C.emissions(blocks, policy=policy, gcv_kcal=gcv_kcal)
    hours = m["covered_s"] / 3600.0
    return {
        "hours": hours, "blocks": len(blocks), "full_blocks": sum(1 for b in blocks if b.get("full")),
        "gap_blocks": sum(1 for b in blocks if b.get("gap")),
        "incomer": m["incomer"], "pf": m["pf"], "md_kva": m["md_kva"], "balance": bal,
        "loads_kwh": gross, "loads_net_kwh": net, "exports_kwh": dict(m["exports"]),
        "seus": seus, "groups_kwh": by_group, "states": states,
        "units": {"frames": frames, "engines": engines},
        "enpi_direct": {"frame line kWh per frame": by_group.get("frame line", 0.0) / frames if frames else None,
                        "engine line kWh per engine": by_group.get("engine line", 0.0) / engines if engines else None},
        "air_m3": m["rates"].get("air_m3", 0.0), "header_m3": m["rates"].get("header_m3", 0.0),
        "gas_scm": m["gas_m3"], "diesel_l": m["diesel_l"], "dry_bulb_c": m["dry_bulb_c"],
        "bill": lines, "cost_shares": shares, "carbon": em,
    }


def _f(x, nd=1):
    return "n/a" if x is None else f"{x:,.{nd}f}"


def markdown(s, title):
    b, e, inc = s["bill"], s["carbon"], s["incomer"]
    out = [f"# {title}", "",
           f"Period: {s['hours']:.2f} h in {s['blocks']} blocks of 30 min ({s['full_blocks']} full, "
           f"{s['gap_blocks']} with a gap in the readings).", "",
           "## Site", "",
           "| Quantity | Value |", "|---|---|",
           f"| Import | {_f(inc['kwh'])} kWh, {_f(inc['kvah'])} kVAh |",
           f"| Reactive | {_f(inc['kvarh'])} kVArh lagging, {_f(inc['kvarh_lead'])} kVArh leading |",
           f"| Power factor (kWh / kVAh) | {_f(s['pf'], 3)} |",
           f"| Maximum demand (30 min) | {_f(s['md_kva'])} kVA |",
           f"| Metered share of the import | {_f(100 * (s['balance']['metered_share'] or 0), 1)} % |",
           f"| Transformer losses | {_f(s['balance']['transformer_loss_kwh'])} kWh |",
           f"| Cable losses | {_f(s['balance']['cable_loss_kwh'])} kWh |",
           f"| Rest of the balance (meter error, unmetered) | {_f(s['balance']['rest_kwh'], 2)} kWh |",
           f"| Frames, engines | {_f(s['units']['frames'], 0)}, {_f(s['units']['engines'], 0)} |",
           f"| Free air delivered | {_f(s['air_m3'])} m3 |",
           f"| Gas, diesel | {_f(s['gas_scm'])} scm, {_f(s['diesel_l'])} l |", "",
           "## Significant energy uses", "",
           f"The loads that make {int(SEU_CUT * 100)} % of the metered load energy, largest first.", "",
           "| Load | kWh | Share | Idle (ready) share |", "|---|---|---|---|"]
    tot = sum(v for v in s["loads_kwh"].values() if v > 0)
    for ld in s["seus"]:
        st = s["states"].get(ld)
        out.append(f"| {ld} | {_f(s['loads_kwh'][ld])} | {_f(100 * s['loads_kwh'][ld] / tot)} % | "
                   f"{_f(100 * st['ready_share']) + ' %' if st else 'no state tag'} |")
    out += ["", "## Energy by group", "", "| Group | kWh |", "|---|---|"]
    out += [f"| {g} | {_f(v)} |" for g, v in sorted(s["groups_kwh"].items(), key=lambda x: -x[1])]
    for ld, v in s["exports_kwh"].items():
        out.append(f"| fed back by {ld} (from the engine's diesel) | -{_f(v)} |")
    out += ["", "Direct EnPI, on the import of the line's meters (the utilities, the building and the losses "
            "are not allocated to the lines):", ""]
    out += [f"- {k}: {_f(v)}" for k, v in s["enpi_direct"].items()]
    out += ["", f"## Bill ({b['licensee']}, {b['period']})", "",
            "| Line | Rs |", "|---|---|",
            f"| Energy charge ({_f(b['kvah'])} kVAh{', time of day' if b['tod_opted_in'] else ''}) | {_f(b['energy_charge'], 0)} |",
            f"| Demand charge (billing demand {_f(b['billing_demand_kva'])} kVA, contract {_f(b['contract_kva'], 0)} kVA, {_f(b['hours'], 2)} h of 730 h) | {_f(b['demand_charge'], 0)} |",
            f"| Load factor rebate (load factor {_f(b['load_factor_pct'])} %) | -{_f(b['rebate'], 0)} |",
            f"| FPPAS | {_f(b['fppas'], 0)} |",
            f"| Electricity duty | {_f(b['duty'], 0)} |",
            f"| Total | {_f(b['total'], 0)} ({_f(b['rs_per_kwh'], 2)} Rs per kWh) |", "",
            *([f"- {n}" for n in b["notes"]] + [""] if b.get("notes") else []),
            f"An excess kWh costs {_f(b.get('marginal_rs_per_kwh'), 2)} Rs (the marginal rate: energy charge, FPPAS and duty).", "",
            "Largest cost shares (energy charge by kWh, demand charge by the kWh of the maximum-demand block):", "",
            "| Load | Rs |", "|---|---|"]
    out += [f"| {ld} | {_f(v, 0)} |" for ld, v in sorted(s["cost_shares"].items(), key=lambda x: -x[1])[:10]]
    out += ["", "## Carbon", "", "| Source | kg CO2 |", "|---|---|",
            f"| Scope 2, grid electricity (location-based) | {_f(e['scope2_location_kg'])} |",
            f"| Scope 1, natural gas ({_f(e['gas_scm'])} scm x {_f(e['factors']['gas_kg_per_scm'], 3)} kg/scm) | {_f(e['scope1_gas_kg'])} |",
            f"| Scope 1, diesel ({_f(e['diesel_l'])} l x {_f(e['factors']['diesel_kg_per_l'], 3)} kg/l) | {_f(e['scope1_diesel_kg'])} |",
            f"| Total | {_f(e['total_kg'])} |", ""]
    out += [f"- {n}" for n in e["notes"]]
    return "\n".join(out) + "\n"
