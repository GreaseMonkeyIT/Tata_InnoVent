"""The savings check of a measure (IPMVP Option B, one isolated load) and the smallest saving that the
ledger can claim.

Option B measures the load that a measure changes, on its own meter, before and after. The baseline model
of that load (baseline.py) gives the energy that the load would have used in the reporting period with
the same output, weather and schedule. The saving is that expected energy less the actual energy.

The uncertainty of the saving follows ASHRAE Guideline 14-2014, section 4.2.11.4 (equations 4-7 and 4-8,
with the 2024 errata), in the form that Reddy and Claridge gave:

    U = 1.26 t CV(RMSE) sqrt((n / n') (1 + 2 / n) (1 / m)) / F

n: the baseline blocks, n' = n (1 - rho) / (1 + rho): the effective blocks when the residuals have a lag-1
autocorrelation rho, m: the reporting blocks, F: the saving as a share of the expected energy, t: the
Student t value at 68 % confidence. Guideline 14 asks for U at most 50 % at 68 % confidence. The smallest
saving share that meets it is F_min = 1.26 t CV sqrt((n / n') (1 + 2 / n) / m) / 0.5. A 2019 study
(arXiv 1801.08175) found that this method tends to understate the uncertainty, so F_min is a lower bound.

The meters add their own error: class 0.5S is +-0.5 % of the reading (IEC 62053-22). A gain error is the
same before and after, so it cancels in a difference on one meter, and the ledger does not add it.
"""
import math

from . import baseline as B


def t68(df):
    """Student t at 68 % two-sided confidence, for the degrees of freedom (a table for small df)."""
    table = {1: 1.82, 2: 1.31, 3: 1.19, 4: 1.13, 5: 1.10, 10: 1.05, 20: 1.02, 30: 1.01}
    if df >= 60:
        return 1.0
    keys = sorted(table)
    for k in keys:
        if df <= k:
            return table[k]
    return 1.01


def n_eff(n, rho):
    rho = max(0.0, min(0.95, rho or 0.0))
    return n * (1.0 - rho) / (1.0 + rho)


def min_saving(model, m):
    """The smallest saving share that one load model can claim over m reporting blocks."""
    cv, n = model.get("cv_rmse"), model.get("n")
    if not cv or not n or m <= 0:
        return None
    ne = max(1.0, n_eff(n, model.get("rho")))
    return 1.26 * t68(n - model.get("p", 3)) * cv * math.sqrt((n / ne) * (1.0 + 2.0 / n) / m) / 0.5


def table(base, blocks_per_year):
    """{load: {"accepted", "cv_rmse", "rho", "n", "month", "year"}}: the smallest saving share of each model
    over a month and a year of 30 min blocks."""
    out = {}
    for ld, mod in sorted(base.get("machines", {}).items()):
        out[ld] = {"accepted": B.accepted(mod), "cv_rmse": mod.get("cv_rmse"), "rho": mod.get("rho"), "n": mod.get("n"),
                   "month": min_saving(mod, blocks_per_year / 12.0), "year": min_saving(mod, blocks_per_year)}
    return out


def option_b(base, load, blocks):
    """The saving of one load over reporting blocks: expected less actual, with its uncertainty at 68 %."""
    mod = base["machines"].get(load)
    full = [b for b in blocks if b.get("full") and load in b["loads"]]
    if mod is None or not full:
        return None
    exp = sum(B.expected_machine(base, load, b) or 0.0 for b in full)
    act = sum(b["loads"][load] for b in full)
    sav = exp - act
    f = sav / exp if exp else None
    m = len(full)
    ne = max(1.0, n_eff(mod["n"], mod.get("rho")))
    u_kwh = 1.26 * t68(mod["n"] - mod.get("p", 3)) * mod["cv_rmse"] * exp * math.sqrt((mod["n"] / ne) * (1.0 + 2.0 / mod["n"]) / m) \
        if mod.get("cv_rmse") else None
    return {"load": load, "blocks": m, "expected_kwh": exp, "actual_kwh": act, "saving_kwh": sav, "saving_share": f,
            "uncertainty_kwh_68": u_kwh, "meets_guideline_14": bool(u_kwh is not None and sav > 0 and u_kwh <= 0.5 * sav),
            "accepted_model": B.accepted(mod)}
