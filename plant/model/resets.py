"""The operator who resets a protection that has latched (2026-11-16, audit P-17).

Some protection states stay on until a person resets them: an overload relay, a high-temperature
trip, the low-gas switch of a burner, the brake monitor of a press, the gas fault of the plasma
cutter. Before this module nothing in a run reset them, so one short event (an air dip, a sag) took a
machine out to the end of the run. A real plant has an operator.

One rule for every latched state, no machine gets its own:
  - The operator can reset only when the cause is gone. Each machine says that itself
    (`cause_gone()`): the relay has cooled under its trip value, the oil or the element is under its
    trip temperature, the air or the gas pressure is back, the brake stops inside its limit.
  - From that moment the reset takes a handling time: a log-normal time with the mean RESET_MEAN_S
    and the coefficient of variation of all manual work (flow.HANDLING_CV). The operator walks to the
    machine, looks at it and resets it.
  - When the cause comes back in that time, the operator waits again.
A fault that stays on (a jam, a worn brake, a low gas supply) keeps its machine out, as before.

RESET_MEAN_S is a project choice: no time-study source was found. 300 s is the mean of the longer
manual tasks of flow.py (a plate onto the cutting table, a load hung on the carrier).

The operator draws from a stream of its own, and draws only when a state has latched. A run with no
latched state is the run it was before.
"""
import random

from .flow import handling_s

RESET_MEAN_S = 300.0


class Latch:
    """One latched state: `latched()`, `cause_gone()` and `reset()` of its machine."""
    __slots__ = ("name", "latched", "cause_gone", "reset", "left")

    def __init__(self, name, latched, cause_gone, reset):
        self.name, self.latched, self.cause_gone, self.reset = name, latched, cause_gone, reset
        self.left = None            # s to the reset, None: the operator is not at it


class ResetOperator:
    def __init__(self, seed=0, mean_s=RESET_MEAN_S):
        self.rng = random.Random(f"operator:{seed}")
        self.mean_s = mean_s
        self.latches = []
        self.resets = {}            # name -> count of resets (no list grows)

    def watch(self, machine, name=None):
        """Add a machine that has `latched`, `cause_gone` and `reset_latch`."""
        self.latches.append(Latch(name or machine.name, machine.latched, machine.cause_gone, machine.reset_latch))

    def step(self, dt):
        for lt in self.latches:
            if not lt.latched() or not lt.cause_gone():
                lt.left = None
                continue
            if lt.left is None:
                lt.left = handling_s(self.rng, self.mean_s)
            lt.left -= dt
            if lt.left <= 0.0:
                lt.reset()
                lt.left = None
                self.resets[lt.name] = self.resets.get(lt.name, 0) + 1
