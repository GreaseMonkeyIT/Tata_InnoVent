"""The allocation of the shared energy uses to the two production lines (ideas.md 21.3 step 6), so that a
line's energy per unit holds its share of the utilities, the building and the losses.

| Shared use | Rule | Basis |
|---|---|---|
| cooling water (cool-1 pump and tower) | by the water each branch takes (the plant's branch flows, integrated per block) | press-1 and lmp-1 oil coolers: frame line; the machines branch (the hot-1 cell heat exchanger): engine line; the compressor's coolers: with the compressor |
| compressed air (compressor-1 and its cooling) | the plasma-1 shield air (the baseline's air model: its coefficient times the cutting seconds) to the frame line; the rest (the fixed demand and the leaks) by the lines' direct energy | the plant model has one modelled air user (baseline.py, audit EN-15) |
| bay building loads | lights, ventilation and air washers of the fabrication bay to the frame line, of the assembly bay to the engine line | the load names (-fab, -asm) |
| office loads | by the floor area of the two bays (3,600 m2 and 1,920 m2, plant/model/catalog.py) | project choice: the office serves both lines |
| transformer load losses | to the feeders by their share of the sum over the blocks of kWh squared (I2 at a steady voltage and power factor), then from each feeder as its loads go | ideas.md 21.3 step 6 |
| transformer no-load losses, cable losses, power factor correction, the rest of the balance | by the lines' allocated energy | project choice: overhead pro rata |
| energy fed back by hot-1 | a credit of the engine line, apart from its use | the lines take each meter's import, as the groups and the baselines do (report.py) |

The rule for "the rest by the lines' direct energy" is a project choice: ISO 50001 leaves the
allocation of common uses to the organization. The fixed air demand of the plant model is a placeholder
(plant/model/plant.py), so the air rest is large.

Without a baseline the compressed air has no plasma share: all of it goes by the lines' direct energy.
"""
from . import ledger as L
from . import report as RP

FAB_M2, ASM_M2 = 3600.0, 1920.0          # plant/model/catalog.py FAB_BAY_M2, ASM_BAY_M2
LINES = ("frame line", "engine line")
COOL_BRANCH = {"press-1": "frame line", "lmp-1": "frame line", "machines": "engine line", "compressor-1": "compressor"}


def allocate(blocks, topo, base=None):
    """{"lines": {line: {"direct", "utilities", "building", "losses", "total"}}, "per_unit": {...}, "notes"}."""
    m = L.merge(blocks)
    grp = RP.groups(topo)
    net = dict(m["loads"])                     # each meter's import, as the groups and the baselines use it
    export = sum(m["exports"].values())
    direct = {ln: sum(v for ld, v in net.items() if grp.get(ld) == ln) for ln in LINES}
    dsum = sum(direct.values())
    share = {ln: (direct[ln] / dsum if dsum > 0 else 0.5) for ln in LINES}
    out = {ln: {"direct": direct[ln], "utilities": 0.0, "building": 0.0, "losses": 0.0} for ln in LINES}
    notes = []
    # compressed air: the plasma share by the air model, the rest by direct energy
    comp = net.get("compressor-1", 0.0)
    cool = net.get("cool-1-pump", 0.0) + net.get("cool-1-tower", 0.0)
    water = m.get("cooling_m3", {})
    wsum = sum(water.values())
    comp_cool = cool * water.get("compressor-1", 0.0) / wsum if wsum > 0 else 0.0
    air_total = m["rates"].get("air_m3", 0.0)
    plasma_share = 0.0
    am = (base or {}).get("air")
    if am and air_total > 0:
        cut = sum(b.get("state_s", {}).get("plasma-1", {}).get("processing", 0.0) for b in blocks)
        plasma_share = min(1.0, max(0.0, am["coef"][1] * cut / air_total))
    else:
        notes.append("No air model: all compressed air goes by the lines' direct energy.")
    air_kwh = comp + comp_cool
    out["frame line"]["utilities"] += air_kwh * plasma_share
    for ln in LINES:
        out[ln]["utilities"] += air_kwh * (1.0 - plasma_share) * share[ln]
    # cooling water by branch flow
    for br, w in water.items():
        to = COOL_BRANCH.get(br)
        if to in LINES and wsum > 0:
            out[to]["utilities"] += cool * w / wsum
        elif to is None and wsum > 0:                  # a branch with no rule: by direct energy
            for ln in LINES:
                out[ln]["utilities"] += cool * w / wsum * share[ln]
    if wsum <= 0 and cool > 0:
        for ln in LINES:
            out[ln]["utilities"] += cool * share[ln]
    # building
    for ld, v in net.items():
        if grp.get(ld) != "building":
            continue
        if ld.endswith("-fab"):
            out["frame line"]["building"] += v
        elif ld.endswith("-asm"):
            out["engine line"]["building"] += v
        else:
            out["frame line"]["building"] += v * FAB_M2 / (FAB_M2 + ASM_M2)
            out["engine line"]["building"] += v * ASM_M2 / (FAB_M2 + ASM_M2)
    # transformer load losses by kWh squared per feeder, then as the feeder's loads go
    f_line = {}
    for f, bus in topo["feeders"].items():
        lds = topo["buses"].get(bus, [])
        tot = sum(max(0.0, net.get(ld, 0.0)) for ld in lds)
        f_line[f] = {ln: (sum(max(0.0, net.get(ld, 0.0)) for ld in lds if grp.get(ld) == ln) / tot if tot > 0 else 0.0)
                     for ln in LINES}
        rest = 1.0 - sum(f_line[f].values())             # utilities and building on this feeder: by direct share
        for ln in LINES:
            f_line[f][ln] += rest * share[ln]
    sq = {f: sum(b["feeders"].get(f, 0.0) ** 2 for b in blocks) for f in topo["feeders"]}
    sqs = sum(sq.values())
    for tr, ls in m["losses_kwh"].items():
        feeds = topo["transformers"].get(tr, [])
        s_tr = sum(sq.get(f, 0.0) for f in feeds)
        for f in feeds:
            if s_tr > 0:
                for ln in LINES:
                    out[ln]["losses"] += ls["load"] * sq[f] / s_tr * f_line[f][ln]
        if s_tr <= 0:
            for ln in LINES:
                out[ln]["losses"] += ls["load"] * share[ln]
    bal = L.balance(m, topo)
    over = bal["transformer_loss_kwh"] - sum(v["load"] for v in m["losses_kwh"].values()) + bal["cable_loss_kwh"] \
        + bal["rest_kwh"] + sum(net.get(ld, 0.0) for ld in net if grp.get(ld) == "power factor correction") \
        + sum(v for ld, v in net.items() if grp.get(ld) not in LINES + ("utilities", "building", "power factor correction"))
    sub = {ln: out[ln]["direct"] + out[ln]["utilities"] + out[ln]["building"] + out[ln]["losses"] for ln in LINES}
    ssum = sum(sub.values())
    for ln in LINES:
        out[ln]["losses"] += over * (sub[ln] / ssum if ssum > 0 else 0.5)
        out[ln]["total"] = sum(out[ln][k] for k in ("direct", "utilities", "building", "losses"))
    # the energy fed back (hot-1's dyno, from the diesel of the engine under test): a credit of its line
    out["engine line"]["fed_back"] = -sum(v for ld, v in m["exports"].items() if grp.get(ld) == "engine line")
    out["frame line"]["fed_back"] = -sum(v for ld, v in m["exports"].items() if grp.get(ld) == "frame line")
    units = {"frame line": m["counts"].get("frames", 0.0), "engine line": m["counts"].get("engines", 0.0)}
    per = {ln: {"direct_kwh_per_unit": out[ln]["direct"] / units[ln] if units[ln] else None,
                "total_kwh_per_unit": out[ln]["total"] / units[ln] if units[ln] else None,
                "net_kwh_per_unit": (out[ln]["total"] + out[ln]["fed_back"]) / units[ln] if units[ln] else None,
                "units": units[ln]}
           for ln in LINES}
    inc = bal["incomer_kwh"]
    return {"lines": out, "per_unit": per, "plasma_air_share": plasma_share, "fed_back_kwh": export,
            "allocated_share_of_import": ((sum(out[ln]["total"] for ln in LINES) - export) / inc) if inc > 0 else None,
            "notes": notes + ["The lines take each meter's import. hot-1 feeds back energy that comes from the diesel of "
                              "the engine under test: it is a credit of the engine line ('fed back'), not a lower use."]}
