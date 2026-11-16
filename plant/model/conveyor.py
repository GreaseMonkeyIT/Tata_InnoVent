"""conveyor-1: a powered roller conveyor that moves weldments between the fabrication stations
(ideas.md 11.5).

Resistance of a roller conveyor (the rolling-resistance form of the drive-power formula, IOP Conf.
Ser. Mater. Sci. Eng. 393 012037): F = m g mu_r on a level line, mu_r = 0.01 to 0.02 for a steel load
on steel rollers (Pulseroller technical guide) plus the rollers' own drag. Power at the drive
shaft P = F v; through the gear unit (SEW R/F/K: 96 % for a 3-stage unit) to the motor.

Motor (2026-11-16, audit P-13): the induction motor model of motor.py, with the datasheet of a 5.5 kW
4-pole IE3 motor of frame 132S (catalog.py). The contactor starts it direct on line. The gear unit
gives the line speed at the motor's rated speed, so the line speed follows the motor speed, and the
load force comes to the motor shaft as a torque: T = F v_line / (w_motor eta_gear). The load's mass
adds its inertia at the shaft, m (v_line / w_motor)^2. The inertia of the gear unit and the rollers
is not in the model (no datasheet value).

A jam (F3) holds the load, so the shaft cannot turn: the motor's `locked` state. The stall current and
the heat then come from the motor's circuit, not from a formula. The class 10 overload relay
(protection.py) trips and opens the contactor. After a reset (resets.py) a load that is still on the
line goes on to its end.

Stop: a conveyor that puts a load at a place has a brakemotor. Its spring-applied brake sets when the
contactor opens and stops the shaft in less than one step, so the model puts the shaft at rest then
(the brake's stop time is not modelled).
"""
import math
from dataclasses import dataclass

from .motor import InductionMotor
from .protection import Overload

G = 9.81


@dataclass(frozen=True)
class ConveyorRating:
    eta_gear: float
    v_mps: float                # line speed at the motor's rated speed
    mu_r: float
    roller_drag_n: float        # empty-line drag
    source: str = ""


class Conveyor:
    IDLE, MOVING, TRIPPED = "idle", "moving", "tripped"

    def __init__(self, name, rating, motor_rating, length_m=12.0):
        self.name, self.r = name, rating
        self.length = length_m
        self.motor = InductionMotor(f"{name}-motor", motor_rating)
        self.w_n = motor_rating.n_rpm * math.pi / 30.0
        self.kv = rating.v_mps / self.w_n          # line speed per shaft speed, m per rad
        self.state = self.IDLE
        self.load_kg = 0.0
        self.x = 0.0
        self.v = 0.0
        self.mu_extra = 0.0            # fault: a seized roller bearing (more drag)
        self.jammed = False            # fault F3
        self.ol = Overload(motor_rating.i_a)
        self.p_el = self.amps = 0.0
        self.moves = 0

    def send(self, mass_kg):
        if self.state == self.IDLE:
            self.load_kg, self.x, self.state = mass_kg, 0.0, self.MOVING

    def force_n(self):
        """The resistance of the line with the present load, N."""
        return self.r.roller_drag_n + self.load_kg * G * (self.r.mu_r + self.mu_extra)

    def step(self, dt, v_ll, f_hz=50.0):
        mo = self.motor
        on = self.state == self.MOVING                         # the contactor
        mo.locked = self.jammed and on                         # a jam holds the load and so the shaft
        if not on:
            mo.w = 0.0                                         # the brake holds the shaft
        t_load = self.force_n() * self.kv / self.r.eta_gear
        # rolling resistance: a constant torque against the motion, brought in over the first 5 % of
        # the speed (the form the other machines use)
        load = lambda w, t=t_load: t * min(1.0, max(w, 0.0) / (0.05 * self.w_n))
        mo.step(dt, v_ll if on else 0.0, f_hz, load, j_load=self.load_kg * self.kv ** 2)
        self.v = max(0.0, mo.w) * self.kv
        if on:
            self.x += self.v * dt
            if self.x >= self.length:
                self.state, self.load_kg = self.IDLE, 0.0
                self.moves += 1
        self.p_el, self.amps = mo.p_in, mo.amps
        if self.ol.step(self.amps, dt) and self.state != self.TRIPPED:
            self.state = self.TRIPPED

    # the operator's reset (resets.py): the trip, the cause and the reset
    def latched(self):
        return self.state == self.TRIPPED

    def cause_gone(self):
        return not self.jammed and self.ol.cool()

    def reset_latch(self):
        """Close the relay. A load that is still on the line goes on to its end."""
        if self.state == self.TRIPPED:
            self.ol.reset()
            self.state = self.MOVING if self.load_kg > 0.0 else self.IDLE

    def tags(self):
        return {"current_a": self.amps, "power_kw": self.p_el / 1000.0, "speed_mps": self.v,
                "moves": self.moves, "state": self.state}

    def check(self):
        out = self.motor.check()
        w_sync = 4.0 * math.pi * 50.0 / self.motor.rating.poles
        if not 0.0 <= self.v <= self.kv * w_sync * 1.05:
            out.append(f"{self.name}: speed out of range")
        return out
