"""Energy by machine state (ideas.md 21.3, step 4).

ISO 14955-3 assesses a machine by its operating states, and ISO 14955-4 covers the presses and the
punch of this plant. I could not read the state names of ISO 14955-1 (research_energy_methods.md,
section 10). The ledger uses the usual sequence off, standby, ready and processing (project choice):

- processing: the machine does its work (a bend, a stroke, a cut, a weld, a test, a wash).
- ready: the machine is on and waits (a hydraulic pump at idle pressure, a flywheel at speed, a
  compressor that runs unloaded, a CED line with hot tanks and no load).
- standby: on, in a low-power state. No machine model of this plant has one.
- off: the machine draws under OFF_KW (a stopped compressor, a conveyor at rest). With meter errors
  on, the ledger can prove this only over a run of still readings (ledger.py, audit EN-1).

The energy of each sample goes to the state of that sample. Energy in "ready" is the idle energy that
ISO 14955 and the idle-press literature treat as a saving candidate (a shutdown rule for long pauses).
A machine with no state tag gets "no state".
"""
OFF_KW = 0.05          # under this a machine draws nothing that a meter class 0.5S can resolve (project choice)

STATE_TAG = {
    "press-1": "press-1.phase", "lmp-1": "lmp-1.phase", "press-2": "press-2.state",
    "pierce-1": "pierce-1.state", "plasma-1": "plasma-1.state", "weld-1": "weld-1.state",
    "weld-2": "weld-2.state", "conveyor-1": "conveyor-1.state", "compressor-1": "compressor-1.state",
    "ced-1": "ced-1.stage", "washer-1": "washer-1.phase", "cold-1": "cold-1.state",
    "hot-1": "hot-1.state", "pallet-1": "pallet-1.state", "qa-scanner-1": "qa-scanner-1.state",
}

PROCESSING = {
    "press-1": {"approach", "bend", "hold", "decompress", "return"},
    "lmp-1": {"approach", "bend", "hold", "decompress", "return"},
    "press-2": {"stroke", "braking"},
    "pierce-1": {"pierce"},
    "plasma-1": {"cut"},
    "weld-1": {"weld"}, "weld-2": {"weld"},
    "conveyor-1": {"moving"},
    "compressor-1": {"loaded"},
    "ced-1": {"degrease", "rinse1", "phosphate", "rinse2", "ced", "uf"},
    "washer-1": {"spray", "dry"},
    "cold-1": {"test"},
    "hot-1": {"test"},
    "pallet-1": {"move"},
    "qa-scanner-1": {"run"},
}
OFF = {"compressor-1": {"stopped"}}
CLASSES = ("processing", "ready", "standby", "off", "no state")


def state_class(machine, state, kw):
    """The ISO 14955 class of one sample of a machine."""
    if kw is not None and kw < OFF_KW:
        return "off"
    if machine not in STATE_TAG or state is None:
        return "no state"
    if state in OFF.get(machine, ()):
        return "off"
    if state in PROCESSING.get(machine, ()):
        return "processing"
    return "ready"
