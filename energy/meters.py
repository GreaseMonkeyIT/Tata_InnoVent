"""The meters of the site, as the energy ledger reads them.

The plant gives energy registers (plant/model/meters.py): each load's feeder meter, the four LV cable
feeders, the incomer's tariff meter, the site gas meter and the diesel register of hot-1. It gives the
transformer losses, the compressed air and the cooling water as rates only. This file names every meter,
gives it a class and reads it.

| Meter | Tags | Class (project choice where marked) |
|---|---|---|
| tariff meter `incomer-1` | `energy_kwh`, `energy_export_kwh`, `energy_kvarh`, `energy_lead_kvarh`, `energy_kvah` | 0.5S, IEC 62053-22 (plant/model/meters.py) |
| feeder meters `feeder-a` to `feeder-d` | `energy_kwh` | 0.5S, IEC 62053-22 |
| load meters (one per load of a bus) | `<load>.energy_kwh`, `hot-1.energy_export_kwh` | 0.5S, IEC 62053-22 |
| gas meter `gas-1` | `volume_m3` | 1 % of reading (project choice) |
| diesel register `hot-1` | `fuel_l` | 0.5 % of reading (project choice) |
| totalizers (a register made from a rate) | `compressor-1.air_m3min`, `compressor-1.header_m3min`, `cool-1.<branch>_m3h`, `tr-x.loss_kw` | the flowmeter or the loss model; exact here |

A real register has a gain error inside its class, not a noise per reading. `Reader` draws the gain of
each meter once per factory (as plant/model/instruments.py draws a calibration bias) and rounds each
reading to the register resolution (0.01 of the unit, project choice). `exact=True` reads the plant's
own registers.
"""
import math
import random

KWH = "energy_kwh"
INCOMER = "incomer-1"
INCOMER_REGS = {"kwh": "energy_kwh", "kwh_export": "energy_export_kwh", "kvarh": "energy_kvarh",
                "kvarh_lead": "energy_lead_kvarh", "kvah": "energy_kvah"}
RESOLUTION = 0.01
CLASS_PCT = {"electric": 0.5, "gas": 1.0, "diesel": 0.5}

# Rates that the ledger integrates into a register (the unit of the rate per hour or per minute).
RATES = {
    "air_m3": ("compressor-1.air_m3min", 60.0),        # free air delivered (m3 per minute)
    "header_m3": ("compressor-1.header_m3min", 60.0),  # air that leaves the receiver
}


def topology(plant):
    """The site's network from a plant (not stepped): {bus: [load names]}, {feeder: bus},
    {transformer: [feeders]}, {load: feeder}. The load names are the tag prefixes of their meters."""
    from model.meters import load_name
    buses = {b.name: [load_name(ld) for ld in b.loads] for b in plant.net.buses()}
    feeders, trafos = {}, {}
    for br in plant.net.branches:
        if br.name.startswith("feeder-"):
            feeders[br.name] = br.child.name
        elif br.name.startswith("tr-"):
            trafos[br.name] = br.child.name
    lv_feeders = {tr: [f for f, bus in feeders.items()
                       if any(br.name == f and br.parent.name == lv for br in plant.net.branches)]
                  for tr, lv in trafos.items()}
    load_feeder = {}
    for f, bus in feeders.items():
        for ld in buses.get(bus, []):
            load_feeder[ld] = f
    for tr, lv in trafos.items():                  # loads on an LV main (the APFC panels): their transformer
        for ld in buses.get(lv, []):
            load_feeder[ld] = tr
    return {"buses": buses, "feeders": feeders, "transformers": lv_feeders, "load_feeder": load_feeder,
            "lv_mains": trafos}


def catalog(tags, topo):
    """The meters of a run from its tag names: {"incomer", "feeders", "loads", "gas", "diesel",
    "exports", "rates", "losses"}."""
    loads = sorted(ld for ld in topo["load_feeder"] if f"{ld}.{KWH}" in tags)
    return {
        "incomer": {k: f"{INCOMER}.{v}" for k, v in INCOMER_REGS.items() if f"{INCOMER}.{v}" in tags},
        "feeders": sorted(f for f in topo["feeders"] if f"{f}.{KWH}" in tags),
        "loads": loads,
        "exports": sorted(t.split(".")[0] for t in tags if t.endswith(".energy_export_kwh")
                          and not t.startswith(INCOMER)),
        "gas": "gas-1.volume_m3" if "gas-1.volume_m3" in tags else None,
        "diesel": "hot-1.fuel_l" if "hot-1.fuel_l" in tags else None,
        "rates": {k: v for k, v in RATES.items() if v[0] in tags},
        "cooling": sorted(t for t in tags if t.startswith("cool-1.") and t.endswith("_m3h")
                          and t != "cool-1.flow_m3h"),
        "losses": sorted(t for t in tags if t.startswith("tr-") and t.endswith((".load_loss_kw", ".no_load_loss_kw"))),
    }


def meter_kind(tag):
    if tag.startswith("gas-1."):
        return "gas"
    if tag.startswith("hot-1.fuel"):
        return "diesel"
    return "electric"


class Reader:
    """Reads registers as the site's meters show them: value x (1 + gain error), rounded to the
    register resolution. The gain error of a meter is drawn once per factory, uniform inside its class."""

    def __init__(self, factory_seed=0, exact=False, resolution=RESOLUTION):
        self.factory_seed = factory_seed
        self.exact = exact
        self.resolution = resolution
        self._gain = {}

    def gain(self, tag):
        g = self._gain.get(tag)
        if g is None:
            if self.exact:
                g = 1.0
            else:
                pct = CLASS_PCT[meter_kind(tag)]
                g = 1.0 + random.Random(f"meter:{self.factory_seed}:{tag}").uniform(-1.0, 1.0) * pct / 100.0
            self._gain[tag] = g
        return g

    def read(self, tag, values):
        """One register column as the meter shows it. A missing value stays None."""
        if self.exact:
            return [None if v is None or not math.isfinite(v) else float(v) for v in values]
        g, r = self.gain(tag), self.resolution
        return [None if v is None or not math.isfinite(v) else math.floor(v * g / r) * r for v in values]


REGISTER_SUFFIXES = (".energy_kwh", ".energy_export_kwh", ".energy_kvarh", ".energy_lead_kvarh", ".energy_kvah")


def ledger_tags(tags):
    """The plant tags that the ledger reads, from all the tags of a sample: the registers, the feeders'
    signed power, the rates it makes into registers, the losses, the production counters, the machine
    states, the outdoor dry bulb, and the condition signals of the maintenance plan (condition.tags). A meter reading system reads these from the meters, not from the
    engine's documents."""
    from . import condition as CD
    from . import ledger as L
    from . import states as ST
    want = set(L.COUNTERS.values()) | set(ST.STATE_TAG.values()) | {L.WEATHER, "gas-1.volume_m3", "hot-1.fuel_l"}
    want |= CD.tags()                           # the condition signals of the maintenance plan (condition.py)
    want |= {tag for tag, _ in RATES.values()}
    out = []
    for t in tags:
        if (t in want or t.endswith(REGISTER_SUFFIXES)
                or (t.startswith("feeder-") and t.endswith(".p_kw"))
                or (t.startswith("cool-1.") and t.endswith("_m3h") and t != "cool-1.flow_m3h")
                or (t.startswith("tr-") and t.endswith(("load_loss_kw", "no_load_loss_kw")))):
            out.append(t)
    return sorted(out)
