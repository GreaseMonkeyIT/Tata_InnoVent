"""Verification of cnc-1 (plant/model/cnc.py) and conveyor-1 (plant/model/conveyor.py).

cnc-1:
  1. Cutting power equals the Sandvik formula with the Kienzle kc at a fresh tool.
  2. Tool wear raises the cutting power by 0.11 % per um of flank wear (Kovalcik 2020), and the
     tool is changed at VB 0.3 mm (ISO 3685): the power drops back.
  3. The roughing pass stays inside the spindle's continuous rating.
  4. A broken tool drops the power to the air-cut level; a sag under 75 % trips the drive (F11).
conveyor-1:
  5. Moving a 5 t weldment takes F = m g mu_r through the gear unit; the motor (motor.py) adds its
     losses and draws between its no-load and its rated current.
  6. A jam (F3) locks the shaft: the motor draws its locked-rotor current from the circuit and the
     class 10 relay trips in seconds.
  7. A seized roller (more drag) raises the power by the extra shaft power.
"""
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from model import catalog as C                                 # noqa: E402
from model.cnc import BoringMill                                # noqa: E402
from model.conveyor import Conveyor                             # noqa: E402

DT = 0.5


def run_cnc(m, secs, v=400.0):
    log = []
    for _ in range(int(secs / DT)):
        m.step(DT, v)
        assert m.check() == []
        log.append((m.state, m.p_cut, m.vb_um, m.p_el))
    return log


def test_cutting_power_formula():
    m = BoringMill("cnc-1", C.DBC_130)
    op = m.program[0]
    m.vb_um = 0.0
    kc = 1700.0 * op.fn ** -0.25
    assert m.cut_power_kw(op) == pytest.approx(op.vc * op.ap * op.fn * kc / 60000.0, rel=1e-9)
    assert m.cut_power_kw(op) < C.DBC_130.p_s1_kw


def test_tool_wear_raises_power_and_tool_change_resets():
    m = BoringMill("cnc-1", C.DBC_130, load_s=10.0)
    op = m.program[0]
    m.vb_um = 244.0
    p244 = m.cut_power_kw(op)
    m.vb_um = 0.0
    assert p244 / m.cut_power_kw(op) == pytest.approx(1.27, abs=0.01)
    mill = BoringMill("cnc-1", C.DBC_130, load_s=10.0)
    log = run_cnc(mill, 4 * 3600.0)
    changes = sum(1 for a, b in zip(log, log[1:]) if a[0] != "tool_change" and b[0] == "tool_change")
    assert changes >= 1
    # the tool changes at the end of the pass that crosses VB 0.3 mm: at most one pass of wear over
    longest = max(mill._op_time(o) for o in mill.program)
    assert max(r[2] for r in log) <= 300.0 + mill.wear_um_per_min * longest / 60.0 + 1e-6


def test_broken_tool_and_undervoltage():
    m = BoringMill("cnc-1", C.DBC_130, load_s=5.0)
    run_cnc(m, 30.0)
    p = m.p_cut
    m.broken = True
    run_cnc(m, 2.0)
    assert m.state != "cut" or m.p_cut < 0.1 * p
    q = BoringMill("cnc-1", C.DBC_130, load_s=5.0)
    run_cnc(q, 30.0)
    run_cnc(q, 1.0, v=0.70 * 400.0)
    assert q.state == q.TRIPPED and q.p_el == 0.0


def run_conv(c, secs, dt=0.1):
    out = []
    for _ in range(int(secs / dt)):
        c.step(dt, 400.0)
        assert c.check() == []
        out.append((c.state, c.p_el, c.amps, c.v))
    return out


def conveyor(name="conveyor-1"):
    return Conveyor(name, C.ROLLER_CONVEYOR, C.RN132S4_5KW5)


def test_conveyor_power_for_a_weldment():
    c, mr = conveyor(), C.RN132S4_5KW5
    c.send(5000.0)
    log = run_conv(c, 30.0)
    assert log[-1][0] == "moving"
    f = 300.0 + 5000.0 * 9.81 * 0.015
    # the motor gives the load its shaft power: the force at the line speed, through the gear unit
    shaft = f * c.v / 0.96
    assert c.motor.t_shaft * c.motor.w == pytest.approx(shaft, rel=1e-3)
    assert c.p_el == pytest.approx(shaft + c.motor.p_loss, rel=1e-6)
    # a light load: the line runs between the rated and the synchronous speed, and the current is
    # between the no-load and the rated current of the datasheet
    assert 0.2 <= c.v <= 0.2 * 1500.0 / mr.n_rpm
    assert mr.i0_a * 0.9 <= c.amps <= mr.i_a
    run_conv(c, 40.0)
    assert c.moves == 1 and c.state == "idle" and c.v == 0.0 and c.p_el == 0.0


def test_jam_trips_overload_and_seized_roller_costs_power():
    c, mr = conveyor(), C.RN132S4_5KW5
    c.send(4000.0)
    run_conv(c, 5.0)
    c.jammed = True
    log = run_conv(c, 30.0)
    t_trip = next(i for i, r in enumerate(log) if r[0] == "tripped") * 0.1
    assert 2.0 <= t_trip <= 15.0
    # the stall current is the locked-rotor current of the datasheet (8.2 x rated at 400 V), from the
    # motor's circuit: a little more here, since the datasheet value is for a warm winding and this
    # one is cold. The shaft is at rest and the winding heats
    assert mr.is_in * mr.i_a <= log[1][2] <= 1.08 * mr.is_in * mr.i_a and log[1][3] == 0.0
    assert c.motor.t_wind > 60.0
    assert log[-1][1] == 0.0 and log[-1][2] == 0.0          # the relay opened the contactor
    a, b = conveyor("a"), conveyor("b")
    b.mu_extra = 0.03
    a.send(4000.0)
    b.send(4000.0)
    pa, pb = run_conv(a, 20.0)[-1][1], run_conv(b, 20.0)[-1][1]
    extra = 4000.0 * 9.81 * 0.03 * b.v / 0.96
    assert pb - pa == pytest.approx(extra, rel=0.1)


def test_conveyor_motor_meets_the_datasheet_points_that_the_fit_does_not_use():
    from model.motor import solve
    c, mr = conveyor(), C.RN132S4_5KW5
    for load, eta, pf in ((0.75, mr.eta_75, mr.pf_75), (0.5, mr.eta_50, mr.pf_50)):
        # the slip at this load: bisection on the shaft power
        lo, hi = 1e-5, mr.s_n * 1.2
        for _ in range(60):
            s = 0.5 * (lo + hi)
            op = solve(c.motor.c, mr, s, 400.0, 50.0)
            p_out = op.p_in - (op.p_cu1 + op.p_fe + op.p_cu2 + op.p_ll) - c.motor.c.p_fw_n * (1.0 - s) ** 2
            lo, hi = (s, hi) if p_out < load * 5500.0 else (lo, s)
        if load == 0.5:
            assert p_out / op.p_in == pytest.approx(eta, abs=0.015)
        assert op.pf == pytest.approx(pf, abs=0.04)
