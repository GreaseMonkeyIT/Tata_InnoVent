"""Tests of the plant fixes of the audit of 2026-11-16.

Each test names the finding it covers.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from model import catalog as C                                   # noqa: E402
from model import frame_line as FL                               # noqa: E402
from model.cycle import periods                                  # noqa: E402
from model.plant import UtilitiesPlant                           # noqa: E402

DT = 0.1


def test_p5_the_hard_plate_changes_the_plate_strength_and_no_other_draw():
    """P-5: F15 sets the plate strength of press-1. The thickness of that plate and the blank of
    press-2 are the draws of the normal day."""
    a, b = UtilitiesPlant(seed=7), UtilitiesPlant(seed=7)
    b._plate_override = 700.0
    for p in (a, b):
        p.step(DT)
    assert b.press.plate.uts_mpa == 700.0 and 470.0 <= a.press.plate.uts_mpa <= 630.0
    assert b.press.plate.t_mm == a.press.plate.t_mm
    assert b.press2.blank.shear_mpa == a.press2.blank.shear_mpa
    assert b.press2.blank.t_mm == a.press2.blank.t_mm
    assert a.rng.random() == b.rng.random()                      # the stream is at the same place


def test_p15_whole_periods_from_a_sum_of_steps():
    t, hits, last = 0.0, 0, 0
    for _ in range(40_000):
        t += DT
        k = periods(t, 1.2)
        hits, last = hits + (k > last), k
    assert hits == 3333                                           # 4,000 s / 1.2 s


@pytest.mark.parametrize("dt", [0.1, 0.05])
def test_p15_every_hit_of_the_punch_line_is_one_period_after_the_last(dt):
    """P-15: pierce-1 makes one hit each 1.2 s, in the same step of each period, and loses none."""
    pl = FL.PunchLine("pierce-1", C.PUNCH_450, C.ABB_M3BP_180MLB4_22KW, C.SIDE_MEMBER)
    pl.motor.w = pl.w_n
    holes = 250
    pl.begin(holes)
    at, strokes, n = [], [], 0
    while pl.state == pl.PIERCE and n < 10_000:
        before = pl.holes
        pl.step(dt, 433.0, 50.0)
        n += 1
        strokes.append(pl.p_bar > C.PUNCH_450.p_circ_bar + 1.0)
        if pl.holes > before:
            at.append(n)
    per = round(C.PUNCH_450.hit_s / dt)
    assert pl.holes == holes and len(at) == holes
    assert at[0] == per and {b - a for a, b in zip(at, at[1:])} == {per}
    # the working stroke takes the same count of steps in each hit
    assert sum(strokes) == holes * round(C.PUNCH_450.stroke_s / dt)


# ------------------------------------------------------------------ P-17: the operator's reset --
from model import fab_stations as FS                             # noqa: E402
from model.conveyor import Conveyor                              # noqa: E402
from model.mech_press import MechanicalPress                     # noqa: E402
from model.resets import RESET_MEAN_S, ResetOperator             # noqa: E402


def _until(step, cond, limit_s, dt=0.5):
    t = 0.0
    while not cond() and t < limit_s:
        step(dt)
        t += dt
    return t


def test_p17_a_latch_resets_a_handling_time_after_its_cause_is_gone():
    """The plasma cutter's gas fault: the air comes back, the operator resets after a handling time,
    and the plate that the fault stopped is cut to its end with every cut of the program."""
    q = FS.PlasmaCutter("plasma-1", C.XPR300, cut_m_per_plate=2.0, pierces_per_plate=4, load_s=5.0)
    op = ResetOperator(seed=3)
    op.watch(q)
    both = lambda dt: (q.step(dt), op.step(dt))
    _until(both, lambda: q.state == "cut", 60.0)
    starts = q.starts
    q.air_bar = 6.0
    both(0.5)
    assert q.state == "gas_fault"
    _until(both, lambda: False, 4.0 * RESET_MEAN_S)              # the cause stays: no reset
    assert q.state == "gas_fault" and op.resets == {}
    q.air_bar = 7.5
    t = _until(both, lambda: q.state != "gas_fault", 10.0 * RESET_MEAN_S)
    assert 0.2 * RESET_MEAN_S < t < 5.0 * RESET_MEAN_S and op.resets == {"plasma-1": 1}
    _until(both, lambda: q.plates == 1, 600.0)
    assert q.plates == 1 and q.starts == starts + 4              # 3 cuts left and the cut done again


def test_p17_the_cause_comes_back_and_the_operator_waits_again():
    q = FS.PlasmaCutter("plasma-1", C.XPR300, load_s=5.0)
    op = ResetOperator(seed=3)
    op.watch(q)
    q.air_bar = 6.0
    both = lambda dt: (q.step(dt), op.step(dt))
    _until(both, lambda: q.state == "gas_fault", 60.0)
    q.air_bar = 7.5
    both(0.5)
    assert op.latches[0].left is not None
    q.air_bar = 6.0
    both(0.5)
    assert op.latches[0].left is None and q.state == "gas_fault"


def test_p17_conveyor_goes_on_after_the_jam_is_cleared_and_the_relay_is_reset():
    c = Conveyor("conveyor-1", C.ROLLER_CONVEYOR, C.RN132S4_5KW5)
    op = ResetOperator(seed=1)
    op.watch(c)
    both = lambda dt: (c.step(dt, 400.0), op.step(dt))
    c.send(4000.0)
    _until(both, lambda: False, 5.0, dt=0.1)
    c.jammed = True
    _until(both, lambda: c.state == c.TRIPPED, 30.0, dt=0.1)
    assert c.state == c.TRIPPED
    _until(both, lambda: False, 3.0 * RESET_MEAN_S)
    assert c.state == c.TRIPPED and c.moves == 0                 # the jam is still there
    c.jammed = False
    _until(both, lambda: c.moves == 1, 10.0 * RESET_MEAN_S, dt=0.1)
    assert c.moves == 1 and c.state == c.IDLE and op.resets == {"conveyor-1": 1}


def test_p17_brake_monitor_one_long_stop_resets_and_a_worn_brake_does_not():
    def press(wear):
        p = MechanicalPress("press-2", C.AIDA_NC1_2000, C.YH2_160L_4, brake_scatter=0.0)
        p.motor.w = p.w_m_n
        p.state, p.brake_wear = p.LOCKED, wear
        op = ResetOperator(seed=2)
        op.watch(p)
        _until(lambda dt: (p.step(dt, 400.0, 50.0), op.step(dt)), lambda: p.state != p.LOCKED,
               10.0 * RESET_MEAN_S, dt=0.1)
        return p
    assert press(0.0).state != MechanicalPress.LOCKED
    assert press(0.3).state == MechanicalPress.LOCKED


def test_p17_in_the_plant_a_burner_lockout_ends_after_the_gas_is_back_and_no_draw_without_a_latch():
    import random
    p = UtilitiesPlant(seed=5)
    assert {lt.name for lt in p.operator.latches} >= {"compressor-1", "press-1", "lmp-1", "press-2",
                                                      "conveyor-1", "plasma-1", "chiller-1", "ced-1-oven"}
    for _ in range(3000):
        p.step(DT)
    assert p.operator.resets == {}
    assert p.operator.rng.getstate() == random.Random("operator:5").getstate()     # no draw so far
    p.gas.p_supply = 5.0
    _until(p.step, lambda: all(b.locked_out for b in p.gas.burners if b.firing > 0.0)
           and any(b.locked_out for b in p.gas.burners), 3600.0, dt=DT)
    out = [b for b in p.gas.burners if b.locked_out]
    assert out
    for _ in range(int(2.0 * RESET_MEAN_S / DT)):
        p.step(DT)
    assert all(b.locked_out for b in out)                         # the supply is still low
    p.gas.p_supply = p.gas.r.p_supply_kpa
    _until(p.step, lambda: not any(b.locked_out for b in out), 10.0 * RESET_MEAN_S, dt=DT)
    assert not any(b.locked_out for b in out) and sum(p.operator.resets.values()) == len(out)
    q = UtilitiesPlant(seed=5, operator_resets=False)
    assert q.operator is None


# ------------------------------------------- P-1, P-7, P-2: partial plants and the range rule --
from model import fault_ranges as FR                             # noqa: E402
from model.wiring import instrument_ranges, wiring              # noqa: E402

PARTS = [dict(), dict(with_press=False, with_fab=False), dict(with_fab=False), dict(with_assembly=False),
         dict(with_press=False, with_fab=False, with_assembly=False), dict(with_building=False, flow=False),
         dict(with_press=False, flow=False)]


@pytest.mark.parametrize("kw", PARTS)
def test_p1_the_documents_of_a_partial_plant_name_only_tags_that_it_gives(kw):
    p = UtilitiesPlant(seed=1, weather="site", **kw)
    for _ in range(20):
        p.step(DT)
    tags = p.tags()
    w = wiring(p)
    named = {t for n in w.values() for role in ("feeds", "commands", "measures") for t in n[role]}
    assert named - set(tags) == set()
    assert set(instrument_ranges(p)) - set(tags) == set()
    ends = FR.ends(p)                                             # the range rule runs on any plant
    assert ("F1" in ends) == (p.press is not None) and ("F4" in ends) == bool(p.fab)
    assert ("F13" in ends) == bool(p.asm) and ("F10" in ends) == bool(p.fab)


def test_p7_the_frame_flow_without_press_1_says_what_it_needs():
    with pytest.raises(ValueError, match="press-1"):
        UtilitiesPlant(with_press=False)


def test_p2_the_range_rule_changes_nothing_in_the_plant():
    p = UtilitiesPlant(seed=1)
    for _ in range(50):
        p.step(DT)
    p.loop.pump.wear = 0.1                      # a fault is on while the rule runs
    p.gas.p_supply = 40.0
    for _ in range(5):
        p.step(DT)
    def state():
        pm = p.loop.pump
        return (pm.wear, pm.q, pm.h, pm.eta, pm.p_shaft, p.gas.p_supply, p.gas.p_out, dict(p.tags()))
    before = state()
    a = FR.ends(p)
    assert state() == before
    # the ends are those of the healthy parts, with or without a fault on
    b = FR.ends(UtilitiesPlant(seed=1))
    assert a["F8"] == pytest.approx(b["F8"]) and a["F10"] == pytest.approx(b["F10"])


# ------------------------------------------------------ P-8, P-10, P-11, P-16 and the weather --
def test_p10_one_handling_time_for_each_idle_phase_of_the_presses_at_any_step():
    """P-10: the flow draws the handling time of press-1 and press-2 once when the press becomes
    idle. The count of draws is the count of idle phases, at a step of 0.1 s and of 0.05 s."""
    from model import flow as FLOW
    for dt in (0.1, 0.05):
        p = UtilitiesPlant(seed=2)
        calls, real = [], FLOW.handling_s
        def spy(rng, mean_s, cv=FLOW.HANDLING_CV):
            calls.append(mean_s)
            return real(rng, mean_s, cv)
        FLOW.handling_s = spy
        try:
            idles, was = 0, False
            for _ in range(int(60.0 / dt)):
                p.step(dt)
                now = p.press.phase == p.press.IDLE
                idles, was = idles + (now and not was), now
        finally:
            FLOW.handling_s = real
        bends = [m for m in calls if m == p.fflow.H_BEND]
        assert 1 <= len(bends) <= idles + 1 and len(bends) == 1          # the press waits for its plates
    f = UtilitiesPlant(seed=2).fflow
    assert (f._cross_pressed, f._cross_welded, f.q_cross_blast) == (0, 0, 0)      # P-11


def test_p8_the_export_limiter_and_the_cell_use_one_value_for_the_services():
    from model.assembly import HotTest
    h = HotTest("hot-1", C.QSL9_F85)
    h.step(DT)
    assert h.p_el == HotTest.SERVICES_W == 5000.0
    import inspect
    src = inspect.getsource(UtilitiesPlant.step)
    assert "self.hot.SERVICES_W" in src and "5000.0" not in src


def test_p16_the_cure_oven_names_its_numbers():
    assert FL.CedLine.CURE_METAL_C == 180.0 < C.CED_LINE.oven_c and FL.CedLine.PUMP_HEAT_SHARE == 0.5


def test_weather_reader_stops_at_a_record_with_a_missing_value(tmp_path):
    from model.weather import HourlyWeather
    rows = ["-BEGIN HEADER-", "-END HEADER-", "YEAR,MO,DY,HR,T2M,RH2M,PS,WS2M"]
    rows += [f"2025,1,{1 + k // 24},{k % 24},20.0,60.0,99.0,1.0" for k in range(72)]
    good = tmp_path / "good.csv"
    good.write_text("\n".join(rows) + "\n")
    assert len(HourlyWeather(str(good)).rows) == 72
    rows[10] = "2025,1,1,7,-999,60.0,99.0,1.0"
    bad = tmp_path / "bad.csv"
    bad.write_text("\n".join(rows) + "\n")
    with pytest.raises(ValueError, match="record 8 has a missing value"):
        HourlyWeather(str(bad))
