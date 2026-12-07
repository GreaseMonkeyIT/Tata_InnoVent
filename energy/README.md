# The energy ledger

The ledger turns the plant's meter registers into energy, cost and carbon. It also gives each
significant energy use an EnPI against a regression baseline, so a fault shows as excess energy in
kWh and in rupees. It reads the same runs as the engine (`eval/nodes.py`), and it changes nothing in
the plant. `plant/model/` and the plant cache key stay as they are.

The plan is ideas.md section 21. This package builds steps 2 to 4 of its order of work (the ledger core, energy by state, the
baselines and the CUSUM) and the live ledger on the plant service. The first step, the energy registers in the plant, was
task 28 (`plant/model/meters.py`). Since 2026-12-05 it also gives the owner's view that the Schneider Yuva Yodha
Challenge 04 brief asks for: machine and part health, the time to each maintenance and its cost, the cost of running
each machine, a plan of repairs and upgrades with the break even of each, a monthly carbon report, and a savings check
("The owner's view" below).

## What it computes

| Part | File | What |
|---|---|---|
| Meters | `meters.py` | Finds the site's meters from the plant's tags and network. Reads each register through a gain error inside its class (drawn once per factory) and rounds it to 0.01 of the unit. `--exact` reads the plant's own registers. |
| Calendar | `clock.py` | Plant seconds to calendar time: 30 min blocks, time-of-day bands, the financial year. |
| Blocks | `ledger.py` | Register differences per meter per 30 min block. A reset register counts its new value. A missing reading or a jump in time (missing rows) is a gap: the next reading takes the energy, the energy is divided over the blocks of the gap by time, and these blocks are marked "gap" (audit EN-6). The 30 min maximum demand, the power factor, energy by machine state, production counts, air, water, gas, diesel, losses and the energy balance. |
| States | `states.py` | Each sample of a machine as processing, ready, standby or off (the ISO 14955 sequence, project choice of the names). Energy in "ready" is idle energy. A second is "off" when its meter proves the load drew under 0.05 kW: a reading that moved gives the power of its second, and a still reading counts as "off" only in a run of at least 720 s (one 0.01 kWh step in that time is under 0.05 kW). A shorter stop counts in the machine state (audit EN-1, 2026-12-05). |
| Bill | `tariff.py`, `data/tariffs/<state>.json` | One tariff file per state. Jharkhand: the JSERC HTS tariff of TSL, TSUISL or JBVNL (FY 2026-27): the kVAh energy charge, the optional time-of-day bands, the demand charge with the 75 % floor and the excess demand above 110 %, the load factor rebate, the duty and the FPPAS. The share of each load. |
| Carbon | `carbon.py`, `data/carbon.json` | Scope 2 location-based from the CEA grid factor of each financial year. Scope 1 from the gas (IPCC 2006, GCV from the invoice) and the hot-1 diesel. |
| Baselines | `baseline.py` | One least-squares model per load meter on 30 min blocks, with one rule for every load: kWh = a + b cycles + c CDH(T_base) + d office share (the load's own cycle counter, the cooling degree-hours above a change point found by grid search, the share of the block in office hours). Two compressed-air models: kWh per m3 of the compressor, and the air the users take (m3 = a + b plasma-1 cutting s: the plasma shield air is the only air user of the plant model, the intercept holds the fixed demand and the leaks, audit EN-15). n, R2, CV(RMSE), NMBE. A model is accepted at CV(RMSE) up to 25 % and NMBE up to 0.5 % in size (the baseline fitness values that LBNL's draft guidance of 30 June 2019 suggests for meter-based savings; R2 is shown, not required). A refused model keeps its x normal, marked, and gives no waste in the live ledger (audit EN-2). "x normal" = actual / expected energy, z = the excess in units of the model's spread, a CUSUM of the residuals. The site is the sum of its loads plus the baseline's loss ratio. |
| Report | `report.py` | The energy review (the loads that make 80 % of the energy), the groups, the bill, the cost shares and the carbon of a period. |
| Condition | `condition.py` | The condition signals of each block: the wear counters (punch hits, plasma starts, compressor hours) and their changes, the aging of transformer insulation (IEC 60076-7) and of hydraulic oil (the Arrhenius rate rule), the measured indicators (cooling flow, tower approach, oil and air-end temperatures, the blast filter's drop after cleaning, the press-2 brake stop time), the seconds in a fault state, and the punch force against its hits. |
| Health | `health.py`, `data/maintenance.json` | Each part's health and the time to its next maintenance, each machine's condition (normal, watch, alarm) with its reasons, and the cost of running each machine (its share of the bill plus its maintenance). |
| Plan | `plan.py` | Repairs, leak repair, a VSD compressor, idle stops, a load shift, rooftop solar and the power factor, each with its cost, saving a year, CO2, payback, NPV and a monthly break-even line. |
| Year | `year.py` | The metered months of the record and a projected year from the baselines and the site weather: energy, bill, Scope 1 and 2 per month, and the GHG Protocol CSV. |
| Savings check | `mv.py` | IPMVP Option B for one load, and the smallest saving each model can claim (ASHRAE Guideline 14). |
| Owner | `owner.py` | All of the above for one period, as JSON and as a report. |
| Live | `service.py` | The ledger on the live plant service (`GET /meters`): today so far, the closed blocks, the x normal of each load, the waste now in rupees per hour, and Prometheus metrics for Grafana. When the plant service starts a new run (a new `run` id in `GET /meters`, or its newest sample below the samples already read), the ledger starts again on the new run (audit EN-4). |

## Run it

The ledger runs with the overhaul's virtual environment, from the repository root.

```
python -m energy run --seed 60000 --hours 6
python -m energy run --seed 66000 --hours 6 --fault F6:0.6:3600 --licensee TSL --no-tod
python -m energy campaign --train 24 --normal 6 --faults F1,F2,F6,F7,F8,F9,F13,F14,F15 --per-fault 3 --workers 3
python -m energy owner --seed 60000 --hours 6 --baseline eval/results/<time>-energy/campaign.json [--fault F1:0.6:3600]
python -m energy sweep --baseline eval/results/<time>-energy/campaign.json --normal 10 --per-fault 5 --pairs F6+F13,F7+F8
```

`owner` writes `owner.json`, `owner.md` and `ghg.csv` for one run. `sweep` gives the owner's view of normal
runs, of runs of every registry fault and of fault pairs, and checks that every part of the view is
there and finite (`sweep.md`). A baseline fitted before 2026-12-05 has no condition statistics, usage
or residual autocorrelation: fit it again with `campaign`.

`run` writes `ledger.json` (every block) and `report.md` for one run. `campaign` fits the baselines on
normal runs of the train split. Then it checks them on normal runs and fault runs of the validation
split. A fault run has the seed, the severity and the onset that `eval/nodes.py` gives it in a
campaign of all registry faults. Thus the ledger and the engine see the same runs, and a cached day
serves both. The results go to `eval/results/<time>-energy/`, which git does not track. Each run takes
about 1 GB of memory while it loads, so set `--workers` to the free memory in GB.

The live ledger reads the live plant service (`live/README.md`):

```
python -m live.plant_service --seed 60000 --speed 20
python -m energy.service --plant http://127.0.0.1:9110 --baseline eval/results/<time>-energy/campaign.json
```

| Endpoint | What |
|---|---|
| `GET /today` | The plant's present day so far: energy, demand, power factor, the bill pro rata, carbon, groups, SEUs, and with a baseline the x normal of each load and the waste now (Rs per hour at the marginal rate of the last closed block, audit EN-7: only a load with an accepted model whose excess is at least 3 x its model's RMSE, the 3-sigma limit of a Shewhart chart, ISO 7870-2; ranked by the excess, audit EN-3) |
| `GET /blocks?since=t` | The closed blocks from calendar second `t` |
| `GET /owner` | The owner's view of the blocks held (today and the day before): health, maintenance, operating cost, the plan, the monthly report, the savings check. Built at most every 10 s. |
| `GET /health`, `/maintenance`, `/plan`, `/carbon` | Parts of `/owner`: the machines, the parts, the measures, the months |
| `GET /carbon.csv` | The GHG Protocol rows of the monthly report |

In the forge preview (`LIVE=1 deploy/console-preview.sh`, since 2026-12-05) the ledger runs as the
container `visr-live-energy` on the live plant, with the newest energy campaign that holds the owner's
view baseline. The console reaches it at `/api/live/energy/` (GET only). The replay exporter keeps its
gauges (VISR_ENERGY), and the Grafana dashboard "VISR energy" (`/grafana/d/visr-energy`) draws them:
today's import, bill and carbon, the waste now, the operating cost, health, condition and the days to
each maintenance.
| `GET /metrics` | `visr_energy_today_kwh`, `_kvah`, `_rs`, `_co2_kg`, `visr_energy_md_kva`, `visr_energy_pf`, `visr_energy_rest_kwh`, `visr_energy_waste_rs_per_h{load}`, `visr_energy_x_normal{load, model}` (model is `accepted` or `refused`, EN-2), `visr_energy_health_pct{asset}`, `visr_energy_condition{asset}` (0 normal, 1 watch, 2 alarm), `visr_energy_operating_rs_per_h{asset}`, `visr_energy_maintenance_days{asset, part}`, `visr_energy_plan_saving_rs_year{step}` |

Tests: `python -m pytest energy/tests -q`. They check the register rules, the blocks and the demand,
the balance, the tariff terms, the carbon policy, the regression, 20 min of the real plant, and the
live ledger against the batch ledger.

## First results (2026-12-03)

This small laptop run is older than the fixes of 2026-12-05. The full campaign below replaces its numbers.

`python -m energy campaign --workers 3` on the laptop, 6 h runs: 24 normal runs of the train split for the
baselines (265 full blocks), then 6 normal runs and 3 runs each of F1, F2, F6, F7, F8, F9, F13, F14 and
F15 of the validation split (the same runs as the engine's campaigns). The first pass simulated the
57 runs in 2,293 s. A re-score from the day cache takes 32 s. Contract demand by the rule: 450 kVA.

| Check | Result |
|---|---|
| Balance, exact registers | rest 0.02 % of a block's import (the losses and the feeder export are integrated from 1 s rates) |
| Balance, meter errors | rest about 0.7 %, inside the class 0.5S of the meters |
| Load models with a cycle counter | R2 0.966 press-1, 0.977 press-2, 0.993 lmp-1, 0.999 pierce-1, 0.968 pallet-1 |
| Office loads (change point and schedule) | R2 0.991 aircon-office, 1.000 lights-office and plug-office |
| Site x normal, normal runs | 0.964 to 1.013 |
| F1, press-1 friction | press-1 1.85 at severity 0.78, 1.07 and 1.09 at 0.08 and 0.17 (normal range 0.99 to 1.03) |
| F2, press-1 pump leakage | press-1 1.23 and 1.10 at 0.91 and 0.65. At 0.14: 0.99 (not seen) |
| F6, air leak | air 1.18 to 1.33 times the users' air (normal 0.999 to 1.001), compressor-1 1.05 to 1.08 |
| F7, transducer fails low | air 1.41, compressor-1 1.19 |
| F13, washer heater | washer-1 1.06 to 1.36 (normal 0.93 to 1.01). Its model is weak (CV 18 %), so z stays low |
| F8, cooling pump wear | the pump takes 40 to 61 % of its normal energy: a fault, but no waste |
| F9, tower fill fouling | not seen in energy |
| F14 and F15 (controls) | site 1.005 to 1.026, about the normal range |

## Full campaign on forge (2026-12-05, after the audit fixes)

`python -m energy campaign --hours 6 --licensee TSUISL --tod --train 120 --normal 30 --per-fault 30
--faults F1,...,F16 --workers 8` on forge (`eval/results/20261204T220044Z-energy`, 202 s, 03:30 IST on
5 December: every run came from the day cache). The code includes the fixes of 2026-12-05: the seconds by
machine state with meter errors on (audit EN-1), the air model with plasma-1 cutting as its only input
(EN-15), the judging window from the block that holds the onset and the "below normal" count (EN-16),
and the acceptance of a model (EN-2). 120 baseline days (1,323 blocks). Each run is judged from the 30 min
block that holds its onset. A normal run is judged from a pseudo-onset drawn by the same rule, so the
normal range comes from windows of the same lengths. The run before the fixes is
`eval/results/20261203T125303Z-energy`.

"Above normal": the root load's x normal is above the highest of the 30 normal runs, and its z is above
their highest z. "Below normal": below the lowest x normal and the lowest z of the normal runs. A machine
that takes less energy than normal shows a fault, but not a waste.

| Fault | Root load | Root x normal (median) | Above normal | Of severity 0.5 and up | Below normal | Air above normal |
|---|---|---|---|---|---|---|
| F1 press-1 friction | press-1 | 1.45 | 29/30 | 16/16 | 0/30 | 0/30 |
| F2 press-1 pump leakage | press-1 | 1.06 | 18/30 | 13/13 | 0/30 | 0/30 |
| F3 conveyor-1 jam | conveyor-1 (model refused) | 26.9 | 30/30 | 18/18 | 0/30 | 0/30 |
| F4 punch wear | pierce-1 | 0.99 | 0/30 | 0/13 | 30/30 | 1/30 |
| F5 weld tip | weld-1 | 1.01 | 0/30 | 0/19 | 0/30 | 1/30 |
| F6 air leak | compressor-1 | 1.05 | 30/30 | 15/15 | 0/30 | 30/30 |
| F7 transducer fails low | compressor-1 | 1.18 | 30/30 | 13/13 | 0/30 | 30/30 |
| F8 cooling pump wear | cool-1 pump and tower | 0.95 | 1/30 | 0/19 | 30/30 | 0/30 |
| F9 tower fill fouling | cool-1 pump and tower | 1.00 | 3/30 | 2/13 | 1/30 | 0/30 |
| F10 low gas pressure | gas-1 (no electric meter) | n/a | n/a | n/a | n/a | 1/30 |
| F11 grid sag | incomer-1 (no load model) | n/a | n/a | n/a | n/a | 2/30 |
| F12 dyno drive trips | hot-1 | 1.91 | 30/30 | 17/17 | 0/30 | 0/30 |
| F13 washer heater | washer-1 | 1.30 | 26/30 | 15/15 | 0/30 | 4/30 |
| F14, F15 (controls) | none | n/a | n/a | n/a | n/a | 1/30, 2/30 |
| F16 tight engine | cold-1 | 1.21 | 26/30 | 18/18 | 0/30 | 1/30 |

Reading:

- The ledger sees a fault that raises the energy of its machine: friction, leakage, an air leak, a failed
  transducer, a dyno trip (hot-1 loses its feed-back and imports almost twice its normal energy), a
  hotter tank, a tight engine. At severity 0.5 and up it sees 16/16, 13/13, 15/15, 13/13, 17/17, 15/15
  and 18/18.
- F3, the conveyor jam: 30/30 above normal, because the block that holds the onset now counts, and that
  block holds the short burst of the jam. After the burst the conveyor draws almost nothing. The
  conveyor's model is refused (CV(RMSE) 73.6 %), so this count rests on a model that the acceptance rule
  does not trust, and the live ledger gives it no waste. Before the fix the count was 17/30 and measured
  where the onset fell in its block (audit EN-16).
- The new count sees two faults that lower energy: the worn cooling pump (F8, 30/30 below normal, the
  pump at about 0.95 x normal) and the punch wear (F4, 30/30 below normal). The F4 drop is small and
  steady: pierce-1 at 0.984 to 0.990 x normal with z -4.7 to -5.1, against a normal range of 1.000 to
  1.009. Do not claim F4: the drop does not come from the wear (audit EN-18, 2026-12-05). The plant
  starts every seed with a new punch, and the 9 h warm-up makes about 10,000 hits, so in every normal
  run the punch is late in its life of 20,000 hits (10,000 to 18,000 hits in the judged window). F4
  changes the punch sooner, so its runs pierce with newer punches: the mean stroke pressure falls from
  about 157.5 bar to 153.5 to 155.4 bar, and the energy per block falls about 1 %, at any severity. A
  real plant has punches at all points of their life, and a worn punch takes more energy per hit, not
  less. The fix is in the plant model (a seeded punch age at the start), so it waits for the next
  plant change. The energy does not show F4, but the punch force does: the owner's view reads the force
  against the hits since each change, and F4 punches wear 10 to 48 times their rated rate (health.py; the
  sweep below, 5 of 5 runs in alarm).
- It does not see a worn weld tip (F5), fouled tower fill (F9: 3/30 above and 1/30 below, the level of
  chance), or a gas fault (no gas meter per burner). F10 and F11 have no electric model of their root, so
  their rows are "n/a", not "not seen" (EN-5). These faults are for the causal engine.
- False crossings: on the fault runs, a machine that is not the root crosses its normal range in 2.5 % of
  the cases above and 4.4 % below (17,340 cases; with accepted models only, 2.7 % and 4.3 %). Above is at
  the chance level for the highest of 30 normal runs (3.2 %). But a run reads 37 load models: in 56 of the
  60 control runs some machine crosses its range (43 above, 45 below). The operator view must rank the
  excess and must not raise an alarm for each crossing. The live ledger's waste now uses a 3-sigma
  limit and accepted models only (EN-2, EN-3).
- The site total sees almost nothing (0 to 8 of 30 runs above the normal range of 0.954 to 1.056): one
  machine's excess drowns in the site's day-to-day spread. A saving or a waste shows on the meter of its
  machine, so the meters must be per significant energy use, not one at the incomer.
- Models: 8 of the 37 load models are refused (CV(RMSE) above 25 %): the two air washers (114.8 %),
  conveyor-1 (73.6 %), fume-weld-2 and fume-weld-1 (63.8 % and 63.2 %), crane-2 (52.7 %), apfc-2 (33.4 %)
  and plasma-1 (29.1 %). Both air models are accepted. The air model (m3 = 147.2 + 0.0020 x plasma-1
  cutting s) has R2 0.21 and CV(RMSE) 0.5 %: the intercept holds almost all the air, as the plant model
  has it.

Limits of these numbers: the z values assume independent blocks, but the residuals of a load are
correlated from block to block, so a z overstates the evidence (the normal runs reach z 6.2 on
cool-1-tower). The air washers follow their thermostat, not a straight line in degrees, so their models
stay weak (R2 0.69, CV(RMSE) 115 %).

## Decisions and sources

| Item | Value | Source or reason |
|---|---|---|
| Demand block | 30 min | JSERC Supply Code 2015, clause 2(tt) |
| Load factor | kVAh / (contract kVA x hours) | Supply Code 2015, clause 2(rr). The clause allows the contract demand or the actual demand. The ledger uses the contract demand (project choice). |
| Site and tariff | The demo plant stays in Jamshedpur (its weather and cooling design). Its tariff is Jharkhand's, with TSUISL as the licensee | Operator decision 2026-12-03. The demo site is a supplier in the Adityapur auto cluster, where TSUISL and JBVNL both hold a licence, and TSUISL has the lower rates. A site in another state (the SME clusters of the Schneider plan: Belgaum, Coimbatore, Indore, Kolhapur, Morbi, Tirupur) gets its state's tariff file at deployment. |
| Time of day | on, with the JSERC bands (off-peak 0.85, normal 1.00, peak 1.20) | Operator decision 2026-12-03. Rule 8A of the 2023 consumer rules applies ToD to C&I consumers above 10 kW from 1 April 2024 (a March 2026 draft moves the date to 1 April 2027). The JSERC FY 2026-27 orders still list it as an option. `--no-tod` gives the flat tariff. A plant that runs all day pays about 1.7 % more under these bands unless it moves load into 22:00 to 06:00. |
| Contract demand | the highest 30 min demand of the baseline days, rounded up to 25 kVA: 450 kVA on the baseline of 2026-12-03 | Project choice. A demand up to 110 % of it costs no excess charge. |
| Duty | Rs 0.05 per billed unit (kVAh) | TSUISL order para 4.4, after the High Court judgment of 5 January 2026 |
| Grid factor | the CEA factor of the block's financial year: v20.0 0.727 (FY 2023-24), v21.0 0.710 (FY 2024-25), v22.0 0.675 (FY 2025-26) | Operator decision 2026-12-03: the latest CEA versions. The GHG Protocol takes the factor of the reporting year. The v21.0 and v22.0 values come from secondary sources, because the CEA file did not open for the fetch tool, and the report says so. `--carbon-policy confirmed` uses only the values read in the CEA file. |
| Gas | 2.11 kg CO2 per scm at 10,000 kcal/scm GCV | IPCC 2006 (56.1 kg/GJ NCV), NCV = 0.9 GCV. Read the GCV from the invoice. |
| Diesel | 2.66 kg CO2 per litre | IPCC 2006 (74.1 kg/GJ, NCV 43.0 TJ/Gg). The density 0.835 kg/l is a project choice inside the IS 1460 limits. |
| Meter class | 0.5S for the electric registers, 1 % gas, 0.5 % diesel | IEC 62053-22 (as in `plant/model/meters.py`). The gas and diesel classes are project choices. |
| SEU cut | the loads that make 80 % of the metered load energy | Project choice. ISO 50001 leaves the criteria to the organization. |
| Cost shares | energy charge by kWh per block, demand charge by the kWh of the maximum-demand block | The coincident peak convention. A tariff rule gives no share per load. |
| Value of an excess kWh | the marginal rate: the energy charge of the block's band, in kVAh at the block's power factor, plus the FPPAS and the duty | Audit EN-7. The common practice for a saving. The bill's average Rs per kWh holds the demand charge (about a seventh of a TSUISL bill), so it overstates a waste by about that share. The demand charge changes only when a kWh sets a new maximum demand. |
| Terms left out of the bill | the prompt payment rebate (2 % for TSL) and the voltage rebate (0 % in the FY 2026-27 orders) | Audit EN-9. The prompt payment rebate depends on the date of payment, not on the meters. The bill's notes name both terms. |
| Calendar | the block dates of the plant's weather year (2025), the tariff of FY 2026-27 | Audit EN-11. The weather file sets the dates, so the carbon factor is that of the blocks' financial year. The bill's notes give both years. |

The feeder registers of the plant count import only. feeder-c runs backwards when the hot-1 dyno feeds
back more than the rest of psu-c takes. The ledger makes the feeder's export register from its signed
power tag and reads it through the feeder's own meter (the gain and the resolution of the import
register, audit EN-8), so the balance closes. The hot-1 export comes from the diesel of the engine under test. The
groups, the energy review and the baselines use each meter's import. The bill credits the export to
hot-1.

`plant/model/meters.py` cites the Maharashtra kVAh billing for the tariff meter. The site is in
Jharkhand, and JSERC also bills HTS in kVAh. The ledger uses the JSERC terms.

## The owner's view (2026-12-05)

The Schneider Yuva Yodha Challenge 04 brief asks for real-time visibility, a lower specific energy,
decarbonisation and SME competitiveness, with predictive maintenance, carbon accounting, load shifting
and an energy audit among its ideas. The owner's view gives these from the plant's own signals, with or
without a fault.

| What the owner sees | How | Source of each number |
|---|---|---|
| Part health and the time to its next maintenance | the CNC counters, the compressor's running hours, oil aging at its temperature, the punch force trend, the brake stop time, the filter drop after cleaning, transformer insulation aging; the rate of use of the period gives the date | `data/maintenance.json`: Atlas Copco and press maker intervals, the plant's ratings (catalog.py), IEC 60076-7, the Arrhenius rate rule |
| Machine condition (normal, watch, alarm) and its reason | energy against the accepted model (z corrected for the residuals' autocorrelation), measured indicators against their normal blocks, fault states, the punch wear rate against its rating | Shewhart warning and action limits (ISO 7870-2) |
| Maintenance cost and downtime | parts price plus labour at the Jharkhand minimum wage; a price that no source gave is marked missing, never guessed | Indian listings, the 2025 wage notification |
| Operating cost of each machine | its share of the bill plus its maintenance accrual, per hour and per cycle | tariff.py, health.py |
| Energy per unit | direct, and with the utilities, building and losses allocated (`allocate.py`) | the plant's branch flows, the air model, floor areas, I2 shares |
| Plan and break even | repairs (the most a repair may cost for a 12-month payback), air leaks, a VSD compressor, idle stops, a night-band load shift, rooftop solar, the power factor; payback, NPV and a monthly cumulative line for each | measured savings; costs in the book; NASA POWER irradiance and the PVWatts losses for solar |
| Carbon and cost by month | metered months, and a projected year from the baselines and the 2025 site weather; GHG Protocol CSV | CEA factors, IPCC 2006 |
| Savings check | IPMVP Option B for one load, and the smallest saving each model can claim | ASHRAE Guideline 14 |

The solar measure reads the hourly irradiance of the site from NASA POWER (the source and the point of the
weather file), kept in the gitignored data folder:
`https://power.larc.nasa.gov/api/temporal/hourly/point?parameters=ALLSKY_SFC_SW_DWN,T2M&community=RE&longitude=86.18&latitude=22.8&start=20250101&end=20251231&format=CSV&time-standard=LST`,
saved as `data/weather/nasa_power_jamshedpur_2025_hourly_solar.csv`. Without the file the plan has no solar
step and says so.

Checks on forge (2026-12-05, every run from the day cache):

- Baseline: `eval/results/20261205T101347Z-energy` (the full campaign again, so that the baseline holds the
  condition statistics, the usage by hour and the residual autocorrelation). Its fault counts are those of
  the campaign above.
- Sweep: `eval/results/20261205T102215Z-sweep`. 115 runs of 6 h: 10 normal, 5 of each of the 16 faults and 5
  of each of the 5 pairs. Every run gave the whole view, with 0 crashes and no missing or infinite value.
  Machine in alarm, out of 5 runs: F1 press-1 4, F2 press-1 2 (1 watch), F3 conveyor-1 5 (it reports
  "tripped"), F4 pierce-1 5 (the punch wears 10 to 48 times its rated rate), F6 compressor-1 5 (with the leak
  repair in the plan), F7 compressor-1 5, F8 cool-1-pump 5 (its flow falls), F12 hot-1 5. F13 washer-1 and
  F16 cold-1 reach watch in 2 and 1 of 5: the view judges the whole run, and the campaign above, which
  judges from the onset block, sees them in 26 and 26 of 30. F5, F9, F10 and F11 show no alarm on their root,
  as in the campaign: these are for the causal engine.
- Alarms that no fault explains: 1 of the 10 normal runs (press-2) and 2 of the 10 control runs. With 37 load
  models at a 3-sigma limit, chance gives about 0.1 a run.
- The punch: normal runs read 1.60 N more force per hit, the plant's rating (213.6 kN x 0.15 / 20,000).
  F4 runs read 15 to 77 N per hit. Two F4 runs had fewer than 200 hits on a new punch, too few for a line.
  In every normal run the punch is late in its life (health 9 to 14 %), the start state of audit EN-18.
- Live: the plant service at 100 x with F1 at 1 h and F6 at 2 h after the warm-up, and the live ledger with
  the new baseline. After 3.9 h, `/health` named press-1 in alarm (1.70 x normal) and compressor-1 in alarm.
  `/plan` added the leak repair and both repairs, `/maintenance` gave all 11 parts with data, and
  `/carbon.csv` and `/metrics` answered.

Limits of these numbers:

- The rate of use, and so every date, comes from the period that the view reads. A 6 h record gives a rough
  rate. The live service holds two days.
- The register of the demo plant (the hours since each service, the transformer ages) is drawn per factory.
  A real site enters its own records.
- The savings check gives very small minimum savings (under 1 % for most loads), because the plant model's
  loads vary much less than real loads. A real site gets larger figures from the same formula.
- The plan's upper bounds (idle stops, the load shift, the VSD) assume that every idle or peak kWh can go.
  The process owner checks each one.
- hot-1 shows a negative operating cost: its share of the bill credits the energy it feeds back, and the
  diesel that makes that energy has no price in the ledger.

## Not built yet

- The good-part count: the plant has no frame verdict and no reject path. An engine that fails the leak
  test or the cold test goes on down the line. Energy per unit counts every unit.
- Energy per frame and per engine from the tracking table (`plant/floor/tracking.py`). The ledger counts
  the units per block from the plant's counters.
- The tariff file of a second state. Karnataka (Belgaum, HESCOM, HT-2(a)) needs the KERC combined
  tariff order of 2025: the copy found online refused the fetch tool, and the secondary figures give no
  date or company.
- Quotes for the prices built partly on an assumption (marked "assumed" in the report, `price_assumed`
  in the book): the plasma electrode, shield and swirl ring, the press-2 brake lining, the transformer oil
  test. A motor upgrade to IE4 waits for a confirmed IEC 60034-30-1 table.
- The console's Energy drawer (the workspace) still sums power samples. The page `/energy` (2026-12-06,
  dashboard/README.md) and the workspace lenses read the ledger. The drawer must read it too, or link to the page.
- The narrator's text for the monthly report (the local model writes it from the totals, and a checker
  refuses any number not in them).
