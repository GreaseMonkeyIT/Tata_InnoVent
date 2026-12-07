#!/usr/bin/env python3
"""Blind faults: the plant fails in ways that the fault registry does not hold (2026-11-16).

Why: the engine's rules, the documents and the instruments grew while the 16 faults of the registry
(plant/model/faults.py) were known. A score on those faults does not show what the engine does with a
fault that nobody planned for. This module draws faults from the physical parameters of the plant
models instead. Most of them are parameters that the models already carry for a fault and that no
test ever changed (a motor's bearing drag, a fouled exchanger, a slipping belt, a clogged filter).

Rules:
  - A blind fault changes one physical parameter of a model at its onset. It never sets a reading.
  - The magnitude follows the rule of the registry's faults: healthy + severity x (end - healthy),
    severity uniform in 0.05 to 1. The ends are in CATALOG, each with its reason. Most are project
    choices for the operator's review: no protection study was done per parameter.
  - A trial draws the parameter, the severity and the onset from its seed. Nobody picks them.
  - The true root is the machine that owns the parameter. A parameter of equipment that has no node
    in the documents (the building, a tightening station) has no root the engine can name: the trial
    is of the class "outside", and the report shows what the engine said.
  - A placebo changes nothing. It is scored as a fault of a machine drawn at random. Its found rate
    is the chance baseline of the bench.
  - The report gives totals per class. The per-trial records go to a file that the report does not
    print (--reveal prints them). Do not read them while the engine's rules still change: a rule made
    after a look at a blind miss makes that fault a known fault.

The models that score the trials come from a campaign of eval/nodes.py (models.pkl). Nothing is
trained here, so a blind trial cannot change the engine.

    python -m eval.blind selfcheck                      # every parameter takes its end value, the plant stays sane
    python -m eval.blind score eval/results/<campaign> --trials 200 --workers 14
"""
import argparse
import concurrent.futures as cf
import hashlib
import inspect
import json
import os
import sys
import time
from dataclasses import dataclass, replace
from typing import Callable

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "plant"))
sys.path.insert(0, ROOT)

from eval import nodes as N                               # noqa: E402
from eval.metrics import wilson                           # noqa: E402

SEED_OFFSET = 20_000        # blind trials of a split: SEED_BASE[split] + SEED_OFFSET + i (no campaign seed is there;
                            # the tuning split has no room, main() refuses it, audit EV-2)
SEV_LO = 0.05               # as the registry's faults (eval/nodes.py main)


@dataclass(frozen=True)
class Blind:
    key: str                 # an opaque name; the report does not print it
    root: object             # the machine that owns the parameter, None: equipment outside the documents
    family: str              # "new": no fault of the registry is of this kind; "seen": the kind of a registry
                             # fault on another machine; "placebo": no change
    ends: Callable           # ends(plant) -> (healthy, end)
    set: Callable            # set(plant, magnitude)
    why: str                 # the reason for the end


def _attr(get, name):
    """A parameter that is an attribute `name` of the object get(plant)."""
    return lambda p, m: setattr(get(p), name, m)


def _scale_z(branch_name):
    def setter(p, m):
        br = next(b for b in p.net.branches if b.name == branch_name)
        z0 = br.__dict__.setdefault("_blind_z0", br.z)
        br.z = z0 * m
    return setter


def _rating(get, field, attr="r"):
    """A field of a frozen rating, scaled by the magnitude (the object gets a new rating)."""
    def setter(p, m):
        o = get(p)
        r0 = o.__dict__.setdefault("_blind_r0", getattr(o, attr))
        setattr(o, attr, replace(r0, **{field: getattr(r0, field) * m}))
    return setter


def _blast_feed(p, m):
    p.blast.feed[0] = m


def _apfc_steps(p, m):
    p.apfc[0].failed_steps = int(round(m))


def _vent_failed(p, m):
    p.vent_fab.failed = int(round(m))


def _nothing(p, m):
    pass


_MOTORS = {"compressor-1": lambda p: p.comp.motor, "press-1": lambda p: p.press.motor,
           "lmp-1": lambda p: p.lmp.motor, "pierce-1": lambda p: p.pierce.motor,
           "press-2": lambda p: p.press2.motor}


def _catalog():
    out = []
    for mach, get in _MOTORS.items():
        out += [
            Blind(f"{mach}/motor-bearing", mach, "new", lambda p, g=get: (0.0, 0.2 * g(p).rating.t_n),
                  _attr(get, "friction_nm"), "project choice: bearing drag up to a fifth of the rated torque"),
            Blind(f"{mach}/motor-cooling", mach, "new", lambda p: (1.0, 0.3), _attr(get, "cooling"),
                  "project choice: a blocked fan cowl leaves 30 % of the cooling"),
            Blind(f"{mach}/rotor-bars", mach, "new", lambda p: (1.0, 1.5), _attr(get, "rotor_r_factor"),
                  "project choice: cage resistance up by half (broken bars)"),
        ]
    out += [
        Blind("compressor-1/inlet-filter", "compressor-1", "new", lambda p: (0.0, 0.1), _attr(lambda p: p.comp, "filter_dp_bar"),
              "project choice: an inlet filter drop of 0.1 bar"),
        Blind("compressor-1/oil-cooler", "compressor-1", "new", lambda p: (0.0, 1.0), _attr(lambda p: p.comp, "cooler_fouling"),
              "the model's scale: the fouling doubles the thermal resistance"),
        Blind("press-1/oil-cooler", "press-1", "new", lambda p: (0.0, 1.0), _attr(lambda p: p.press.cooler, "fouling"),
              "the model's scale: the fouling doubles the thermal resistance"),
        Blind("lmp-1/oil-cooler", "lmp-1", "new", lambda p: (0.0, 1.0), _attr(lambda p: p.lmp.cooler, "fouling"),
              "the model's scale: the fouling doubles the thermal resistance"),
        Blind("lmp-1/ram-friction", "lmp-1", "seen", lambda p: (0.0, 0.2 * p.lmp.r.force_kn * 1e3),
              _attr(lambda p: p.lmp, "friction_extra_n"), "project choice: a fifth of the rated force (the kind of F1)"),
        Blind("lmp-1/pump-leak", "lmp-1", "seen", lambda p: (1.0, 20.0), _attr(lambda p: p.lmp, "leak_factor"),
              "project choice: 20 x the healthy leakage (the kind of F2)"),
        Blind("press-2/belt", "press-2", "new", lambda p: (0.0, 0.1), _attr(lambda p: p.press2, "belt_slip"),
              "project choice: 10 % belt slip"),
        Blind("press-2/brake", "press-2", "new", lambda p: (0.0, 0.5), _attr(lambda p: p.press2, "brake_wear"),
              "project choice: the stop time up by half (the brake monitor locks the press on its limit)"),
        Blind("conveyor-1/roller", "conveyor-1", "new", lambda p: (0.0, 5.0 * p.conv.r.mu_r), _attr(lambda p: p.conv, "mu_extra"),
              "project choice: 5 x the rolling resistance (a seized roller bearing)"),
        Blind("plasma-1/electrode", "plasma-1", "new", lambda p: (p.plasma.wear_v_per_pierce, 5.0 * p.plasma.wear_v_per_pierce),
              _attr(lambda p: p.plasma, "wear_v_per_pierce"), "project choice: the electrode wears 5 x faster"),
        Blind("weld-2/tip", "weld-2", "seen", lambda p: (0.0, 1.0), _attr(lambda p: p.welders[1], "tip_wear"),
              "the model's scale (the kind of F5, on the other cell)"),
        Blind("blast-1/filter", "blast-1", "new", lambda p: (0.0, 1.0), _attr(lambda p: p.blast, "clog"),
              "the model's scale: the share of the filter that cleaning cannot clear"),
        Blind("blast-1/turbine-feed", "blast-1", "new", lambda p: (1.0, 0.0), _blast_feed,
              "the model's scale: one turbine loses its abrasive feed"),
        Blind("cool-1/strainer", "cool-1", "new", lambda p: (1.0, 4.0), lambda p, m: setattr(
            p.loop, "k_ser", p.loop.__dict__.setdefault("_blind_k0", p.loop.k_ser) * m),
              "project choice: 4 x the series resistance of the loop (a clogged strainer)"),
        Blind("cool-1/plate-exchanger", "cool-1", "new", lambda p: (0.0, 1.0), _attr(lambda p: p.tower.phe, "fouling"),
              "the model's scale: the fouling doubles the thermal resistance"),
        Blind("gas-1/regulator", "gas-1", "new", lambda p: (1.0, 5.0), _rating(lambda p: p.gas, "droop_kpa_per_m3h"),
              "project choice: 5 x the regulator droop (a worn regulator)"),
        Blind("tr-1/radiators", "tr-1", "new", lambda p: (1.0, 1.3), _rating(lambda p: p.tr1, "d_theta_or", "rating"),
              "project choice: the top-oil rise up by 30 % (blocked radiators)"),
        Blind("tr-2/radiators", "tr-2", "new", lambda p: (1.0, 1.3), _rating(lambda p: p.tr2, "d_theta_or", "rating"),
              "project choice: the top-oil rise up by 30 % (blocked radiators)"),
        Blind("washer-1/heater", "washer-1", "new", lambda p: (1.0, 0.5), _rating(lambda p: p.washer, "heater_kw"),
              "project choice: half the heater elements fail"),
        Blind("hot-1/dyno-drive", "hot-1", "new", lambda p: (p.hot.regen_eta, 0.6), _attr(lambda p: p.hot, "regen_eta"),
              "project choice: the drive feeds back 60 % of the brake power"),
        Blind("cold-1/drive", "cold-1", "new", lambda p: (p.cold.eta, 0.6), _attr(lambda p: p.cold, "eta"),
              "project choice: the drive efficiency falls to 60 %"),
        Blind("ced-1/rectifier", "ced-1", "new", lambda p: (1.0, 0.8), _rating(lambda p: p.ced, "rect_eta"),
              "project choice: the rectifier loses a fifth of its efficiency"),
        Blind("ced-1/oven-seal", "ced-1", "new", lambda p: (1.0, 2.0), _rating(lambda p: p.ced, "oven_ua_w_k"),
              "project choice: the cure oven loses twice the heat (a door seal)"),
        Blind("pallet-1/jam", "pallet-1", "new", lambda p: (0.0, 1.0), lambda p, m: setattr(p.pallet, "jam", m >= 0.5),
              "binary: a pallet stuck at a stop (on from severity 0.5)"),
    ]
    for f in "abcd":
        out.append(Blind(f"incomer-1/feeder-{f}", "incomer-1", "new", lambda p: (1.0, 3.0), _scale_z(f"feeder-{f}"),
                         "project choice: 3 x the feeder impedance (a bad joint); the feeder voltages are incomer-1's measures"))
    out += [
        Blind("outside/tight-1-socket", None, "new", lambda p: (0.0, 1.0), _attr(lambda p: p.tight[0], "socket_wear"),
              "the model's scale"),
        Blind("outside/leak-1-seal", None, "new", lambda p: (0.0, 24.0), _attr(lambda p: p.leak, "leak_sccm"),
              "twice the reject limit of the leak test (12 scc/min)"),
        Blind("outside/ced-chiller", None, "new", lambda p: (0.0, 10.0), _attr(lambda p: p.ced_chiller, "fouling_k"),
              "project choice: a dirty condenser acts as 10 K more ambient"),
        Blind("outside/roof-fans", None, "new", lambda p: (0.0, 2.0), _vent_failed, "project choice: up to 2 roof fans fail"),
        Blind("outside/crane-hoist", None, "new", lambda p: (0.0, 0.3), _attr(lambda p: p.cranes[0], "hoist_drag"),
              "project choice: hoist drag of 30 % of the rated input"),
        Blind("outside/apfc-steps", None, "new", lambda p: (0.0, 3.0), _apfc_steps, "project choice: up to 3 capacitor steps fail"),
        Blind("outside/office-aircon", None, "new", lambda p: (0.0, 0.5), _attr(lambda p: p.aircon, "eer_loss"),
              "project choice: half the efficiency lost"),
        Blind("placebo", "?", "placebo", lambda p: (0.0, 0.0), _nothing, "no change: the chance baseline"),
    ]
    return out


CATALOG = _catalog()
BY_KEY = {b.key: b for b in CATALOG}
PLACEBO_SHARE = 0.15        # of the trials (project choice: enough for a chance baseline with a useful interval)


def trial(seed, hours, machines):
    """The blind trial of a seed: (key, severity, onset_s, root). Every choice comes from the seed."""
    r = np.random.default_rng(seed)
    onset = N.onset_draw(r, hours)
    sev = float(r.uniform(SEV_LO, 1.0))
    real = [b for b in CATALOG if b.family != "placebo"]
    if r.uniform() < PLACEBO_SHARE:
        return "placebo", sev, onset, sorted(machines)[int(r.integers(len(machines)))]
    b = real[int(r.integers(len(real)))]
    return b.key, sev, onset, b.root


def version():
    """What decides a blind run's plant tags beyond the plant itself: this module's catalog and loop."""
    h = hashlib.sha256(N.plant_version().encode())
    for fn in (_catalog, simulate, _attr, _scale_z, _rating):
        h.update(inspect.getsource(fn).encode())
    return h.hexdigest()[:16]


def simulate(seed, hours, key, severity, onset_s):
    """The plant run of a blind trial, in the form of eval/nodes.py `simulate`: the parameter takes its
    magnitude at the first step at or after the onset and keeps it. The ends come from a separate plant
    of the seed, so the plant that runs is the normal run of its seed until the onset."""
    b = BY_KEY[key]
    healthy, end = b.ends(N.new_plant(seed))
    mag = healthy + severity * (end - healthy)
    p = N.new_plant(seed)
    raw, m, lead, on = {}, 0, 0, False
    every = int(round(N.SAMPLE_S / N.DT))
    n = int((hours * 3600.0 + N.WARMUP_S) / N.DT)
    rec_from = N.WARMUP_S - min(N.LEAD_S, N.WARMUP_S)
    t_on = N.WARMUP_S + onset_s
    for k in range(n):
        if not on and p.t >= t_on:
            b.set(p, mag)
            on = True
        p.step(N.DT)
        if p.t >= rec_from and k % every == 0:
            tags = p.tags()
            for t in tags.keys() - raw.keys():
                raw[t] = [None] * m
            for t, col in raw.items():
                col.append(tags.get(t))
            m += 1
            lead += p.t < N.WARMUP_S
    return raw, {"seed": seed, "severity": severity, "magnitude": mag, "onset_s": onset_s, "lead": lead}


def view(seed, hours, key, severity, onset_s):
    """The engine view of a blind run on disk (the form of eval/nodes.py `view`): the documents and the
    instruments of the plant applied to the tags, as `record` applies them. Returns the path."""
    from model.instruments import Instruments
    from model.wiring import instrument_ranges, wiring
    ident = repr((seed, float(hours), key, severity, onset_s, version(), N.view_version()))
    path = os.path.join(N._view_dir(), f"blind-{seed}-{hashlib.sha256(ident.encode()).hexdigest()[:20]}.npz")
    if os.path.exists(path) and N._view_meta(path)["key"] == ident:
        return path
    raw, info = simulate(seed, hours, key, severity, onset_s)
    p = N.new_plant(seed)
    w = wiring(p)
    need = sorted({t for d in w.values() for role in ("feeds", "commands", "measures") for t in d[role]})
    commands = {t for d in w.values() for t in d["commands"]}
    inst = Instruments(N.FACTORY_SEED, noise=N.INSTRUMENTS, ranges=instrument_ranges(p))
    n = len(next(iter(raw.values())))
    rows = {}
    for t in need:
        col = raw.get(t, [None] * n)
        rows[t] = N._array(col if (t in commands or not N.INSTRUMENTS) else inst.read_column(t, col, seed))
    N.save_view(path, ident, w, rows, info)
    return path


# ----------------------------------------------------------------------------- the score --

_CTX = {}


def _init(models_path):
    import pickle
    from eval import cf as CF
    with open(models_path, "rb") as fh:
        m = pickle.load(fh)
    nodes = {n: N.Node.from_state(s) for n, s in m["nodes"].items()}
    CF._CTX.update(nodes=nodes, w=m["wiring"], tnodes=nodes, twin=None)
    _CTX.update(w=m["wiring"], hours=m["hours"])


def _calib(path):
    from eval import cf as CF
    return CF.calib_job(path, None, suspects=())


def _trial_job(seed):
    """One blind trial through the trained engine: the alarms, the graph rule and the windows of the
    counterfactual (eval/cf.py `fault_job`), with the trial's own record."""
    from eval import cf as CF
    w, hours = _CTX["w"], _CTX["hours"]
    machines = {d["asset"] for d in w.values()}
    key, sev, onset, root = trial(seed, hours, machines)
    path = view(seed, hours, key, sev, onset)
    info = dict(N._view_meta(path)["info"], fid="blind", root=root or "", control=root is None)
    rec = CF.fault_job("fault", path, info)
    b = BY_KEY[key]
    rec.update(blind=key, family=b.family, klass="placebo" if b.family == "placebo" else ("outside" if root is None else "inside"))
    return rec


def score(results, trials, split="validation", workers=4, calib_step=4):
    """Blind trials through the trained nodes of a campaign. Returns (summary, per-trial records)."""
    import pickle
    from eval import cf as CF
    mpath = os.path.join(results, "models.pkl")
    with open(mpath, "rb") as fh:
        m = pickle.load(fh)
    w = m["wiring"]
    asset = {n: d["asset"] for n, d in w.items()}
    seeds = [N.SEED_BASE[split] + SEED_OFFSET + i for i in range(trials)]
    t0 = time.time()
    with cf.ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(mpath,)) as ex:
        cal = [ex.submit(_calib, p) for _, p in m["calib"][::calib_step]]
        futs = {ex.submit(_trial_job, sd): sd for sd in seeds}
        cal_w = [x for f in cal for x in f.result()]
        recs = []
        for f in cf.as_completed(futs):
            recs.append(f.result())
            print(f"trial {len(recs)} of {len(seeds)} done ({time.time() - t0:.0f} s)", flush=True)
    sig2 = CF.free_variance(cal_w, w)
    for rec in recs:
        wins = rec.pop("windows")
        named = None
        if wins:
            x = wins[0]
            sc = CF.target_scores(x, sig2, CF.targets_at(rec, x["t"], CF.POST_S / N.SAMPLE_S), asset)
            named = max(sc, key=sc.get) if sc and max(sc.values()) > 0 else None
        g = rec.get("named_g120") or []
        rec["named_cf"] = named if named is not None else (g[0] if len(g) == 1 else None)
        rec["any_alarm"] = bool(rec["alarmed"])
    recs.sort(key=lambda r: r["seed"])
    return summary(recs), recs


def _rate(k, n):
    lo, hi = wilson(k, n) if n else (0.0, 0.0)
    return {"k": k, "n": n, "ci95": [lo, hi]}


def summary(recs):
    """Totals per class. inside: found = the root machine alarms after the onset; root named = the
    counterfactual (the engine's rule), and the graph rule as the cross-check. placebo: the same counts
    against a machine drawn at random, the chance baseline. outside: the trials with an alarm."""
    out = {}
    for name, pick in (("inside", lambda r: r["klass"] == "inside"),
                       ("inside, new kind", lambda r: r["klass"] == "inside" and r["family"] == "new"),
                       ("inside, the kind of a registry fault", lambda r: r["klass"] == "inside" and r["family"] == "seen"),
                       ("placebo", lambda r: r["klass"] == "placebo")):
        rs = [r for r in recs if pick(r)]
        out[name] = {"found": _rate(sum(bool(r.get("detected")) for r in rs), len(rs)),
                     "root_named": _rate(sum(r.get("named_cf") == r["root"] for r in rs), len(rs)),
                     "root_named_graph": _rate(sum(bool(r.get("top1_g120")) for r in rs), len(rs)),
                     "any_alarm": _rate(sum(r["any_alarm"] for r in rs), len(rs))}
    rs = [r for r in recs if r["klass"] == "outside"]
    out["outside"] = {"any_alarm": _rate(sum(r["any_alarm"] for r in rs), len(rs))}
    return out


def report_md(summ, meta):
    def cell(x):
        return f"{x['k']} / {x['n']} ({100 * x['ci95'][0]:.0f} to {100 * x['ci95'][1]:.0f} %)" if x["n"] else "-"
    L = [f"# Blind faults ({meta['date']})", "",
         f"Models: {meta['results']}. Trials: {meta['trials']} on the {meta['split']} days, seeds from {meta['seed0']}. "
         f"The catalog has {meta['catalog']} parameters; {100 * PLACEBO_SHARE:.0f} % of the trials are placebos.", "",
         "| Class | Trials found (95 % CI) | Root named, counterfactual | Root named, graph rule | Trials with an alarm |",
         "|---|---|---|---|---|"]
    for name, row in summ.items():
        if name == "outside":
            L.append(f"| outside the documents | - | - | - | {cell(row['any_alarm'])} |")
        else:
            L.append(f"| {name} | {cell(row['found'])} | {cell(row['root_named'])} | {cell(row['root_named_graph'])} | "
                     f"{cell(row['any_alarm'])} |")
    L += ["", "Placebo: no change in the plant, scored against a machine drawn at random. Its numbers are what "
          "chance gives. The per-trial records are in the JSON file next to this report."]
    return "\n".join(L) + "\n"


def selfcheck(seconds=120.0):
    """Every parameter of the catalog at its end value on a new plant: the setter works, the value
    differs from the healthy one (but for the placebo), and the plant's own checks pass."""
    bad = []
    for b in CATALOG:
        p = N.new_plant(N.SEED_BASE["tuning"])
        healthy, end = b.ends(p)
        try:
            for _ in range(int(60.0 / N.DT)):
                p.step(N.DT)
            b.set(p, end)
            for _ in range(int(seconds / N.DT)):
                p.step(N.DT)
            msgs = p.check()
            tags = p.tags()
            nonfinite = [t for t, v in tags.items() if isinstance(v, float) and not np.isfinite(v)]
            if b.family != "placebo" and healthy == end:
                msgs.append("the end equals the healthy value")
            if msgs or nonfinite:
                bad.append((b.key, msgs[:3], nonfinite[:3]))
        except Exception as e:                                # a setter that does not fit the plant
            bad.append((b.key, [f"{type(e).__name__}: {e}"], []))
        print(f"{b.key:32s} healthy {healthy:10.4g}  end {end:10.4g}  {'ok' if not bad or bad[-1][0] != b.key else 'FAIL'}",
              flush=True)
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selfcheck", help="every parameter at its end value on a new plant")
    a2 = sub.add_parser("score", help="blind trials through the trained nodes of a campaign")
    a2.add_argument("results", help="an eval/nodes.py results folder with models.pkl")
    a2.add_argument("--trials", type=int, default=200)
    a2.add_argument("--split", default="validation", choices=("tuning", "validation"))
    a2.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    a2.add_argument("--reveal", action="store_true", help="print the per-trial records (they make the faults known)")
    a = ap.parse_args(argv)
    if a.cmd == "selfcheck":
        bad = selfcheck()
        for key, msgs, nonfinite in bad:
            print(f"FAIL {key}: {msgs} {nonfinite}")
        print(f"{len(CATALOG)} parameters, {len(bad)} failed")
        return 1 if bad else 0
    import datetime
    # audit EV-2: the blind seeds must stay in their split. Tuning has no room: 40000 + 20000 is the
    # first validation seed, so a tuning blind run would score the validation split's normal days.
    seed0 = N.SEED_BASE[a.split] + SEED_OFFSET
    if any(N.split_of(sd) != a.split for sd in (seed0, seed0 + a.trials - 1)):
        ap.error(f"the blind seeds {seed0} to {seed0 + a.trials - 1} leave the {a.split} split (audit EV-2)")
    summ, recs = score(a.results, a.trials, a.split, a.workers)
    meta = {"results": os.path.basename(os.path.normpath(a.results)), "trials": a.trials, "split": a.split,
            "seed0": N.SEED_BASE[a.split] + SEED_OFFSET, "catalog": len(CATALOG) - 1,
            "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    md = report_md(summ, meta)
    with open(os.path.join(a.results, "blind.json"), "w") as fh:
        json.dump({"meta": meta, "summary": summ, "trials": recs}, fh, indent=1,
                  default=lambda o: o.tolist() if hasattr(o, "tolist") else float(o))
    with open(os.path.join(a.results, "blind.md"), "w", encoding="utf-8") as fh:
        fh.write(md)
    print("\n" + md)
    if a.reveal:
        for r in recs:
            print(json.dumps({k: r.get(k) for k in ("seed", "blind", "severity", "root", "detected", "named_cf",
                                                    "named_g120", "alarmed")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
