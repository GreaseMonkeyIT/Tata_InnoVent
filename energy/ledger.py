"""The ledger core (ideas.md 21.3 steps 1, 4 and 5, 21.5 step 2): register differences per meter per
30 min block.

The input is one run as the plant gives it: every tag every second ({tag: column}), the plant time of
each sample, and the run's calendar (clock.py). The ledger does not read the plant's power tags. It reads
the meters' registers (meters.py) and takes their differences, as a meter reading system does:

- The energy between two readings goes to the block of the later reading. With a reading every second,
  a block boundary moves by at most one second.
- A register that reads lower than its last reading was reset or replaced: the difference is the new
  reading (the counter reset rule of live/engine.py and of Prometheus rate()).
- A missing reading (None) does not stop the count. The next good reading takes the energy of the gap.
  A step between two rows longer than JUMP_S (missing rows) is a gap too. The energy of a gap is
  divided over the blocks that the gap covers, in proportion to the time in each block, and each of
  these blocks is marked "gap" (audit EN-6). Before this rule the later block got all of the energy,
  and as a full block it could set the maximum demand. The values of a rate (air, cooling water,
  losses, the feeder export) over a jump are divided in the same way.
- A block is "full" when readings cover all of its 30 min. The time of a jump is not covered. Only a
  full block gives a maximum demand (the demand is the block's kVAh over its hours: JSERC Supply Code
  2015, clause 2(tt)).

The ledger also counts, per block: the energy and the seconds of each load by machine state (states.py), the units made
(production counters), the compressed air and the cooling water (rates made into registers), the
transformer losses, the gas and the diesel, the mean outdoor dry bulb, and the condition signals of the
maintenance plan (condition.py: wear counters, oil and insulation aging, indicators, fault states).

A register read at a resolution r cannot give the power of one second: at r = 0.01 kWh one step is
36 kW over a second, so a load under 36 kW moves its register by 0 in most seconds (audit EN-1). A
second whose reading moved is classed by its own power. A second whose reading did not move is "off"
only when the register shows that the load drew under OFF_KW: the reading stayed the same for at least
r x 3600 / OFF_KW seconds (720 s at 0.01 kWh), and less than one step in that time is under OFF_KW. A
shorter still run takes the class of the machine state. A stop thus counts as "off" only after the
meter can prove it, and a stop shorter than that window counts in the machine state. In the live
ledger a block is built from its own readings, so a still run that started in the block before counts
from the block start.

The plant's feeder registers count import only, but feeder-c runs backwards when the hot-1 dyno feeds
back more than the other loads of psu-c take. A bidirectional feeder meter has an export register too.
The ledger makes it from the feeder's signed power tag (`feeder-x.p_kw`, every second) and reads it
through the same meter as the feeder's import register: the same gain error and the same resolution
(audit EN-8). Before this rule the export was exact and the import was not, and the cable loss of
feeder-c mixed the two.

The balance of a block: the incomer's import equals the load meters, less the energy fed back, plus the
transformer losses and the cable losses. With exact registers the rest is under 1e-6 of the import
(plant/tests/test_part_meters.py). With meter errors, the rest is the meters' error. A rest above the
combined meter class is energy that no meter explains (ideas.md section 7, loss detection).
"""
import math

from . import clock as CK
from . import condition as CD
from . import meters as M
from . import states as ST

BLOCK_S = 1800.0
JUMP_S = 1.5                   # a step between rows above 1.5 x the reading interval (1 s) is a gap (EN-6)

# The units each line makes and the cycle counter of each machine (plant/model tags).
LINE_UNITS = {"frames": "rivet-1.frames", "engines": "hot-1.engines"}
MACHINE_UNIT = {
    "press-1": "press-1.bends", "lmp-1": "lmp-1.bends", "press-2": "press-2.strokes",
    "pierce-1": "pierce-1.punch_hits", "plasma-1": "plasma-1.plates", "weld-1": "weld-1.parts",
    "weld-2": "weld-2.parts", "blast-1": "blast-1.parts", "ced-1": "ced-1.loads",
    "washer-1": "washer-1.parts", "conveyor-1": "conveyor-1.moves", "rivet-1": "rivet-1.frames",
    "qa-scanner-1": "qa-scanner-1.parts", "pallet-1": "pallet-1.engines_moved",
    "cold-1": "cold-1.tested", "hot-1": "hot-1.engines", "tight-1": "tight-1.bolts", "tight-2": "tight-2.bolts",
}
QUALITY = {"leak_tested": "leak-1.tested", "leak_rejects": "leak-1.rejects",
           "cold_tested": "cold-1.tested", "cold_rejects": "cold-1.rejects"}
COUNTERS = {**LINE_UNITS, **{f"{m}": t for m, t in MACHINE_UNIT.items()}, **QUALITY}
WEATHER = "site.dry_bulb_c"


def _num(v):
    return v is not None and not isinstance(v, (str, bool)) and math.isfinite(v)


def deltas(col, start, base=False):
    """Per-sample differences of a register from sample `start` on: [(i, d, gap)], or [(i, d, j)] with
    j the sample of the reading before when `base` is true. The reading before `start` is the base.
    Reset rule and gap rule as in the module text."""
    out = []
    last = None
    for j in range(start - 1, -1, -1):          # the last good reading before the window
        if _num(col[j]):
            last = j
            break
    for i in range(start, len(col)):
        v = col[i]
        if not _num(v):
            continue
        if last is None:
            last = i
            continue
        d = v - col[last]
        if d < 0:
            d = v                               # the register was reset
        out.append((i, d, last) if base else (i, d, last != i - 1))
        last = i
    return out


def export_register(col, times):
    """A cumulative export register (kWh) from a signed power column (kW): the power under 0, integrated
    over the time since the last good value. None where the power is missing."""
    out, e, last = [], 0.0, None
    for i, p in enumerate(col):
        if not _num(p):
            out.append(None)
            continue
        if last is not None and p < 0:
            e -= p * (times[i] - times[last]) / 3600.0
        out.append(e)
        last = i
    return out


def still_off(col, times, step):
    """The samples in which a register read at resolution `step` proves its load drew under OFF_KW:
    the samples after the first of a run of equal readings that lasts at least step x 3600 / OFF_KW
    seconds. None when step is 0 (exact readings: each second gives its own power)."""
    if not step:
        return None
    window = step * 3600.0 / ST.OFF_KW
    out = set()
    run = []                                    # the good samples of the present run of equal readings
    for i, v in enumerate(col):
        if not _num(v):
            continue
        if run and v != col[run[0]]:
            if times[run[-1]] - times[run[0]] >= window:
                out.update(run[1:])
            run = []
        run.append(i)
    if run and times[run[-1]] - times[run[0]] >= window:
        out.update(run[1:])
    return out


def _block(b):
    return {"start": b * BLOCK_S, "end": (b + 1) * BLOCK_S, "covered_s": 0.0, "gap": False,
            "incomer": {k: 0.0 for k in M.INCOMER_REGS}, "feeders": {}, "feeder_export": {}, "loads": {},
            "exports": {}, "states": {}, "state_s": {}, "gas_m3": 0.0, "diesel_l": 0.0, "rates": {},
            "cooling_m3": {}, "losses_kwh": {}, "counts": {}, "_wx": [0.0, 0]}


def build(cols, times, clock, topo, reader=None, start=0, end=None, laws=None):
    """The blocks of one run. cols: {tag: list}, times: plant s of each sample, start/end: the samples
    of the window (from `start`, the readings before it only give the base)."""
    reader = reader or M.Reader()
    end = len(times) if end is None else end
    cat = M.catalog(set(cols), topo)
    abs_t = [clock.abs_s(t) for t in times[:end]]
    blocks = {}

    def blk_at(t):
        b = int(t // BLOCK_S)
        if b not in blocks:
            blocks[b] = _block(b)
        return blocks[b]

    def blk(i):
        return blk_at(abs_t[i])

    dt = [times[i] - times[i - 1] if i > 0 else 0.0 for i in range(end)]
    jump = [d > JUMP_S for d in dt]
    first = max(start, 1)

    def shares(i, j):
        """[(block, fraction)] of the time from sample j to sample i. A normal step goes to the block of
        sample i. A gap (j != i - 1) or a jump is divided over its blocks by time, and they are marked
        "gap" (EN-6). A gap that starts before the window counts from the window's base."""
        t0, t1 = max(abs_t[j], abs_t[first - 1]), abs_t[i]
        if (j == i - 1 and not jump[i]) or t1 <= t0:
            return [(blk(i), 1.0)]
        out, t = [], t0
        while t < t1:
            e = min(t1, (math.floor(t / BLOCK_S) + 1) * BLOCK_S)
            bk = blk_at(t)
            bk["gap"] = True
            out.append((bk, (e - t) / (t1 - t0)))
            t = e
        return out

    def add(where, key, i, j, d):
        for bk, f in shares(i, j):
            where(bk)[key] = where(bk).get(key, 0.0) + d * f

    def integrate(where, key, col, per_h=1.0):
        """A rate made into a register: value x the step's hours, from the row before."""
        for i in range(max(start, 1), end):
            if _num(col[i]):
                add(where, key, i, i - 1, col[i] * per_h * dt[i] / 3600.0)

    for i in range(max(start, 1), end):         # covered time: the time of a jump is not covered
        if not jump[i]:
            blk(i)["covered_s"] += dt[i]

    def reg(tag):
        return reader.read(tag, cols[tag][:end])

    def registers(where, key, col):
        for i, d, j in deltas(col, max(start, 1), base=True):
            add(where, key, i, j, d)

    for k, tag in cat["incomer"].items():
        registers(lambda bk: bk["incomer"], k, reg(tag))
    for f in cat["feeders"]:
        registers(lambda bk: bk["feeders"], f, reg(f"{f}.{M.KWH}"))
    for f in cat["feeders"]:                    # the export register of a feeder, read by the feeder's meter (EN-8)
        col = cols.get(f"{f}.p_kw")
        if col is not None:
            ex = reader.read(f"{f}.{M.KWH}", export_register(col[:end], times[:end]))
            registers(lambda bk: bk["feeder_export"], f, ex)
    for ld in cat["exports"]:
        registers(lambda bk: bk["exports"], ld, reg(f"{ld}.energy_export_kwh"))
    step = 0.0 if reader.exact else reader.resolution
    for ld in cat["loads"]:
        stag = ST.STATE_TAG.get(ld)
        scol = cols.get(stag) if stag else None
        rcol = reg(f"{ld}.{M.KWH}")
        still = still_off(rcol, times, step)
        for i, d, j in deltas(rcol, max(start, 1), base=True):
            add(lambda bk: bk["loads"], ld, i, j, d)
            span = times[i] - times[j]
            if still is not None and d == 0:    # a still reading: "off" only when the meter proves it (EN-1)
                kw = 0.0 if i in still else None
            else:
                kw = d * 3600.0 / span if span > 0 else None
            cls = ST.state_class(ld, scol[i] if scol is not None else None, kw)
            for bk, f in shares(i, j):
                st = bk["states"].setdefault(ld, {})
                st[cls] = st.get(cls, 0.0) + d * f
            for k in range(max(j + 1, first), i + 1):   # the covered seconds of the step (a jump is not covered)
                if not jump[k]:
                    ss = blk(k)["state_s"].setdefault(ld, {})
                    ss[cls] = ss.get(cls, 0.0) + dt[k]
    for key, tag in (("gas_m3", cat["gas"]), ("diesel_l", cat["diesel"])):
        if tag:
            for i, d, j in deltas(reg(tag), max(start, 1), base=True):
                for bk, f in shares(i, j):
                    bk[key] += d * f
    for key, (tag, per_h) in cat["rates"].items():          # m3 per minute: x 60 per hour
        integrate(lambda bk: bk["rates"], key, cols[tag], per_h)
    for tag in cat["cooling"]:
        integrate(lambda bk: bk["cooling_m3"], tag.split(".", 1)[1].removesuffix("_m3h"), cols[tag])
    for tag in cat["losses"]:
        tr, kind = tag.split(".", 1)
        kind = "load" if kind == "load_loss_kw" else "no_load"
        integrate(lambda bk, tr=tr: bk["losses_kwh"].setdefault(tr, {"load": 0.0, "no_load": 0.0}), kind, cols[tag])
    for name, tag in COUNTERS.items():
        if tag in cols:
            for i, d, g in deltas(cols[tag][:end], max(start, 1)):
                if d:
                    bk = blk(i)
                    bk["counts"][name] = bk["counts"].get(name, 0) + d
    CD.collect(cols, times, start, end, blk, jump, laws)    # wear counters, aging, indicators (condition.py)
    if WEATHER in cols:
        col = cols[WEATHER]
        for i in range(max(start, 1), end):
            if _num(col[i]):
                w = blk(i)["_wx"]
                w[0] += col[i]
                w[1] += 1
    out = []
    for b in sorted(blocks):
        out.append(_finish(blocks[b], topo))
    return out


def _finish(bk, topo):
    CD.finish(bk)
    w = bk.pop("_wx")
    bk["dry_bulb_c"] = w[0] / w[1] if w[1] else None
    bk["full"] = bk["covered_s"] >= BLOCK_S - 1.5     # a reading every second: the first second is the base
    t = bk["start"]
    bk["date"], bk["hour"], bk["fy"] = CK.date_of(t), CK.hour_of_day(t), CK.fiscal_year(t)
    inc = bk["incomer"]
    hours = bk["covered_s"] / 3600.0
    bk["kva"] = inc["kvah"] / hours if bk["full"] and hours > 0 else None
    bk["pf"] = inc["kwh"] / inc["kvah"] if inc["kvah"] > 0 else None
    bk["balance"] = balance(bk, topo)
    return bk


def balance(bk, topo):
    """The energy balance of a block (module text). Cable loss = feeder meter less its loads."""
    loads = sum(bk["loads"].values())
    export = sum(bk["exports"].values())
    tr_loss = sum(v["load"] + v["no_load"] for v in bk["losses_kwh"].values())
    cable = 0.0
    for f, kwh in bk["feeders"].items():
        bus = topo["feeders"][f]
        mine = sum(bk["loads"].get(ld, 0.0) - bk["exports"].get(ld, 0.0) for ld in topo["buses"].get(bus, []))
        cable += kwh - bk.get("feeder_export", {}).get(f, 0.0) - mine
    inc = bk["incomer"]["kwh"] - bk["incomer"]["kwh_export"]
    explained = loads - export + tr_loss + cable
    return {"incomer_kwh": inc, "loads_kwh": loads, "export_kwh": export, "transformer_loss_kwh": tr_loss,
            "cable_loss_kwh": cable, "rest_kwh": inc - explained,
            "metered_share": (loads - export) / inc if inc > 0 else None}


def total(blocks, key_path):
    """Sum of one number over blocks: key_path like ("incomer", "kwh")."""
    s = 0.0
    for bk in blocks:
        v = bk
        for k in key_path:
            v = v.get(k, 0.0) if isinstance(v, dict) else 0.0
        s += v or 0.0
    return s


def merge(blocks):
    """The sum of several blocks as one record (a shift, a day, a run): the same keys, summed."""
    out = {"incomer": {k: 0.0 for k in M.INCOMER_REGS}, "feeders": {}, "feeder_export": {}, "loads": {},
           "exports": {}, "states": {},
           "gas_m3": 0.0, "diesel_l": 0.0, "rates": {}, "cooling_m3": {}, "losses_kwh": {}, "counts": {},
           "covered_s": 0.0, "blocks": len(blocks), "gap": any(b["gap"] for b in blocks)}
    for bk in blocks:
        for k in ("gas_m3", "diesel_l", "covered_s"):
            out[k] += bk[k]
        for sect in ("incomer", "feeders", "feeder_export", "loads", "exports", "rates", "cooling_m3", "counts"):
            for k, v in bk[sect].items():
                out[sect][k] = out[sect].get(k, 0.0) + v
        for sect in ("states", "state_s"):
            for ld, st in bk.get(sect, {}).items():
                o = out.setdefault(sect, {}).setdefault(ld, {})
                for c, v in st.items():
                    o[c] = o.get(c, 0.0) + v
        for tr, v in bk["losses_kwh"].items():
            o = out["losses_kwh"].setdefault(tr, {"load": 0.0, "no_load": 0.0})
            o["load"] += v["load"]
            o["no_load"] += v["no_load"]
    full = [b["kva"] for b in blocks if b.get("kva") is not None]
    out["md_kva"] = max(full) if full else None
    out["md_block"] = next((b["start"] for b in blocks if b.get("kva") is not None and b["kva"] == out["md_kva"]), None)
    inc = out["incomer"]
    out["pf"] = inc["kwh"] / inc["kvah"] if inc["kvah"] > 0 else None
    wx = [b["dry_bulb_c"] for b in blocks if b.get("dry_bulb_c") is not None]
    out["dry_bulb_c"] = sum(wx) / len(wx) if wx else None
    return out
