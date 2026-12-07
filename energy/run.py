"""One plant run for the ledger: every tag every second, its clock and its network.

The runs come from `eval/nodes.py`: `simulate` (one fault) or `simulate_multi` (a pair), through the same
day cache as the engine's campaigns (the same key, so a cached day serves both). The ledger reads the
plant's tags as they are, before the engine's documents and instruments, because the meters are not in
the documents. The meter errors are the ledger's own (meters.Reader).

The window: the samples after the plant's warm-up (the part that a campaign scores). The last sample
of the lead gives the base reading of every register.
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for p in (ROOT, os.path.join(ROOT, "plant")):
    if p not in sys.path:
        sys.path.insert(0, p)

from eval import nodes as N                                           # noqa: E402

from . import clock as CK                                             # noqa: E402
from . import meters as M                                             # noqa: E402


def raw_run(seed, hours, fault=None):
    """({tag: column}, info) of a run, from the day cache when its key matches, else simulated (and cached)."""
    multi = bool(fault) and isinstance(fault[0], (tuple, list))
    got = None
    if N.CACHE:
        path, key = N._cache_path(seed, hours, fault, N.plant_version() + (N.multi_version() if multi else ""))
        if os.path.exists(path):
            got = N._load(path, key)
    if got is None:
        got = N.simulate_multi(seed, hours, fault) if multi else N.simulate(seed, hours, fault)
        if N.CACHE:
            N._save(path, key, *got)
    return got


def load(seed, hours, fault=None):
    """A run for the ledger: {"cols", "times", "start", "clock", "topo", "info"}."""
    cols, info = raw_run(seed, hours, fault)
    n = len(next(iter(cols.values())))
    lead = info["lead"]
    t0 = N.WARMUP_S - lead * N.SAMPLE_S              # plant time of the first sample (simulate's rec_from)
    times = [t0 + i * N.SAMPLE_S for i in range(n)]
    plant = N.new_plant(seed)                        # not stepped: the calendar and the network
    return {"cols": cols, "times": times, "start": lead, "clock": CK.Clock(N.day_of_year(seed), plant.t_day0_h),
            "topo": M.topology(plant), "info": info, "seed": seed, "hours": hours, "fault": fault}


def blocks_of(seed, hours, fault, factory, exact):
    """The ledger blocks of one run (a worker of `python -m energy campaign`; it lives here and not in
    __main__ so that a Windows process pool can import it)."""
    from . import ledger as L
    run = load(seed, hours, fault)
    bl = L.build(run["cols"], run["times"], run["clock"], run["topo"], M.Reader(factory, exact=exact),
                 start=run["start"])
    multi = bool(fault) and isinstance(fault[0], (tuple, list))
    onset = (min(f[2] for f in fault) if multi else fault[2]) if fault else None      # a pair: its first fault
    onset_abs = run["clock"].abs_s(N.WARMUP_S + onset) if fault else None
    return {"seed": seed, "fault": fault, "blocks": bl, "topo": run["topo"], "onset_abs": onset_abs,
            "warmup_abs": run["clock"].abs_s(N.WARMUP_S),
            "info": {k: v for k, v in run["info"].items() if k != "faults"}}
