"""Energy baselines and EnPIs (ideas.md 21.3 step 3; ISO 50006:2023).

A ratio "kWh per part" looks worse at low output and better at high output when a machine has a base
load (research_energy_methods.md, section 4.1). ISO 50006 lists statistical-model EnPIs for this case.
The ledger fits one linear model per load meter (each significant energy use is one of them) on the
30 min blocks of normal runs, on the import of the meter (the hot-1 export is a credit of the bill,
not a lower use):

    kWh = a + b cycles + c CDH(T_base) + d office share

One rule for every load, with the same relevant variables:

- cycles: the load's own cycle counter in the block (bends, strokes, hits, parts), when it has one.
- CDH(T_base): cooling degree-hours of the block, max(0, mean dry bulb - T_base) x block hours. T_base is
  the change point of the load, found by a grid search from 16 to 36 C (the three-parameter cooling
  change-point model of ASHRAE Guideline 14 and its Inverse Modeling Toolkit). A load that does not
  follow the weather gets a coefficient near 0.
- office share: the share of the block inside the site's office hours (09:00 to 18:00, the site's own
  schedule, a static factor in ISO 50006 terms).

Each model has its n, R2, CV(RMSE) and NMBE (the statistics of ASHRAE Guideline 14). A model is
accepted when its CV(RMSE) is at most 25 % and its NMBE at most 0.5 % in size: the baseline fitness
values that LBNL suggests for meter-based savings claims ("LBNL Guidance on Requirements for
Meter-Based IPMVP Option C Savings Claims", draft of 30 June 2019, which also suggests R2 > 0.7). R2 is
shown but not required: a load that varies little has a low R2 with a good fit, as the example in the
same document shows (audit EN-2, 2026-12-05). A refused model still gives its x normal, marked, and
the live ledger leaves it out of the waste now.

The EnPI of a
period is actual / expected energy ("x normal"): 1.00 is the normal energy for the same output, weather
and schedule, 1.22 is 22 % more. The base load `a` stays visible. The excess has a z value: the excess
over (RMSE x square root of the blocks), the size of the excess in units of the model's own spread.

Two more models for the compressed air (30 min blocks):

| Model | What |
|---|---|
| compressor-1, kWh = a + b m3 of free air | whether the compressor makes its air as well as before (a worn compressor, a pressure band set too high) |
| compressed air, m3 = a + b plasma-1 cutting s | whether the plant takes more air than its users explain |

The intercept of the air model holds the base demand and the leaks. An air leak that grows shows as
excess air, and its cost is the excess m3 x the compressor's kWh per m3. The inputs are the air users
of the plant model: the plasma shield air of plasma-1 (118 slpm while it cuts) is the only one. The
other users are one fixed demand that follows the header pressure (plant/model/plant.py, a
placeholder), so the intercept holds most of the air. press-2 and the leak test take no air in the
plant, so they are not inputs (audit EN-15, 2026-12-05). A baseline fitted with other inputs gives no
air assessment: fit it again.

The site: the expected import is the sum of the loads' expected energy, less the energy fed back, plus
the losses at the loss ratio of the baseline (bottom up, so the site and its loads agree).

A CUSUM of the residuals (actual - expected, cumulated over the blocks) shows when a use starts to take
more than its model expects (energy monitoring and targeting practice).

The baseline period: runs of the train split, on days that cover the 12 months (eval/nodes.py day rule),
because the site air runs from 5.8 to 43.5 C over the year (research note: a full operating cycle).
"""
import numpy as np

from . import clock as CK
from . import ledger as L

MIN_ROWS = 8
ACCEPT_CV_RMSE = 0.25          # LBNL draft guidance of 2019-06-30, suggested baseline fitness (EN-2)
ACCEPT_NMBE = 0.005
COMPRESSOR = "compressor-1"
OFFICE_H = (9.0, 18.0)
BASES_C = tuple(float(t) for t in range(16, 37))


def ols(X, y):
    """Least squares with an intercept. X: rows x k (no constant column), y: rows."""
    X = np.asarray(X, float)
    y = np.asarray(y, float)
    A = np.column_stack([np.ones(len(y)), X]) if X.size else np.ones((len(y), 1))
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    fit = A @ coef
    res = y - fit
    n, p = len(y), A.shape[1]
    ss_res, ss_tot = float(res @ res), float(((y - y.mean()) ** 2).sum())
    mean = float(y.mean())
    rmse = (ss_res / max(n - p, 1)) ** 0.5
    return {"coef": coef.tolist(), "n": n, "p": p,
            "r2": 1.0 - ss_res / ss_tot if ss_tot > 0 else None,
            "cv_rmse": rmse / mean if mean else None,
            "nmbe": float(res.sum()) / ((n - p) * mean) if mean and n > p else None,
            "rmse": rmse, "mean": mean}


def accepted(model):
    """True when a model meets the acceptance limits (module text). A model with no CV(RMSE) or NMBE
    (a mean of 0, too few blocks) is not accepted."""
    cv, nm = model.get("cv_rmse"), model.get("nmbe")
    return cv is not None and nm is not None and cv <= ACCEPT_CV_RMSE and abs(nm) <= ACCEPT_NMBE


def predict(model, x):
    c = model["coef"]
    return c[0] + sum(ci * xi for ci, xi in zip(c[1:], x))


def office_share(bk):
    """The share of the block inside the office hours (a block of 30 min starts on the half hour)."""
    a, z = OFFICE_H
    h0 = CK.hour_of_day(bk["start"])
    h1 = h0 + (bk["end"] - bk["start"]) / 3600.0
    return max(0.0, min(h1, z) - max(h0, a)) / (h1 - h0)


def cdh(bk, base_c):
    t = bk.get("dry_bulb_c")
    return 0.0 if t is None else max(0.0, t - base_c) * bk["covered_s"] / 3600.0


def x_of(machine, bk, base_c):
    x = [bk["counts"].get(machine, 0.0)] if machine in L.MACHINE_UNIT else []
    return x + [cdh(bk, base_c), office_share(bk)]


def _load_model(machine, blocks):
    rows = [bk for bk in blocks if bk.get("full") and machine in bk["loads"]]
    if len(rows) < MIN_ROWS:
        return None
    y = [bk["loads"][machine] for bk in rows]
    best = None
    for tb in BASES_C:                              # the change point: the base with the least residual
        mod = ols([x_of(machine, bk, tb) for bk in rows], y)
        if best is None or mod["rmse"] < best["rmse"] - 1e-12:
            best = {**mod, "base_c": tb}
    best["x"] = (["cycles"] if machine in L.MACHINE_UNIT else []) + ["cdh", "office_share"]
    best["unit"] = L.MACHINE_UNIT.get(machine)
    return best


def compressor_rows(blocks):
    return [([bk["rates"].get("air_m3", 0.0)], bk["loads"][COMPRESSOR])
            for bk in blocks if bk.get("full") and COMPRESSOR in bk["loads"]]


AIR_X = ("plasma-1 cutting s",)          # the air users of the plant model (audit EN-15)


def air_x(bk):
    return [bk.get("state_s", {}).get("plasma-1", {}).get("processing", 0.0)]


def air_rows(blocks):
    return [(air_x(bk), bk["rates"].get("air_m3", 0.0)) for bk in blocks if bk.get("full") and "air_m3" in bk["rates"]]


def fit(runs_blocks, machines):
    """The baseline of a set of normal runs (a list of each run's blocks)."""
    allb = [b for bl in runs_blocks for b in bl]
    full = [b for b in allb if b.get("full")]
    out = {"machines": {}, "compressor_air": None, "air": None, "runs": len(runs_blocks), "blocks": len(full)}
    for m in machines:
        mod = _load_model(m, full)
        if mod:
            out["machines"][m] = mod
    rows = compressor_rows(full)
    if len(rows) >= MIN_ROWS:
        out["compressor_air"] = {**ols([r[0] for r in rows], [r[1] for r in rows]), "x": ["air_m3"]}
    rows = air_rows(full)
    if len(rows) >= MIN_ROWS:
        out["air"] = {**ols([r[0] for r in rows], [r[1] for r in rows]), "x": list(AIR_X)}
    net = sum(sum(b["loads"].values()) - sum(b["exports"].values()) for b in full)
    inc = sum(b["balance"]["incomer_kwh"] for b in full)
    out["loss_ratio"] = (inc - net) / net if net > 0 else 0.0
    for m, mod in out["machines"].items():
        mod["rho"] = residual_rho(mod, m, runs_blocks)
    out["conditions"] = condition_stats(full)
    out["usage"] = usage(full)
    return out


def residual_rho(mod, machine, runs_blocks):
    """The lag-1 autocorrelation of a load model's residuals over consecutive full blocks of each run
    (the n' of ASHRAE Guideline 14's savings uncertainty, mv.py). 0 when there are too few pairs."""
    xs, ys = [], []
    for bl in runs_blocks:
        prev = None
        for bk in bl:
            if not bk.get("full") or machine not in bk["loads"]:
                prev = None
                continue
            r = bk["loads"][machine] - max(0.0, predict(mod, x_of(machine, bk, mod["base_c"])))
            if prev is not None:
                xs.append(prev)
                ys.append(r)
            prev = r
    if len(xs) < MIN_ROWS:
        return 0.0
    a, b = np.asarray(xs), np.asarray(ys)
    if a.std() == 0 or b.std() == 0:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def condition_stats(full):
    """The normal range of each measured indicator (condition.py `mean`, `min`, `max`) over the normal
    full blocks: {key: {"mean", "sd", "n"}}. The key is "mean:<tag>", "min:<tag>" or "max:<tag>"."""
    vals = {}
    for bk in full:
        c = bk.get("cond", {})
        for kind in ("mean", "min", "max"):
            for tag, v in c.get(kind, {}).items():
                vals.setdefault(f"{kind}:{tag}", []).append(v)
    out = {}
    for k, v in vals.items():
        if len(v) >= MIN_ROWS:
            a = np.asarray(v, float)
            out[k] = {"mean": float(a.mean()), "sd": float(a.std(ddof=1)), "n": len(v)}
    return out


def usage(full):
    """The mean of each input of the models and of the other flows per full block of the normal runs,
    by hour of day: what the projected year (year.py) and the plan (plan.py) read. {hour: {...}} with the
    cycles, the energy and the idle ("ready") energy of each load, the gas, the diesel, the export of
    each load, the import and its power factor."""
    by = {}
    for bk in full:
        h = int(CK.hour_of_day(bk["start"]))
        d = by.setdefault(h, {"n": 0, "counts": {}, "gas_m3": 0.0, "diesel_l": 0.0, "exports": {}, "kwh": 0.0,
                              "kvah": 0.0, "loads": {}, "ready": {}})
        d["n"] += 1
        for k, v in bk["loads"].items():
            d["loads"][k] = d["loads"].get(k, 0.0) + v
        for k, st in bk.get("states", {}).items():
            d["ready"][k] = d["ready"].get(k, 0.0) + st.get("ready", 0.0)
        for k, v in bk["counts"].items():
            d["counts"][k] = d["counts"].get(k, 0.0) + v
        for k, v in bk["exports"].items():
            d["exports"][k] = d["exports"].get(k, 0.0) + v
        d["gas_m3"] += bk["gas_m3"]
        d["diesel_l"] += bk["diesel_l"]
        d["kwh"] += bk["incomer"]["kwh"]
        d["kvah"] += bk["incomer"]["kvah"]
    out = {}
    for h, d in by.items():
        n = d["n"]
        out[str(h)] = {"n": n, "counts": {k: v / n for k, v in d["counts"].items()},
                       "exports": {k: v / n for k, v in d["exports"].items()},
                       "loads": {k: v / n for k, v in d["loads"].items()},
                       "ready": {k: v / n for k, v in d["ready"].items()},
                       "gas_m3": d["gas_m3"] / n, "diesel_l": d["diesel_l"] / n, "kwh": d["kwh"] / n,
                       "pf": d["kwh"] / d["kvah"] if d["kvah"] > 0 else None}
    return out


def expected_machine(base, machine, bk):
    mod = base["machines"].get(machine)
    if mod is None or machine not in bk["loads"]:
        return None
    return max(0.0, predict(mod, x_of(machine, bk, mod["base_c"])))


def assess(base, blocks, machines):
    """Actual against expected energy for each load over the full blocks of a period (with the z value
    and the CUSUM per block), the compressed air, and the site."""
    full = [b for b in blocks if b.get("full")]
    out = {"machines": {}, "site": None, "compressor_air": None, "air": None}
    site_exp = 0.0
    for m in machines:
        act = exp = 0.0
        cus, path, k = 0.0, [], 0
        for bk in full:
            e = expected_machine(base, m, bk)
            if e is None:
                continue
            a = bk["loads"][m]
            act += a
            exp += e
            cus += a - e
            k += 1
            path.append(round(cus, 3))
        site_exp += exp
        if k and exp > 0:
            sd = base["machines"][m]["rmse"] * k ** 0.5
            out["machines"][m] = {"actual_kwh": act, "expected_kwh": exp, "x_normal": act / exp,
                                  "excess_kwh": act - exp, "z": (act - exp) / sd if sd > 0 else None,
                                  "cusum": path, "cv_rmse": base["machines"][m]["cv_rmse"],
                                  "accepted": accepted(base["machines"][m])}
    ca = base.get("compressor_air")
    if ca:
        act = sum(bk["loads"].get(COMPRESSOR, 0.0) for bk in full)
        exp = sum(max(0.0, predict(ca, [bk["rates"].get("air_m3", 0.0)])) for bk in full)
        air = sum(bk["rates"].get("air_m3", 0.0) for bk in full)
        sd = ca["rmse"] * len(full) ** 0.5
        out["compressor_air"] = {"actual_kwh": act, "expected_kwh": exp, "x_normal": act / exp if exp else None,
                                 "z": (act - exp) / sd if sd > 0 else None,
                                 "air_m3": air, "kwh_per_m3": act / air if air else None,
                                 "baseline_kwh_per_m3": ca["coef"][1], "accepted": accepted(ca)}
    am = base.get("air")
    if am and list(am.get("x", ())) != list(AIR_X):
        am = None                                   # fitted with other inputs: refit it (EN-15)
    if am and ca:
        act = sum(bk["rates"].get("air_m3", 0.0) for bk in full)
        exp = sum(max(0.0, predict(am, air_x(bk))) for bk in full)
        kwh_m3 = ca["coef"][1]                      # the compressor's kWh per m3 of the baseline
        sd = am["rmse"] * len(full) ** 0.5
        out["air"] = {"actual_m3": act, "expected_m3": exp, "x_normal": act / exp if exp else None,
                      "z": (act - exp) / sd if sd > 0 else None,
                      "excess_m3": act - exp, "excess_kwh": (act - exp) * kwh_m3, "kwh_per_m3": kwh_m3,
                      "accepted": accepted(am) and accepted(ca)}
    if full and site_exp > 0:
        export = sum(sum(b["exports"].values()) for b in full)
        exp = (site_exp - export) * (1.0 + base.get("loss_ratio", 0.0))
        act = sum(b["balance"]["incomer_kwh"] for b in full)
        out["site"] = {"actual_kwh": act, "expected_kwh": exp, "x_normal": act / exp if exp else None,
                       "excess_kwh": act - exp}
    return out
