"""Cycle events of a machine that repeats on a fixed period (2026-11-16).

A machine's time is a sum of steps, so it is not exact: twelve steps of 0.1 s give 1.2000000000000002
or 1.1999999999999997. The test `t % period < dt` then finds an event one step early or late, and can
lose one. `periods` counts the whole periods in a time with a tolerance, so an event is in the same
step each cycle, and no event is lost. The tolerance is far below a step and far above the sum's
error. The rule does not depend on the step length, so a sub-step of the fault clock is safe.
"""

EVENT_EPS_S = 1e-9


def periods(t_s, period_s):
    """The count of whole periods in t_s."""
    return int((t_s + EVENT_EPS_S) // period_s)
