"""The workers of `python -m energy sweep` (they live here and not in __main__, so that a process pool
that spawns or forks a server can import them): the owner's view of one run and its check."""
import math

from . import run as R
from . import tariff as T

N = R.N


def check_view(v):
    """The problems of one owner's view: a part of the view that is missing or not a finite number."""
    bad = []
    if v.get("waiting"):
        return ["no blocks"]
    hl, pl = v["health"], v["plan"]
    for a, m in hl["machines"].items():
        if m["status"] not in ("ok", "plan", "due", "watch", "alarm"):
            bad.append(f"{a}: status {m['status']}")
        for k in ("operating_rs_per_h", "energy_rs_per_h"):
            x = m.get(k)
            if x is not None and not math.isfinite(x):
                bad.append(f"{a}: {k} {x}")
    for p in hl["parts"]:
        if not p["data"]:
            bad.append(f"{p['asset']} {p['part']}: no data")
        elif p["health_pct"] is None and p["basis"] != "calendar":
            bad.append(f"{p['asset']} {p['part']}: no health")
    for m in pl["measures"]:
        for k in ("saving_rs_year", "payback_months", "npv_rs"):
            x = m.get(k)
            if x is not None and not math.isfinite(x):
                bad.append(f"{m['id']}: {k} {x}")
    if v.get("year") is not None and not v["year"]["months"]:
        bad.append("no months in the carbon report")
    return bad


def sweep_job(sd, hours, fl, factory, exact, licensee, tod, base, cd, policy):
    """One run of `sweep` (a worker): the owner's view and its check, summarized."""
    from . import owner as OW
    try:
        r = R.blocks_of(sd, hours, fl, factory, exact)
        tf = T.load_tariff(licensee)
        v = OW.view(r["blocks"], r["topo"], tf, cd, tod=tod, base=base, factory=factory, policy=policy, with_year=False)
    except Exception as e:                         # a crash is the finding
        import traceback
        return {"seed": sd, "fault": fl, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()}
    hl = v["health"]
    roots = []
    if fl:
        fids = [x[0] for x in fl] if isinstance(fl[0], (tuple, list)) else [fl[0]]
        roots = [N.FR.FAULTS[f].node for f in fids if N.FR.FAULTS[f].node]
    alarms = sorted(a for a, m in hl["machines"].items() if m["condition"] == "alarm")
    watch = sorted(a for a, m in hl["machines"].items() if m["condition"] == "watch")
    return {"seed": sd, "fault": fl, "roots": roots, "problems": check_view(v), "alarms": alarms, "watch": watch,
            "machines": len(hl["machines"]), "parts_with_data": sum(1 for p in hl["parts"] if p["data"]),
            "parts": len(hl["parts"]), "plan": [m["id"] for m in v["plan"]["measures"]],
            "root_status": {x: {k: hl["machines"].get(x, {}).get(k) for k in ("status", "condition", "health_pct")}
                            | {"reasons": hl["machines"].get(x, {}).get("reasons", [])[:2]}
                            for x in (roots + (["cool-1-pump", "cool-1-tower"] if "cool-1" in roots else []))},
            "hours": hl["hours"], "year_rs": hl["year"]}
