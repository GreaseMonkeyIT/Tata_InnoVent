"""The condition signals of each 30 min block: the wear counters, the aging of oil and insulation, and the
measured indicators that a maintenance plan reads (health.py).

The ledger (ledger.py) calls `collect` for the samples of its window. Each block gets `cond`:

| Key | What | Rule |
|---|---|---|
| `last` | the last good reading of a counter in the block | punch hits and plasma starts since the change, the compressor's running and loaded hours |
| `use` | the counter's increase in the block | a reading lower than the one before is a change (the counter starts from 0), so the increase is the new reading (the reset rule of ledger.deltas) |
| `resets` | the number of changes in the block | a punch change, a consumable change |
| `mean` | the mean of an indicator in the block | cooling water flow, tower approach, oil and air-end temperatures |
| `min`, `max` | the lowest and highest reading | the blast filter's drop right after a pulse cleaning (a fall of more than 50 Pa between two readings; a block with no cleaning has none), the press-2 brake stop time |
| `aging_h` | hours of life used, at the rate of the aging law | transformer insulation (IEC 60076-7), hydraulic oil (the Arrhenius rate rule) |
| `fault_s` | seconds in a fault state, per machine | a machine that reports tripped, jam, locked or reboot, and the hot-1 dyno trip |
| `punch` | the punch force against its hits since the change, as sums for a least-squares line | one segment per punch; a change starts a new segment |

Aging laws (the constants are in data/maintenance.json with their sources):

- Transformer insulation (IEC 60076-7:2018, clause 6): the relative aging rate V = 2^((theta_h - 98) / 6)
  for paper that is not thermally upgraded, with the hot spot theta_h = top oil + H g_r K^y. The plant
  gives the top oil (`tr-x.oil_c`) and the load (`tr-x.load_pct`). H g_r and y are the transformer's
  values in plant/model/catalog.py (IS 1180 level 2, IEC 60076-7 values for ONAN distribution units).
  The steady-state gradient leaves out the winding time constant (4 min), which is short against a block.
- Hydraulic oil: the oxidation rate of a mineral oil doubles for each 10 C (the Arrhenius rate rule,
  Machinery Lubrication). The reference is 60 C (the hydraulic-oil life nomograms of Danfoss and
  Vickers). Below the reference the rate stays 1 (project choice: water and dirt, not heat, then end the
  oil's life, so cool oil gets no credit). The oil ages only while its pump runs (the press draws power).

Every rule reads only the plant's own tags. A tag that the plant does not give leaves its key out, and a
missing reading (None) is skipped.
"""
import functools
import json
import math
import os

DATA = os.path.join(os.path.dirname(__file__), "data", "maintenance.json")

FAULT_STATES = {"tripped", "jam", "locked", "reboot", "lockout", "gas_fault"}
STATE_TAGS = ("press-1.phase", "lmp-1.phase", "press-2.state", "pierce-1.state", "plasma-1.state", "weld-1.state",
              "weld-2.state", "conveyor-1.state", "compressor-1.state", "ced-1.stage", "washer-1.phase",
              "cold-1.state", "hot-1.state", "pallet-1.state", "qa-scanner-1.state")
COUNTERS = ("pierce-1.punch_hits", "plasma-1.electrode_starts", "compressor-1.running_h", "compressor-1.loaded_h")
MEANS = ("cool-1.flow_m3h", "compressor-1.element_c", "press-1.oil_c", "lmp-1.oil_c", "chiller-1.lwt_c",
         "washer-1.tank_c")
FLOORS = {"blast-1.filter_dp_pa": ("blast-1.filter_floor_pa", 50.0)}   # the drop right after a pulse cleaning
MINS = ()
MAXS = ("press-2.brake_stop_ms",)
APPROACH = ("cool-1-tower.basin_c", "site.wet_bulb_c")          # the tower's approach to the wet bulb
TRANSFORMERS = ("tr-1", "tr-2")
OILS = {"press-1": "press-1.oil_c", "lmp-1": "lmp-1.oil_c"}
OIL_RUN_KW = 0.5               # a press that draws more runs its pump (project choice, above any meter's noise)


@functools.lru_cache(maxsize=4)
def _book(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_book(path=DATA):
    """The maintenance book (data/maintenance.json): the aging laws, the parts and the measures (read once;
    do not change the returned dict)."""
    return _book(os.path.abspath(path))


def tags():
    """Every plant tag that the condition signals read (the live plant service sends them in GET /meters)."""
    out = set(COUNTERS) | set(MEANS) | set(FLOORS) | set(MINS) | set(MAXS) | set(APPROACH) | set(STATE_TAGS)
    out |= {f"{t}.{k}" for t in TRANSFORMERS for k in ("oil_c", "load_pct")}
    out |= set(OILS.values()) | {f"{a}.power_kw" for a in OILS}
    out |= {"hot-1.dyno_trip", "hot-1.state", "pierce-1.punch_hits", "pierce-1.last_force_kn"}
    return out


def _num(v):
    return v is not None and not isinstance(v, (str, bool)) and math.isfinite(v)


def transformer_rate(oil_c, load_pct, h_gr, y):
    """IEC 60076-7 relative aging rate of non-upgraded paper at a top-oil temperature and a load."""
    k = max(0.0, load_pct) / 100.0
    theta_h = oil_c + h_gr * k ** y
    return 2.0 ** ((theta_h - 98.0) / 6.0)


def oil_rate(oil_c, ref_c, per_c):
    """The Arrhenius rate rule for a hydraulic oil: 2^((T - ref) / per), at least 1 (module text)."""
    return max(1.0, 2.0 ** ((oil_c - ref_c) / per_c))


def collect(cols, times, start, end, blk, jump, laws=None):
    """Fill `cond` of each block from the samples start..end-1. blk(i): the block of sample i. jump[i]:
    the step to sample i is a gap (its time is not covered). laws: the "aging" part of maintenance.json."""
    first = max(start, 1)
    laws = laws if laws is not None else load_book()["aging"]

    def cond(i):
        b = blk(i)
        if "cond" not in b:
            b["cond"] = {"last": {}, "use": {}, "resets": {}, "mean": {}, "min": {}, "max": {}, "aging_h": {},
                         "fault_s": {}, "punch": [], "_sum": {}}
        return b["cond"]

    def dt(i):
        return 0.0 if jump[i] else times[i] - times[i - 1]

    for tag in COUNTERS:
        col = cols.get(tag)
        if col is None:
            continue
        last = None
        for j in range(first - 1, -1, -1):
            if _num(col[j]):
                last = col[j]
                break
        for i in range(first, end):
            v = col[i]
            if not _num(v):
                continue
            c = cond(i)
            if last is not None:
                d = v - last
                if d < 0:                      # a change: the counter starts again
                    c["resets"][tag] = c["resets"].get(tag, 0) + 1
                    d = v
                c["use"][tag] = c["use"].get(tag, 0.0) + d
            c["last"][tag] = v
            last = v
    for tag in MEANS:
        col = cols.get(tag)
        if col is None:
            continue
        for i in range(first, end):
            if _num(col[i]):
                s = cond(i)["_sum"].setdefault(tag, [0.0, 0])
                s[0] += col[i]
                s[1] += 1
    b_col, w_col = cols.get(APPROACH[0]), cols.get(APPROACH[1])
    if b_col is not None and w_col is not None:
        for i in range(first, end):
            if _num(b_col[i]) and _num(w_col[i]):
                s = cond(i)["_sum"].setdefault("cool-1-tower.approach_c", [0.0, 0])
                s[0] += b_col[i] - w_col[i]
                s[1] += 1
    for tags, key, pick in ((MINS, "min", min), (MAXS, "max", max)):
        for tag in tags:
            col = cols.get(tag)
            if col is None:
                continue
            for i in range(first, end):
                if _num(col[i]):
                    d = cond(i)[key]
                    d[tag] = pick(d[tag], col[i]) if tag in d else col[i]
    for tag, (key, step) in FLOORS.items():     # a fall of more than `step` between two readings is a cleaning
        col = cols.get(tag)
        if col is None:
            continue
        for i in range(first, end):
            if _num(col[i]) and _num(col[i - 1]) and col[i] < col[i - 1] - step:
                d = cond(i)["min"]
                d[key] = min(d[key], col[i]) if key in d else col[i]
    tr = laws.get("transformer", {})
    for name in TRANSFORMERS:
        oil, load = cols.get(f"{name}.oil_c"), cols.get(f"{name}.load_pct")
        if oil is None or load is None:
            continue
        for i in range(first, end):
            if _num(oil[i]) and _num(load[i]):
                a = cond(i)["aging_h"]
                a[name] = a.get(name, 0.0) + transformer_rate(oil[i], load[i], tr["h_gr_k"], tr["y"]) * dt(i) / 3600.0
    ol = laws.get("hydraulic_oil", {})
    for asset, tag in OILS.items():
        oil, kw = cols.get(tag), cols.get(f"{asset}.power_kw")
        if oil is None or kw is None:
            continue
        for i in range(first, end):
            if _num(oil[i]) and _num(kw[i]) and kw[i] > OIL_RUN_KW:
                a = cond(i)["aging_h"]
                key = f"{asset}.oil"
                a[key] = a.get(key, 0.0) + oil_rate(oil[i], ol["ref_c"], ol["doubling_c"]) * dt(i) / 3600.0
    for tag in STATE_TAGS:
        col = cols.get(tag)
        if col is None:
            continue
        asset = tag.split(".")[0]
        for i in range(first, end):
            if col[i] in FAULT_STATES:
                f = cond(i)["fault_s"]
                f[asset] = f.get(asset, 0.0) + dt(i)
    trip, hstate = cols.get("hot-1.dyno_trip"), cols.get("hot-1.state")
    if trip is not None:
        for i in range(first, end):
            if _num(trip[i]) and trip[i] >= 0.5 and (hstate is None or hstate[i] != "tripped"):
                f = cond(i)["fault_s"]
                f["hot-1"] = f.get("hot-1", 0.0) + dt(i)
    hits, force = cols.get("pierce-1.punch_hits"), cols.get("pierce-1.last_force_kn")
    if hits is not None and force is not None:
        prev = None
        for j in range(first - 1, -1, -1):
            if _num(hits[j]):
                prev = hits[j]
                break
        for i in range(first, end):
            h, f = hits[i], force[i]
            if not (_num(h) and _num(f)):
                continue
            if prev is not None and h != prev:          # a hit: its force is the new reading
                c = cond(i)
                new = h < prev
                if new or not c["punch"]:
                    c["punch"].append({"new": bool(new), "n": 0, "sh": 0.0, "sf": 0.0, "shh": 0.0, "shf": 0.0,
                                       "sff": 0.0, "h0": h, "h1": h})
                s = c["punch"][-1]
                s["n"] += 1
                s["sh"] += h
                s["sf"] += f
                s["shh"] += h * h
                s["shf"] += h * f
                s["sff"] += f * f
                s["h1"] = h
            prev = h


def finish(bk):
    """Turn the running sums of a block into means (called by ledger._finish)."""
    c = bk.get("cond")
    if c is None:
        bk["cond"] = {"last": {}, "use": {}, "resets": {}, "mean": {}, "min": {}, "max": {}, "aging_h": {},
                      "fault_s": {}, "punch": []}
        return
    for tag, (s, n) in c.pop("_sum", {}).items():
        if n:
            c["mean"][tag] = s / n


def merge_punch(blocks):
    """The segments of the present punch over a run of blocks: the sums since the last change."""
    seg = None
    for bk in blocks:
        for s in bk.get("cond", {}).get("punch", []):
            if seg is None or s["new"]:
                seg = dict(s)
            else:
                for k in ("n", "sh", "sf", "shh", "shf", "sff"):
                    seg[k] += s.get(k, 0.0)
                seg["h1"] = s["h1"]
    return seg
