"""Machine and part health, the time to the next maintenance, and the cost of running each machine.

The input is the ledger's blocks of a period (with their condition signals, condition.py), the
maintenance book (data/maintenance.json), the state of each part at the start of the period (the
register) and, when there is one, the energy baseline (baseline.py). Nothing here reads a fault label.

Part health (one rule per basis, each with its limit from the book):

| Basis | Used | Health |
|---|---|---|
| counter | the CNC counter since the last change (plasma arc starts) | 1 - used / life |
| counter_hours | hours since the last service: the register at the start plus the counter's increase (compressor running hours) | 1 - used / interval |
| aging_hours | oil hours at the reference temperature: the register plus the aging of the period (condition.py, the Arrhenius rate rule) | 1 - used / interval |
| punch | the punch hits since the change, and the wear that the force trend shows | 1 - the larger of hits / life and the measured wear |
| condition | the last block's indicator (the brake stop time, the filter drop right after a pulse cleaning) | (limit - value) / (limit - normal) |
| insulation | the transformer's age at the window's aging rate plus the aging of the period (IEC 60076-7) | 1 - used / normal life; a life in years, not a maintenance date (the yearly oil test is the transformer's maintenance) |

The punch: the force of a hit rises with the punch wear, to (1 + gain) times the force of a new punch at
the end of its life (the plant's PUNCH_450). A least-squares line of the force against the hits since
the change gives the force of a new punch (its intercept) and the wear per hit (its slope). The hits
left are the fewer of the counter's and the line's. A punch that wears faster than its rating shows
here first. With fewer than MIN_HITS hits in the segment, only the counter counts. The slope against the
rated slope (force of a new punch x gain / life) is also a condition signal: z = (slope - rated) / its
standard error, watch at 2 and alarm at 3. A punch late in its life reads a low health whether it wears
as rated or not, so the wear rate, not the health, tells a faster wear apart. On the plant (2026-12-05)
normal runs read 1.60 N per hit, the rating, and F4 runs 15 to 77 N per hit.

Time to the next maintenance: the units left divided by the rate of use in the period (the units per
covered hour), in plant hours. A condition part uses the slope of its block values, and only a slope
whose t value is at least 2 gives a date (else "no trend"). Calendar days divide the plant hours by
the site's operating hours per day (book economics.hours_per_year / 365).

Machine condition (normal, watch, alarm), from three signals:

- energy: the load's x normal over the full blocks of the period against its accepted model. The z value
  is corrected for the lag-1 autocorrelation rho of the model's residuals (the effective number of
  blocks n (1 - rho) / (1 + rho)), because consecutive blocks are not independent. Watch at |z| >= 2,
  alarm at |z| >= 3 (the warning and action limits of a Shewhart chart, ISO 7870-2). Above normal is a
  waste. Below normal is a deviation (a stopped or weak machine), not a waste.
- indicators: the last full block of each measured indicator against its normal blocks (book
  "indicators"), on the side that harms.
- fault states: any second in a fault state in the period (tripped, jam, locked, reboot, the dyno trip)
  is an alarm.

Machine health is the lowest health of its parts, and the part is named. A machine with no wear part in
the book has no health number, only its condition.

Cost of running a machine (Rs per hour of the period): its share of the electricity bill (tariff.py:
energy charge by kWh, the demand charge by the kWh of the maximum-demand block) plus its maintenance
accrual (the cost of each service times the rate of use over the interval). A part with no price adds
its labour only and is marked. A price built partly on an assumption is marked "assumed" (the book's
price_assumed says what). A condition part has no interval, so it adds nothing until it is due.
"""
import math
import random

from . import baseline as B
from . import clock as CK
from . import condition as CD
from . import ledger as L
from . import tariff as T

MIN_HITS = 200                 # hits in a punch segment before its force line counts (project choice)
PLAN_PCT = 30.0                # plan the part when its health is below this (the deck's part card: "the month it reaches 30 %")
Z_WATCH, Z_ALARM = 2.0, 3.0


def demo_register(book, factory=0):
    """The state of each part at the start of the record, for the demo plant: drawn once per factory,
    uniform over the part's interval (book "register")."""
    rng = random.Random(f"register:{factory}")
    reg = {}
    lo, hi = book["register"]["transformer_age_years"]
    for p in book["parts"]:
        key = f"{p['asset']}:{p['part']}"
        if p["basis"] in ("counter_hours", "aging_hours"):
            reg[key] = {"since_service": rng.uniform(0.0, p["interval"])}
        elif p["basis"] == "insulation":
            reg[key] = {"age_years": rng.uniform(lo, hi)}
        if p.get("calendar_h"):
            reg.setdefault(key, {})["since_check_h"] = rng.uniform(0.0, p["calendar_h"])
    return reg


def _hours(blocks):
    return sum(b["covered_s"] for b in blocks) / 3600.0


def _sum(blocks, sect, key):
    return sum(b.get("cond", {}).get(sect, {}).get(key, 0.0) for b in blocks)


def _last(blocks, sect, key):
    for b in reversed(blocks):
        v = b.get("cond", {}).get(sect, {}).get(key)
        if v is not None:
            return v
    return None


def _series(blocks, ind):
    """[(block mid time h, value)] of an indicator "kind:tag" over the full blocks."""
    kind, tag = ind.split(":", 1)
    out = []
    for b in blocks:
        if not b.get("full"):
            continue
        v = b.get("cond", {}).get(kind, {}).get(tag)
        if v is not None:
            out.append(((b["start"] + b["end"]) / 7200.0, v))
    return out


def trend(points):
    """Least-squares slope (per hour) of [(t, v)] and its t value. (None, None) with fewer than 3 points."""
    if len(points) < 3:
        return None, None
    n = len(points)
    mt = sum(t for t, _ in points) / n
    mv = sum(v for _, v in points) / n
    sxx = sum((t - mt) ** 2 for t, _ in points)
    if sxx <= 0:
        return None, None
    b = sum((t - mt) * (v - mv) for t, v in points) / sxx
    res = [v - (mv + b * (t - mt)) for t, v in points]
    s2 = sum(r * r for r in res) / (n - 2) if n > 2 else 0.0
    se = math.sqrt(s2 / sxx) if s2 > 0 else 0.0
    return b, (abs(b) / se if se > 0 else math.inf if b else 0.0)


def punch_line(seg, with_se=False):
    """(force of a new punch kN, kN per hit) from a punch segment's sums, or None. with_se: also the
    standard error of the slope (least squares: s^2 n / (n Shh - Sh^2))."""
    if not seg or seg["n"] < MIN_HITS or seg["h1"] - seg["h0"] < MIN_HITS:
        return None
    n, sh, sf, shh, shf = seg["n"], seg["sh"], seg["sf"], seg["shh"], seg["shf"]
    d = n * shh - sh * sh
    if d <= 0:
        return None
    b = (n * shf - sh * sf) / d
    a = (sf - b * sh) / n
    if a <= 0:
        return None
    if not with_se:
        return a, b
    sse = max(0.0, seg.get("sff", 0.0) - a * sf - b * shf)
    se = math.sqrt(sse / (n - 2) * n / d) if n > 2 and "sff" in seg else None
    return a, b, se


def _status(health, remaining):
    if remaining is not None and remaining <= 0:
        return "due"
    if health is not None and 100.0 * health < PLAN_PCT:
        return "plan"
    return "ok"


def parts(blocks, book, register, hours_per_day):
    """The health and the next maintenance of every part in the book (module text)."""
    h = _hours(blocks)
    lab = book["labour"]["rs_per_h"]
    out = []
    for p in book["parts"]:
        key = f"{p['asset']}:{p['part']}"
        reg = register.get(key, {})
        row = {"asset": p["asset"], "part": p["part"], "kind": p["kind"], "basis": p["basis"], "unit": p["unit"],
               "interval": p.get("interval"), "used": None, "remaining": None, "health_pct": None,
               "rate_per_h": None, "hours_to_due": None, "days_to_due": None, "evidence": "", "data": True}
        basis = p["basis"]
        if basis in ("counter", "punch"):
            last = _last(blocks, "last", p["counter"])
            if last is None:
                row["data"] = False
            else:
                use = _sum(blocks, "use", p["counter"])
                row["used"], row["rate_per_h"] = last, (use / h if h else None)
                row["remaining"] = p["interval"] - last
                row["health_pct"] = 100.0 * max(0.0, 1.0 - last / p["interval"])
                resets = _sum(blocks, "resets", p["counter"])
                row["evidence"] = f"counter {last:.0f} of {p['interval']:.0f} {p['unit']}" + (
                    f", {resets:.0f} change(s) in the period" if resets else "")
                if basis == "punch":
                    line = punch_line(CD.merge_punch(blocks), with_se=True)
                    if line:
                        a, b, se = line
                        rated = a * p["wear_force_gain"] / p["interval"]       # kN per hit of a punch that wears as rated
                        row["wear_rate_x"] = b / rated if rated > 0 else None
                        if se and se > 1e-6 * rated:
                            row["wear_z"] = (b - rated) / se
                        else:                           # a line with no scatter: 5 % above the rating counts (project choice)
                            row["wear_z"] = math.inf if b > 1.05 * rated else 0.0
                        wear = max(0.0, b * last / (a * p["wear_force_gain"]))
                        row["measured_wear"] = wear
                        row["force_new_kn"] = a
                        row["slope_kn"] = b
                        row["evidence"] += (f"; force trend: new punch {a:.1f} kN, +{1000 * b:.2f} N per hit, "
                                            f"wear {100 * wear:.0f} % of the limit")
                        if b > 0:
                            left = (a * (1.0 + p["wear_force_gain"]) - (a + b * last)) / b
                            if left < row["remaining"] - 0.01 * p["interval"]:     # sooner by more than 1 % of the life
                                row["evidence"] += " (the force trend ends the punch first)"
                            row["remaining"] = min(row["remaining"], left)
                        row["health_pct"] = 100.0 * max(0.0, 1.0 - max(last / p["interval"], wear))
        elif basis == "counter_hours":
            use = _sum(blocks, "use", p["counter"])
            if _last(blocks, "last", p["counter"]) is None:
                row["data"] = False
            else:
                used = reg.get("since_service", 0.0) + use
                row["used"], row["rate_per_h"] = used, (use / h if h else None)
                row["remaining"] = p["interval"] - used
                row["health_pct"] = 100.0 * max(0.0, 1.0 - used / p["interval"])
                row["evidence"] = (f"{used:.0f} of {p['interval']:.0f} {p['unit']} since the service "
                                   f"({use:.1f} h in the period)")
        elif basis == "aging_hours":
            if not any(p["aging"] in b.get("cond", {}).get("aging_h", {}) for b in blocks) \
                    and not _last(blocks, "mean", f"{p['asset']}.oil_c"):
                row["data"] = False
            else:
                use = _sum(blocks, "aging_h", p["aging"])
                used = reg.get("since_service", 0.0) + use
                row["used"], row["rate_per_h"] = used, (use / h if h else None)
                row["remaining"] = p["interval"] - used
                row["health_pct"] = 100.0 * max(0.0, 1.0 - used / p["interval"])
                oil = _last(blocks, "mean", f"{p['asset']}.oil_c")
                row["evidence"] = (f"{used:.0f} of {p['interval']:.0f} {p['unit']} since the change; the period aged "
                                   f"it {use:.1f} h in {h:.1f} h" + (f" (oil {oil:.1f} C in the last block)" if oil else ""))
        elif basis == "condition":
            pts = _series(blocks, p["indicator"])
            if not pts:
                row["data"] = False
            else:
                x = pts[-1][1]
                span = p["limit"] - p["normal"]
                frac = (p["limit"] - x) / span
                row["used"] = x
                row["remaining"] = p["limit"] - x
                row["health_pct"] = 100.0 * min(1.0, max(0.0, frac))
                b, tv = trend(pts)
                row["rate_per_h"] = b
                row["trend_t"] = tv
                row["evidence"] = f"{x:.0f} {p['unit']} (normal {p['normal']:.0f}, limit {p['limit']:.0f})"
                if b is not None and b * span > 0 and tv is not None and tv >= 2.0:
                    row["evidence"] += f", rising {abs(b):.2f} per hour"
                else:
                    row["evidence"] += ", no trend" if b is not None else ", too few blocks for a trend"
                    row["rate_per_h"] = None
        elif basis == "insulation":
            use = _sum(blocks, "aging_h", p["aging"])
            if not any(p["aging"] in b.get("cond", {}).get("aging_h", {}) for b in blocks):
                row["data"] = False
            else:
                tr = book["aging"]["transformer"]
                life = tr["life_years_at_ref"] * 8760.0
                v = use / h if h else 0.0
                used = reg.get("age_years", 0.0) * 8760.0 * v + use
                row["used"], row["rate_per_h"] = used, v
                row["remaining"] = life - used
                row["health_pct"] = 100.0 * max(0.0, 1.0 - used / life)
                row["evidence"] = (f"aging rate {v:.4f} x the 98 C reference; {reg.get('age_years', 0.0):.1f} years in "
                                   f"service at this rate; {used:.0f} of {life:.0f} h of life used (a life, not a "
                                   f"maintenance date)")
        if basis == "insulation":
            row["life_years_left"] = (row["remaining"] / row["rate_per_h"] / 8760.0
                                      if row["data"] and row["rate_per_h"] else None)
        elif row["data"] and row["remaining"] is not None:
            if row["remaining"] <= 0:
                row["hours_to_due"] = 0.0
            elif row["rate_per_h"] and row["rate_per_h"] > 0:
                row["hours_to_due"] = row["remaining"] / row["rate_per_h"]
            if row["hours_to_due"] is not None:
                row["days_to_due"] = row["hours_to_due"] / hours_per_day
        ev_cost = (p.get("parts_rs") or 0.0) + p.get("labour_h", 0.0) * lab
        row["event_cost_rs"] = ev_cost
        row["downtime_h"] = p.get("downtime_h", 0.0)
        row["cost_missing"] = p.get("parts_missing") or (None if p.get("parts_rs") is not None else "no price")
        row["cost_assumed"] = p.get("price_assumed")
        if p.get("interval") and row["rate_per_h"] and basis != "insulation":
            row["maint_rs_per_h"] = ev_cost * row["rate_per_h"] / p["interval"]
        else:
            row["maint_rs_per_h"] = 0.0
        row["status"] = _status(row["health_pct"] / 100.0 if row["health_pct"] is not None else None, row["remaining"])
        row["source"] = p["source"]
        out.append(row)
        if p.get("calendar_h"):                 # a check by the calendar (the yearly oil test of a transformer)
            since = reg.get("since_check_h", 0.0) + h * 8760.0 / (hours_per_day * 365.0)
            left = p["calendar_h"] - since
            out.append({"asset": p["asset"], "part": p["part"].split(" (")[0] + ": yearly check",
                        "kind": "check", "basis": "calendar", "unit": "calendar h", "interval": p["calendar_h"],
                        "used": since, "remaining": left, "health_pct": None, "rate_per_h": None,
                        "hours_to_due": max(0.0, left / 24.0) * hours_per_day, "days_to_due": max(0.0, left / 24.0),
                        "data": True,
                        "evidence": f"{since / 24.0:.0f} of {p['calendar_h'] / 24.0:.0f} days since the last check",
                        "event_cost_rs": ev_cost, "downtime_h": p.get("downtime_h", 0.0),
                        "cost_missing": row["cost_missing"], "cost_assumed": row["cost_assumed"],
                        "maint_rs_per_h": ev_cost / p["calendar_h"] * 8760.0 / (hours_per_day * 365.0),
                        "status": "due" if left <= 0 else "ok", "source": p["source"]})
    return out


def _zadj(z, rho):
    if z is None:
        return None
    rho = max(0.0, min(0.95, rho or 0.0))
    return z * math.sqrt((1.0 - rho) / (1.0 + rho))


def conditions(blocks, base, book, machines):
    """{asset: {"condition", "reasons": [...], "energy": {...}}} (module text)."""
    out = {m: {"condition": "normal", "reasons": []} for m in machines}

    def raise_(m, level, why):
        d = out.setdefault(m, {"condition": "normal", "reasons": []})
        rank = {"normal": 0, "watch": 1, "alarm": 2}
        if rank[level] > rank[d["condition"]]:
            d["condition"] = level
        d["reasons"].append(f"{level}: {why}")

    for m, s in _fault_seconds(blocks).items():
        raise_(m, "alarm", f"reported a fault state for {s:.0f} s in the period")
    if base:
        asm = B.assess(base, blocks, sorted(base["machines"]))
        for m, v in asm["machines"].items():
            mod = base["machines"][m]
            z = _zadj(v["z"], mod.get("rho"))
            out.setdefault(m, {"condition": "normal", "reasons": []})["energy"] = {
                "x_normal": v["x_normal"], "excess_kwh": v["excess_kwh"], "z": v["z"], "z_adjusted": z,
                "accepted": v["accepted"]}
            if not v["accepted"] or z is None:
                continue
            word = "above" if z > 0 else "below"
            what = "a waste" if z > 0 else "a deviation, not a waste"
            if abs(z) >= Z_ALARM:
                raise_(m, "alarm", f"energy {v['x_normal']:.3f} x normal, {word} its model (z {z:+.1f}): {what}")
            elif abs(z) >= Z_WATCH:
                raise_(m, "watch", f"energy {v['x_normal']:.3f} x normal (z {z:+.1f})")
        air = asm.get("air")
        if air and air.get("accepted") and air.get("z") is not None:
            z = air["z"]
            if z >= Z_ALARM:
                raise_("compressor-1", "alarm", f"the plant takes {air['x_normal']:.3f} x the air its users explain "
                       f"(+{air['excess_m3']:.0f} m3, z {z:+.1f}): leaks or a new user")
            elif z >= Z_WATCH:
                raise_("compressor-1", "watch", f"air {air['x_normal']:.3f} x what the users explain (z {z:+.1f})")
        stats = base.get("conditions", {})
        full = [b for b in blocks if b.get("full")]
        for tag, ind in book["indicators"].items():
            if tag.startswith("_"):
                continue
            st = stats.get(f"mean:{tag}")
            x = _last(full, "mean", tag)
            if not st or x is None or st["sd"] <= 0:
                continue
            z = (x - st["mean"]) / st["sd"] * ind["sign"]
            if z >= Z_ALARM:
                raise_(ind["asset"], "alarm", f"{ind['what']}: {x:.2f} against a normal {st['mean']:.2f} (z {z:+.1f})")
            elif z >= Z_WATCH:
                raise_(ind["asset"], "watch", f"{ind['what']}: {x:.2f} against a normal {st['mean']:.2f} (z {z:+.1f})")
    return out


def _fault_seconds(blocks):
    out = {}
    for b in blocks:
        for m, s in b.get("cond", {}).get("fault_s", {}).items():
            out[m] = out.get(m, 0.0) + s
    return out


def assess(blocks, book, register, tariff, contract_kva, tod=False, base=None, hours_per_year=None):
    """Health, maintenance and the cost of running each machine over a period of blocks."""
    hours_per_year = hours_per_year or book["economics"]["hours_per_year"]
    hpd = hours_per_year / 365.0
    h = _hours(blocks)
    pr = parts(blocks, book, register, hpd)
    m = L.merge(blocks)
    loads = sorted(set(m["loads"]) | {p["asset"] for p in pr if p["asset"] in m["loads"]})
    cond = conditions(blocks, base, book, loads + [p["asset"] for p in pr])
    for p in pr:                                # a punch that wears faster than its rating (module text)
        z, x = p.get("wear_z"), p.get("wear_rate_x")
        if z is None or x is None or z < Z_WATCH:
            continue
        c = cond.setdefault(p["asset"], {"condition": "normal", "reasons": []})
        level = "alarm" if z >= Z_ALARM else "watch"
        if {"normal": 0, "watch": 1, "alarm": 2}[level] > {"normal": 0, "watch": 1, "alarm": 2}[c["condition"]]:
            c["condition"] = level
        c["reasons"].insert(0, f"{level}: the {p['part']} wears {x:.1f} x its rated rate (force +{1000 * p.get('slope_kn', 0):.1f} "
                               f"N per hit; z {min(z, 999):.0f})")
    _, shares = T.bill(blocks, tariff, contract_kva, tod=tod) if blocks else ({}, {})
    machines = {}
    for asset in sorted(set(loads) | {p["asset"] for p in pr} | set(cond)):
        mine = [p for p in pr if p["asset"] == asset]
        with_h = [p for p in mine if p.get("health_pct") is not None]
        worst = min(with_h, key=lambda p: p["health_pct"]) if with_h else None
        due = [p for p in mine if p.get("hours_to_due") is not None and p["basis"] != "insulation"]
        nxt = min(due, key=lambda p: p["hours_to_due"]) if due else None
        e_rs = shares.get(asset, 0.0) / h if h else None
        mt_rs = sum(p.get("maint_rs_per_h", 0.0) for p in mine)
        unit = L.MACHINE_UNIT.get(asset)
        cycles = m["counts"].get(asset, 0.0)
        st = m.get("state_s", {}).get(asset, {})
        tot_s = sum(st.values())
        c = cond.get(asset, {"condition": "normal", "reasons": []})
        status = "alarm" if c["condition"] == "alarm" else (
            "due" if any(p["status"] == "due" for p in mine) else
            "plan" if worst and worst["health_pct"] < PLAN_PCT else
            "watch" if c["condition"] == "watch" else "ok")
        machines[asset] = {
            "health_pct": worst["health_pct"] if worst else None,
            "limiting_part": worst["part"] if worst else None,
            "condition": c["condition"], "reasons": c["reasons"], "energy": c.get("energy"),
            "status": status,
            "next_maintenance": ({"part": nxt["part"], "hours": nxt["hours_to_due"], "days": nxt["days_to_due"],
                                  "cost_rs": nxt["event_cost_rs"], "cost_missing": nxt["cost_missing"]} if nxt else None),
            "kwh": m["loads"].get(asset), "energy_rs_per_h": e_rs, "maintenance_rs_per_h": mt_rs,
            "operating_rs_per_h": (e_rs or 0.0) + mt_rs if e_rs is not None else (mt_rs or None),
            "run_share": (1.0 - st.get("off", 0.0) / tot_s) if tot_s else None,
            "idle_share_of_kwh": _idle(m, asset),
            "unit": unit, "cycles": cycles,
            "rs_per_cycle": ((e_rs or 0.0) + mt_rs) * h / cycles if cycles and h else None,
        }
    year = {"energy_rs": sum(v["energy_rs_per_h"] or 0.0 for v in machines.values()) * hours_per_year,
            "maintenance_rs": sum(v["maintenance_rs_per_h"] or 0.0 for v in machines.values()) * hours_per_year}
    return {"hours": h, "hours_per_year": hours_per_year, "parts": pr, "machines": machines, "year": year,
            "from": blocks[0]["start"] if blocks else None, "to": blocks[-1]["end"] if blocks else None,
            "date_to": CK.date_of(blocks[-1]["end"]) if blocks else None,
            "notes": [f"Days count {hpd:.1f} operating hours per calendar day ({hours_per_year:.0f} h a year, book economics).",
                      "A rate of use comes from this period only: a longer record steadies it.",
                      "Register (hours since each service, transformer ages): " + register.get("_source", "the demo register, drawn per factory")]}


def _idle(m, asset):
    st = m.get("states", {}).get(asset)
    if not st:
        return None
    tot = sum(st.values())
    return st.get("ready", 0.0) / tot if tot > 0 else None
