# Plant models (sim overhaul)

This folder holds the physics library of the plant sim overhaul (`ideas.md` sections 11.2 and 11.3).
Each module is one shared part model or one machine. Each model has its own verification tests in
`plant/tests/test_part_*.py` and `plant/tests/test_machine_*.py`.

Rules for every model:

- Each number comes from a cited source. A number with no source has the mark "project choice".
- A fault changes a physical parameter only. It never sets an output value.
- `check()` returns the physics violations of the present state. An empty list means sane.
- The tests compare the model with data that the fit or the calibration did not use.

Local copies of the datasheets are in `references/` (gitignored, see `references/INDEX.md`).

Run the tests from the repository root:

```
python -m pytest plant/tests/test_part_motor.py plant/tests/test_part_power.py plant/tests/test_part_heat.py plant/tests/test_part_pump.py -q
```

## Induction motor (`motor.py`)

The model is a double-cage equivalent circuit with leakage saturation, fitted to the datasheet
(method: Pedra et al., IEEE Trans. Energy Conversion 19(2), 2004). Each step solves the circuit in
steady state at the present slip. The shaft speed integrates the torque balance with an implicit
step. A two-mass thermal network (windings, body) gives the winding temperature.

Reference motor: ABB M3BP 180MLB 4, 22 kW, 4-pole, 400 V, 50 Hz, IE3, TEFC (IC411), design N.
Source: [ABB data sheet 3GBP182420-ADC](https://www.baldor.com/api/products/EMM18224-PPN/drawings/EMM18224-PPN_TECH), 2015-12-23.

### Sources

| Item | Source |
|---|---|
| Rated, part-load, starting and no-load data, weight, starting times | ABB data sheet 3GBP182420-ADC |
| Additional load losses: 2.5 % to 0.5 % of input at rated load, square of torque | [ABB TM018 on IEC 60034-2-1](https://library.e.abb.com/public/66734f08bb2145c3b357145589b92f53/TM018%20IEC%2060034-2-1%20Rev%20C%202009_lowres.pdf) |
| Effect of 90 % voltage | IEEE 141-1993, in [US DOE Motor Tip Sheet 9](https://www.energy.gov/sites/prod/files/2014/04/f15/motor_tip_sheet9.pdf), and [EASA](https://easa.com/resources/trade_press/effect-of-voltage-variation-on-induction-motor-characteristics) |
| Leakage split stator / rotor 0.4 / 0.6 (design B or N) | IEEE 112 practice, in [a university lab handout](https://engineering.purdue.edu/~dionysis/EE452/Lab12/Lab12.pdf) |
| Acceptance bands | IEC 60034-1 tolerances, as reproduced in [a manufacturer catalogue](https://www.kirloskaroilengines.com/documents/541738/e8c2ba11-ec76-fda5-41cf-4551a0f57349) |
| Leakage saturation at high current | Boldea and Nasar, *The Induction Machines Design Handbook* |
| Resistance against temperature (copper 234.5, aluminium 225) | IEC 60034-1 |

Project choices: the iron share of the fixed losses (2/3), the friction and windage shape, the
shape of the leakage saturation curve, the split of the rated rise between windings and body
(0.4), the standstill cooling of a TEFC motor (0.35 of rated).

### Verification (2026-10-08)

The fit uses the rated point, the 75 % load efficiency, the no-load current, the starting current,
torque and power factor, the breakdown torque and the two starting times. All other rows are checks
with data that the fit did not use.

| Quantity | Model | Reference | In the fit |
|---|---|---|---|
| Rated current, efficiency, power factor, speed | 41.5 A, 93.2 %, 0.820, 1480 rpm | 41.5 A, 93.3 %, 0.82, 1480 rpm | yes |
| 75 % load: current, efficiency, power factor | 32.6 A, 94.1 %, 0.780 | 32.5 A, 94.1 %, 0.78 | efficiency only |
| 50 % load: current, efficiency, power factor | 24.8 A, 94.4 %, 0.683 | 24.5 A, 94.1 %, 0.69 | no |
| No-load current | 16.6 A | 16.6 A | yes |
| Starting current, torque, power factor | 339 A, 2.82 TN, 0.454 | 340 A, 2.8 TN, 0.48 | yes |
| Breakdown torque | 3.10 TN | 3.1 TN | yes |
| 90 % voltage, rated load: current, slip, efficiency | +10.0 %, +29 %, -0.7 points | +5 to +11 %, +22 to +23 %, -1 to -3 % | no |
| 90 % voltage: starting current | -10.0 % | -10 to -12 % | no |
| V/f at 25 Hz, rated torque: slip speed, current | 20.8 rpm, 42.1 A | equal to 50 Hz (20.0 rpm, 41.5 A) | no |
| Rotor loss of a no-load start | within 5 % of 0.5 J w² | 0.5 J w² (textbook) | no |
| Energy balance over start, load and coast down | within 1 % | conservation | no |
| Winding rise at rated load | 80 K | 80 K (class B) | yes (calibration) |
| Locked rotor to the limit, cold and hot | 28.3 s, 15.2 s (limit 220 °C) | 27 s, 15 s maximum starting time | yes (calibration) |

Faults: bearing friction raises the current and lowers the speed. Blocked cooling raises the winding
temperature and leaves the current almost unchanged. Broken rotor bars raise the slip in proportion
to the cage resistance. A locked shaft draws the starting current and heats the windings to the limit
in the datasheet starting time.

### Known limits

- No harmonic torques: the torque at 300 rpm is 2.99 TN, the datasheet minimum is 2.1 TN. A start
  under heavy load is a little faster in the model than in a real motor.
- The slip rise at 90 % voltage (+29 %) is above the IEEE 141 value for standard motors (+22 %).
- No current sidebands from broken bars in the circuit, and no supply unbalance in the motor's own solve.
  Since 2026-10-28 the waveform bursts carry rotor sidebands at `sideband_db` (`bursts.py`) and the
  network has a negative sequence for a supply unbalance (`unbalance.py`), both outputs only.
- The fit takes about 15 s per rating. `fits.json` keeps each fit (tracked in git), so a container
  never refits. Raise `FIT_VERSION` in `motor.py` when the circuit or the fit changes.
- One step costs about 15 µs. Large steps (0.1 s) split into substeps: implicit on the stable
  slopes only, at most 2 % of synchronous speed per substep. On the stable slope the implicit step
  is solved to convergence with Newton iterations (2026-10-15). One linearization was not enough:
  after a sudden load drop the speed overshot synchronous speed, and press-1 seemed to generate
  (-10.7 kW at a 0.1 s step, -1.3 kW at 0.02 s). Now the result does not depend on the step size
  (`test_load_drop_with_a_large_step_does_not_overshoot_sync`).

## Power network (`power.py`)

A radial network: the 11 kV grid (a source EMF behind its fault impedance), the transformers, the
LV cable feeders, and the buses with their loads. Each tick a backward/forward sweep solves it with
the load powers of the tick. A load sees the new bus voltage in the next tick (one cycle at a 20 ms
tick). A grid dip changes the source EMF (IEC 61000-4-11 class 3 levels in `catalog.DIPS_CLASS3`).
The transformer temperatures follow the IEC 60076-7 exponential model (top oil, hot spot).

| Item | Value | Source |
|---|---|---|
| 11 kV fault level | 500 MVA, X/R 10 | MSEDCL 5/10 MVA transformer specification 2019 (fault level); X/R project choice |
| TR-1, 630 kVA 11/0.433 kV Dyn11 (fab bay, utilities) | uk 4.5 %, level 2 totals 1745 W at 50 %, 4850 W at 100 % | IS 1180-1:2014 A4 level 2 table, [BIS summary](https://www.bis.gov.in/wp-content/uploads/2022/04/Transformers-_compressed.pdf), page 3 |
| TR-2, 315 kVA (assembly bay, office) | uk 4.5 %, 955 W at 50 %, 2750 W at 100 % | same |
| Any other IS 1180 rating, 250 to 2500 kVA | `catalog.is1180_level2(kva)` | same table |
| Temperature rises | top oil 40 K, winding 45 K | IS 1180 |
| Thermal model constants | oil 180 min, winding 4 min, x 0.8, y 1.6, H 1.1 | IEC 60076-7 values as cited by arXiv 1906.01570 |
| LV feeder cable | 3.5C 300 mm² Al XLPE: 0.129 + j0.0703 Ω/km, 452 A | [Polycab LT catalogue](https://cms.polycab.com/media/cxibmmjk/final_lt-cable-catalog_v9_ord-10054.pdf) |

Project choices: the no-load current (1 %, IS 1180 allows 2 %), the average oil rise (0.8 of the
top-oil rise), the 11 kV X/R, the cable lengths, the ambient air of the yard (35 °C).

Transformer sizes (2026-10-15). The first full-plant run loaded the old 2000 and 1600 kVA units at
6 to 16 %, and the site exported power when the hot test fed back. The site is now one shop with
its building services (`building.py`), and a 24 h load study of the whole shop sized the
transformers (with the APFC panels below): TR-1 mean 373 kVA, 15 min maximum demand 396 kVA, 1 s
peak 511 kVA; TR-2 mean 122 kVA, maximum demand 159 kVA, peak 288 kVA. The rule is the conventional one: the smallest
IS 1180 standard rating with the 15 min maximum demand at most 80 % of the rating and no overload,
not even for a second. Distribution transformers have their best efficiency near 50 % load (BIS:
designed for maximum efficiency at lower loads; US DOE buyer's guide: optimised at 50 % load
factor). Result: TR-1 630 kVA (mean 59 %; 500 kVA would peak at 102 %), TR-2 315 kVA
(mean 39 %; 250 kVA would peak at 115 %). The tests in `test_part_power.py` still use 2000 and
1600 kVA units: they check the network model, not the shop.

A factory does not export power: no export permit, and a reverse-power relay (ANSI 32) at the
incomer would trip. `UtilitiesPlant.check()` flags any export. hot-1's regenerative dyno has an
export limiter: it feeds back at most what keeps 20 kW of import at the incomer, and its braking
resistor takes the rest (the usual fallback at a site without an export permit). The 20 kW margin
is a project choice.

Power factor correction (2026-10-15). Without it the site ran at a median power factor of 0.84
(0.55 at the lowest). Indian tariffs penalise that: KSEB HT industry from 0.95 down (doubled under
0.90), MERC under 0.90, both with an incentive above 0.95. So each LV main has an APFC panel
(`power.Apfc`): LV-1 6 × 25 kVAr, LV-2 4 × 25 kVAr at 440 V, sized by Q_c = P (tan phi1 - tan phi2)
from the shop's own load. The controller targets 0.98 lagging, switches one step per 30 s, never
runs a main far leading, and keeps a removed step out for 180 s (IEC 60831-1: discharge to 75 V
within 3 min). The billing power factor (kWh / kVAh, the MSEDCL method) is then above 0.95. The
instantaneous power factor still dips while hot-1 feeds back, as on a real site: the real power
at the incomer falls and the reactive power of the transformers and motors stays.

A drive that feeds power back still draws reactive power: `KwLoad` now gives Q = |P| tan(phi).
Before the fix, Q = P tan(phi) made the regenerating dyno a capacitor. hot-1's drive has an active
front end at a power factor of 0.99 (project choice).

Verification (2026-10-08, `test_part_power.py`):

| Check | Model | Reference |
|---|---|---|
| Regulation at rated current, PF 0.8 | equal to the IEC 60076-1 formula (4.33 %) | IEC 60076-1 |
| Power balance, grid to loads | exact (1e-6) | conservation |
| LV bus fault current, TR-1 | 40.1 kA | 42.7 kA on an infinite grid (I_N / uk) |
| Grid dip to 70 % | both lines dip together, 0.62 to 0.70 at the MCC | common mode (ideas.md 11.8) |
| Four 22 kW DOL starts on TR-1 | TR-1 MCC dips 1 to 8 %, TR-2 under 0.15 of that | separate transformers isolate the lines |
| Top oil and hot spot at rated load | 40 K and 54.3 K rise, 63 % of the oil rise after tau_o | IEC 60076-7 |

## Heat exchanger and thermal mass (`heat.py`)

Counterflow effectiveness-NTU (Incropera and DeWitt, chapter 11), UA set from one rated duty,
film coefficients with flow^0.8 (Dittus-Boelter), fouling as an extra resistance. Checks: the
textbook limits of the effectiveness, the rated duty, the energy balance, the effects of flow,
fouling and inlet temperature, no heat from cold to hot (`test_part_heat.py`).

## Centrifugal pump (`pump.py`)

Pump curve through the shut-off head and the rated point, efficiency curve with its best point at
the rated flow, operating point on a static-plus-friction system curve. Checks: the affinity laws
(Q ~ n, H ~ n², P ~ n³), the operating point on both curves, wear and throttling effects, zero flow
above the shut-off head (`test_part_pump.py`).

## Cooling loop (`cooling.py`)

The closed process-water loop cool-1: the pump against the loop resistance, the users in parallel
branches (flow shares 1/sqrt(k)), two lumped water masses (supply and return header), and the
chiller between them. Checks (`test_part_cooling.py`): the flow split and the operating point,
a closed valve sends its flow to the other branches, the energy balance, the warming rate when the
users exceed the chiller, and the flow of a worn pump against the analytic solution.

## Protection (`protection.py`)

The IEC 60947-4-1 class 10 overload relay and the ANSI 27 undervoltage relay of the LOG-100 sim,
as shared parts (sources in SCENARIOS.md section 12).

## compressor-1 (`compressor.py`)

A fixed-speed, oil-injected, water-cooled screw compressor with load/unload control, auto stop,
a star-delta starter, a motor overload relay, the receiver and the header. The air end follows
polytropic compression (n = 1.3), the unloaded power falls with the sump blow-down, the oil cooler
is an effectiveness-NTU exchanger behind a thermostatic by-pass valve, and the aftercooler heat goes
to the same water.

Reference machine: Atlas Copco GA 37 W, 7.5 bar variant, on an ABB M3BP 225SMA 4, 37 kW IE3 motor
([ABB data sheet 3GBP222210-ADC](https://www.baldor.com/api/products/EMM22374-PPN/drawings/EMM22374-PPN_TECH)).

| Item | Value | Source |
|---|---|---|
| FAD at 7.0 bar(e) | 116 l/s (ISO 1217 Annex C) | Atlas Copco GA 30-90 leaflet |
| Electrical input at 7.0 bar(e), water-cooled | 40.8 kW | GA 30/37/45 instruction book 2920 1163 04 |
| Unloading, nominal working pressure, safety valve | 7.5, 7.0, 8.5 bar(e) | instruction book |
| Star-delta changeover | 10 s after the start | instruction book |
| Oil by-pass valve | all oil through the cooler at about 55 °C | instruction book |
| Overload relay setting | 42 A in the phase circuit (72.7 A line) | instruction book |
| Unloaded input | 24.9 % of loaded | CAGI sheet GA 37 water-cooled 100 psig |
| Blow-down | about 40 s | US DOE compressed air sourcebook v3, p. 39 |
| Heat split | 76 % oil cooler, 15 % aftercooler, 5 % motor | Kaeser CSD brochure |
| Receiver | 1.5 m³ by V = 0.25 Qc P1 / (fmax dP) | instruction book formula |

Project choices: element shutdown 120 °C, 6 starts per hour (Compressed Air Challenge: size for
6 to 8), auto stop after 10 min unloaded, 0.5 m³ of header pipework, the cooling water flow
(0.9 kg/s, a 10 K rise), the oil flow (1.0 kg/s, for the 70 to 75 °C element outlet), the shaft
power 37.9 kW (calibrated to the 40.8 kW input on the fitted motor).

Verification (2026-10-08, `test_machine_compressor.py`, 11 checks):

| Check | Model | Reference |
|---|---|---|
| Input, FAD, specific power at 7.0 bar(e) | 40.8 kW, 116.3 l/s, 5.85 kW per m³/min | 40.8 kW, 116 l/s, 5.86 |
| Power against pressure | +7.6 % per bar | DOE: +1 % per 2 psi (about +7 % per bar) |
| Unloaded input after blow-down | 25 % of loaded, 90 % of the fall in 15 to 45 s | CAGI 24.9 %, DOE about 40 s |
| Power at 50 % capacity (1.6 gal/cfm storage) | between 74 and 90 % | DOE curves: 87 % (1 gal/cfm), 76 % (3 gal/cfm) |
| Star-delta start | star current about 1/3 of DOL, delta at 10 s, then loaded | star-delta practice, instruction book |
| Header band and start limit over 3 h | inside 6.9 to 7.5 bar(e), at most 6 starts per hour | controller settings |
| Heat to water, element outlet, water rise | 0.96 of shaft power, 70.8 °C, 10.0 K | Kaeser 0.95, book 70 to 75 °C |
| Warmer water | no change while the cooler has capacity, then the element rises; lost water flow trips it | thermostatic by-pass valve, element shutdown |
| Failed-low transducer (F7) | stays loaded, holds the 8.5 bar safety valve, motor at 75.6 A (relay 72.7 A, class 10 does not trip at 1.04 x) | emergent |
| Leak (F6), clogged intake filter | more loaded time; less delivery | DOE leak practice |
| Air mass balance over 1 h | exact (1e-3) | conservation |

## chiller-1 (`chiller.py`)

An air-cooled screw chiller behind a three-way tempering valve. The process loop runs at about
27 °C (above the dew point of a humid plant), but an air-cooled chiller leaves water at 15 °C at
most. The valve mixes chilled water into the process return to hold the process supply. Capacity
and compressor power come from the manufacturer's table (leaving water against ambient air),
held at the table's leaving-water edge (the compressor envelope). Part load, the minimum step,
the anti-recycle timer, a class 10 overload relay and ANSI 27 undervoltage complete it.
Condenser fouling (F9) acts as a hotter day.

Reference machine: Daikin EWAD190AJYNN, R-134a, 2 single-screw compressors, 2 circuits.

| Item | Value | Source |
|---|---|---|
| Capacity and compressor input, LWT 4 to 15 °C, ambient 25 to 44 °C | 184.0 kW / 76.7 kW at 7 °C and 35 °C; 222.5 / 85.4 kW at 14 °C and 35 °C | [Daikin EWAD190-280AJYNN capacity tables](https://www.daikin.es/content/dam/MDM/TechnicalDrawings/AppliedSystems/EN/EWAD190-280AJYNN_capcool_EN.pdf) |
| Minimum capacity, max running current, PF | 12.5 %, 178.2 A, 0.86 | Daikin IOM, table 18 |
| Start-to-start, minimum off | 600 s, 180 s | Daikin control panel manual D-EOMCP00104-14EN, 6.6 |
| Chiller setpoint range | 4 to 14 °C (the model runs at 14 °C) | same manual |
| Part load at constant conditions | P / P_full = PLR (1 + 0.053 (1 - PLR)) | derived: the ESEER / EER ratio of the EWAD-D-SR 190 (2.91 / 2.28) with this table's ambient relief |

Project choices: the tempering arrangement and the 27 °C process supply, the condenser fans
(6 kW), the evaporator design flow (5 K rise), the plant ambient.

Verification (2026-10-08, `test_machine_chiller.py`, 6 checks): the table points; a 44 °C day
takes more than 20 % of the capacity at 14 °C; the valve holds 27 °C on the loop under capacity
with a COP between 2 and 6; above capacity the valve opens fully, the chiller's leaving water
rises and the loop warms past 29 °C in an hour; an undervoltage stop waits out the start-to-start
timer; condenser fouling costs capacity and more than 5 % power at the same load.

Decided 2026-10-08 (the operator: the conventional choice): cool-1 uses a cooling tower with a
plate heat exchanger (below). chiller-1 stays as a part, and the plant can still run on it
(`UtilitiesPlant(cooling="chiller")`).

## Measurement (`sensors.py`)

Each instrument draws its own fixed error inside its accuracy class, adds a small noise, rounds to
its resolution and holds between samples. Faults: drift, stuck. Classes: Pt100 RTD IEC 60751
class B ±(0.3 + 0.005|t|) °C and class A; current transformer class 0.5S (Schneider Electric FAQ
FA243581 on IEC 61869-2); pressure transmitter 0.25 % of span (project choice). Checks in
`test_part_sensors.py`.

## Fuel gas (`gas.py`)

The utility line, a pressure regulator with droop and a minimum differential, the header, and the
burners (orifice flow with the square root of pressure, heat = flow × LHV × efficiency, a
low-gas-pressure switch that locks out until a reset, as EN 746-2 and NFPA 86 require). Checks in
`test_part_gas.py` with test values. The sourced plant values follow with furnace-1.

## Utilities plant (`plant.py`)

Since 2026-10-15 the plant is the whole site: the utilities, the truck frame line (below), the
engine assembly line and the building. The frame line replaced the excavator boom line on the
operator's word: furnace-1 and cnc-1 left the plant, and their models stay in this folder as parts.
TR-1 is 800 kVA and the APFC panels are 400 and 200 kVAr: the same rules as before, applied to a
new load study (`plant/load_study.py`, see "Plant verification"). The machine heat branch on cool-1
has no placeholder load any more (`machine_heat_w` defaults to 0 and stays as a stress-test knob).
`weather="site"` drives the plant from the site weather and `flow=True` (default) runs the material
flow. The tests run with `weather="fixed"` (35 °C, the 1 % wet bulb), as before.

The text below is the phase 1 description (2026-10-08).

The supply, compressor-1, chiller-1 and cool-1 wired together (ideas.md 13.1, phase 1 item 6):
incomer-1 → MV bus → TR-1 (630 kVA) → psu-a, psu-b; TR-2 (315 kVA) → psu-c, psu-d. compressor-1,
chiller-1, the loop pump and the fab bay services are on psu-b (two cable runs). The cranes and the
fume extractors are on psu-a with the fab line. The assembly bay services and the office block are
on psu-d. The plant has a time of day (`t_day0_h`, default 08:00) for the office schedule, a seed
for every random draw, and material batches (`material_spread`, default on): press-1 plate and
press-2 blank change every 40 bends or 200 blanks, inside S355J2 (UTS 470 to 630 MPa) and EN 10029
class A (-0.5 / +1.2 mm for 8 to 15 mm plate). press-1 is on psu-a, its oil cooler a loop branch that its
thermostatic valve opens and closes. Each tick: the network solves with the last loads, the machines
step on their bus voltage and their branch water, the loop takes their heat. Placeholders until
the machines exist: one heat branch for the line machines, and the loop pump drive (90 %
efficiency, PF 0.85).

Network rules added for the plant: below 0.7 pu a constant-power load acts as a constant
impedance (the usual load-model rule), and under 0.3 pu of source EMF the buses follow the source
(an interruption is not a load flow).

Verification (2026-10-08, `test_plant_utilities.py`, 6 checks):

| Check | Result |
|---|---|
| 2 h of normal running | MCC 430 to 433 V, loop supply 27.0 °C, compressor 6.9 to 7.5 bar(e), chiller COP about 2.4, about 750 times real time |
| Power balance at the incomer | exact (1e-6) |
| Design flows | pump 60 m³/h at 25 m, compressor branch 0.88 kg/s |
| F7 through the plant | compressor-1 stays loaded at 8.5 bar(e), more power and more heat into cool-1 |
| IEC 61000-4-11 class 3 dips | the chiller rides through the short and shallow dips. The 80 % dip for 5 s is a near miss that depends on the bus: with the APFC panel psu-b sits at 428 V and the dip leaves 343 V (it rides through); without the panel 424 V leaves 340 V less 0.5 V (its ANSI 27 stage stops it, then it restarts). The test checks the physics: a stop exactly when the bus is under 340 V for more than 2 s. |
| F11, a 70 % sag for 4 s | the chiller trips on undervoltage, waits 180 s off and 600 s start to start, the loop warms more than 1 K, then recovers to 27 °C |
| press-1 on psu-a | its bend current dips psu-a; psu-c on TR-2 moves less than 0.2 of that; the oil stays at 35 to 60 °C |

## press-1 (`press_brake.py`)

A CNC hydraulic press brake: the 37 kW motor at constant speed, a fixed-displacement pump, the
two cylinders on the ram, a relief valve, the oil tank, and a water-cooled oil cooler on cool-1
behind a thermostatic valve. The PLC runs the cycle: approach (gravity and prefill), bend, hold,
decompress, return, part handling. The bend pressure comes from the air-bending force of the
plate. Pump leakage follows the oil viscosity (ISO VG 46, ASTM D341), so hot oil bends slower and
makes more heat. Every hydraulic loss goes into the oil.

Reference machine: LVD PPEB 320/40 ([brochure 2021](https://www.lvdgroup.com/sites/default/files/uploads/downloads/PPEB_2021_EN.pdf)).

| Item | Value | Source |
|---|---|---|
| Force, length, stroke | 3200 kN, 4000 mm, 300 mm | LVD PPEB brochure |
| Approach, working, return speed | 120, 14, 130 mm/s | LVD PPEB brochure |
| Main motor, tank, maximum pressure | 37 kW, 400 l, 285 bar | LVD PPEB brochure |
| Cylinder area | 1123 cm² | derived: force / pressure |
| Annulus area | 0.105 of the bore | derived: the same pump flow gives 14 and 130 mm/s |
| Air-bending force | F = 1.42 UTS t² L / V | Durma tonnage rule |
| Plate | S355J2, UTS 510 MPa (470 to 630), 12 mm, 2.5 m, V = 120 mm | British Steel S355J2 sheet; V = 10 t (MetalForming chart) |
| Oil temperature | 35 to 60 °C, not above 70 °C | Durma maintenance notes |
| Oil viscosity | VG 46: 46 cSt at 40 °C, 6.8 cSt at 100 °C | ISO 3448 grade, ASTM D341 relation |

Project choices: ram mass (4 t), pump efficiencies (0.95 volumetric, 0.90 hydraulic-mechanical),
idle circulation (8 bar), guide friction (2 % of force), the water-cooled oil cooler (15 kW, valve
opens at 45 °C; LVD offers an air cooler), 25 s of part handling per bend, the force-penetration
shape.

Verification (2026-10-08, `test_machine_press.py`, 8 checks): the brochure speeds; the bend
pressure equals the air-bending force over the area (196 bar for 2173 kN); the VG 46 viscosity
points; hot oil (65 °C) bends slower than cool oil (40 °C); the oil heat balance; the oil stays
inside 35 to 60 °C with the cooler and trips at 70 °C without water; the idle current near the
motor's no-load current and the bend current under 1.2 x rated; ram guide friction (F1) raises the
bend and return pressures, pump wear (F2) slows the bend, a harder plate (F15) raises the bend
pressure with a healthy machine. One cycle is about 35 s; 30 min of press run in about 1 s.

Not yet: the press's small model (it needs the rhythm discovery of ideas.md 12.3 step 2 first,
because the press has no state signal like the compressor's load state).

## cool-1 cooling tower and plate exchanger (`cooling_tower.py`)

The conventional process cooling: an induced-draft counterflow cooling tower, and a gasketed plate
heat exchanger between the open tower water and the closed process loop. Merkel's equation on the
fill (4-point Chebyshev), KaV/L = C (L/G)^-0.6, C from the maker's rating; saturated air enthalpy
from the Magnus vapour pressure. The fans cycle on a basin thermostat (29 °C, off 1 K under it),
15 % natural draft with the fans stopped. Fill fouling (F9) lowers the characteristic.

| Item | Value | Source |
|---|---|---|
| Tower rating | 68 m³/h, 35.0 → 29.4 °C at 25.6 °C wet bulb, 2 fans 2.2 kW, 47,200 cfm | [EVAPCO AT catalog 331D](https://www.evapco.eu/sites/evapco.eu/files/inline-files/at_catalog_331d.pdf), AT 14-99 |
| Fill exponent | n = -0.6 (range -0.35 to -1.1, mostly -0.55 to -0.65) | SPX Marley TB-R61 |
| Approach against load, evaporation | approach grows with water flow at a fixed range; evaporation 0.00085 × 1.8 × flow × range | BEE guidebook chapter 7 |
| Site design wet bulb | 28.1 °C, 1 % (Jamshedpur) | ISHRAE / TMYx weather files, climate.onebuilding.org |
| Fill fouling | 18 % capability lost on a fouled film pack | Brentwood Industries |
| Plate exchanger | approach about 1 K, U about 6,000 W/m² K for water-water | Wessels Wesplate submittal, Alfa Laval |

Project choices: the basin set point (29 °C), the natural draft (15 %), the basin volume (6 m³),
the plate exchanger design point (250 kW, 1.4 K approach), the tower pump load (3.7 kW).

Verification (2026-10-08): `test_part_cooling_tower.py` (5 checks: the saturated enthalpy, the
rating reproduced to 0.02 K, the approach grows with load and follows the wet bulb and never goes
under it, fouling and a stopped fan, the plate exchanger design duty) and `test_plant_utilities.py`
(the process supply a few kelvin above the 28.1 °C wet bulb with the compressor and the press in
range; a wet bulb of 29.5 °C or fouled fill warms the loop).

## furnace-1 (`furnace.py`)

Not in the plant since 2026-10-15: a truck frame is not stress-relieved. The model stays as a part.

A gas-fired car-bottom stress-relieving furnace on the plant gas header: four zones along the car,
each with a 375 kW burner (gas.py), a PID on the firing, a chamber node and a share of the load. The
load takes heat by convection and radiation; steel heat capacity from EN 1993-1-2; the lining
loses heat to the room; the flue takes the rest of the gas heat by the DOE available-heat chart.
The program follows AWS D1.1 postweld heat treatment: load under 315 °C, heat at most 220 °C/h per
inch above 315 °C, hold at 595 to 650 °C for 1 h per 25 mm, cool at most 260 °C/h per inch with the
combustion air blower blowing ambient air (burners off), then the car comes out.

| Item | Value | Source |
|---|---|---|
| Program rates, hold, cool | as above | AWS D1.1 as given in the LANL welding standard GWS 1-08; ASME UCS-56 for the hold time |
| Steel heat capacity | 440 J/kg K at 20 °C, 760 at 600 °C | EN 1993-1-2, 3.4.1.2 |
| Available heat, natural gas, 10 % excess air | 63 % at 600 °C, 61 % at 650 °C, 55.6 % at 760 °C | US DOE process heating tip sheet 2 |
| Cooling air | 9.52 m³ air per m³ of methane plus 10 % excess | combustion chemistry |
| Furnace pattern | car-bottom, several zones, high-velocity burners, ceramic fibre, skin under 80 °C | Nutec Bickley, Pyradia, BHEL tender 2621200030 |

Project choices (no maker table found): 25 t of steel plus 6 t of car per batch, 4 zones of 375 kW,
150 m² of load surface, the lining loss (0.65 W/m² K), the chamber heat capacity, the convection
coefficient and the emissivity, the coupling between zones, the PID gains, the 15 kW blower.

Zone layout (2026-10-15). The first full-plant run showed four identical zones, which no real
furnace has. Each zone now has its own wall area from the 3.5 × 3.5 × 8.5 m chamber: the side
walls and the roof split evenly, and the end zones also carry an end wall (zone 1 the back wall,
zone 4 the door). A boom is heavier at its ends (the foot pin boss, the arm and cylinder bosses), so
zones 1 and 4 carry 30 % of the load mass each on 24 % of its surface (project choices). The end
zones lag in a heat-up. At the hold the zone controllers bring each zone to the setpoint, inside
the ±8 °C of API stress-relief furnace qualification (API annex M, as quoted on Scribd).

Verification (2026-10-08, `test_machine_furnace.py`, 7 checks): the steel heat capacity and the
available-heat points; the program inside the AWS heating and cooling rates, the hold inside 595 to
650 °C for at least 1 h with the zones within 85 K; the energy balance (gas heat = flue + lining +
load + chamber, to 1e-6); a flame failure in one zone makes it lag and lengthens the cycle; a low gas
supply (F10) locks the burners out; a leaking door seal costs gas; a thermocouple that reads 20 K
high leaves a cold spot (smaller than 20 K: the neighbouring zones heat it). One cycle (about 20 h,
about 500 m³ of gas for 25 t) simulates in under a second.

## cnc-1 (`cnc.py`)

Not in the plant since 2026-10-15: the frame line pierces its holes (pierce-1) and does not bore
them. The model stays as a part.

A horizontal boring mill machining the four pin bores of a boom (rough, semi-finish and finish
passes). Cutting power by the Sandvik boring formula Pc = vc ap fn kc / 60,000 with the Kienzle
kc = kc1 hm^-mc (S355 in Sandvik P1.1/P1.2: kc1 1,500 to 1,770, mc 0.25; the model uses 1,700). Flank
wear grows with cutting time and raises the power by 0.11 % per um (Kovalcik et al., MM Science
Journal 2020: +27 % at 244 um); the tool changes at the end of the pass that crosses VB 0.3 mm
(ISO 3685). The spindle drive is 22 kW continuous, 26 kW for 30 min, 3,383 N m, 2,500 rpm, 70 kVA
supply (DN Solutions DBC 130 II brochure). A VFD undervoltage trip (under 75 % for 50 ms, project
choice) gives the F11 path.

Project choices: the pass parameters (vc, ap, fn, bore sizes), the wear rate (about 60 min of
cutting per insert), the 6 kW base load, the 0.85 drive efficiency, the load and tool-change times.
Verification (`test_machine_cnc_conveyor.py`): the formula, the +27 % at 244 um, tool changes with at
most one pass of wear over the limit, a broken tool falls to the air-cut level, a 70 % sag trips the
drive.

## conveyor-1 (`conveyor.py`)

A powered roller conveyor moving weldments between stations: F = drag + m g mu_r, mu_r 0.015 for
steel on steel rollers (Pulseroller guide: 0.01 to 0.02), through an SEW 3-stage gear unit (96 %).

Since 2026-11-16 (audit P-13) the drive is the induction motor model of `motor.py`, started direct on
line. Before that, the conveyor had an efficiency table, and a jam set the current to 7 x rated by a
formula. That broke the fault rule (a fault never sets an output value). Now a jam (F3) sets the
motor's `locked` state: the shaft is at rest, the stall current and the winding heat come from the
motor's circuit, and the class 10 relay trips and opens the contactor. A seized roller raises the
drag.

| Motor value | Datasheet | Source |
|---|---|---|
| Output, speed, current | 5.5 kW, 1475 rpm, 10.5 A at 400 V delta, 50 Hz | Regal Rexnord (Rotor nl) 6RN132S04E30, datasheet V2.07 (2023-01-19), https://media.marathonelectric.com/images/d120001/medias/docus/572/Article_6RN132S04E30U463041_DataPack_9.pdf |
| Efficiency at 100 / 75 / 50 % load | 89.6 / 89.6 / 88.6 % (IE3) | the same |
| Power factor at 100 / 75 / 50 % load | 0.84 / 0.80 / 0.71 | the same |
| Locked rotor | 8.2 x current, 2.8 x torque | the same |
| Breakdown torque, pull-up torque | 3.9 x, 2.2 x | the same |
| No-load current, inertia, weight | 4.4 A, 0.046 kg m2, 75 kg | the same |

The earlier text named an SEW DRN132S4 for its efficiency points (SEW addendum 30589460: 89.6 % at
full load). That addendum does not give the starting data that the motor model needs, so the
datasheet of a motor of the same size and class replaced it.

The gear unit gives the line speed (0.2 m/s) at the motor's rated speed, so a light load runs a
little faster (0.203 m/s). The load's mass adds its inertia at the shaft. The motor is a brakemotor:
when the contactor opens, the brake stops the shaft in less than one step (the stop time is not
modelled). The inertia of the gear unit and the rollers is not modelled. Project choices: speed
0.2 m/s, 12 m length, 300 N empty drag.

Verification (`test_machine_cnc_conveyor.py`): the shaft power for a 5 t weldment from the formula and
the current between the no-load and the rated value, the stall current of a jam equal to the
datasheet's locked-rotor current and the trip in 2 to 15 s, a seized roller's extra shaft power, and
the datasheet's part-load points that the fit does not use.

## press-2 (`mech_press.py`)

A mechanical punching press with a flywheel and a pneumatic clutch-brake on a high-slip motor: each
stroke takes the clutch engagement energy (twice the kinetic energy of the crank and slide) and the
punching work F t c out of the flywheel over the last 30 degrees of crank; the motor's slip rises and
it brings the flywheel back before the next stroke. Brake stopping-time monitor (OSHA 1910.217
(b)(14)); clutch air from the plant air header through a 4.5 bar pressure switch (F6 path).

| Item | Value | Source |
|---|---|---|
| Press | 2000 kN at 6 mm above BDC, 160 mm stroke, 35 to 70 spm, 15 kW, clutch air 0.5 MPa | Aida NC1 specification sheet 2021 |
| Flywheel slowdown per stroke | 10 to 15 % | The Fabricator, "Stamping 101" |
| Flywheel energy | 15.6 kJ to a 20 % slowdown | derived: a full-tonnage stroke (2000 kN x 6 mm) is the 15 % share |
| Motor | Wannan YH2-160L-4, 15 kW, 380 V 50 Hz, slip 8 %, 32.3 A, 82 %, PF 0.86, 5.5 x LRC, 2.6 x LRT | WNM YH2 catalog |
| High-slip convention | Design D: slip 5 % or more, locked-rotor torque 275 % or more | NEMA MG 1 1.19.1.4, 12.38.3 |

Project choices: breakdown torque 2.9 x, rotor inertia 0.10 kg m², 140 kg, flywheel 350 rpm, 40 spm,
crank and slide inertia 4 kg m², the 30-degree working angle, the blank (400 mm cut in 10 mm S355,
shear 400 MPa, c 0.5), brake stop 180 ms and monitor limit 220 ms.

Brake (2026-10-15). The stopping time was a fixed 180 ms. It now comes from the brake physics:
stopping time = valve and brake response (50 ms) + J w / T_brake. The brake torque gives 180 ms at
the rated flywheel speed. The friction scatters from stroke to stroke (1 sigma 2 %), and the
flywheel speed at the stop changes with the last stroke, so the stopping time moves as a real brake
monitor shows it. The response time and the scatter are project choices. A design N motor holds its speed
and draws about 4 x rated current at each stroke; the high-slip motor stays near 2 x.

Verification (2026-10-08, `test_machine_press2.py`, 5 checks): a normal stroke slows the flywheel
10 to 15 % (13.4 %) and it recovers before the next stroke, peak current under 3 x rated; low clutch
air blocks the strokes; a worn brake trips the monitor; bearing friction raises the idle current and
belt slip lowers the flywheel speed; a thicker blank deepens the slowdown with the same idle current.
In the plant: press-2 runs on psu-a with its clutch air from the plant header, and a large air leak
(F6) stops both press-2 and the plasma.

## Plasma consumables (`fab_stations.py`, 2026-10-17)

The electrode of plasma-1 (Hypertherm XPR300) wears with each start, and the arc voltage rises
0.01 V per start (project choice). The consumables are changed before the next plate when they
reach their life: 1,368 starts, or 1,368 x 20 s of arc time, whichever comes first. Hypertherm gives
1,368 cuts of 20 s on 20 mm mild steel at 300 A ("Reduce plasma cutting operating costs with
XPR300"). One cut is one start. The arc-time limit (for cuts longer than the test cut) and the
300 s change time are project choices. The state is `change` during the change. The CNC counts the
starts since the change (tag `electrode_starts`), and the plasma-1 node reads it as a PLC input.

The consumables are of any age when a plant run starts (`age`, drawn per seed from its own random
stream). Before this, every run started with new consumables and the arc voltage rose all day,
which no node input could explain.

## Engine assembly line, part 1 (`assembly.py`)

| Station | Model | Sources | Project choices |
|---|---|---|---|
| pallet-1 | roller pallet transfer, one engine per takt; a jam holds the transfers, the drives slip on their roller clutches | Bosch Rexroth TS 5 (6 m/min, SEW DRS71S4 0.37 kW per section, 300 kg pallets) | 8 sections, 3 m per station, takt 290 s (about 300 engines/day on 24 h) |
| tight-1 | snug + angle tightening, final torque scatter from the tool capability, controller mean/peak power, reset under 0.7 pu | Desoutter EAD280-260 (6 sigma under 8 %), CVI3 (1 kVA mean, 5 kW peak, 17 W standby) | 180 N m head bolts, 6 s per bolt pair, the 0.7 pu reset |
| washer-1 | 80 °C tank heat balance with heater, parts, losses; HP and LP spray pumps; dryer; a heater control fault holds the tank hotter (F13) | MecWash block line at an Indian truck maker (80 °C, 11 kW HP and 18.5 kW LP pumps, 8 min per block); StingRay 8473 (120 kW heater) | 2000 l tank, 15 kW dryer, 450 kg block, 400 W/K loss, the part leaves 15 K under the tank |
| leak-1 | pressure decay = leak (P_atm Q t / V) + the part cooling during the test (ideal gas, dP/P = dT/T, 0.34 % per K); low air means no fill | InterTech (12 l water jacket, 40 s); Cincinnati Test Systems (1.4 bar, 12 scc/min reject); ATEQ F620 (supply 1 to 2 bar over test) | 15 s settle, 25 s test, 500 Pa reject, part cooling rate |

Per-part realism (2026-10-15). The first full-plant run showed values that never moved: the washer
tank at exactly 80.000 °C, every engine with the same cold-test torque, every part perfectly tight.

- washer-1: an on/off thermostat with a 2 K band (on at 78 °C, off at 80 °C: project choice), so
  the tank and the part-out temperature cycle as a real heater does.
- leak-1: each part has its own small leak, log-normal with a median of 1 scc/min and a geometric
  spread of 2, and 0.5 % of the parts are porosity leakers at 15 to 60 scc/min. No published
  production reject rate was found, so these are project choices. `leak_sccm` stays as the fault
  (a leak in every part, for example a worn fixture seal).
- cold-1: each engine has its own friction, 1 sigma 3 % (project choice: no published production
  spread found). It stays well inside the ±20 % reject band.
- leak-1, cold-1 and hot-1 now have `tags()`: the last result, the verdict, the count and the
  rejects. The plant tags include every assembly station.

Verification (2026-10-08, `test_machine_assembly.py`, 4 checks): the leak decay from the formula; a
tight part 30 K warm fails (the F13 false reject) and a tight part at room temperature passes; low
air gives no fill; the washer tank at 80 °C and a 10 K control offset leaves the block more than 7 K
warmer; 3 sigma torque scatter under 4 % and a worn socket more than 2.5 x wider; a dip resets the
nutrunner controller; one engine per takt and a jam holds the line.

### Test stands (`assembly.py`: ColdTest, HotTest)

| Stand | Model | Sources | Project choices |
|---|---|---|---|
| cold-1 | the unfired engine turned at 500 rpm for 120 s; torque = motored FMEP x displacement / 4 pi; a tight bearing (F16, a product fault) raises it; reject outside +-20 % of the reference; non-regenerative drive (brake resistor) | Heywood motored-friction correlation; SciELO diesel plant study (80 to 1,000 rpm, 2 min); Siemens test stand whitepaper; US 9863847 (+-20 %) | the test speed, the drive efficiency 0.9 |
| hot-1 | the fired engine through idle, 25/50/75 %, rated, idle against a regenerative AC dyno; heat to coolant and exhaust; the dyno feeds the brake power back (a negative load on psu-c); a dyno trip (F12) stops it at once | Cummins CFP9E-F85 (QSL9: 306 kW, 89.1 l/h, 145 kW coolant, 36 kW room); Horiba Dynas3 HT 350; Detroit Diesel hot-test points; Gao 2019 (more coolant share at low load) | part-load efficiency and coolant-share shapes, regeneration 0.90, 5 kW cell services |

Verification (`test_machine_assembly.py`, 2 more checks): the cold-test reference torque from the
correlation, healthy engines pass and a 35 % tight bearing fails; at rated load the hot test gives
306 kW brake and the spec sheet's 145 kW to coolant, feeds back more than 250 kW, a larger coolant
share at 25 % load, and a dyno trip turns the cell into a small positive load.

In the plant (`test_assembly_line_on_tr2_with_f12_and_f13`): the whole assembly line runs on TR-2
(psu-c), the hot test's engine coolant and cnc-1's spindle heat go onto cool-1 (the placeholder heat for
the machines still without a branch fell from 120 to 40 kW), each washed block is leak-tested after its
transfer (two stations with blow-off air halve its excess temperature: a project choice; without it
every block failed, as real lines know, which is why they cool the block first). A dyno trip (F12)
raises TR-2's load by more than 250 kW at once; a washer that runs 15 K hot (F13) turns tight blocks
into leak-test rejects. Checks that study the utilities or the fabrication line alone build the plant
with `with_assembly=False`, so psu-c and the loop carry no assembly load.

## Building services (`building.py`)

Every real factory has loads besides its machines. Without them the site load was too low for its
transformers, and the site exported power (ideas.md 17.5). The site is one shop with two bays and an
office block (operator, 2026-10-15). Sizes are project choices: fab bay 30 × 120 m with 12 m to the
eaves, assembly bay 24 × 80 m, 8 m high, office block 800 m².

| Load | Model | Source |
|---|---|---|
| Lighting | power density × floor area. Shop 8.8 W/m², always on (three shifts). Office 6.9 W/m², office hours, 10 % outside them. | 2021 IECC building area method (energycodes.gov LPD update, Washington state code table). ECBC 2017 values not found. |
| Roof ventilation | 8 air changes per hour in the fab bay, 6 in the assembly bay. Fans of the HTTI-100-4T class (7.5 kW, 56,700 m³/h) at 80 % of their free-air flow: 8 fans and 2 fans. | OHS (8 to 10 in a welding area), general ventilation 6 to 8; Sodeca HTTI table |
| Make-up air | evaporative air washers supply the extracted air: fan power Q dp / eta (145 Pa, eta 0.6) and a 0.37 kW pump per 51,000 m³/h unit. On at 30 °C and above. | L&T-SuFin air washer listing; efficiency and switch point project choices |
| Fume extraction | one 4 kW, 4,000 m³/h central extractor per robotic welding cell, while the cell runs | IperJet DF6 |
| EOT cranes | two 15 t cranes: hoist 32.5 kW electrical at the rated load, scaled by the lifted mass; long travel 11 kW and cross travel 5.5 kW at half load. A lift of 1 to 4 t every 6 min. | 15 t crane motor calculation; BHEL crane specification; cycle project choices |
| Office | plug loads 8.07 W/m² in office hours (30 % outside); air conditioning: 175 W/m² design cooling × part load over the ISEER outdoor range of 24 to 43 °C, divided by an EER of 3.5; 10 kW of cooling always on for the control room and the server room | ASHRAE AEDG medium office; Indian planning range 150 to 200 W/m²; EER project choice (no VRF value found) |

Power factors (project choices): LED lighting 0.95, fan motors 0.85, inverter air conditioning
0.95, plug loads 0.90, crane drives 0.95. Faults (parameters only): roof fans out of service, air
washer pad fouling, a clogged fume filter, hoist drag, an air conditioner losing EER.

Verification (`test_plant_site.py`): the fan counts and powers from the formulas, the office load
by day and by night, the crane lifts, the air washer thermostat, no export at night at the hot
test's rated stage (also on a 25 °C night, when the air washers stay off and the export limiter
must act), the transformer loading of the shop, the furnace zones, the washer band, the press-2
brake times, the material batches, and the leak and cold tests per part.

## Truck frame line (`frame_line.py`, `press_brake.py` as lmp-1)

The product (operator, 2026-10-15): a riveted heavy-truck ladder frame, as a frame factory such as
Tata Motors Jamshedpur makes it (its plant profile lists a 5,000 t press, CNC punching and CED
painting). The order of work is the one of the frame maker Press Kogyo: the side member plate is
pierced, formed into a U channel on a 5,000 t press, and painted as parts (medium and heavy
trucks). Then the side and cross members are joined into a ladder, mainly with rivets and bolts.

| Station | Model | Main numbers | Source |
|---|---|---|---|
| Side member | S500MC, 8 mm, 9.0 m, 300 × 90 mm channel, 271 kg, 8.64 m² | UTS 550 to 700 MPa; a frame comes to about 840 kg | EN 10149-2 (Salzgitter sheet); Press Kogyo frame sizes (heavy cargo 840 to 940 kg) |
| pierce-1 | CNC hydraulic punch, 450 kN head, ABB 22 kW unit | F = π d t τ, τ = 0.8 UTS: 214 kN for a 17 mm hole; 1.2 s a hit; 250 to 400 holes a member | Peddinghaus Forax 450 listing; Cole-Tuve line cycle; Hörmann Automotive (up to 800 holes, the bottleneck) |
| lmp-1 | 5,000 t hydraulic press, 2 × ABB 160 kW | 6.5 mm/s working, 360 mm/s approach, 640 l/min at 300 bar; U forming 1,300 t | Schuler SHP 50000 listings; ABB catalogue 9AKK106128 |
| ced-1 | degrease, phosphate, CED, cure oven; chiller-1 on the bath | bath 30 °C, 300 V, 135 s, 20 mg/C, 20 µm; phosphate 50 °C for 120 s; oven 200 °C for 20 min | CED patents; SciELO phosphating study |
| rivet-1 | hydraulic riveting, two tools | 120 fasteners a frame, 150 kN, 4 s a swage | Hydac riveting systems (up to 500 kN for truck frames); Huck-Fit metric sizes |

Project choices (no maker data found): the punch's stroke, life and wear force, the press's system
pressure, slide mass and tank, the CED tank sizes, burners, losses, film thickness and density,
the degrease temperature, the rinse and hoist times, the oven setpoint, the fastener count and
force. Each is marked in `catalog.py`.

The return area of lmp-1 comes from its return force (slide and guide friction at half the system
pressure), so the return runs at about 125 mm/s. The listing's 234 mm/s needs a prefill or
accumulator circuit that the model does not have.

Verification (2026-10-15, `test_machine_frame_line.py`, 9 checks): the 160 kW motor fit meets its
catalogue current and power factor; the punch force from the shear formula and its wear gain; a
punch change at the punch's life; F4 (a three times faster wear) gives three times the wear and a
higher force; the U forming force and pressure inside the 5,000 t press; the CED charge per load
(95 % of film mass / yield in three time constants), the bath within 2 K of its setpoint, the tanks
at their setpoints; two riveting tools finish a frame in 120 / 2 × 4 s; the wet bulb against the
psychrometric chart; the handling times with their stated mean and CV.

## Site weather (`weather.py`)

Hourly dry bulb, humidity and pressure for Jamshedpur (22.80 N, 86.18 E) from NASA POWER (MERRA-2,
public domain), 2025. The wet bulb comes from the ASHRAE psychrometric equations (Fundamentals 2017,
ch. 1), solved by bisection. `day_of_year` sets the day of the year of a plant run. Without it, the
seed picks the day, so the seeds cover the seasons. `eval/nodes.py` gives each split its own days
(`eval/README.md`). 2025: dry bulb 5.8 to 43.5 °C (mean daily range 11.2 K), wet bulb 5.0 to 27.8 °C, 1 %
above 27.1 °C (the ISHRAE 1 % design value is 28.1 °C; the reanalysis grid smooths the peaks).

The file is not in the repository (`data/` is gitignored). Fetch it into
`data/weather/nasa_power_jamshedpur_2025_hourly.csv`:

```
curl -o data/weather/nasa_power_jamshedpur_2025_hourly.csv "https://power.larc.nasa.gov/api/temporal/hourly/point?parameters=T2M,RH2M,PS,WS2M&community=RE&longitude=86.18&latitude=22.80&start=20250101&end=20251231&format=CSV&time-standard=LST"
```

Without the file, `weather="site"` falls back to the fixed design condition and says so. A record
with a missing value (-999) stops the reader with an error (2026-11-16): a record that is left out
moves every later hour of the year.

## Material flow (`flow.py`)

Each station starts when its part arrives from upstream and an operator has handled it. Before
this, each station ran its own fixed clock, and the plant showed 19 tags with an exact machine
period (verification pass 1). The rules are the same for every station:

- Operator handling is log-normal with the station's mean and one coefficient of variation for all
  manual work, 0.3 (project choice inside the "low variability" class of Hopp and Spearman, Factory
  Physics, CV under 0.75). Machine programs stay exact: robot seams, test schedules, wash cycles,
  the CED deposition.
- A new frame or engine enters when the work in process is under a cap (CONWIP), so the slowest
  station sets the pace. The frame line's bottleneck is pierce-1 (2 members × 250 to 400 holes ×
  1.2 s), the engine line's is hot-1.
- Each heavy transfer asks one of the bay's cranes for a lift.

The work contents per frame (bends, strokes, welded cross members, cut length, blast speed, scan
time) are project choices that keep each station below the bottleneck. They are in `flow.py` and
`plant.py`.

## Fault registry (`faults.py`)

F1 to F16 of ideas.md 11.10 as one table: each fault names the parameter it changes, its unit, its
healthy value and its true root. The registry adds no fault and no physics. 2026-10-15 (the frame
line, the operator's word): F4 is punch wear on pierce-1 (a slow drift on a cyclic machine, as cnc-1
tool wear was), and F10 reaches the CED tank burners and cure oven.

### Fault magnitudes (`fault_ranges.py`)

One rule for every fault: a trial draws a severity s, uniform in (0, 1], and the magnitude is
healthy + s × (end − healthy). The end is never a hand-picked number:

| Fault | End (s = 1) | How the end is found | Check (2026-10-16) |
|---|---|---|---|
| F1 | extra friction 0.29 of the rated force | press-1 reaches its relief valve on the hardest batch plate | at the end the bend reaches 295 bar (the relief); at s = 0.5, 254 bar |
| F2 | 21 × healthy leakage | press-1's pump flow is all leakage at that bend (a stall) | |
| F4 | 50 × healthy wear rate | a punch wears out within one member of 400 holes | |
| F5 | tip wear 1 | the weld cell model's own scale | |
| F6 | 2.5 × healthy leak | compressor-1 cannot hold the load pressure | past the end the receiver falls to 6.52 bar(e); at s = 0.5 it holds 6.90 |
| F7 | reading 0 bar(e) | any reading under the 6.9 bar(e) load pressure keeps it loaded | |
| F8 | pump wear 0.80 | compressor-1's water leaves at 50 °C (Atlas Copco maximum) | at the end it leaves at 49.1 °C |
| F9 | 18 % of the fill capability | Brentwood's measured loss of a fouled film pack | |
| F10 | supply 57.5 kPa | the header falls to the burners' low-gas switch | past the end the header is 4.7 kPa and the burners lock out; at s = 0.5 it holds 29.9 kPa |
| F11 | a level of 0.8, 0.7, 0.4 or 0 pu | IEC 61000-4-34 levels, with the IEC 61000-4-11 class 3 durations | |
| F13 | +15 K | a water tank under about 95 °C | |
| F14 | rigging in a fifth of the time | project choice (for review) | |
| F15 | UTS 720 MPa | a plate of the next grade, S460, on a line set for S355J2 | |
| F16 | +40 % friction | project choice (for review): twice the ±20 % cold test band | |

F3 and F12 are on or off.

## Plant verification (`plant/verify_plant.py`, `plant/load_study.py`)

`verify_plant.py` runs the whole site with the site weather and the flow for 24 h per seed and
checks, once a second: every machine's `check()`, the load-flow mismatch, the loop energy balance,
every numeric tag (finite, LV buses inside ±10 %, transformers at most 100 %, no export), tags that
never change (a fake constant) and tags with an exact machine period (listed for review).

`load_study.py` sizes the transformers and the APFC panels by the rules in `catalog.py` (see
TR_FAB, APFC_LV1).

Results (4 seeds × 24 h, the site weather and the flow):

| Pass | Finding | Fix |
|---|---|---|
| 1 (boom line, fixed weather) | 19 tags on an exact machine period; HVAC and tower flat all day | material flow, site weather |
| 2 (frame line) | none of the old faults; the healthy line rejected about half its engines at leak-1 on cool days (median decay 43 Pa, limit 42 Pa) | part cooling station by a design rule (130 s) |
| 3 | physics checks clean, load flow 1e-6, loop energy 0.004 to 0.018 %, no exact period, leak decay median 17 Pa (95 %: 26 Pa), one reject: a 191 Pa porosity leaker | - |

Flat in every run after pass 3: counters with no fault to count (resets, rejects, the jam flag),
constant-power equipment (bay lights, roof fans, the scanner), and chiller-1's leaving water, which
the model holds exactly at its setpoint while the unit has spare capacity (a model limit).

## Virtual instruments, version 0 (`instruments.py`, 2026-10-16)

The engine reads instruments, never the sim state (ideas.md 17.2). Each tag's instrument follows from
the quantity it measures: a Pt100 class A up to 150 °C (IEC 60751), a type K class 1 thermocouple
above (IEC 60584-1), a power metering device of class 0.5 for current, voltage and power (IEC
61557-12, read as ±0.5 % of reading: to confirm against the standard's table), a pressure
transmitter of ±0.075 % of span (Delval PTI40), a magnetic flowmeter of ±0.5 % of reading. Each
device has a calibration bias inside its class, drawn once per factory (the runs are days of the
same plant), noise of a fifth of its accuracy and a resolution of 0.01 of the unit (0.1 °C). PLC
states and commands stay exact. Project choices: the noise share, the resolution, the transmitter
spans. Not in v0: refresh rates, deadbands, quality flags, drift and stuck failures, clocks. Since
2026-10-28 they exist, off by default: the front end below (`instruments.FrontEnd`) and the device
clocks and links (`devices.py`).
Verification (`test_part_instruments.py`, 10 checks): the accuracy of each class, the bias the same on
every day of one factory and different between factories, inside the class, noise of a fifth of the
accuracy, digital values unchanged, a whole column (`read_column`) equal to single readings, and the
live reader equal to the column reader.

The live reader (`Instruments.stream`, 2026-10-21, for `live/plant_service.py`) reads many
instruments one sample at a time. `read_column` and the live reader share one rule (`_readings`), and
each instrument draws its noise from the same stream, so sample k of a tag is element k of its
column, bit for bit.

## Speed paths and the equivalence gate (2026-10-16)

The plant is the ground truth of every score, so a change made only for speed must give the same
values. These changes give the same values bit for bit:

| Part | Speed path | Why the values stay the same |
|---|---|---|
| Cooling tower (`cooling_tower.py`) | The bisection skips the steps whose outcome a bracket around the root already decides. The bracket comes from a secant solve that starts at the last tick's answer. | A bisection's answer depends only on the outcome of each comparison. The bracket ends are "clearly" true and false: Merkel minus the target beyond 1e-10, about 60 × the largest rounding noise measured near the root. |
| Cooling tower, compiled | The plain 60-step bisection with Merkel written out (`_bisect_k`). | The same operations in the same order. |
| Motor (`motor.py`) | The circuit solve (`_solve_core_k`) and the net torque of the inner loops (`_net_torque_k`) are compiled. The inner loops no longer build an operating point. | The same operations in the same order. |
| Network (`power.py`) | The backward/forward sweeps are compiled (`_sweep_k`). The walk order and the transformer magnetizing var are kept between ticks. | The kernel copies the complex `sum()` of the Python that runs it: Python 3.14 adds with Neumaier compensation, Python 3.11 adds in order. |
| Chiller (`chiller.py`) | The table interpolation is compiled (`_bilinear_k`). The index search uses `bisect`. | The same operations in the same order. |

`_jit.py` compiles a kernel with numba when numba is installed. Set `VISR_NUMBA=0` for the pure
Python path. Numba gives the same values as CPython for `exp`, `sqrt`, `pow` and float and complex
arithmetic (1e6 random values on the laptop and on forge). The exception is `x ** 2` with a constant
exponent: numba computes `x * x`, and CPython calls the C `pow`, which differs in the last bit for
about 0.07 % of values. The kernels therefore read the exponent 2.0 at run time.

A consequence of the `sum()` rule: the laptop (Python 3.11) and forge (Python 3.14) give values that
differ in the last bits for the same seed. Each machine has its own day cache (`eval/README.md`).

**Gate (`plant/equivalence.py`).** The tool runs the same days with a reference copy of `model/` and
with the working tree, and compares every tag every second. The default tolerance is zero. A change
that is not exact gives `--atol` and `--rtol`, and must also pass `verify_plant.py`.

    python plant/equivalence.py --ref <folder with the reference model/> --hours 3 --seeds 40000,60001 --faults ,F9,F1

Tests: `plant/tests/test_speed_paths.py` compares each speed path with the plain code.

## The power quality analyzer at incomer-1 (2026-10-22)

The instrument sheet (ideas.md 17.3) puts a power quality analyzer of IEC 61000-4-30 Class A at the
11 kV metering of incomer-1: voltage, current, power and dips. Until 2026-10-22 the plant gave
incomer-1 only P, Q and the power factor. `UtilitiesPlant` now keeps the 11 kV bus voltage of each
step over the analyzer's last interval and gives two tags:

| Tag | What |
|---|---|
| `incomer-1.voltage_v` | the 11 kV bus voltage, line to line, of the last step |
| `incomer-1.v_min_v` | the lowest 11 kV bus voltage of the last `CLASS_A_WINDOW_S` (1 s) |

IEC 61000-4-30 gives the residual voltage of a dip as the lowest r.m.s. value during the dip. A poll
of the present value every 1 s misses a dip of a few cycles (the F11 levels of 0.5 s and shorter,
IEC 61000-4-34 class 3). The lowest value of the interval does not. The interval equals the 1 s poll
of the engine (a project choice). The analyzer only reads the bus voltage: every other tag of the
plant is the same, value for value (checked over 20 min with a dip). The documents give incomer-1 the
lowest voltage as a measure (`wiring.py`).

Verification (`test_part_class_a.py`): a dip of one cycle between two polls shows in the next poll of
`v_min_v` and not in `voltage_v`, and `v_min_v` never exceeds `voltage_v`.

## Device time and links (`timing.py`, `devices.py`, 2026-10-28, task 23)

A real plant has no single clock. Each device that stamps data keeps time on its own quartz crystal, a
sync client pulls it back to the reference, and data and sync travel over links that delay, lose and
fail. `timing.py` has the models; `devices.py` puts them on the plant's devices. Off by default:
`UtilitiesPlant(devices=None)` builds nothing, and the plant runs the code it ran before.
`UtilitiesPlant(devices=DeviceConfig(...))` (or `devices=True`) adds a `DeviceLayer` that steps after
each plant step. It only reads the plant's tags and draws from its own random streams, so every plant tag
stays the same, value for value (`test_device_layer_leaves_the_plant_as_it_was`).

| Item | Value | Source |
|---|---|---|
| Quartz crystal at 25 °C | ±20 ppm, about 1.7 s per day | Silicon Labs, RTC drift management; Schneider Electric FAQ FA12099 (a PLC's quartz) |
| Crystal over 0 to 70 °C | -101 to +20 ppm (-8.7 to +1.7 s per day); as a parabola about 25 °C, -0.04 ppm/K² | Schneider Electric FAQ FA12099 (-101 ppm at 70 °C less the -20 ppm tolerance, over 45 K squared) |
| NTP | millisecond range, sub-millisecond on a LAN at best; poll 64 s (minpoll 6) to 1024 s (maxpoll 10) | OMICRON (Baumgartner, Riesch, Rudigier, IMEKO TC4 2014); Wikipedia "Network Time Protocol" (RFC 5905); ntp.conf defaults quoted by Red Hat |
| PTP, power profile IEEE C37.238 | 1 µs across up to 16 switches; sync, announce and peer delay once a second | Trystar / Cyber Sciences PTP presentation; Nokia documentation of C37.238-2017; research check of 2026-10-15 (under 100 µs with hardware stamps) |
| IRIG-B | many devices reach 1 ms | OMICRON paper on IEEE 1588 (research check of 2026-10-15) |
| SER | 1 ms resolution; PTP or IRIG-B sync | Cyber Sciences CyTime brochure and press release PR-SER-09 (Trystar) |
| Modbus RTU | 11 bits per character; 3.5 characters between frames: 2.0 ms at 19,200 baud | Modbus over Serial Line v1.02, as summarized by Industrial Monitor Direct |
| PROFINET RT | send clock 1 ms × a reduction ratio; a drive recommended at 4 ms | ABB PLC help (PROFINET IO device); Nanotec PROFINET drive manual |
| OPC UA subscription | publishing 1000 ms, sampling 500 ms (half of it), deadband none, percent or absolute, keep-alive after 5 intervals | Kepware OPC UA Client driver help (PTC) |
| Historian | on change past a deadband, with a maximum time between records | Ignition tag history documentation (Inductive Automation) |
| PLC scan | 8 to 12 ms for a modest program; a scan of 7 ms grew to 12 to 18 ms under online polling | research check of 2026-10-15; Industrial Monitor Direct (a secondary source) |
| PLC watchdog | maximum cycle time 150 ms, the CPU stops past it | the S7-1500 default as Industrial Monitor Direct gives it (secondary; to confirm in the Siemens manual) |
| Class A analyzer | basic interval of 10 cycles (200 ms at 50 Hz), aligned to the time reference | IEC 61000-4-30 |

Project choices: the link delays, jitters and losses of `timing.LINKS` (a meter answers in 20 ms; the
plant Ethernet 0.5 ms and 0.1 ms of jitter; no loss unless set), the meters' register refresh of 1 s
(the research check calls it a project choice), the device temperatures (the shop air for the PLCs
and meters in the bays, 25 °C in the air-conditioned electrical and control rooms), a hand-set start
offset of up to ±1 s for a clock with no sync, a sync's residual as a normal draw, the uniform scan
time, the spike rate.

The device rule (`devices.device_of`, one rule for every tag): `incomer-1.*` is read by the Class A
analyzer (`incomer-1-pqa`: Ethernet, PTP, stamped on its own clock at its last 200 ms interval); an
asset's current, voltage, power, kVAr and power factor by its feeder meter (`<asset>-pmd`: Modbus RTU,
no sync, stamped by the SCADA at the poll); every other tag by the asset's PLC (`<asset>-plc`: Ethernet,
NTP, stamped by the SCADA at the poll, its image written by its scans). The SER (`ser-1`, PTP) logs every
change of the documents' state commands to 1 ms on its own clock; it keeps its log through an outage. The
SCADA (NTP) polls every device every second and keeps, per tag, the value, its stamp and a quality:
`good`, `bad` (no answer: the last good value held), or `uncertain` (a PLC whose watchdog stopped it).

`DeviceConfig` switches each part: `clocks` (off: every device on true time), `links` (off: instant and
lossless), `scan` (off: a PLC answers with the plant's value of the last step); `outages` by device or by
link kind (`{"ethernet": [(300, 360)]}` stops the PLCs, the analyzer, the SER's sync and the SCADA's sync,
while the meters on RS-485 keep answering), `spike_p` for scans under communication load.

The plant steps every 0.1 s, so the layer sees it at the end of each step: a scan or a meter refresh
between two steps reads the state of the step before, and the SER stamps a change at the step in which
the plant made it (the plant's own resolution).

The PLC scan. Today every PLC function of the plant (the compressor's load and unload, the cooler valves,
the tower fans, the washer heater, the burners, the export limiter) runs inside its machine model, once
per plant step of 0.1 s. A modelled scan of 8 to 12 ms cannot run that logic without taking it out of the
machine models into the separate PLC layer (`plc/`, `vplc/`, outside `plant/`). So the scan stops at a
model with tests: `timing.ScanCycle` reads its inputs once at the start of each scan (a pulse shorter
than a scan can fall between two reads), writes its outputs at the end (an output follows an input
within two scans), grows under communication load and stops the CPU past its watchdog. In the device
layer it sets when each PLC's image was written and gives the readings of a stopped CPU quality
`uncertain`.

The tc netem setup of the forge containers (the links of the real network) comes later; it is not built
here.

Verification (`test_part_timing.py`, 10 checks): 20 ppm is 1.728 s a day; 200 crystals stay inside -101
to +20 ppm from 0 to 70 °C, a crystal at 70 °C drifts 7 s a day from the curve alone; NTP holds a clock
inside 6 ms, PTP inside 30 µs, IRIG-B inside 5 ms, with no sync it drifts 0.72 s in 10 h, and an outage of
its link lets it drift until the link is back; the Modbus wire time and gap, the jitter's mean, the loss
share, nothing through an outage; the scan time, the input image read once per scan, an output within two
scans, the spikes and the watchdog stop; on the plant, every tag the same with the layer on, the stamps,
the qualities through an Ethernet outage, and the SER log; with clocks and links off, every stamp is the
true poll time.

Equivalence (2026-10-28): `plant/equivalence.py` against the `overhaul` branch, the layer off, 1 h after a
30 min warm-up, seeds 40000 and 60001, a normal day and F9, F1 and F11: 658,800 values per case, all
equal at zero tolerance.

### Cross-check of the motor with OpenModelica (`plant/crosscheck/`)

The reference is the induction machine of the Modelica Standard Library 4.0.0
(`Modelica.Electrical.Machines.BasicMachines.InductionMachines.IM_SquirrelCage`): a dynamic space-phasor
model with the electrical transients. The library machine has one cage, motor.py two in parallel. Two
library cage components on the same rotor space phasor are that circuit (their currents add at the same
rotor voltage), so `IM_DoubleCage` extends the library machine with a second cage. Known differences:
the library has no leakage saturation (the check sets motor.py's `sat`, which acts above 1.5 × rated
current, to 0) and puts its core-loss conductance before the stator leakage, motor.py after it.

`motor_om.py` writes the model (`VisrMotorCheck.mo`, generated for the ABB M3BP 180MLB 4, 22 kW, per
phase of a delta connection) and an OpenModelica script: the steady state at 15 slips from standstill to
a quarter of the rated slip, with and without the losses (line current, P, Q, and the air-gap or shaft
torque; tolerance 0.5 % without the losses, 2 % with them), and a direct-on-line start against the rated
torque of a quadratic load (the time to 90 % of the rated speed within 10 %, the final speed within
0.5 %).

Status (2026-10-28): OpenModelica could not be installed in the cloud session. Its hosts are not on the
allowed list: `build.openmodelica.org` (the apt repository) and `libraries.openmodelica.org` (the
package index that installs the Modelica Standard Library). No Modelica compiler has checked the
generated model yet. With those hosts allowed, or on a machine with OpenModelica:

    python plant/crosscheck/motor_om.py --out /tmp/om          # writes, runs omc, compares; exit 0 on PASS

Without omc the script writes the model, the script and motor.py's reference values and exits with code
2. `test_crosscheck_om.py` checks the parameter mapping, the reference's rated point (41.5 A, 141.8 N m
at the rated slip) and that the committed model is the generated one; it runs the comparison where omc is
installed.

## The instrument layer finished (task 24, 2026-10-28)

The true status before this task, from the code:

| Item | Status before | Now |
|---|---|---|
| Three-phase phasors | missing: power.py carries one phase-to-neutral phasor per bus, the positive sequence | `unbalance.py`: the negative sequence, each phase, V2, I2, Z2 (off by default) |
| Waveform bursts | missing: a motor gives its RMS current, power, power factor and slip | `bursts.py` (off by default) |
| Per-part records | partial: leak-1 and cold-1 kept (result, verdict) lists in memory without time stamps, tight-1 its final torques, the weld cells nothing per seam; the tags hold the last result | event records with time stamps (off by default) |
| The rest of each instrument | version 0: bias, noise, resolution and the low end of the range. `sensors.py` (drift, stuck, a sample period) is a part that no plant model uses | `instruments.FrontEnd` (off by default) |

### Three phases (`unbalance.py`)

`UtilitiesPlant(three_phase=True, supply_unbalance=u, supply_unbalance_deg=angle)`. After each load flow
the negative sequence is solved on the same radial network: a source EMF of u times the positive
sequence at the grid, the grid, cable and transformer impedances as in the positive sequence (static
devices), an induction motor as its own circuit at slip 2 - s (the negative-sequence rotor resistance goes
with 1 / (2 - s), near the locked-rotor value: SEL, as cited in a Control.com thread; US patent
4,025,834), and every other load as a constant impedance at its present power (project choice; a load
that feeds power back draws none: hot-1's active front end controls its currents). There is no zero
sequence: the motors are three-wire, and the Dyn11 transformers do not pass it. Each phase is built
from the two sequences (Fortescue), and u2 = |V2| / |V1| (EN 50160 and IEC 61000-4-30; EN 50160: 95 % of
the 10 min values under 2 % on LV and MV, Schneider Electric's PM8000 EN 50160 note).

| Tag | What |
|---|---|
| `incomer-1`, `psu-a` to `psu-d`: `va_v`, `vb_v`, `vc_v`, `va_deg`, `vb_deg`, `vc_deg` | each phase to neutral, magnitude and angle |
| the same buses: `v2_v`, `unbalance_pct` | the negative sequence and u2 |
| `incomer-1`: `ia_a`, `ib_a`, `ic_a`, `i2_a` | the 11 kV line currents and I2 |
| `compressor-1`, `press-1`, `press-2`, `lmp-1`: `ia_a`, `ib_a`, `ic_a`, `i2_a`, `z2_ohm`, `z2_deg` | each motor feeder's line currents, I2, and the measured Z2 = V2 / I2 |

The instruments read u2 to ±0.15 points (IEC 61000-4-30 Class A over 0.5 to 5 %, as Schneider
Electric's ION note on the standard gives it) and the angles to 1 degree (project choice).

A balanced supply gives today's values: V2 = I2 = 0, the phases are the positive sequence turned by 0,
-120 and +120 degrees, and every existing tag is the same. The negative sequence does not act back on the
plant (a known limit): the extra losses of I2 do not heat the motors (DOE tip sheet 7: the rise grows by
2 u2² per cent), and its braking torque is left out. So every existing tag is the same at any unbalance.

Verification (`test_part_instrument_layer.py`): with a balanced supply every existing tag the same,
equal phases 120 degrees apart, V2 and I2 zero; with 1 % at the source, the 11 kV bus near 1 % and the
MCC buses lower (the motors draw the negative sequence), compressor-1's current unbalance 6 to 10 times
the voltage unbalance at its terminals, its Z2 within 30 % of its locked-rotor impedance, V1 and V2 back
from the phase tags (Fortescue), every existing tag the same.

### Waveform bursts (`bursts.py`)

A burst is 10 s at 10 kHz of the three phase currents and voltages (the research check of 2026-10-15):
0.1 Hz of resolution, the reciprocal of its length (Reliability Magazine, load effects on ESA/MCSA). The
plant steps every 0.1 s and a motor's electrical state is quasi-static, so a burst is built on demand
from the motor's state when it starts: the phase phasors of its current and voltage (with the negative
sequence when the plant runs three phases) and its slip, plus the rotor sidebands at (1 ∓ 2s) f (Iris
Power, PCIC 2015) at `InductionMotor.sideband_db` under the fundamental: -60 dB for a healthy cage
(project choice, under the -54 dB of the healthiest band of the industry guideline as the Fabrico blog
gives it, a secondary source; the same guideline puts one or two broken bars at -45 to -35 dB), and the
acquisition noise (1e-4 of the channel's range, project choice). The parameter changes only the burst.

`UtilitiesPlant(bursts={"period_s": 600})` (a timer) or `{"trigger": f}` (on each rise of `f(plant)`)
records bursts of the steady-load motors; `plant.bursts.get(k)` builds burst k. A burst is valid only if
the motor's load state held to its end. Steady load: compressor-1 while loaded or unloaded. The cool-1
pump, the tower fans and the roof fans are power loads without a motor model (`PumpDrive`, `TowerLoads`,
`RoofExtractors`), so they give no burst until they have one.

Verification: the RMS of each phase equals its line current tag, the sidebands sit at (1 ∓ 2s) f at -60
dB and at a set -40 dB (to 1 dB), the recorder keeps only bursts whose state held.

### Per-part records

`UtilitiesPlant(records=True)` keeps `plant.part_records`: one record per event, apart from the time
series, stamped with the plant time of the step in which it ended.

| Kind | Station | Fields |
|---|---|---|
| `bolt` | tight-1, tight-2 | spindle, final torque, final angle |
| `leak` | leak-1 | pressure decay, verdict, fill reached, the part's temperature at the test |
| `cold` | cold-1 | mean torque, verdict, test speed |
| `seam` | weld-1, weld-2 | seam, duration, mean current, its ripple (1 sigma), mean voltage, arc energy |

The angle of a torque-plus-angle tightening: a target of 90 degrees (project choice, no engine maker's
value found), scattered with the tool's capability: Desoutter gives ±5 degrees at a 40 degree target and
±10 at 180 for its angle-head electric nutrunners (product capability document 6159992450), ±6.8 at 90,
read as 3 sigma (project choice). It draws from its own stream, so the torques and every other draw stay
the same. The qa-scanner verdict and any reject path are left out (the operator decides them).

Verification: every existing tag the same with the records on, the bolt torques the station's own, the
angles about their target with the set scatter, the leak and cold records equal to the stations'
results, a seam's energy its current times voltage times time.

### The rest of each instrument (`instruments.FrontEnd`)

`front_end(readings, spec)` takes a column of readings (`read_column`) through the rest of an instrument,
in order: the failures (drift per hour from a time; stuck: the reading freezes; dropout: no reading),
the damping (first order) and an averaging window, the register refresh (the value held between
refreshes), the deadband with a maximum time between records, and an OPC UA quality per sample (OPC UA
Part 8: Good; Uncertain_EngineeringUnitsExceeded over 120 % of the range, IEC 61869-2's limit for a CT;
Bad_SensorFailure in a dropout). A stuck reading stays Good: the instrument does not know.
`default_front_end(tag)` gives the defaults of the tag's instrument class:

| Class | Default | Source |
|---|---|---|
| temperature transmitter | damping 5 s | Rosemount 644 configuration data sheet |
| pressure transmitter | damping 0.4 s | Rosemount 3051 configuration data sheet |
| magnetic flowmeter | damping 2.0 s | Rosemount 8700 configuration data sheet (its example value; project choice) |
| feeder meter | register refresh 1 s | research check of 2026-10-15 (project choice) |
| deadband, maximum time between records | none | Kepware OPC UA client (none, percent or absolute); Ignition tag history |

Off by default: `read_column` and `Stream` give the readings of version 0, value for value. The failure
modes are instrument settings, not plant faults, and are not in the fault registry.

Verification: the damping's step (63 % after one time constant), the averaging, the refresh, the
deadband and the maximum time between records, drift, stuck and dropout, the qualities, the defaults by
class, and the accuracy of the new unbalance and angle tags.

Equivalence (2026-10-28, after the four parts): `plant/equivalence.py` against the `overhaul` branch with
every switch off, 1 h after a 30 min warm-up, seeds 40000 and 60001, a normal day and F9, F1 and F11:
658,800 values per case, all equal at zero tolerance. With the switches on, the tests above show every
existing tag the same.

## PLC state tags of pallet-1 and cold-1 (task 25, 2026-10-28)

`wiring.py` said: pallet-1 and cold-1 give no PLC state tag yet, and a model with no input can only
predict a mean, so they are not nodes. The instrument sheet (ideas.md 17.3) gives them: pallet-1, a pallet
transfer of the TS 5 class (8 sections of 0.37 kW), with PLC section states and an engine count; cold-1, a
cold test stand on a non-regenerative drive, with the drive's speed and torque and a result per engine.

| Tag | What |
|---|---|
| `pallet-1.state` | the line's PLC state: `move` (a transfer in this step), `idle`, `jam`. The same flag sets the drives' power (0.8 of rated moving, 0.3 idle, 0.9 against a jammed pallet), so the state explains the power |
| `pallet-1.section_1` to `section_8` | each section: `move` (a pallet travels on it), `hold` (a pallet at its stop gate), `free`, `jam`. Layout (project choice): 1 loading after leak-1, 2 tight-1, 3 tight-2, 4 cold-1, 5 hot-1, 6 unloading, 7 and 8 the return of the empty pallets; the plant flow gives the positions |
| `pallet-1.engines` | the engines unloaded at the end of the line |
| `cold-1.state` | `idle`, `rig` (an engine on the stand, being rigged: the flow's handling time), `test` (turned at the test speed) |
| `cold-1.speed_rpm` | the drive's speed: the test speed while testing, 0 otherwise |

cold-1 already gave the drive torque (`torque_nm`), its power and the result per engine (`last_torque_nm`,
`last_ok`, `tested`, `rejects`). Both are now nodes of the documents: pallet-1 (`psu-c.voltage_v` in,
`pallet-1.state` as its PLC input, `pallet-1.power_kw` out) and cold-1 (`psu-c.voltage_v`, `cold-1.state`;
`cold-1.power_kw`, `cold-1.torque_nm`, `cold-1.speed_rpm` out). The section states do not change the
power of the model (its drives run together), so they are PLC tags, not node inputs. The instrument ranges
(project choices where no rating is given): pallet-1 its 8 section drives, 2.96 kW; cold-1 twice its
reference torque and the power of it.

Consequences for the engine. The documents have two more nodes, so a campaign trains them, and the live
engine service refuses a plant whose documents differ from the models of its pack: a pack made before
2026-10-28 needs a new campaign. F16 (a tight engine at cold-1) is a product fault, and cold-1's drive
torque shows it. Until 2026-11-16 the registry had it as a control case with no root, so an alarm of the
cold-1 node in an F16 run counted as a false alarm. Since then the root of F16 is cold-1: the station
that measures the product must find it. F14 and F15 stay control cases.

Every existing tag keeps its values: the new states read flags the models already had (`pallet-1.moving`
is the flag of the power), and the flow only marks the rigging. Verification (`test_part_plc_states.py`):
the line state pairs with its power in every sample of an hour; a move shows on its sections and an idle
line has none moving; a jam holds the line and its sections; the engine count; cold-1's state, speed and
power together, an engine rigged before it is turned; the two nodes in the documents, their tags in the
plant, the ranges.

Equivalence (2026-10-28): `plant/equivalence.py --new-tags` against the `overhaul` branch, 1 h after a
30 min warm-up, seeds 40000 and 60001, a normal day and F9, F1 and F11: 658,800 values per case, all equal
at zero tolerance; 12 tags only in the new run (pallet-1's state, 8 sections and count, cold-1's state and
speed). `--new-tags` (2026-10-28) lets a change add tags: every tag of the reference must still be there
and equal.

## Energy and flow tags (`meters.py`, task 28, 2026-10-28)

The plant gave power per machine and no energy. A real site counts energy: a feeder meter (IEC 61557-12,
energy class 0.5S of IEC 62053-22) on each outgoing feeder, the incomer's tariff meter, and the utilities'
flowmeters. `Meters` reads the plant each step and gives new tags only; every existing tag keeps its value.

| Tag | What |
|---|---|
| `<load>.energy_kwh` | the energy register of each feeder meter: the load's power as the load flow took it (scaled as a constant impedance under 0.7 pu, nothing in an interruption), integrated each step |
| `hot-1.energy_export_kwh` | the energy hot-1's dyno fed back |
| `incomer-1.energy_kwh`, `energy_export_kwh`, `energy_kvarh`, `energy_lead_kvarh`, `energy_kvah` | the tariff meter: active import and export, reactive lagging and leading, apparent. MSEDCL bills HT consumers in kVAh since 1 April 2020 and counts the leading kVArh (MERC order, as summarized by AISSMS IOIT's PQ cell; MSEDCL's kVAh billing presentation) |
| `feeder-a` to `feeder-d`: `p_kw`, `q_kvar`, `energy_kwh` | each LV cable feeder at its LV main: the MCC's power and the cable loss |
| `tr-1`, `tr-2`: `load_loss_kw`, `no_load_loss_kw`, `loss_kw` | the transformer losses of the load flow: the series loss and the no-load loss at the primary voltage |
| `compressor-1.air_m3min`, `compressor-1.header_m3min` | the free air delivered, and the air that leaves the receiver (users, leaks, the safety valve) |
| `cool-1.<branch>_m3h` | the water through each user branch of cool-1 (compressor-1, machines, press-1, lmp-1) |
| `gas-1.flow_m3h`, `gas-1.volume_m3` | the site gas meter (`GasSupply.flow_m3h`, not exported before) and its register |
| `hot-1.fuel_l_h`, `hot-1.fuel_l` | the fuel flow of the engine under test and its register; at rated power the spec sheet's 89.1 l/h |

The registers count from the start of the plant run, warm-up included (project choice). No frame verdict
and no reject path. The tags are not in the documents (wiring.py), so the engine does not read them.
The meters cost 10 to 16 % of the plant's step time (an hour of plant in 7.3 s against 6.6 s alone;
94 s against 81 s for the 8 runs of the equivalence gate).

Equivalence (2026-10-28): `plant/equivalence.py --new-tags` against the `overhaul` branch, 1 h after a
30 min warm-up, seeds 40000 and 60001, a normal day and F9, F1 and F11: 658,800 values per case, all equal
at zero tolerance; 83 tags only in the new run (the 12 of task 25 and 71 of the meters).

Verification (`test_part_meters.py`): over 20 min the loads' registers, less hot-1's export, plus the
network losses equal the incomer's register to 1e-6, the site never exports and the registers only count
up; each feeder's power is its MCC's power and its cable loss; the no-load loss is the IS 1180 value at
the primary voltage and the load loss the rated one times the load factor squared; the branches add up to
the loop flow; the gas and fuel registers grow with their flows; hot-1 at rated power burns 89.1 l/h; no
meter tag is in the documents.

## What these changes do to the plant output and the cache key (2026-10-28)

The day cache of `eval/nodes.py` keys a run on a hash of every file in `plant/model/` except
`instruments.py` and `wiring.py`, which it applies at load time (and hashes into the key of the engine
view). So every task here changes the plant's cache key, and every campaign simulates its days again once.

| Task | Plant output (every tag of a run) | Cache key | Engine view |
|---|---|---|---|
| 23, device time and links | the same: the layer is off by default and only reads | changes (timing.py, devices.py, plant.py) | the same values |
| 24, the instrument layer | the same: every part is off by default | changes (unbalance.py, bursts.py, plant.py, assembly.py, fab_stations.py, motor.py) | new key (instruments.py), the same values |
| 25, pallet-1 and cold-1 | 12 new tags; the others the same | changes (assembly.py, flow.py, plant.py) | new key (wiring.py): two more nodes and their tags |
| 28, energy and flows | 71 new tags; the others the same | changes (meters.py, plant.py, assembly.py) | the same: the new tags are not in the documents |

## Changes of 2026-11-16 (the plant fixes of the audit)

These changes are on the branch `audit-fixes`. They change the plant output, so every cached run and
every score needs a new simulation. `plant/tests/test_audit_fixes.py` has a test for each one.

| Change | Before | Now |
|---|---|---|
| The control fault F15 (`plant.py`) | The override skipped the draw of the plate strength, so the plate thickness of press-1 and the blank of press-2 changed too. | The plant always draws, then applies the override. An F15 run is the normal day with one parameter changed. |
| Cycle events (`cycle.py`, new) | `t % period < dt` on a time that is a sum of steps: pierce-1 lost about 1 hit in 3,000 and moved others by one step. | `periods(t, period)` counts the whole periods with a tolerance of 1e-9 s. An event is a rise of that count. pierce-1 uses it, and the free-running forms of pallet-1, washer-1 and hot-1. |
| conveyor-1 (`conveyor.py`) | An efficiency table. A jam set the current to 7 x rated by a formula. | The induction motor model with a public datasheet. A jam sets the motor's `locked` state. See the conveyor-1 section. |
| Latched protection (`resets.py`, new) | A trip, a lockout or a gas fault stayed to the end of the run. | An operator resets it after its cause is gone. See below. |
| Partial plants (`wiring.py`, `fault_ranges.py`, `plant.py`) | The documents of a plant without lmp-1 or hot-1 named their tags. The range rule failed without press-1. | Each feed of cool-1 depends on its own machine. The range rule gives no range for a machine that is absent. The frame flow without press-1 stops with a clear error. |
| The range rule (`fault_ranges.py`) | `ends` set the pump wear and the gas supply of the plant it read, and put fixed values back. | `ends` computes on a copy of the pump and of the gas supply. It changes nothing in the plant. |
| Handling time of press-1 and press-2 (`flow.py`) | Drawn twice per idle phase at a step of 0.1 s, and the count depended on the step. | Drawn once, when the press becomes idle. |
| Names for numbers | 5,000 W in two files, 180 and 0.5 in the cure oven and the bath. | `HotTest.SERVICES_W`, `CedLine.CURE_METAL_C` (180 C metal, under the 200 C oven air), `CedLine.PUMP_HEAT_SHARE`. The values are the same. |
| The weather reader (`weather.py`) | Left out a record with a missing value. | Stops with an error. |

### The operator's reset (`resets.py`)

Some protection states stay on until a person resets them. `ResetOperator` has one rule for every one
of them:

1. The operator can reset only when the cause is gone. Each machine gives that test itself.
2. From that moment the reset takes a handling time. It is log-normal with a mean of 300 s
   (`RESET_MEAN_S`) and the coefficient of variation of all manual work (0.3, `flow.py`).
3. When the cause comes back in that time, the operator waits again.

| Machine | Latched state | The cause is gone when |
|---|---|---|
| compressor-1 | tripped (overload relay, element temperature) | the relay is under its trip value and the element is under its trip temperature |
| press-1, lmp-1 | tripped (oil temperature) | the oil is 5 K under the trip temperature |
| conveyor-1 | tripped (overload relay) | the jam is gone and the relay is under its trip value. The load goes on to the end of the line |
| chiller-1 | tripped (overload relay) | the relay is under its trip value |
| plasma-1 | gas fault | the air is at or above the minimum pressure. The cut that the fault stopped starts again |
| press-2 | locked (brake monitor) | the brake stops inside the monitor's limit from the rated flywheel speed. A worn brake stays locked |
| each burner of ced-1 | lockout (low-gas switch) | the header holds the switch pressure with every burner at its rated flow |

A fault that stays on keeps its machine out, as before. The 300 s is a project choice: no time-study
source was found, and it equals the mean of the longer manual tasks of `flow.py`. The operator has a
random stream of its own and draws only when a state has latched, so a run with no latched state is
unchanged. `UtilitiesPlant(operator_resets=False)` keeps every latch to the end of the run. The reset
adds no tag: the machine's state tag shows it.
