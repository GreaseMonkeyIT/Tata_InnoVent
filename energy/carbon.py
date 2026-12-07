"""The emissions of a period (ideas.md 21.3 step 8). Factors in data/carbon.json.

- Scope 2, location-based: imported kWh x the CEA weighted average of the financial year of each block
  (the GHG Protocol takes the factor of the reporting year). Policy "reported" (the default, operator
  decision 2026-12-03: the newest CEA versions are the latest values) uses each year's value, and the
  result notes a value that is not yet read in the CEA file. Policy "confirmed" uses a year's factor
  only when it is read in the CEA file, else the newest such factor, and names the year it wanted.
- Scope 1, natural gas: scm x GCV x NCV share x 4.1868e-6 GJ/kcal x 56.1 kg/GJ (IPCC 2006). The GCV is an
  input (the gas invoice). The plant's gas meter counts m3 at standard conditions (project reading of
  GasSupply.flow_m3h).
- Scope 1, diesel: litres x density x NCV x 74.1 kg/GJ (IPCC 2006). hot-1 burns it in the engine test.
- Refrigerant: no leak record in the plant, so no number (said in the result).

A product figure from this ledger is gate to gate: the steel of a frame is outside it.
"""
import json
import os

from . import clock as CK

DATA = os.path.join(os.path.dirname(__file__), "data", "carbon.json")
KCAL_GJ = 4.1868e-6


def load_factors(path=DATA):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def grid_factor(fy, doc, policy="reported"):
    """(t CO2 per MWh, the factor's record, a note) for a financial year."""
    rows = doc["grid"]["factors"]
    want = next((r for r in rows if r["fy"] == fy), None)
    if want and (want["status"] == "confirmed" or policy == "reported"):
        note = "" if want["status"] == "confirmed" else f"v{want['version']} for FY {fy} is {want['status']}, not confirmed"
        return want["t_per_mwh"], want, note
    conf = [r for r in rows if r["status"] == "confirmed"]
    best = max(conf, key=lambda r: r["fy"])
    note = (f"FY {fy}: no confirmed CEA factor"
            + (f" (v{want['version']} reports {want['t_per_mwh']}, {want['status']})" if want else "")
            + f"; used v{best['version']} (FY {best['fy']})")
    return best["t_per_mwh"], best, note


def gas_kg_per_scm(doc, gcv_kcal=None):
    g = doc["natural_gas"]
    gcv = g["gcv_kcal_per_scm"] if gcv_kcal is None else gcv_kcal
    return gcv * g["ncv_share_of_gcv"] * KCAL_GJ * g["ef_kg_per_gj_ncv"]


def diesel_kg_per_l(doc):
    d = doc["diesel"]
    return d["density_kg_per_l"] * d["ncv_gj_per_kg"] * d["ef_kg_per_gj_ncv"]


def emissions(blocks, doc=None, policy="reported", gcv_kcal=None):
    """kg CO2 of the blocks, by scope and source, with the factors used and their notes."""
    doc = doc or load_factors()
    s2, notes, used = 0.0, set(), {}
    for bk in blocks:
        fy = CK.fiscal_year(bk["start"])
        f, row, note = grid_factor(fy, doc, policy)
        s2 += bk["incomer"]["kwh"] * f                 # t/MWh = kg/kWh
        used[fy] = {"version": row["version"], "t_per_mwh": f, "status": row["status"]}
        if note:
            notes.add(note)
    gas_m3 = sum(b["gas_m3"] for b in blocks)
    diesel_l = sum(b["diesel_l"] for b in blocks)
    kg_gas, kg_dsl = gas_kg_per_scm(doc, gcv_kcal), diesel_kg_per_l(doc)
    return {
        "scope2_location_kg": s2,
        "scope1_gas_kg": gas_m3 * kg_gas, "scope1_diesel_kg": diesel_l * kg_dsl,
        "scope1_refrigerant_kg": None,
        "scope1_kg": gas_m3 * kg_gas + diesel_l * kg_dsl,
        "total_kg": s2 + gas_m3 * kg_gas + diesel_l * kg_dsl,
        "gas_scm": gas_m3, "diesel_l": diesel_l,
        "factors": {"grid": used, "gas_kg_per_scm": kg_gas, "diesel_kg_per_l": kg_dsl},
        "notes": sorted(notes) + ["refrigerant: no leak record in the plant, no number",
                                  "Scope 2 is location-based; T&D losses are Scope 3 (CEA factor per net generation)"],
    }


def per_kwh_kg(bk, doc=None, policy="reported"):
    doc = doc or load_factors()
    return grid_factor(CK.fiscal_year(bk["start"]), doc, policy)[0]
