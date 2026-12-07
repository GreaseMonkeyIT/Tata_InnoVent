"""The electricity bill of a period, and its share for each load (ideas.md 21.3 step 7).

The tariffs are one file per state in data/tariffs/ (jharkhand.json: the JSERC orders for FY 2026-27).
The demo plant runs in Jamshedpur weather, so its default is the Jharkhand file and its default
licensee (TSUISL). A site in another state (an SME cluster of the Schneider plan) gets the file of its
state with the same keys. Only the file changes, not the code. The bill follows the terms of supply of the orders:

- energy charge: the billed units are kVAh, so the power factor is inside the energy charge. With the
  time-of-day option, each 30 min block takes the factor of its band (off-peak 0.85, normal 1.00,
  peak 1.20).
- demand charge: on the billing demand, the higher of the maximum demand (the highest 30 min average
  kVA) and 75 % of the contract demand. If the maximum demand is above 110 % of the contract demand,
  the demand above the contract demand costs 1.5 times the rate.
- load factor rebate: each 1 % of load factor above 65 % gives 1 % off the energy charge, up to 15 %.
  Load factor = kVAh / (contract kVA x hours) (Supply Code 2015, clause 2(rr), project choice of the
  contract demand as its basis).
- electricity duty per billed unit, and the fuel and power purchase cost adjustment (FPPAS) as a
  percentage of the energy charge (an input, 0 by default).

A period shorter than a month (a 6 h run, a day) gets the demand charge pro rata to its hours over
730 h. The maximum demand and the load factor are then those of the period, not of a billing month.
The ledger says so in the bill ("period").

The bill leaves out two terms of the tariff file, and its notes say so (audit EN-9): the prompt payment
rebate (2 % for TSL), because it depends on the date of payment and not on the meters, and the voltage
rebate (0 % in the FY 2026-27 orders). The notes also give the two calendars of a bill (audit EN-11):
the block dates come from the plant's weather year, so the carbon factor is that of the blocks'
financial year, while the tariff is that of its order (FY 2026-27).

The value of an excess kWh (a waste, a saving) is the marginal rate (audit EN-7): the energy charge of
the block's band, in kVAh at the block's power factor, plus the FPPAS and the duty. The demand charge
and the load factor rebate are left out: they do not change with one more kWh unless the kWh sets a
new maximum demand. The average Rs per kWh of a bill holds the demand charge (about a seventh of the
TSUISL bill), so it makes a waste read high by about that share.

The share of each load (cost allocation, a convention, not a tariff rule):
- the energy charge of a block goes to the loads by their share of the block's kWh. The transformer
  losses, the cable losses and the rest of the balance go to "losses and unmetered".
- the demand charge goes to the loads by their share of the kWh in the block of the maximum demand
  (the coincident peak method).
- the duty, the FPPAS and the rebate follow the energy charge.
"""
import json
import os

from . import clock as CK

DATA = os.path.join(os.path.dirname(__file__), "data", "tariffs")
DEFAULT_STATE = "jharkhand"
OVERHEAD = "losses and unmetered"


def states(path=DATA):
    """{state file name: the file's content} of every tariff file."""
    out = {}
    for f in sorted(os.listdir(path)):
        if f.endswith(".json"):
            with open(os.path.join(path, f), encoding="utf-8") as fh:
                out[f[:-5]] = json.load(fh)
    return out


def licensees(path=DATA):
    return sorted(k for doc in states(path).values() for k in doc["licensees"])


def default_licensee(state=DEFAULT_STATE, path=DATA):
    return states(path)[state]["default_licensee"]


def load_tariff(licensee=None, state=None, path=DATA):
    """The tariff of a licensee: the common terms of its state's file and its own rates. licensee None:
    the default licensee of `state` (the demo plant's state when that is None too)."""
    docs = states(path)
    if licensee is None:
        state = state or DEFAULT_STATE
        licensee = docs[state]["default_licensee"]
    for name, doc in docs.items():
        if (state is None or name == state) and licensee in doc["licensees"]:
            return {**doc["common"], **doc["licensees"][licensee], "licensee": licensee, "state": doc["state"],
                    "tod_default": doc["common"]["tod"].get("applied_by_default", False)}
    raise KeyError(f"no tariff for licensee {licensee!r}: {licensees(path)}")


def demand_charge(md_kva, contract_kva, t):
    """The monthly demand charge (Rs) for a maximum demand and a contract demand."""
    rate = t["demand_rs_per_kva_month"]
    if md_kva is None:
        md_kva = 0.0
    if md_kva > t["excess_demand_threshold"] * contract_kva:
        return rate * contract_kva + t["excess_demand_multiplier"] * rate * (md_kva - contract_kva)
    return rate * max(md_kva, t["billing_demand_floor"] * contract_kva)


def load_factor_pct(kvah, contract_kva, hours):
    return 100.0 * kvah / (contract_kva * hours) if contract_kva > 0 and hours > 0 else 0.0


def rebate_pct(lf_pct, t):
    r = t["load_factor_rebate"]
    return min(r["max_pct"], max(0.0, lf_pct - r["from_pct"]) * r["per_pct"])


def block_factor(bk, t, tod):
    return CK.tod_band(bk["hour"], t["tod"]["bands"])[1] if tod else 1.0


def marginal_rs_per_kwh(blocks, t, tod=False, fppas_pct=None):
    """The marginal rate of the blocks (module text): Rs per kWh, the mean of the blocks weighted by
    their kWh. None when the blocks have no import."""
    fp = (t["fppas_pct"] if fppas_pct is None else fppas_pct) / 100.0
    rs = kwh = 0.0
    for b in blocks:
        k = b["incomer"]["kwh"]
        pf = b.get("pf") or 1.0
        if k > 0:
            rs += k / pf * (t["energy_rs_per_kvah"] * block_factor(b, t, tod) * (1.0 + fp) + t["duty_rs_per_unit"])
            kwh += k
    return rs / kwh if kwh > 0 else None


def notes(blocks, t):
    """The notes of a bill: the terms left out and the two calendars (module text)."""
    out = []
    if t.get("prompt_payment_rebate_pct"):
        out.append(f"Not in the bill: the prompt payment rebate of {t['prompt_payment_rebate_pct']:g} %, "
                   "which depends on the date of payment.")
    if t.get("voltage_rebate_pct"):
        out.append(f"Not in the bill: the voltage rebate of {t['voltage_rebate_pct']:g} %.")
    fys = sorted({b["fy"] for b in blocks if b.get("fy")})
    if fys:
        out.append(f"The block dates come from the plant's weather year (FY {', '.join(fys)}), and the carbon "
                   f"factor is that of these years. The tariff is that of the order: {t['order']}.")
    return out


def bill(blocks, t, contract_kva, tod=False, fppas_pct=None):
    """The bill of the blocks of a period. Returns the lines of the bill and the share of each load."""
    hours = sum(b["covered_s"] for b in blocks) / 3600.0
    rate = t["energy_rs_per_kvah"]
    kvah = sum(b["incomer"]["kvah"] for b in blocks)
    kwh = sum(b["incomer"]["kwh"] for b in blocks)
    energy = [b["incomer"]["kvah"] * rate * block_factor(b, t, tod) for b in blocks]
    energy_charge = sum(energy)
    full = [b for b in blocks if b.get("kva") is not None]
    md = max((b["kva"] for b in full), default=None)
    md_blk = next((b for b in full if b["kva"] == md), None)
    month = demand_charge(md, contract_kva, t)
    prorata = min(1.0, hours / t["hours_per_month"])
    dem = month * prorata
    lf = load_factor_pct(kvah, contract_kva, hours)
    reb = rebate_pct(lf, t) / 100.0 * energy_charge
    fp = (t["fppas_pct"] if fppas_pct is None else fppas_pct) / 100.0 * energy_charge
    duty = t["duty_rs_per_unit"] * kvah
    total = energy_charge + dem - reb + fp + duty
    lines = {
        "licensee": t["licensee"], "order": t["order"], "tod_opted_in": bool(tod), "contract_kva": contract_kva,
        "hours": hours, "period": "month" if hours >= t["hours_per_month"] else "pro rata of a month",
        "kwh": kwh, "kvah": kvah, "pf": kwh / kvah if kvah else None,
        "md_kva": md, "md_block": md_blk["start"] if md_blk else None,
        "billing_demand_kva": max(md or 0.0, t["billing_demand_floor"] * contract_kva),
        "excess_demand": bool(md and md > t["excess_demand_threshold"] * contract_kva),
        "energy_charge": energy_charge, "demand_charge_month": month, "demand_charge": dem,
        "load_factor_pct": lf, "rebate": reb, "fppas": fp, "duty": duty, "total": total,
        "rs_per_kwh": total / kwh if kwh else None,
        "marginal_rs_per_kwh": marginal_rs_per_kwh(blocks, t, tod, fppas_pct), "notes": notes(blocks, t),
    }
    return lines, shares(blocks, energy, dem, md_blk, (fp + duty - reb) / energy_charge if energy_charge else 0.0)


def shares(blocks, energy, demand, md_blk, follow):
    """The cost of each load (module text). follow: (FPPAS + duty - rebate) per Rs of energy charge."""
    out = {}

    def put(name, rs):
        out[name] = out.get(name, 0.0) + rs

    for bk, ec in zip(blocks, energy):
        inc = bk["balance"]["incomer_kwh"]
        if inc <= 0:
            continue
        rest = ec
        for ld, kwh in bk["loads"].items():
            net = kwh - bk["exports"].get(ld, 0.0)
            rs = ec * net / inc * (1.0 + follow)
            put(ld, rs)
            rest -= ec * net / inc
        put(OVERHEAD, rest * (1.0 + follow))
    if demand:
        # The block of the maximum demand. A period with no full block has none: its demand charge
        # (the 75 % floor, pro rata) goes by the energy of the whole period.
        src = [md_blk] if md_blk is not None else blocks
        inc = sum(b["balance"]["incomer_kwh"] for b in src)
        if inc <= 0:
            put(OVERHEAD, demand)
            return out
        rest = demand
        loads = {}
        for b in src:
            for ld, kwh in b["loads"].items():
                loads[ld] = loads.get(ld, 0.0) + kwh - b["exports"].get(ld, 0.0)
        for ld, net in loads.items():
            put(ld, demand * net / inc)
            rest -= demand * net / inc
        put(OVERHEAD, rest)
    return out


def tod_shift(blocks, t, loads, to_band="off-peak"):
    """What a move of some loads' energy into one band would change in the energy charge (Rs), with the
    ToD option on: the same kVAh at the band's factor instead of each block's own. The kVAh of a load is
    its kWh over the block's power factor (project choice: the PF of the block)."""
    f_to = next(b["factor"] for b in t["tod"]["bands"] if b["name"] == to_band)
    rate = t["energy_rs_per_kvah"]
    d = 0.0
    for bk in blocks:
        pf = bk.get("pf") or 1.0
        kvah = sum(bk["loads"].get(ld, 0.0) for ld in loads) / pf
        d += kvah * rate * (f_to - block_factor(bk, t, True))
    return d
