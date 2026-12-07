"""Checks of the energy ledger: the register rules, the blocks and the demand, the balance, the energy by
state, the tariff terms, the carbon factors, the baseline regression, and one short run of the real plant."""
import os
import sys

import numpy as np
import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "plant"))

from energy import baseline as B                                      # noqa: E402
from energy import carbon as C                                        # noqa: E402
from energy import clock as CK                                        # noqa: E402
from energy import ledger as L                                        # noqa: E402
from energy import meters as M                                        # noqa: E402
from energy import states as ST                                       # noqa: E402
from energy import tariff as T                                        # noqa: E402

TOPO = {"buses": {"lv-1": ["apfc-1"], "psu-a": ["press-1", "lights-fab"]},
        "feeders": {"feeder-a": "psu-a"}, "transformers": {"tr-1": ["feeder-a"]},
        "load_feeder": {"press-1": "feeder-a", "lights-fab": "feeder-a", "apfc-1": "tr-1"},
        "lv_mains": {"tr-1": "lv-1"}}


def synthetic(n=7200, start=0, kw_press=40.0, kw_lights=20.0, loss_kw=2.0, cable_kw=1.0, pf=0.9):
    """A site of two loads on one feeder, read every second from plant time 0: the registers grow with
    the powers, press-1 bends in the first 10 min of every 30 min."""
    cols = {k: [] for k in ("press-1.energy_kwh", "lights-fab.energy_kwh", "apfc-1.energy_kwh",
                            "feeder-a.energy_kwh", "feeder-a.p_kw", "tr-1.load_loss_kw", "tr-1.no_load_loss_kw",
                            "press-1.phase", "press-1.bends", "rivet-1.frames", "site.dry_bulb_c",
                            *[f"incomer-1.{v}" for v in M.INCOMER_REGS.values()])}
    e = {"p": 0.0, "l": 0.0, "f": 0.0, "kwh": 0.0, "kvah": 0.0, "kvarh": 0.0}
    for i in range(n):
        bend = (i % 1800) < 600
        p = kw_press if bend else 5.0
        h = 1.0 / 3600.0
        if i:
            e["p"] += p * h
            e["l"] += kw_lights * h
            e["f"] += (p + kw_lights + cable_kw) * h
            tot = p + kw_lights + cable_kw + loss_kw
            e["kwh"] += tot * h
            e["kvah"] += tot / pf * h
            e["kvarh"] += tot * (1 / pf ** 2 - 1) ** 0.5 * h
        cols["press-1.energy_kwh"].append(e["p"])
        cols["lights-fab.energy_kwh"].append(e["l"])
        cols["apfc-1.energy_kwh"].append(0.0)
        cols["feeder-a.energy_kwh"].append(e["f"])
        cols["feeder-a.p_kw"].append(p + kw_lights + cable_kw)
        cols["tr-1.load_loss_kw"].append(loss_kw / 2)
        cols["tr-1.no_load_loss_kw"].append(loss_kw / 2)
        cols["press-1.phase"].append("bend" if bend else "idle")
        cols["press-1.bends"].append(i // 1800 * 10 + (min(i % 1800, 600) // 60))
        cols["rivet-1.frames"].append(i // 3600)
        cols["site.dry_bulb_c"].append(30.0)
        for k, v in (("energy_kwh", e["kwh"]), ("energy_kvah", e["kvah"]), ("energy_kvarh", e["kvarh"]),
                     ("energy_export_kwh", 0.0), ("energy_lead_kvarh", 0.0)):
            cols[f"incomer-1.{k}"].append(v)
    return cols, [float(i) for i in range(n)]


def test_deltas_reset_and_gap_rules():
    col = [0.0, 1.0, 2.0, None, None, 5.0, 0.5, 1.5]
    got = L.deltas(col, 1)
    assert [(i, round(d, 6), g) for i, d, g in got] == [(1, 1.0, False), (2, 1.0, False), (5, 3.0, True),
                                                         (6, 0.5, False), (7, 1.0, False)]
    assert L.deltas([3.0, 4.0, 6.0], 2) == [(2, 2.0, False)]        # the reading before the window is the base


def test_blocks_demand_balance_and_states():
    cols, times = synthetic()
    clock = CK.Clock(0, 0.0)
    bl = L.build(cols, times, clock, TOPO, M.Reader(exact=True), start=1)
    assert [b["start"] for b in bl] == [0.0, 1800.0, 3600.0, 5400.0]
    full = [b for b in bl if b["full"]]
    assert len(full) == 4                       # the first block lost only its base second: still full
    assert bl[0]["covered_s"] == 1799.0
    kw = (40.0 * 600 + 5.0 * 1200) / 1800 + 20.0 + 1.0 + 2.0
    for b in full:
        assert b["kva"] == pytest.approx(kw / 0.9, rel=2e-3)
        assert b["pf"] == pytest.approx(0.9, rel=1e-6)
        assert abs(b["balance"]["rest_kwh"]) < 1e-3
        st = b["states"]["press-1"]
        assert st["processing"] == pytest.approx(40.0 * 600 / 3600, rel=2e-3)
        assert st["ready"] == pytest.approx(5.0 * 1200 / 3600, rel=2e-3)
        ss = b["state_s"]["press-1"]
        assert ss["processing"] + ss["ready"] == pytest.approx(b["covered_s"])
        assert ss["processing"] in (599.0, 600.0)
    assert sum(b["counts"].get("frames", 0) for b in bl) == 1
    assert bl[1]["counts"]["press-1"] == 10


def test_states_with_meter_errors_keep_the_seconds_of_a_small_load():
    # audit EN-1: at 0.01 kWh a 5 kW load moves its register in about 1 of 7 seconds. The old rule
    # called the other seconds "off" (1,033 of the 1,200 ready seconds of a block).
    cols, times = synthetic()
    bl = L.build(cols, times, CK.Clock(0, 0.0), TOPO, M.Reader(factory_seed=3), start=1)
    for b in [b for b in bl if b["full"]]:
        ss = b["state_s"]["press-1"]
        assert ss.get("off", 0.0) == 0.0
        assert ss["processing"] + ss["ready"] == pytest.approx(b["covered_s"])
        assert ss["ready"] == pytest.approx(1200.0, abs=2.0)


def test_still_off_needs_a_run_the_meter_can_prove():
    step = 0.01
    window = step * 3600.0 / ST.OFF_KW                  # 720 s
    kw = [5.0] * 600 + [0.0] * 1800 + [5.0] * 600 + [0.0] * 300 + [5.0] * 600
    e, col = 0.0, []
    for i, p in enumerate(kw):
        if i:
            e += p / 3600.0
        col.append(int(e / step) * step)
    times = [float(i) for i in range(len(kw))]
    off = L.still_off(col, times, step)
    long_stop = set(range(600, 2400))
    short_stop = set(range(3000, 3300))
    assert len(off & long_stop) >= 1800 - 10            # the 30 min stop is "off" (a few seconds of carry)
    assert not off & short_stop                         # a 5 min stop is shorter than the window: not proven
    assert len(off - long_stop) <= 10                   # nothing else
    assert L.still_off(col, times, 0.0) is None         # exact readings: each second decides alone
    assert window == 720.0


def test_meter_gain_and_resolution():
    r = M.Reader(factory_seed=3)
    g = r.gain("press-1.energy_kwh")
    assert abs(g - 1.0) <= 0.005 and g == M.Reader(factory_seed=3).gain("press-1.energy_kwh")
    assert r.read("press-1.energy_kwh", [100.0])[0] == pytest.approx(int(100.0 * g / 0.01) * 0.01)
    assert M.Reader(exact=True).read("x.energy_kwh", [1.234567, None]) == [1.234567, None]


def test_tariff_files_and_defaults():
    t = T.load_tariff()
    assert t["licensee"] == "TSUISL" and t["state"] == "Jharkhand" and t["tod_default"] is True
    assert set(T.licensees()) >= {"TSL", "TSUISL", "JBVNL"}
    assert T.load_tariff("JBVNL", state="jharkhand")["energy_rs_per_kvah"] == 6.40
    with pytest.raises(KeyError):
        T.load_tariff("NOPE")


def test_tod_bands_and_fiscal_year():
    bands = T.load_tariff("TSL")["tod"]["bands"]
    assert CK.tod_band(23.5, bands) == ("off-peak", 0.85) and CK.tod_band(3.0, bands)[1] == 0.85
    assert CK.tod_band(7.0, bands)[1] == 1.2 and CK.tod_band(12.0, bands)[1] == 1.0 and CK.tod_band(19.0, bands)[1] == 1.2
    assert CK.fiscal_year(0.0) == "2024-25" and CK.fiscal_year(100 * 86400.0) == "2025-26"


def test_demand_charge_terms():
    t = T.load_tariff("TSL")
    assert T.demand_charge(300.0, 600.0, t) == 450.0 * 450.0          # under the 75 % floor
    assert T.demand_charge(620.0, 600.0, t) == 450.0 * 620.0          # inside 110 %
    assert T.demand_charge(700.0, 600.0, t) == 450.0 * 600.0 + 1.5 * 450.0 * 100.0
    assert T.rebate_pct(70.0, t) == 5.0 and T.rebate_pct(90.0, t) == 15.0 and T.rebate_pct(60.0, t) == 0.0


def test_bill_shares_add_up_and_tod():
    cols, times = synthetic(n=4 * 1800 + 1)
    bl = L.build(cols, times, CK.Clock(0, 0.0), TOPO, M.Reader(exact=True), start=1)
    t = T.load_tariff("TSUISL")
    lines, sh = T.bill(bl, t, 100.0)
    assert sum(sh.values()) == pytest.approx(lines["total"], rel=1e-9)
    assert lines["energy_charge"] == pytest.approx(lines["kvah"] * 5.15, rel=1e-9)
    tod, _ = T.bill(bl, t, 100.0, tod=True)                            # 00:00 to 02:00: off-peak
    assert tod["energy_charge"] == pytest.approx(0.85 * lines["energy_charge"], rel=1e-9)


def test_carbon_factor_policy_and_fuels():
    doc = C.load_factors()
    f, row, note = C.grid_factor("2025-26", doc, policy="confirmed")
    assert f == 0.727 and row["version"] == "20.0" and "no confirmed" in note
    f2, row2, note2 = C.grid_factor("2025-26", doc)                    # the default: the year's own factor
    assert f2 == 0.675 and row2["version"] == "22.0" and "not confirmed" in note2
    assert C.grid_factor("2023-24", doc) == (0.727, doc["grid"]["factors"][0], "")
    assert C.gas_kg_per_scm(doc) == pytest.approx(2.11, abs=0.01)    # research note: 2.11 at 10,000 kcal/scm
    assert C.diesel_kg_per_l(doc) == pytest.approx(0.835 * 0.043 * 74.1, rel=1e-9)


def test_state_classes():
    assert ST.state_class("compressor-1", "unloaded", 10.0) == "ready"
    assert ST.state_class("compressor-1", "stopped", 1.0) == "off"
    assert ST.state_class("press-1", "bend", 30.0) == "processing"
    assert ST.state_class("press-1", "bend", 0.0) == "off"
    assert ST.state_class("lights-fab", None, 30.0) == "no state"


def test_baseline_regression_recovers_the_model():
    rng = np.random.default_rng(0)
    x = rng.integers(0, 20, 200).astype(float)
    y = 3.0 + 0.5 * x + rng.normal(0, 0.05, 200)
    mod = B.ols(x[:, None], y)
    assert mod["coef"][0] == pytest.approx(3.0, abs=0.05) and mod["coef"][1] == pytest.approx(0.5, abs=0.01)
    assert mod["r2"] > 0.99 and abs(mod["nmbe"]) < 1e-9


def test_assess_marks_excess_energy():
    cols, times = synthetic(n=8 * 1800 + 1)
    normal = L.build(cols, times, CK.Clock(0, 0.0), TOPO, M.Reader(exact=True), start=1)
    base = B.fit([normal] * 8, ["press-1"])            # 8 copies: enough rows, a perfect fit
    cols2, _ = synthetic(n=8 * 1800 + 1, kw_press=60.0)
    worse = L.build(cols2, times, CK.Clock(0, 0.0), TOPO, M.Reader(exact=True), start=1)
    a = B.assess(base, worse, ["press-1"])["machines"]["press-1"]
    exp_ratio = (60.0 * 600 + 5.0 * 1200) / (40.0 * 600 + 5.0 * 1200)
    assert a["x_normal"] == pytest.approx(exp_ratio, rel=1e-3) and a["excess_kwh"] > 0
    assert a["cusum"] == sorted(a["cusum"])             # the excess grows block by block


def test_air_model_uses_the_plant_air_users_only():
    # audit EN-15: press-2 and the leak test take no air in the plant; the plasma shield air is the only user
    assert B.AIR_X == ("plasma-1 cutting s",)
    bk = {"full": True, "loads": {"compressor-1": 20.0}, "rates": {"air_m3": 150.0}, "counts": {"press-2": 40},
          "state_s": {"plasma-1": {"processing": 300.0}}, "exports": {}, "balance": {"incomer_kwh": 0.0}}
    assert B.air_x(bk) == [300.0]
    ca = {"coef": [2.0, 0.12], "rmse": 1.0}
    now = {"coef": [140.0, 0.002], "rmse": 5.0, "x": list(B.AIR_X)}
    old = {"coef": [147.2, 0.0021, -0.002, -0.01], "rmse": 5.0,
           "x": ["plasma-1 cutting s", "press-2 strokes", "leak tests"]}
    got = B.assess({"machines": {}, "compressor_air": ca, "air": now}, [bk], [])
    assert got["air"]["expected_m3"] == pytest.approx(140.0 + 0.002 * 300.0)
    assert B.assess({"machines": {}, "compressor_air": ca, "air": old}, [bk], [])["air"] is None


def test_fault_runs_are_judged_from_the_onset_block_and_both_sides():
    # audit EN-16: the block that holds the onset is judged, and a stopped root load counts as below normal
    from energy import __main__ as E
    bl = [{"start": s, "end": s + 1800.0} for s in (0.0, 1800.0, 3600.0)]
    assert [b["start"] for b in E.judged_blocks(bl, 2000.0)] == [1800.0, 3600.0]
    assert [b["start"] for b in E.judged_blocks(bl, 1800.0)] == [1800.0, 3600.0]

    def row(x, z):
        return {"kind": "fault", "fault": ["F3", 0.5, 100.0], "roots": ["conveyor-1"], "root_x": {"conveyor-1": x},
                "root_z": {"conveyor-1": z}, "site": None, "air": None, "root_excess_kwh": 0.0, "rs_per_kwh": 8.0}
    res = {"normal_band": {"conveyor-1": (0.75, 1.48)}, "normal_z": {"conveyor-1": 2.0},
           "normal_z_low": {"conveyor-1": -2.0}, "rows": [row(20.0, 9.0), row(0.0, -6.0), row(1.0, 0.1)]}
    got = E.fault_summary(res)[0]
    assert got["root_above"] == 1 and got["root_below"] == 1
    del res["normal_z_low"]                     # a campaign.json from before EN-16
    assert E.fault_summary(res)[0]["root_below"] is None
    res["rows"] = [{**row(0.0, 0.0), "fault": ["F10", 0.5, 100.0], "roots": ["gas-1"], "root_x": {}, "root_z": {}}]
    got = E.fault_summary(res)[0]                # a root with no load model: n/a, not 0/30 (audit EN-5)
    assert got["root_above"] is None and got["roots"] == ["gas-1"]


def test_real_plant_balance_and_bill():
    """20 min of the real plant, read every second: the balance closes, the shares add up to the bill."""
    from eval.nodes import new_plant
    p = new_plant(60000)
    cols, times = {}, []
    for k in range(1, 12001):
        p.step(0.1)
        if k % 10 == 0:
            tg = p.tags()
            for t, v in tg.items():
                cols.setdefault(t, []).append(v)
            times.append(p.t)
    topo = M.topology(new_plant(60000))
    bl = L.build(cols, times, CK.Clock(0, p.t_day0_h), topo, M.Reader(exact=True), start=1)
    for b in bl:
        inc = b["balance"]["incomer_kwh"]
        assert abs(b["balance"]["rest_kwh"]) < 1e-3 * inc + 0.02
    lines, sh = T.bill(bl, T.load_tariff("JBVNL"), 650.0)
    assert sum(sh.values()) == pytest.approx(lines["total"], rel=1e-9)


def test_a_gap_across_a_block_boundary_is_divided_by_time():
    # audit EN-6: the energy of a gap goes to the blocks it covers, not all to the later block
    cols, times = synthetic(n=2 * 1800)
    keep = [i for i in range(len(times)) if not 1700 <= i < 1900]          # 200 rows missing: a jump
    jc = {k: [v[i] for i in keep] for k, v in cols.items()}
    jt = [times[i] for i in keep]
    nc = {k: list(v) for k, v in cols.items()}                             # the same rows read as None
    for k in ("lights-fab.energy_kwh", "incomer-1.energy_kvah"):
        for i in range(1700, 1900):
            nc[k][i] = None
    for c, t in ((jc, jt), (nc, times)):
        bl = L.build(c, t, CK.Clock(0, 0.0), TOPO, M.Reader(exact=True), start=1)
        assert [b["start"] for b in bl] == [0.0, 1800.0] and all(b["gap"] for b in bl)
        for b in bl:                                                       # 20 kW for 30 min in each block
            assert b["loads"]["lights-fab"] == pytest.approx(10.0, rel=2e-3)
    bl = L.build(jc, jt, CK.Clock(0, 0.0), TOPO, M.Reader(exact=True), start=1)
    assert not any(b["full"] for b in bl) and bl[0]["covered_s"] == pytest.approx(1699.0)
    for b in bl:                                                           # the state seconds are the covered time
        assert sum(b["state_s"]["press-1"].values()) == pytest.approx(b["covered_s"])


def test_feeder_export_is_read_by_the_feeder_meter():
    # audit EN-8: the export register has the gain and the resolution of the feeder's import register
    cols, times = synthetic(n=1801)
    cols["feeder-a.p_kw"] = [-30.0 if 600 <= i < 1200 else v for i, v in enumerate(cols["feeder-a.p_kw"])]
    exact = L.build(cols, times, CK.Clock(0, 0.0), TOPO, M.Reader(exact=True), start=1)
    assert exact[0]["feeder_export"]["feeder-a"] == pytest.approx(30.0 * 600 / 3600, rel=1e-9)
    r = M.Reader(factory_seed=3)
    got = L.build(cols, times, CK.Clock(0, 0.0), TOPO, r, start=1)[0]["feeder_export"]["feeder-a"]
    assert got == pytest.approx(5.0 * r.gain("feeder-a.energy_kwh"), abs=0.011)
    assert round(got / 0.01) == pytest.approx(got / 0.01, abs=1e-6)       # a whole number of register steps


def test_marginal_rate_and_bill_notes():
    # audit EN-7: an excess kWh is valued at the energy charge of its band, the FPPAS and the duty.
    # audit EN-9 and EN-11: the notes name the terms left out and the two calendars.
    cols, times = synthetic(n=4 * 1800 + 1)
    bl = L.build(cols, times, CK.Clock(0, 0.0), TOPO, M.Reader(exact=True), start=1)
    t = T.load_tariff("TSUISL")
    flat = T.marginal_rs_per_kwh(bl, t)
    assert flat == pytest.approx((5.15 + 0.05) / 0.9, rel=1e-6)
    assert T.marginal_rs_per_kwh(bl, t, tod=True) == pytest.approx((0.85 * 5.15 + 0.05) / 0.9, rel=1e-6)
    lines, _ = T.bill(bl, t, 100.0)
    assert lines["marginal_rs_per_kwh"] == pytest.approx(flat) and flat < lines["rs_per_kwh"]
    assert not any("prompt payment" in n for n in lines["notes"])
    assert any("weather year (FY 2024-25)" in n and "FY 2026-27" in n for n in lines["notes"])
    tsl, _ = T.bill(bl, T.load_tariff("TSL"), 100.0)
    assert any("prompt payment rebate of 2 %" in n for n in tsl["notes"])
    assert T.marginal_rs_per_kwh([], t) is None


def test_one_copy_of_the_fault_run_rule():
    # audit EN-12: eval/nodes.py, eval/blind.py and the energy campaign draw seeds and onsets by one rule
    from energy import __main__ as E
    N = E.N
    j = list(N.FR.FAULTS).index("F3")
    for i in (0, 7):
        seed = N.SEED_BASE["validation"] + 1000 * (j + 1) + i               # the rule as the V30 campaigns ran it
        r = np.random.default_rng(seed)
        onset = float(r.uniform(3600.0, 6.0 * 3600.0 - 3600.0))
        want = (seed, ("F3", float(r.uniform(0.05, 1.0)), onset))
        assert E.fault_job("F3", i, 6.0) == want == N.fault_run("validation", j, i, "F3", 6.0)
    assert E.pseudo_onset(60001, 6.0) == float(np.random.default_rng(60001).uniform(3600.0, 18000.0))
