"""Checks of the owner's view: the condition signals of the blocks, part health and the time to maintenance,
the machine condition, the plan and its break even, the projected year, the savings check, and the live
service's owner endpoints."""
import json
import math
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "plant"))

from energy import baseline as B                                      # noqa: E402
from energy import clock as CK                                        # noqa: E402
from energy import condition as CD                                    # noqa: E402
from energy import health as H                                        # noqa: E402
from energy import ledger as L                                        # noqa: E402
from energy import mv as MV                                           # noqa: E402
from energy import owner as OW                                        # noqa: E402
from energy import plan as PL                                         # noqa: E402
from energy import tariff as T                                        # noqa: E402
from energy import year as Y                                          # noqa: E402
from energy.tests.test_ledger import TOPO, synthetic                  # noqa: E402

BOOK = CD.load_book()


def test_aging_laws():
    tr = BOOK["aging"]["transformer"]
    # IEC 60076-7: rate 1 at a 98 C hot spot, x2 for each 6 K
    assert CD.transformer_rate(98.0 - tr["h_gr_k"], 100.0, tr["h_gr_k"], tr["y"]) == pytest.approx(1.0)
    assert CD.transformer_rate(104.0 - tr["h_gr_k"], 100.0, tr["h_gr_k"], tr["y"]) == pytest.approx(2.0)
    # the Arrhenius rate rule: x2 for each 10 C above 60 C, no credit below
    assert CD.oil_rate(70.0, 60.0, 10.0) == pytest.approx(2.0)
    assert CD.oil_rate(40.0, 60.0, 10.0) == 1.0


def _with_cond(n=7200):
    """The synthetic site plus the condition tags: a punch with a change at sample 3000 and a force that
    rises with its hits, plasma starts, compressor hours, a transformer, press oil, a brake that slows,
    and a conveyor trip of 60 s."""
    cols, times = synthetic(n)
    hits, force, starts, run_h = [], [], [], []
    h = 15000
    for i in range(n):
        if i == 3000:
            h = 0
        if i % 2 == 0:
            h += 1
        hits.append(float(h))
        force.append(170.0 * (1.0 + 0.15 * h / 20000.0) * (2.0 if i > 3000 else 1.0) ** 0)   # healthy wear
        starts.append(float(1000 + i // 60))
        run_h.append(5.0 + i / 3600.0)
    cols.update({"pierce-1.punch_hits": hits, "pierce-1.last_force_kn": force,
                 "plasma-1.electrode_starts": starts, "compressor-1.running_h": run_h,
                 "tr-1.oil_c": [50.0] * n, "tr-1.load_pct": [60.0] * n,
                 "press-1.oil_c": [70.0] * n, "press-1.power_kw": [20.0] * n,
                 "press-2.brake_stop_ms": [180.0 + 10.0 * i / n for i in range(n)],
                 "conveyor-1.state": ["tripped" if 100 <= i < 160 else "idle" for i in range(n)]})
    return cols, times


def test_condition_signals_of_the_blocks():
    cols, times = _with_cond()
    bl = L.build(cols, times, CK.Clock(0, 0.0), TOPO, start=1)
    c = [b["cond"] for b in bl]
    assert sum(x["resets"].get("pierce-1.punch_hits", 0) for x in c) == 1              # one punch change
    assert sum(x["fault_s"].get("conveyor-1", 0.0) for x in c) == pytest.approx(60.0)
    assert sum(x["use"]["compressor-1.running_h"] for x in c) == pytest.approx((len(times) - 1) / 3600.0, rel=1e-6)
    # press oil at 70 C ages twice as fast while the pump runs
    assert sum(x["aging_h"]["press-1.oil"] for x in c) == pytest.approx(2.0 * (len(times) - 1) / 3600.0, rel=1e-6)
    seg = CD.merge_punch(bl)
    assert seg["h0"] == 1 and seg["n"] > 1000                                          # the present punch only
    a, b = H.punch_line(seg)
    assert a == pytest.approx(170.0, rel=1e-6) and b == pytest.approx(170.0 * 0.15 / 20000.0, rel=1e-6)


def test_part_health_and_time_to_maintenance():
    cols, times = _with_cond()
    bl = L.build(cols, times, CK.Clock(0, 0.0), TOPO, start=1)
    reg = {"compressor-1:4,000 h service: oil, oil filter, air filter, separator": {"since_service": 3000.0},
           "press-1:hydraulic oil change (400 l)": {"since_service": 1000.0},
           "tr-1:insulation life (IEC 60076-7 aging)": {"age_years": 10.0, "since_check_h": 8000.0}}
    rows = {(p["asset"], p["basis"]): p for p in H.parts(bl, BOOK, reg, 24.0)}
    pc = rows[("pierce-1", "punch")]
    assert pc["used"] == pytest.approx(cols["pierce-1.punch_hits"][-1])
    assert pc["health_pct"] == pytest.approx(100.0 * (1 - pc["used"] / 20000.0), abs=0.5)
    assert pc["hours_to_due"] == pytest.approx(pc["remaining"] / pc["rate_per_h"])
    cp = rows[("compressor-1", "counter_hours")]
    assert cp["used"] == pytest.approx(3002.0, abs=0.01) and cp["remaining"] == pytest.approx(998.0, abs=0.01)
    assert cp["hours_to_due"] == pytest.approx(998.0, rel=1e-3)                        # it runs every hour
    oil = rows[("press-1", "aging_hours")]
    assert oil["rate_per_h"] == pytest.approx(2.0, rel=1e-3)
    assert oil["hours_to_due"] == pytest.approx((4000.0 - oil["used"]) / 2.0, rel=1e-3)
    br = rows[("press-2", "condition")]
    assert 70.0 < br["health_pct"] < 80.0 and br["rate_per_h"] > 0 and br["hours_to_due"] > 0
    ins = rows[("tr-1", "insulation")]
    assert ins["health_pct"] > 99.0                                                   # a cool transformer barely ages
    cal = rows[("tr-1", "calendar")]
    assert cal["days_to_due"] == pytest.approx((8760.0 - 8000.0 - 2.0) / 24.0, abs=0.01)
    assert all(p["event_cost_rs"] >= 0 for p in rows.values())
    assert rows[("press-2", "condition")]["cost_assumed"]                              # an assumed price, marked


def test_a_faster_wearing_punch_shows_in_the_force_trend():
    cols, times = _with_cond()
    cols["pierce-1.last_force_kn"] = [170.0 * (1.0 + 0.15 * 3.0 * h / 20000.0) for h in cols["pierce-1.punch_hits"]]
    bl = L.build(cols, times, CK.Clock(0, 0.0), TOPO, start=1)
    pc = next(p for p in H.parts(bl, BOOK, {}, 24.0) if p["basis"] == "punch")
    assert pc["measured_wear"] == pytest.approx(3.0 * pc["used"] / 20000.0, rel=1e-3)
    assert pc["remaining"] == pytest.approx(20000.0 / 3.0 - pc["used"], rel=1e-3)      # the trend ends it first
    assert pc["wear_rate_x"] == pytest.approx(3.0, rel=1e-3)
    tf = T.load_tariff("TSUISL")
    hl = H.assess(bl, BOOK, {}, tf, 450.0)
    assert hl["machines"]["pierce-1"]["condition"] == "alarm"
    assert "wears 3.0 x its rated rate" in hl["machines"]["pierce-1"]["reasons"][0]


def test_machine_condition_from_energy_indicators_and_fault_states():
    runs = [L.build(*synthetic(7200), CK.Clock(d, 0.0), TOPO, start=1) for d in range(4)]
    base = B.fit(runs, ["press-1", "lights-fab"])
    base["machines"]["press-1"]["rmse"] = 0.2
    base["machines"]["press-1"]["cv_rmse"] = 0.01
    base["machines"]["press-1"]["nmbe"] = 0.0
    cols, times = _with_cond()
    bl = L.build(cols, times, CK.Clock(5, 0.0), TOPO, start=1)
    for b in bl:
        b["loads"]["press-1"] *= 1.3                                                   # 30 % more energy
    c = H.conditions(bl, base, BOOK, ["press-1", "conveyor-1"])
    assert c["press-1"]["condition"] == "alarm" and "a waste" in c["press-1"]["reasons"][0]
    assert c["conveyor-1"]["condition"] == "alarm" and "fault state" in c["conveyor-1"]["reasons"][0]


def test_plan_payback_cashflow_and_npv():
    cf = PL.cashflow(12000.0, 12000.0, 24)
    assert cf[0] == (0, -12000.0) and cf[12] == (12, 0.0)
    assert PL.npv(100.0, 0.0, 5, 10.0) == -100.0
    assert PL.npv(0.0, 110.0, 1, 10.0) == pytest.approx(100.0)
    m = PL._measure("x", "upgrade", "x", "a", 60000.0, 1000.0, 120000.0, 0.7, 10.0, 10.0, "", "")
    assert m["payback_months"] == pytest.approx(6.0) and m["co2_t_year"] == pytest.approx(0.7)
    assert m["cashflow"][6][1] == pytest.approx(0.0)


def test_pv_profile_from_irradiance():
    s = BOOK["measures"]["rooftop_solar"]
    rows = [(6, 1, 12, 1000.0, 25.0 - 1000.0 * (s["noct_c"] - 20.0) / 800.0)]       # cell at 25 C
    prof = PL.pv_kwh_per_kwp(rows, s)
    assert prof[12] == pytest.approx((1 - s["losses_pct"] / 100.0) * s["inverter_eff"])


def test_savings_check_shrinks_with_more_blocks_and_grows_with_autocorrelation():
    mod = {"cv_rmse": 0.10, "n": 1000, "p": 3, "rho": 0.0}
    a, b = MV.min_saving(mod, 100), MV.min_saving(mod, 10000)
    assert b < a
    assert MV.min_saving({**mod, "rho": 0.6}, 100) > a
    assert a == pytest.approx(1.26 * 1.0 * 0.10 * math.sqrt(1.002 / 100) / 0.5, rel=1e-6)


def test_owner_view_complete_with_and_without_baseline():
    runs = [L.build(*synthetic(7200), CK.Clock(d, float(d * 6 % 24)), TOPO, start=1) for d in range(8)]
    base = B.fit(runs, ["press-1", "lights-fab"])
    assert base["usage"] and "rho" in base["machines"]["press-1"]
    cols, times = _with_cond()
    bl = L.build(cols, times, CK.Clock(40, 0.0), TOPO, start=1)
    tf = T.load_tariff("TSUISL")
    for b_ in (None, base):
        v = OW.view(bl, TOPO, tf, 450.0, tod=True, base=b_, with_year=b_ is not None)
        assert not v.get("waiting")
        assert v["health"]["machines"]["pierce-1"]["health_pct"] is not None
        assert v["plan"]["measures"] and all(m["kind"] for m in v["plan"]["measures"])
        md = OW.markdown(v, "t")
        assert "Maintenance schedule" in md and "Plan, ranked by payback" in md
        json.dumps(v, default=str)
    # the projected year from weather rows of its own (the NASA POWER file is not in git)
    wx = [(mo, 1 + d, hr, 20.0 + mo + 5.0 * (6 <= hr < 18)) for mo in range(1, 13) for d in range(28) for hr in range(24)]
    proj = Y.projected(base, tf, 450.0, True, BOOK["economics"], wx=wx)
    yr = Y.report(bl, base, tf, 450.0, True, BOOK["economics"], proj=proj)
    assert len(yr["months"]) == 12 and all(m["kwh"] > 0 for m in yr["months"].values())
    csv = Y.ghg_csv(yr)
    assert csv.count("\n") == 1 + 3 * 12


def test_live_service_owner_endpoints(monkeypatch):
    from energy import service as SV
    cols, times = _with_cond(4000)
    tags = list(cols)
    info = {"day_of_year": 3, "t_day0_h": 0.0, "warmup_s": 0.0}
    led = SV.LiveLedger(info, TOPO, T.load_tariff("TSUISL"), 450.0, None, True)
    led.feed(tags, [(i, times[i], [cols[t][i] for t in tags]) for i in range(len(times))])
    o = led.owner()
    assert o["health"]["machines"] and o["plan"]["totals"]["steps"] >= 0


def test_allocation_adds_up_to_the_import():
    from energy import allocate as AL
    topo = {"buses": {"psu-a": ["press-1", "lights-fab"], "psu-c": ["hot-1"], "psu-b": ["compressor-1"],
                      "psu-d": ["lights-office"]},
            "feeders": {"feeder-a": "psu-a", "feeder-b": "psu-b", "feeder-c": "psu-c", "feeder-d": "psu-d"},
            "transformers": {"tr-1": ["feeder-a", "feeder-b"], "tr-2": ["feeder-c", "feeder-d"]}, "lv_mains": {}}
    bk = {"loads": {"press-1": 40.0, "lights-fab": 5.0, "hot-1": 30.0, "compressor-1": 20.0, "lights-office": 6.0},
          "exports": {}, "feeders": {"feeder-a": 46.0, "feeder-b": 20.5, "feeder-c": 30.5, "feeder-d": 6.0},
          "feeder_export": {}, "rates": {"air_m3": 100.0}, "cooling_m3": {}, "counts": {"frames": 2, "engines": 3},
          "losses_kwh": {"tr-1": {"load": 1.0, "no_load": 0.5}, "tr-2": {"load": 0.6, "no_load": 0.3}},
          "incomer": {"kwh": 105.0, "kvah": 110.0, "kvarh": 0.0, "kvarh_lead": 0.0, "kwh_export": 0.0},
          "gas_m3": 0.0, "diesel_l": 0.0, "covered_s": 1800.0, "gap": False, "states": {}, "state_s": {},
          "kva": 220.0, "start": 0.0, "end": 1800.0, "dry_bulb_c": 30.0}
    al = AL.allocate([bk], topo)
    tot = sum(x["total"] + x["fed_back"] for x in al["lines"].values())
    assert tot == pytest.approx(105.0)
    assert al["lines"]["frame line"]["building"] == pytest.approx(5.0 + 6.0 * 3600 / 5520)
    assert al["per_unit"]["engine line"]["units"] == 3
