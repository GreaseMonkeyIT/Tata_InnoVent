"""The energy ledger from the command line.

    python -m energy run --seed 60000 --hours 6 [--fault F6:0.6:3600] [--licensee TSL] [--tod]
    python -m energy campaign --train 24 --normal 6 --faults F1,F2,F6,F7,F8,F9,F13,F14,F15 --per-fault 3
    python -m energy owner --seed 60000 --baseline <campaign.json> [--fault F1:0.6:3600]
    python -m energy sweep --baseline <campaign.json> --normal 3 --per-fault 2 --workers 3

`run` writes the ledger of one run: ledger.json (every block) and report.md. `owner` writes the owner's
view of one run (owner.py: health, maintenance, operating cost, the plan with break even, the monthly
carbon report, the savings check): owner.json, owner.md and ghg.csv. `sweep` runs the owner's view on
normal runs and on runs of every registry fault and pair, and checks that each part of the view is
there (sweep.md). `campaign` fits the
baselines (baseline.py) on normal runs of the train split, then checks them on normal runs and fault
runs of the validation split. A fault run has the seed, the severity and the onset that eval/nodes.py
gives it (the same runs as the engine's campaigns, so a cached day serves both). The result folder is
eval/results/<time>-energy (not tracked by git) unless --out names another.
"""
import argparse
import concurrent.futures as cf
import json
import math
import os
import time

import numpy as np

from . import baseline as B
from . import ledger as L
from . import meters as M
from . import report as RP
from . import run as R
from . import sweep as SW
from . import tariff as T

N = R.N
CONTRACT_STEP_KVA = 25.0
SITE_CONTRACT_KVA = 450.0      # the rule of contract_demand on the baseline days of 2026-12-03 (LOG-143)


def contract_demand(md_values):
    """The contract demand from the maximum demands of the baseline days: the highest, rounded up to
    25 kVA (project choice). A demand up to 110 % of it then costs no excess charge, and the 75 % floor
    stays under the usual maximum demand."""
    return math.ceil(max(md_values) / CONTRACT_STEP_KVA) * CONTRACT_STEP_KVA


def parse_fault(s):
    if not s:
        return None
    fid, sev, onset = s.split(":")
    return (fid, float(sev), float(onset))


def fault_job(fid, i, hours, split="validation"):
    """The seed, severity and onset of fault run i of `fid`, as eval/nodes.py draws them in a campaign
    of all registry faults in order (the V30 campaigns): fault j of the list gets seeds from 1000 (j + 1)."""
    return N.fault_run(split, list(N.FR.FAULTS).index(fid), i, fid, hours)       # audit EN-12


def pseudo_onset(seed, hours):
    """Seconds after the warm-up: the onset rule of fault_job, drawn from a normal run's own seed."""
    return N.onset_draw(np.random.default_rng(seed), hours)


def _out(a, tag):
    d = a.out or os.path.join(R.ROOT, "eval", "results", time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"-{tag}")
    os.makedirs(d, exist_ok=True)
    return d


def cmd_run(a):
    r = R.blocks_of(a.seed, a.hours, parse_fault(a.fault), a.factory, a.exact)
    tf = T.load_tariff(a.licensee)
    s = RP.summarize(r["blocks"], r["topo"], tf, a.contract_kva, tod=a.tod, policy=a.carbon_policy)
    d = _out(a, "energy")
    with open(os.path.join(d, "ledger.json"), "w", encoding="utf-8") as fh:
        json.dump({"seed": a.seed, "fault": r["fault"], "blocks": r["blocks"], "summary": s}, fh, indent=1, default=str)
    title = f"Energy ledger, seed {a.seed}" + (f", fault {a.fault}" if a.fault else "")
    with open(os.path.join(d, "report.md"), "w", encoding="utf-8") as fh:
        fh.write(RP.markdown(s, title))
    print(f"written to {d}")


def judged_blocks(blocks, onset_abs):
    """The blocks a run is judged on: from the block that holds the onset. A fault shorter than the rest
    of that block was missed when the judging began at the next block (audit EN-16)."""
    return [b for b in blocks if b["end"] > onset_abs]


def _root_loads(fid, topo):
    root = N.FR.FAULTS[fid].node if fid in N.FR.FAULTS else ""
    if root == "cool-1":
        return ["cool-1-pump", "cool-1-tower"]
    return [root] if root else []


def cmd_campaign(a):
    t0 = time.time()
    fids = [f for f in a.faults.split(",") if f] if a.faults else []
    jobs = [("train", N.SEED_BASE["train"] + i, None) for i in range(a.train)]
    jobs += [("normal", N.SEED_BASE["validation"] + i, None) for i in range(a.normal)]
    for fid in fids:
        for i in range(a.per_fault):
            sd, fl = fault_job(fid, i, a.hours)
            jobs.append(("fault", sd, fl))
    got = {}
    with cf.ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(R.blocks_of, sd, a.hours, fl, a.factory, a.exact): (kind, sd) for kind, sd, fl in jobs}
        for k, f in enumerate(cf.as_completed(futs), 1):
            kind, sd = futs[f]
            got[(kind, sd)] = f.result()
            print(f"{k}/{len(futs)} {kind} {sd} ({time.time() - t0:.0f} s)", flush=True)
    train = [got[k] for k in sorted(got) if k[0] == "train"]
    topo = train[0]["topo"]
    machines = sorted({ld for r in train for b in r["blocks"] for ld in b["loads"]})
    base = B.fit([r["blocks"] for r in train], machines)
    mds = [L.merge(r["blocks"])["md_kva"] for r in train]
    cd = a.contract_kva or contract_demand([m for m in mds if m])
    tf = T.load_tariff(a.licensee)
    rows = []
    for (kind, sd), r in sorted(got.items()):
        if kind == "train":
            continue
        bl = r["blocks"]
        onset_abs = r["onset_abs"]
        if onset_abs is None and kind == "normal":
            # A normal run is judged from a pseudo-onset drawn by the rule of a fault's onset, so the
            # normal range comes from windows of the lengths that the fault runs have (a short window
            # spreads more than a whole run).
            onset_abs = r["warmup_abs"] + pseudo_onset(sd, a.hours)
        if onset_abs is not None:
            bl = judged_blocks(bl, onset_abs)
        if not any(b.get("full") for b in bl):
            continue
        s = RP.summarize(bl, topo, tf, cd, tod=a.tod, policy=a.carbon_policy)
        asm = B.assess(base, bl, machines)
        fid = r["fault"][0] if r["fault"] else None
        roots = _root_loads(fid, topo) if fid else []
        top = sorted(((v["excess_kwh"], m) for m, v in asm["machines"].items()), reverse=True)[:3]
        rows.append({"kind": kind, "seed": sd, "fault": r["fault"], "roots": roots, "summary_hours": s["hours"],
                     "site": asm["site"], "compressor_air": asm["compressor_air"], "air": asm["air"],
                     "root_x": {m: asm["machines"][m]["x_normal"] for m in roots if m in asm["machines"]},
                     "root_z": {m: asm["machines"][m]["z"] for m in roots if m in asm["machines"]},
                     "root_excess_kwh": sum(asm["machines"][m]["excess_kwh"] for m in roots if m in asm["machines"]),
                     "top_excess": [(m, e) for e, m in top], "rs_per_kwh": s["bill"]["rs_per_kwh"],
                     "marginal_rs_per_kwh": s["bill"]["marginal_rs_per_kwh"],
                     "machines": {m: {k: v[k] for k in ("x_normal", "excess_kwh", "z")} for m, v in asm["machines"].items()}})
    normal = [r for r in rows if r["kind"] == "normal"]
    band = {}
    for m in machines:
        xs = [r["machines"][m]["x_normal"] for r in normal if m in r["machines"]]
        if xs:
            band[m] = (min(xs), max(xs))
    site_xs = [r["site"]["x_normal"] for r in normal if r["site"]]
    air_xs = [r["air"]["x_normal"] for r in normal if r.get("air")]
    normal_z = {m: max(r["machines"][m]["z"] for r in normal if m in r["machines"] and r["machines"][m]["z"] is not None)
                for m in band if any(m in r["machines"] and r["machines"][m]["z"] is not None for r in normal)}
    normal_z_low = {m: min(r["machines"][m]["z"] for r in normal if m in r["machines"] and r["machines"][m]["z"] is not None)
                    for m in normal_z}
    d = _out(a, "energy")
    res = {"args": vars(a), "contract_kva": cd, "train_md_kva": mds, "baseline": base, "rows": rows,
           "normal_band": band, "site_normal_band": (min(site_xs), max(site_xs)) if site_xs else None,
           "air_normal_band": (min(air_xs), max(air_xs)) if air_xs else None, "normal_z": normal_z,
           "normal_z_low": normal_z_low,
           "wall_s": time.time() - t0}
    with open(os.path.join(d, "campaign.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, default=str)
    with open(os.path.join(d, "report.md"), "w", encoding="utf-8") as fh:
        fh.write(campaign_md(res))
    print(f"written to {d}")


def _rate(r):
    """The Rs per excess kWh of a run: the marginal rate (audit EN-7), or the bill's average rate in a
    campaign.json from before it."""
    return r.get("marginal_rs_per_kwh") or r.get("rs_per_kwh") or 0.0


def _median(xs):
    xs = sorted(x for x in xs if x is not None)
    return None if not xs else xs[len(xs) // 2] if len(xs) % 2 else 0.5 * (xs[len(xs) // 2 - 1] + xs[len(xs) // 2])


def fault_summary(res):
    """Per fault: runs, the root load's median x normal, the runs where the root load is above the
    highest x normal and the highest z of the normal runs (all runs, and severity 0.5 and up), the runs
    where it is below the lowest x normal and the lowest z of the normal runs (a stopped machine, audit
    EN-16), the median site and air x normal and the runs above their normal range, the median excess
    in Rs."""
    band, zb, zl = res["normal_band"], res.get("normal_z", {}), res.get("normal_z_low")
    sb, ab = res.get("site_normal_band"), res.get("air_normal_band")
    out = []
    for fid in sorted({r["fault"][0] for r in res["rows"] if r["fault"]}, key=lambda f: int(f[1:])):
        rs = [r for r in res["rows"] if r["fault"] and r["fault"][0] == fid]

        def above(r):
            got = [m for m, x in r["root_x"].items() if m in band and x > band[m][1]
                   and r["root_z"].get(m) is not None and r["root_z"][m] > zb.get(m, 0.0)]
            return bool(got)

        def below(r):
            if zl is None:                          # a campaign.json from before EN-16
                return False
            got = [m for m, x in r["root_x"].items() if m in band and x < band[m][0]
                   and r["root_z"].get(m) is not None and m in zl and r["root_z"][m] < zl[m]]
            return bool(got)
        # a root with no load model (gas-1, incomer-1) gives "n/a", not "0/30" (audit EN-5)
        roots = [m for m in rs[0]["roots"] if m in band]
        rx = [max(r["root_x"].values()) if r["root_x"] else None for r in rs]
        hi = [r for r in rs if r["fault"][1] >= 0.5]
        out.append({
            "fid": fid, "n": len(rs), "roots": rs[0]["roots"],
            "root_x_median": _median(rx),
            "root_above": sum(above(r) for r in rs) if roots else None,
            "root_above_high": sum(above(r) for r in hi) if roots else None, "n_high": len(hi),
            "root_below": sum(below(r) for r in rs) if roots and zl is not None else None,
            "site_x_median": _median([r["site"]["x_normal"] for r in rs if r["site"]]),
            "site_above": sum(1 for r in rs if r["site"] and sb and r["site"]["x_normal"] > sb[1]),
            "air_x_median": _median([r["air"]["x_normal"] for r in rs if r.get("air")]),
            "air_above": sum(1 for r in rs if r.get("air") and ab and r["air"]["x_normal"] > ab[1]),
            "excess_rs_median": _median([r["root_excess_kwh"] * _rate(r) for r in rs]) if roots else None,
        })
    return out


def summary_md(res):
    f = lambda x, nd=3: "n/a" if x is None else f"{x:.{nd}f}"                  # noqa: E731
    out = ["## By fault", "",
           "Each run is judged from the 30 min block that holds its onset (a normal run from a pseudo-onset drawn "
           "by the same rule). Root above normal: the root load's x normal is above the highest x normal of the "
           "normal runs and its z above their highest z (both conditions). Root below normal: below the lowest "
           "x normal and the lowest z of the normal runs (a stopped machine: a deviation, not a waste). Site and "
           "air above normal: above the highest x normal of the normal runs.", "",
           "| Fault | Runs | Root load | Root x normal (median) | Root above normal | Of severity 0.5 and up | "
           "Root below normal | Site x normal (median) | Site above normal | Air x normal (median) | Air above normal | "
           "Root excess Rs (median) |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in fault_summary(res):
        ra = "n/a" if r["root_above"] is None else f"{r['root_above']}/{r['n']}"
        rh = "n/a" if r["root_above_high"] is None else f"{r['root_above_high']}/{r['n_high']}"
        rb = "n/a" if r.get("root_below") is None else f"{r['root_below']}/{r['n']}"
        out.append(f"| {r['fid']} | {r['n']} | {', '.join(r['roots']) or 'none (a control or no meter)'} | "
                   f"{f(r['root_x_median'])} | {ra} | {rh} | {rb} | {f(r['site_x_median'])} | {r['site_above']}/{r['n']} | "
                   f"{f(r['air_x_median'])} | {r['air_above']}/{r['n']} | {f(r['excess_rs_median'], 0)} |")
    normal = [r for r in res["rows"] if r["kind"] == "normal"]
    sb = res.get("site_normal_band")
    out += ["", f"Normal validation runs: {len(normal)}. Site x normal {f(sb[0])} to {f(sb[1])}." if sb else "", ""]
    return out


def campaign_md(res):
    base, rows = res["baseline"], res["rows"]
    out = ["# Energy baselines and the fault excursion", "",
           f"Baseline: {base['runs']} normal runs of the train split ({base['blocks']} full blocks of 30 min). "
           f"Contract demand {res['contract_kva']:.0f} kVA (the highest maximum demand of these runs, rounded up to 25 kVA).", "",
           "## Models", "",
           "Accepted: CV(RMSE) at most 25 % and NMBE at most 0.5 % in size (baseline.py, EN-2).", "",
           "| SEU | Model | n | R2 | CV(RMSE) | NMBE | Accepted |", "|---|---|---|---|---|---|---|"]

    def row(name, mod, form):
        r2 = "n/a" if mod["r2"] is None else f"{mod['r2']:.3f}"
        cv = "n/a" if mod["cv_rmse"] is None else f"{100 * mod['cv_rmse']:.1f} %"
        nm = "n/a" if mod["nmbe"] is None else f"{100 * mod['nmbe']:.2f} %"
        return f"| {name} | {form} | {mod['n']} | {r2} | {cv} | {nm} | {'yes' if B.accepted(mod) else 'no'} |"

    if base.get("compressor_air"):
        c = base["compressor_air"]["coef"]
        out.append(row("compressor-1, air", base["compressor_air"], f"kWh = {c[0]:.2f} + {c[1]:.4f} x m3 of free air"))
    if base.get("air"):
        c = base["air"]["coef"]
        terms = "".join(f" + {ci:.4f} x {name}" for ci, name in zip(c[1:], base["air"]["x"]))
        out.append(row("compressed air (m3)", base["air"], f"m3 = {c[0]:.1f}{terms}"))
    for m, mod in sorted(base["machines"].items(), key=lambda x: -x[1]["mean"]):
        c = mod["coef"]
        cyc = f" + {c[1]:.4f} x {mod['unit']}" if mod["unit"] else ""
        k = 2 if mod["unit"] else 1
        form = f"kWh = {c[0]:.2f}{cyc} + {c[k]:.3f} x CDH({mod['base_c']:.0f} C) + {c[k + 1]:.2f} x office share"
        out.append(row(m, mod, form))
    out += ["", f"Site: the sum of the load models, less the energy fed back, plus the losses at the baseline's "
            f"loss ratio ({100 * base.get('loss_ratio', 0):.2f} % of the net load energy)."]
    sb = res.get("site_normal_band")
    out += [""] + summary_md(res)
    out += ["", "## Validation, run by run", "",
            "x normal = actual energy / the energy that the model expects for the same output, weather and schedule. "
            "z = the excess over the model's RMSE x the square root of the blocks. A fault run counts from its onset.",
            f"Site x normal on the normal validation runs: {sb[0]:.3f} to {sb[1]:.3f}." if sb else "",
            (f"Air x normal on the normal validation runs: {res['air_normal_band'][0]:.3f} to "
             f"{res['air_normal_band'][1]:.3f}.") if res.get("air_normal_band") else "", "",
            "| Run | Fault (severity, onset s) | Site x normal | Air x normal (excess kWh) | Root load x normal | Root excess kWh | Root excess Rs | Largest excess kWh |",
            "|---|---|---|---|---|---|---|---|"]
    band = res["normal_band"]
    for r in rows:
        f = r["fault"]
        fs = f"{f[0]} ({f[1]:.2f}, {f[2]:.0f})" if f else "none"
        site = f"{r['site']['x_normal']:.3f}" if r["site"] else "n/a"
        air = f"{r['air']['x_normal']:.3f} ({r['air']['excess_kwh']:+.1f})" if r.get("air") else "n/a"
        rx = ", ".join(f"{m} {x:.3f}" + (f" (z {r['root_z'][m]:+.1f})" if r["root_z"].get(m) is not None else "")
                       + (" above the normal range" if m in band and x > band[m][1] else "")
                       for m, x in r["root_x"].items()) or "n/a"
        exc = f"{r['root_excess_kwh']:.1f}" if r["roots"] else "n/a"
        rs = f"{r['root_excess_kwh'] * _rate(r):.0f}" if r["roots"] else "n/a"
        top = ", ".join(f"{m} {e:+.1f}" for m, e in r["top_excess"])
        out.append(f"| {r['kind']} {r['seed']} | {fs} | {site} | {air} | {rx} | {exc} | {rs} | {top} |")
    zb = res.get("normal_z", {})
    out += ["", "The normal range of each load (x normal and z on the normal validation runs):", "",
            "| Load | x normal, lowest | x normal, highest | z, highest |", "|---|---|---|---|"]
    out += [f"| {m} | {lo:.3f} | {hi:.3f} | {zb.get(m, float('nan')):+.1f} |" for m, (lo, hi) in sorted(band.items())]
    out.append("")
    out.append(f"Wall time {res['wall_s']:.0f} s.")
    return "\n".join(out) + "\n"


def cmd_report(a):
    """Write report.md again from a campaign.json (a new report form needs no new campaign)."""
    with open(a.campaign, encoding="utf-8") as fh:
        res = json.load(fh)
    out = os.path.join(os.path.dirname(a.campaign), "report.md")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(campaign_md(res))
    print(f"written to {out}")


def _base(path):
    if not path:
        return None, None
    with open(path, encoding="utf-8") as fh:
        camp = json.load(fh)
    return camp["baseline"], camp.get("contract_kva")


def cmd_owner(a):
    from . import owner as OW
    from . import year as Y
    base, cd = _base(a.baseline)
    r = R.blocks_of(a.seed, a.hours, parse_fault(a.fault), a.factory, a.exact)
    tf = T.load_tariff(a.licensee)
    v = OW.view(r["blocks"], r["topo"], tf, a.contract_kva or cd or SITE_CONTRACT_KVA, tod=a.tod, base=base,
                factory=a.factory, policy=a.carbon_policy)
    d = _out(a, "owner")
    with open(os.path.join(d, "owner.json"), "w", encoding="utf-8") as fh:
        json.dump({"seed": a.seed, "fault": r["fault"], **v}, fh, indent=1, default=str)
    title = f"Owner's view, seed {a.seed}" + (f", fault {a.fault}" if a.fault else "")
    with open(os.path.join(d, "owner.md"), "w", encoding="utf-8") as fh:
        fh.write(OW.markdown(v, title))
    if v.get("year"):
        with open(os.path.join(d, "ghg.csv"), "w", encoding="utf-8", newline="") as fh:
            fh.write(Y.ghg_csv(v["year"]))
    print(f"written to {d}")


def cmd_sweep(a):
    base, cd = _base(a.baseline)
    cd = a.contract_kva or cd or SITE_CONTRACT_KVA
    jobs = [(N.SEED_BASE["validation"] + i, None) for i in range(a.normal)]
    fids = [f for f in (a.faults.split(",") if a.faults else list(N.FR.FAULTS)) if f]
    for fid in fids:
        for i in range(a.per_fault):
            jobs.append(fault_job(fid, i, a.hours))
    pairs = [tuple(x.strip() for x in pr.split("+")) for pr in a.pairs.split(",") if pr.strip()]
    for j, pair in enumerate(pairs):              # the draw of eval/nodes.py main, so a cached pair day serves both
        for i in range(a.per_fault):
            sd = N.SEED_BASE["validation"] + 17000 + 100 * j + i
            r = np.random.default_rng(sd)
            jobs.append((sd, tuple((fid, float(r.uniform(0.05, 1.0)), N.onset_draw(r, a.hours)) for fid in pair)))
    t0 = time.time()
    got = []
    with cf.ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(SW.sweep_job, sd, a.hours, fl, a.factory, a.exact, a.licensee, a.tod, base, cd, a.carbon_policy)
                for sd, fl in jobs]
        for k, f in enumerate(cf.as_completed(futs), 1):
            got.append(f.result())
            print(f"{k}/{len(futs)} ({time.time() - t0:.0f} s)", flush=True)
    got.sort(key=lambda r: (r["fault"] is not None, str(r["fault"]), r["seed"]))
    d = _out(a, "sweep")
    with open(os.path.join(d, "sweep.json"), "w", encoding="utf-8") as fh:
        json.dump(got, fh, indent=1, default=str)
    lines = ["# Owner's view on normal and fault runs", "",
             f"{len(got)} runs of {a.hours:g} h. Each run gets the whole owner's view (health, maintenance, operating "
             "cost, plan). Problems: a part of the view that is missing or not finite (`check_view`).", "",
             "| Run | Fault | Problems | Root machine: status, condition, health | Alarms | Plan steps |",
             "|---|---|---|---|---|---|"]
    for r in got:
        if r.get("error"):
            lines.append(f"| {r['seed']} | {r['fault']} | CRASH {r['error']} | | | |")
            continue
        f = r["fault"]
        fs = "none" if not f else (", ".join(f"{x[0]} {x[1]:.2f}" for x in f) if isinstance(f[0], (list, tuple))
                                   else f"{f[0]} {f[1]:.2f} at {f[2]:.0f} s")
        rs = "; ".join(f"{x}: {v['status']}, {v['condition']}, {v['health_pct']:.0f} %" if v.get("health_pct") is not None
                       else f"{x}: {v['status']}, {v['condition']}" for x, v in r["root_status"].items()) or "n/a"
        lines.append(f"| {r['seed']} | {fs} | {'; '.join(r['problems']) or 'none'} | {rs} | {', '.join(r['alarms']) or 'none'} | "
                     f"{', '.join(r['plan'])} |")
    crashes = sum(1 for r in got if r.get("error"))
    lines += ["", f"Crashes: {crashes}. Runs with a problem: {sum(1 for r in got if r.get('problems'))}. "
              f"Wall time {time.time() - t0:.0f} s.", ""]
    with open(os.path.join(d, "sweep.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print(f"written to {d}")
    return 1 if crashes else 0


def parser():
    ap = argparse.ArgumentParser(prog="python -m energy")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("report").add_argument("campaign", help="campaign.json of `python -m energy campaign`")
    for name in ("run", "campaign", "owner", "sweep"):
        p = sub.add_parser(name)
        p.add_argument("--hours", type=float, default=6.0)
        p.add_argument("--licensee", default=None, choices=T.licensees(),
                       help=f"default: the demo plant's licensee ({T.default_licensee()})")
        p.add_argument("--tod", action=argparse.BooleanOptionalAction, default=None,
                       help="the time-of-day tariff (default: the state file's choice, on for Jharkhand)")
        p.add_argument("--factory", type=int, default=N.FACTORY_SEED, help="the meters' calibration")
        p.add_argument("--exact", action="store_true", help="read the plant's registers with no meter error")
        p.add_argument("--carbon-policy", default="reported", choices=["reported", "confirmed"],
                       help="reported: the CEA factor of each financial year (default); confirmed: only factors read in the CEA file")
        p.add_argument("--out")
    r = sub.choices["run"]
    r.add_argument("--seed", type=int, required=True)
    r.add_argument("--fault", help="FID:severity:onset_s after the warm-up")
    r.add_argument("--contract-kva", type=float, default=SITE_CONTRACT_KVA)
    o = sub.choices["owner"]
    o.add_argument("--seed", type=int, required=True)
    o.add_argument("--fault", help="FID:severity:onset_s after the warm-up")
    o.add_argument("--baseline", help="campaign.json of `python -m energy campaign`")
    o.add_argument("--contract-kva", type=float, default=None)
    w = sub.choices["sweep"]
    w.add_argument("--baseline", help="campaign.json of `python -m energy campaign`")
    w.add_argument("--normal", type=int, default=3)
    w.add_argument("--faults", default="", help="default: every registry fault")
    w.add_argument("--per-fault", type=int, default=2)
    w.add_argument("--pairs", default="", help="fault pairs in the order of the campaign, for example F6+F13,F7+F8")
    w.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    w.add_argument("--contract-kva", type=float, default=None)
    c = sub.choices["campaign"]
    c.add_argument("--train", type=int, default=24)
    c.add_argument("--normal", type=int, default=6)
    c.add_argument("--faults", default="F1,F2,F6,F7,F8,F9,F13,F14,F15")
    c.add_argument("--per-fault", type=int, default=3)
    c.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    c.add_argument("--contract-kva", type=float, default=None)
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    if a.cmd == "report":
        return cmd_report(a)
    t = T.load_tariff(a.licensee)
    a.licensee = t["licensee"]
    if a.tod is None:
        a.tod = t["tod_default"]
    if a.hours + N.WARMUP_S / 3600.0 > 24.0:
        raise SystemExit("a run longer than one day leaves its block of days (eval/nodes.py day_of_year)")
    return {"run": cmd_run, "campaign": cmd_campaign, "owner": cmd_owner, "sweep": cmd_sweep}[a.cmd](a)


if __name__ == "__main__":
    main()
