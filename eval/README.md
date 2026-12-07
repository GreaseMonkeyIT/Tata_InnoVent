# eval: the score harness

This package scores the engine against ground truth (`ideas.md` section 16). Before it, VISR had one
pass or fail per scenario and no accuracy number. The harness runs many random trials, scores each
one against the truth that the simulator knows, and reports every rate with its sample size and a
95 % Wilson interval.

| File | Content |
|---|---|
| `metrics.py` | The metric definitions: verdict, detection, top-1, top-3, mean reciprocal rank, delay, false alarms per hour, trip card precision, recall, lead time and ETA error. Pure functions. |
| `legacy.py` | One trial of today's engine (v1, the box engine) on the box's plant simulator (`plant/sim/main.py`), through `correlation/service.py` as on the box. |
| `harness.py` | The campaign: plans the trials, runs each one in a fresh process, scores them and writes the report. |
| `nodes.py` | The node score: every node of the plant with one method (below). `--save-models` also writes `models.pkl` for `cf.py` and `joint.py`. |
| `cf.py` | The counterfactual root (`ideas.md` 12.3 step 10) and the replay error of the twin (step 8), on the saved models of a campaign. |
| `joint.py` | The joint pass of the twin (step 9): the nodes with a chained input refitted on free replay inputs, for the twin only. |
| `dowhy_check.py` | The reference check of the counterfactual root against DoWhy-GCM: synthetic models with a known root, and the validation fault runs of a campaign. |
| `tests/test_metrics.py` | Unit checks of the metrics on hand-made timelines. |

## Run

From the repository root, with the project venv `.venv` (laptop: Python 3.11.9 from pyenv-win, made
with uv from `correlation/requirements.txt` plus pytest, numba and pymodbus 3.6.9; forge:
`~/visr-venv`, Python 3.14). The venv is in `.gitignore` and `.stignore`, so each machine has its own:

    uv venv --python <pyenv 3.11.9 python.exe> .venv
    uv pip install --python .venv/Scripts/python.exe -r correlation/requirements.txt pytest numba pymodbus==3.6.9

```
python -m eval.harness --runs 30 --calm 10
python -m pytest eval/tests -q
```

Each run writes `eval/results/<UTC time>-<split>/`: `runs.jsonl` (the raw pass timelines),
`report.json` and `report.md`. The results folder is gitignored. Copy a number into a document only
with the name of its run folder.

## Rules

1. **Two seed ranges.** The tuning split (seeds from 10,000) is for development. The test split
   (seeds from 900,000) is held out. The harness runs it only with `--freeze`, at the freeze of
   phase 4 (`ideas.md` 13.1). Nobody looks at the test split before then.
2. **Name what was scored.** Each report records the git commit, whether the tree had changes, and
   a hash of the engine settings, the engine source and the simulator.
3. **Intervals.** Every rate has its n and a 95 % Wilson interval.
4. **One process per trial.** `service.py` keeps its memory in module state, so a second trial in
   the same process would inherit the first one's baselines.

## How a trial runs

1. **Learn:** the plant runs normally for 30 min. The engine runs a pass every 10 s (the box's
   `ENGINE_INTERVAL`), and its baselines learn and mature.
2. **Lock:** every baseline is locked, as the operator does on the box after a soak (LOG-089).
3. **Calm:** a random calm stretch of 5 to 20 min, so that the fault onset is not at a fixed time.
4. **Fault:** the scenario's fault at a random magnitude.
5. **Watch:** 15 min (25 min for PS2, whose cascade is slow). The harness emulates OpenPLC's thermal
   latch and records each trip.

A calm run (PS0) watches 1 h with no fault. The calm stretch before each onset also counts as calm
time for the false alarm rate.

| Scenario | Fault | True root | Magnitude range (scripted value) |
|---|---|---|---|
| PS1 | press-1 bearing friction | press-1 | 1.5 to 2.3 (1.9) |
| PS2 | compressor-1 pressure transducer fails low | compressor-1 | reads 4.5 to 6.5 bar (5.5) |
| PS5 | cool-1 pump wear | chiller-1 | pump health 0.35 to 0.60 (0.45) |
| PS7 | supply dip | incomer-1 | 80 to 90 % of nominal (85 %) |

The ranges are project choices: about 20 to 35 % around the scripted fault.

## Definitions

- **Verdict:** the first root that holds rank 1 for 3 consecutive passes (30 s). An operator acts
  on a root that holds, not on one pass.
- **Detection:** a verdict inside the watch window.
- **Top-1:** the verdict is the true root. **Top-3:** the true root is in the top 3 of the verdict
  pass. **MRR:** the mean of 1 / rank of the true root in the verdict pass (0 when it is absent).
- **Delay:** seconds from the onset to the verdict pass.
- **False alarm:** a verdict while the plant is calm. One episode counts once.
- **Trip card:** true when its machine trips inside the watch window. A trip is covered when a card
  for that machine came before it. Lead time and ETA error are measured on the first card.

## Scope and limits

- Only the plant families run here (rail voltage, coolant temperature). PS3 (network), PS4A and PS4B
  (SCADA integrity) and PS6 (edge plane) run in other layers on the box and need a box campaign.
- The API's slow-drift trip rule (BOOK.md chapter 9) is not in the engine, so it is not scored here.
- This is a tuning-split score. The engine was tuned on these scenarios, so it is still an optimistic
  number. The held-out split and the public datasets (`ideas.md` 16.4) give the honest one.

## Where the campaigns run

On forge the campaigns run outside the cluster at low priority, from the synced worktree
`~/VISR_Overhaul`, with a user venv `~/visr-venv` (numpy, pytest):

    screen -dmS visr-eval bash -c "cd ~/VISR_Overhaul && nice -n 10 ~/visr-venv/bin/python -m eval.nodes --hours 6 --runs 8 --faults F1,F6 --fault-runs 10 > /var/tmp/visr-eval-nodes.log 2>&1"

## Node score, one method for every node (`nodes.py`, 2026-10-15)

The machine score before it (`machines.py`, removed 2026-10-19) had a hand-written input list,
model size, filter set and phase input per machine, and scored faults that are not on the agreed
list. `nodes.py` builds every node from the plant's documents (`plant/model/wiring.py`: a node's
feeds, PLC commands and measures) with one rule: the same model size and filters for all,
categorical commands one-hot, the residual spread per command state. The data are whole-plant runs
with the site weather and the material flow, on separate days of the year per split:

| Split | Seeds | Use |
|---|---|---|
| train | from 30,000 | the models learn here |
| tuning | from 40,000 | development |
| validation | from 60,000 | a change stays only if it holds here too |
| test | from 940,000 | only at the freeze (`--freeze`) |

Inside a split, the normal runs take the seeds from +0, fault j of the list from +1000 (j + 1), the
pairs from +17,000 + 100 j, and the blind trials from +20,000. `eval/nodes.py` refuses a count past
its block (more than 1,000 normal runs, 16 faults of 1,000 runs, or 30 pairs of 100 runs), because the
runs would reuse the seeds of the next block (audit EV-1). The tuning split has no room for blind
trials: 40,000 + 20,000 is the first validation seed, so `eval/blind.py --split tuning` stops (audit
EV-2).

Days of the year (`day_of_year`, since LOG-114): the year is cut into blocks of 7 days, and the
blocks go to train, tuning, validation and test in turn. No run starts on the last day of a block,
so a run that crosses midnight stays in its own block. Each split has 78 days, with 6 to 9 days in
every month. Run k of a split goes to the month `MONTHS[k % 12]`: 4 training days fall in January,
April, July and October, and 12 training days cover all 12 months. The seed still sets the start
hour, the noise and the material flow. A run can be at most 24 h long, warm-up included.

Inside the month, round `k // 12` picks the day from a fixed order of the month's days (since
2026-11-16). A split uses every day of a month once before it uses a day again. The train split
keeps the first 2 days of the order (`FIT_DAYS`) for the fit rounds, and the later rounds go round
the other days. The default campaign has 120 training runs on all 78 days of the train split: 24 fit
runs on 24 days, and 96 runs for the spreads and the limits on the other 54 days. No day of the year
has a fit run and a limit run. A limit day can have two limit runs, with another plant seed and
another start hour. Another split of the training runs (`--calib fit3`, `fit4`, `thirds`) can share
days: the campaign prints a warning, and the report's first line gives the count. Before this rule
the 120 runs were on 74 days, and 24 of the 96 limit runs were on a day that a fit run also had.

Warm-up and lead (since LOG-116): the plant runs 9 h before a run is scored. That is 3 x its
slowest time constant, the transformer top oil (180 min), so about 5 % of the gap from the start
state is left. It was 30 min, and the oil still heated through the scored hours. The last 2 h of the
warm-up (the longest filter time constant) are recorded as the run's lead. The lead runs through the
model's filters, so they start from history, as in a plant that runs all the time. The lead is not
fitted, calibrated or scored. The onset times of the faults count from the end of the warm-up.

Training days (`fit_and_calibration`): the training runs come in rounds of 12, one day per month.
Since LOG-118 the default is `--train 120 --calib fit2`: the first two rounds (24 days, 2 per
month) are the days the models fit on, and the other eight rounds (96 days, 8 per month) set the
residual spreads and the alarm limits. So both cover the year. The rule `thirds` (every third round
sets the spreads, the default of LOG-114 to LOG-117) stays as an option.

    python -m eval.nodes --hours 6 --runs 8 --splits tuning,validation

Alarm rules (`--rule`). The default is `cusumkv` (LOG-118). The other rules stay as options. All
work on the standardized residuals z (the residual divided by its spread for the PLC state):

- `gate`: the rule of today's engine. A node alarms when at least 79 of the last 120 samples have
  |z| above 3.5 (the 35th percentile of the window above 3.5). The window forgets. A machine that
  works in short cycles (a press bend of 8 s in about 41 s) never fills it.
- `cusum`: a two-sided CUSUM on each output, S+ = max(0, S+ + z - 0.5) and S- = max(0, S- - z - 0.5).
  The node alarms when a sum passes its limit h, and the alarm ends when the sums fall back to 0.
  Samples outside the training range add nothing.
- `cusumk`: CUSUM with a k per output from the slow bias of the calibration days: the 0.99
  quantile of |mean z| over 30 min windows, never below 0.5.
- `cusumkv` (the default): `cusumk`, and also a one-sided CUSUM on the variance of each residual,
  for a fault that adds noise with no shift (a worn welding contact tip, F5). The statistic is the
  residual less its 60 s mean, squared, divided by its calibration variance, less 1. Its k and h
  come from the calibration days by the same rules. Not on controller outputs (an output of the
  asset's own control loops, such as an on/off valve): their residual is a switching error.
- `both`: the gate or plain CUSUM (the combined Shewhart-CUSUM scheme).

The spike rule (`--spike`, off by default, 2026-10-28), with any rule. The CUSUM cannot see an event
that lasts one poll: its limit is the largest sum of the calibration days, which a slow bias builds
over hours. In the last campaign a dip of 0.2 s (F11 level 0.4) showed in incomer-1.v_min_v in one
poll, with z about -598 (seed 51006), and the node's sums reached 156 (seed 51006, a sample outside the
training range) and 598 (seed 51005, covered) against its limit of 2,266.
The spike rule is the Shewhart part of the combined Shewhart-CUSUM scheme (Lucas, 1982): a sample
alarms when its largest |z| over the node's outputs passes `h_spike`. The limit is per node, from the
calibration days by the rule of the CUSUM limit (`cusum_limit` on the day maxima of that statistic:
the largest by default, `--alpha` and `--limit` as for h), never below 3 (the Shewhart limit). It reads
z before `--clip`, and `--confirm` does not hold it back. An alarm of the rule lasts its sample, and its
change point is its sample. Nothing in it is set for a node, an output or a fault.

Coverage and the spike rule: a sample outside the training range counts for the rule when the sample
before it was covered (`spike_judged`: the first second outside). An event of one poll that reaches
the node's inputs in the same poll takes them out of range in that second, and the coverage rule hid
exactly that sample (seed 51006). A node that stays outside its range keeps its "don't know" after the
first second, so a long excursion (a hot day, a fault upstream) gives the rule one sample, not hours.
The limit is taken over the same samples of the calibration days, so it holds their first seconds
outside the range too. The cost: a victim whose inputs leave their range in one second can pass the
limit in that second, by an extrapolation error larger than any of the calibration days. The root
rules then weigh it as any victim alarm.

To measure it, a campaign with `--spike` against the same campaign without it, on the tuning split,
then the validation split (`--splits tuning`, `--splits validation`). The report's node rows give
`h_spike` (set for every campaign, used only with `--spike`), and its `meta` records `spike`.

Limits: each node takes h from its calibration days. The default (`--alpha` not set) is the largest
calibration-day maximum, so with 96 spread runs a node passes it on about 1 normal run in 97. With
`--alpha`, the split-conformal quantile of the day maxima at that alpha, and with `--limit gumbel` a
Gumbel fit to them. Never below the textbook 5.

Coverage ("don't know"): a sample counts only when every feature lies inside its training range
(with a 10 % margin). Two kinds of input do not count, because a fault of the node itself can drive
them out of range: an output of the asset's own control loops (LOG-117), and a feedback input, one
whose node can be reached from this node's outputs through the documents (`feedback_inputs`,
LOG-118: a failing cooling pump heats the water the compressor returns to cool-1).

Counter changes (`--cmd-delta`, the default since 2026-10-28). A PLC counter among a node's commands
(`is_counter` on the training runs: whole numbers that step up, mostly by one) also enters as its change
since the last sample (`d:<tag>`). A counter that steps by one at a cycle event carries the phase of the
cycle, which its level and its filters do not resolve. A step down is a reset (a new electrode), and
its change is then the new value. On the validation split (LOG-128, 30 runs per case) the changes left
detection the same, raised the root named from 300 to 305 of 390, and raised pierce-1's R2 from 0.17 to
0.80. The reset rule came after that campaign and is not measured yet. `--no-cmd-delta` turns the
changes off. A saved node keeps the inputs it was trained with (`delta_in`), so the models of a
campaign before the change, and a live pack made from them, work as before: a node from before
2026-10-22 has no change inputs, and one from before the reset rule takes the plain change.

Root naming (`score_fault`): "root first" is the strict count, the first machine to alarm and no
tie. The engine's rule ("root named", the graph rule, `top1_g120`): of the machines that alarm
within 120 s of the first, those downstream of another candidate in the documents drop out
(`downstream`, unless the two are in a cycle), and the earliest of the rest is named. Machines that
alarm in the same second are split by the earlier change point (Page's estimate, `change_point`:
the sample after the last zero of the single CUSUM sum that passed its limit). The change point
alone is also reported (`top1_cp`).

The engine's root of a single fault (since LOG-124, `--root cf`, the default): the counterfactual
of `cf.py`. A campaign with fault runs saves its models, runs `cf.py` on the single-fault runs
(`cf-root.json` and `cf-root.md` in the results folder) and puts its root into the report as
"Root named (counterfactual, the engine's rule)". The graph rule stays in three places: as the
cross-check column of the report, as the fallback (`cf.py` takes the graph rule's root when no
reset removes any trouble), and as the rule for fault pairs. `--root graph` scores the graph rule
only (no `cf.py` run, about 10 to 15 min less on forge).

Fault pairs (`--pairs F6+F13,F7+F8 --pair-runs 10`, LOG-118, ideas.md 11.9 and 11.10): runs with
two faults, each at its own random severity and onset (`simulate_multi`). The engine names as roots
the machines that alarm after the first onset, except one that a machine upstream of it in the
documents (not in a cycle with it) alarmed before, by at most 120 s. A pair passes when every real
root (not the control cases F14 and F15) is named and has alarmed for its own fault: a first alarm
after its onset, or, when the other fault already holds the machine in alarm, a single CUSUM sum of
the machine that crosses its limit with a change that began after the onset (`crossings`).

Fault timing (`fault_step`, 2026-10-28). The plant steps every 0.1 s (`DT`). A fault goes on at the
start of the first step at or after its onset (at most 0.1 s late, inside one poll). A transient fault
(F11, a dip of the IEC 61000-4-11 class 3 durations) clears its duration after it went on. When that
time falls inside a step, the plant steps to it, the fault clears, and the plant steps the rest of the
0.1 s (a sub-step). Before, the clearing was tested only at the start of a step, so a dip shorter than
a step (level 0, one cycle, 20 ms) went on and off with no step between, unless its onset fell less
than 20 ms before a step: in the last campaign that rule predicted the missing dips in 10 of 10 F11
runs. The other levels last 10, 25 and 250 cycles, whole steps, and their runs are the same as before,
value for value. `simulate`, `simulate_multi` and the live plant (`live/plant_service.py`) step the
faults with the same function.

The range rule (`fault_ranges.ends`) runs on a separate plant of the seed (`new_plant(seed)`, since
2026-10-28), so a fault run is the normal run of its seed until the onset, value for value. Before,
`simulate` ran it on the plant of the run for every fault that is not binary, and `simulate_multi`
always. It moved the cooling pump's operating point and gave a start transient that the normal run of
the same seed has not (at most 1e-10 of a value after the warm-up, LOG-125). The magnitudes are the
same: the separate plant is the plant of the run before its first step.

The plant takes a short step (checked 2026-10-28). Its integrators scale with the step (the motor speed
in adaptive substeps, backward Euler for the heat, exact exponentials for the relays), its events and
timers count seconds, a cycle event (a punch hit, a conveyor move) is found as a crossing in the last
step, so two sub-steps count it once, and the compiled kernels (`plant/model/_jit.py`) solve the motor
circuit and the network with no step. From the same state, two sub-steps of 0.02 s and 0.08 s against
one step of 0.1 s moved the readings by at most 3 % (lmp-1 in a bend, the ram's explicit step) and
passed the plant's checks. Two things differ after a sub-step, both inside the plant's own rules: the
network solves once more, and a weld cell in a seam draws its current ripple once more, so its noise
after the dip is another draw of the same distribution.

LOG-115 and LOG-118 have the scores of the rules.

Switches for experiments (LOG-118).

| Switch | Values | What it does |
|---|---|---|
| `--root` | `cf` (default), `graph` | the rule that names the root of a single fault (LOG-124) |
| `--calib` | `fit2` (default), `fit3`, `fit4`, `thirds` | `fitK`: the first K rounds of 12 training days fit, every later round sets the spreads and limits |
| `--alpha` | none (default) | the chance that a normal day passes a node's limit; none: the largest calibration-day maximum |
| `--limit` | `conformal` (default), `gumbel` | `gumbel`: the limit from a Gumbel fit to the day maxima |
| `--clip` | none (default) | robust CUSUM: \|z\| is capped at this value before it enters a sum |
| `--confirm` | 0 (default) | an alarm counts once it has lasted this many seconds |
| `--cap` | none (default) | each CUSUM sum holds at this multiple of its limit, for example 2. The alarm then goes off soon after the cause is gone. With no cap a sum has no upper limit (2026-11-16, not measured yet) |
| `--cmd-delta` | on (default since 2026-10-28) | a PLC counter among a node's commands also enters as its change since the last sample, and a step down counts as a reset (LOG-128); the switch stays so that older command lines run |
| `--no-cmd-delta` | off (default) | leave the counter changes out, as before 2026-10-28 |
| `--spike` | off (default) | the spike rule: one sample whose largest \|z\| passes a limit per node from the calibration days alarms; outside the training range only the first sample counts (2026-10-28) |
| `--no-feedback-rule` | off (default) | count feedback inputs for coverage, as before LOG-118 |
| `--no-added-loop-inputs` | off (default) | leave out the loop outputs that `wiring.py` adds to a machine's own node |
| `VISR_FACTORY` (environment) | 0 (default) | another factory: other calibration biases of the instruments |
| `VISR_HIDDEN` (environment) | 32,32 (default) | the hidden layers of every node's network |
| `VISR_VAR_STEADY_S` (environment) | 0 (default) | the variance statistic leaves out this many seconds after a change of the PLC state |

The report records the rule, the split, the limit settings, the network size, the factory and the
instrument switch in its `meta`.

The instruments draw their noise per tag from the tag's own stream (`Instruments.read_column`,
seeded by the run and the tag), so a change to the documents does not change the noise of the other
readings.

The engine view (since 2026-10-17): `view()` saves each run once as the engine sees it, after the
documents and the instruments, in `eval/cache/view/` (`VISR_VIEW_DIR` moves it). Text states are
stored as integer codes with their names (`Text`). The main process of a campaign holds only the
paths. Each node worker loads only its own tags, and a scored run only while it scores that run.
The values are the ones `record()` gives, so a report does not change. The key holds a hash of the
plant code, `wiring.py`, `instruments.py` and the encoding, so a change to any of them makes new
views.

Loop nodes and the air header (since LOG-117): the documents (`plant/model/wiring.py`) list the
PLC control loops of the plant (`loops`): compressor-1 load and unload on the header pressure, the
cooler valves of press-1 and lmp-1 on their oil temperature, the tower fan on the basin
temperature, the washer-1 heater on its tank temperature, and the ced-1 burners on the tank and oven
temperatures. Each loop gives a node `<asset>:loop`, with the measured variable in and the controller
output out. A text output (the compressor's state) becomes one output per category. A machine's own
node takes its loop outputs as inputs. The air header is a node too (`compressor-1:air`): the
compressor's state and the modelled users in, the transducer at the receiver and the gauges at the
users out.

Coverage rule: an input that is an output of the asset's own control loops does not count for
coverage. When a fault drives a machine's own controller where it never went (compressor-1 loaded
for hours under F6 or F7), that is a symptom. Before, the node said "don't know" there.

Faults are scored per machine: a machine alarms when the first of its nodes alarms, and the root
must be that machine.

Each fault trial also reports the delay from the root's first activity: the first second after the
onset at which a state command of the root (a phase, a state) changes. A fault in an idle press acts
only when the press moves.

First job: false alarms per node in normal running. Fault trials follow when the magnitude rule of
the fault registry (`plant/model/faults.py`) is decided.

Details of the method (2026-10-16):

- Training: 12 days, 9 to fit and 3 held out for the residual spreads and the R² (in-sample
  residuals are small by construction and make every new day alarm). Spreads from the covered
  samples when at least 600 are covered, else from all; a node with no finite spread stops the run.
- "Don't know": no alarm where a node's inputs leave their training range (10 % margin); the report
  gives the share of time covered.
- One filter set for every node: 5 s, 30 s, 2 min, 10 min, 30 min and 2 h.
- The data are read through the virtual instruments (`plant/model/instruments.py`), with the ranges
  of the metered quantities from the plant's documents (`wiring.instrument_ranges`). Set
  `VISR_INSTRUMENTS=0` for exact signals.
- The gate is today's (35th percentile of |z| over 120 s above 3.5), computed as a rolling count: at
  least 79 of 120 samples above 3.5. That is exact except one sample short of it, where the count
  rule gives no alarm (5 of 290 alarm samples in a check on 5,000 random samples, never an extra one).
- Fault trials: `--faults F1,F2,...` with the magnitude rule of `plant/model/fault_ranges.py`. Per
  fault: detection on the true root node, the root alarming first (top-1), the delay, the number of
  nodes alarmed, and the alarms before the onset.

### Speed (2026-10-16)

These changes make an engine iteration faster. They do not change the method.

- **Simulated-day cache.** The tags of a run depend only on the plant code, the weather file, the
  seed, the length and the fault. `record()` saves every tag of a run, before the instruments, to
  `eval/cache/<seed>-<key>.npz`. A later campaign loads the run when the key matches. The key holds
  a hash of the files in `plant/model/` (except `wiring.py` and `instruments.py`), the weather file
  and the source of `simulate()` and of the fault timing (`fault_plan`, `fault_step`, since
  2026-10-28). A change to the plant makes new keys, so a stale day never loads.
  The documents (`wiring.py`) and the instruments are applied at load time, in the same order as
  before, so their noise is the same. A 2.7 h day takes about 2.7 MB. `VISR_CACHE=0` turns the
  cache off and `VISR_CACHE_DIR` moves it. The folder is in `.gitignore` and in `.stignore`, so
  each machine keeps its own cache. A plant change makes new keys, and nothing reads the old files
  again: `python -m eval.prune_cache` lists the files of old plant and view versions, and
  `--delete` deletes them. It keeps the current versions and any file whose key it cannot read, and
  it stops when a folder has no file of the current versions (audit OP-1, 2026-12-05). On forge the
  cache is on the slow disk (`eval/cache` is a link to `/mnt/slowdisk/visr-cache`).
- **Nodes in parallel.** Each node trains and then scores every run in its own process, with its
  own tags only. The nodes are independent, so the report is the same as in one process.
- **Memory.** A run's columns are numpy arrays, 8 bytes per value. As lists of Python floats they
  took about 32 bytes per value: campaign 6 (348 runs of 6 h) grew to 12 GB on forge.
- **Filter bank.** `FilterBank.run` uses block matrix products, not a loop over the samples
  (`twin/node_model.py`). It equals the loop to 1e-14 of the signal (test: 1e-9).
- **Proof.** A small campaign (`--hours 2.2 --train 2 --runs 1 --faults F1,F6 --fault-runs 1`) ran
  with the code before these changes, then fresh, from the cache, and from the cache with the nodes
  in parallel. The three new reports are identical. Against the old code, every alarm, episode and
  fault result is identical. The R² values differ in the 11th digit, from the rounding of the
  filter bank. Wall time: 111 s (old), 103 s (fresh), 20 s (cache), 7 s (cache and parallel nodes).
- **forge.** A 32-run campaign (`--hours 6 --train 12 --runs 4 --faults F1,F6,F9 --fault-runs 2
  --workers 14`): 289 s fresh, 50 s from the cache, identical reports. A 6.5 h run takes 86 s (143 s
  in campaign 6, before the plant speed paths of `plant/model/README.md`). About 7 MB per cached day.

## The twin and the counterfactual root (`cf.py`, `joint.py`, 2026-10-19, LOG-122)

    python -m eval.nodes --hours 6 --runs 8 --faults F1,...,F16 --fault-runs 10 --pairs F6+F13,F11+F5,F7+F8,F1+F15,F14+F9 --save-models
    python -m eval.cf eval/results/<UTC time>-nodes --tag c4 --workers 14
    python -m eval.joint eval/results/<UTC time>-nodes --workers 14
    python -m eval.cf eval/results/<UTC time>-nodes --tag c5 --twin-models --workers 14

`--save-models` writes the trained nodes as plain data (`Node.state`, so that a file written by
`python -m eval.nodes` loads in another program), the documents and the paths of the scored views.
With it, a campaign gives the same report as without it (T1 against P3: the same `report.md`).

`cf.py` recomputes the alarms and the graph rule of every fault and pair run with the saved models,
then explains each run with the twin (`twin/twin.py`, `twin/README.md` CP-3 has the method). It writes
`cf-<tag>.json` and `cf-<tag>.md` into the results folder. The JSON keeps the normalized terms of
every window (the trouble per node, and the trouble that each suspect's reset removes per node), so
a new rule on them needs no new replay. Since 2026-10-22 it also keeps `sig2`, the free-replay
variance of each output (`free_variance`), which the live engine needs too (`live/engine.py pack`
computes it the same way, from the calibration windows without the suspects' replays).

| Switch | Default | What it does |
|---|---|---|
| `--window` | 900 | seconds of the window before the alarm |
| `--post` | 120 | seconds after the alarm, and the span in which a machine's alarm makes it a target |
| `--calib-step` | 4 | use every n-th calibration day for the free replay variance (24 of 96 days) |
| `--kinds` | fault,pair | the run kinds to score |
| `--twin-models` | off | replay with the models of `joint.py` (the alarms and the coverage keep the step 1 models) |
| `--limit` | 0 | score only the first n runs of each split (a quick check) |
| `VISR_CF_TROUBLE` (environment) | all | `numeric`: count only number outputs that are not controller outputs (c1) |

Fault pairs: a pair run gets a window at the first alarm of every machine, and at a new crossing of a
CUSUM sum (its change point after the first onset), up to 12 windows. The first alarms come first.
The named roots are the explanations of all windows. A window where no reset removes any trouble
names nothing.

`joint.py` refits each node with a chained input on its 24 fit days twice: with the measured inputs
and with the chained inputs from a free replay of the step 1 twin over the whole day. The targets
stay the measured outputs. It writes `twin_models.pkl`.

## The reference check against DoWhy-GCM (`dowhy_check.py`, 2026-10-19, LOG-124)

DoWhy-GCM (JMLR 25, 2024) is the reference implementation of the root cause method of Budhathoki et
al. (ICML 2022). DoWhy 0.14 needs scipy 1.15.3, so it is in its own venv on the laptop
(`%USERPROFILE%/venvs/visr-dowhy`, Python 3.11.9, numpy 2.4.6 as in `.venv`), not in `.venv`.
forge cannot install it (Python 3.14: only DoWhy 0.8 from wheels).

    %USERPROFILE%/venvs/visr-dowhy/Scripts/python.exe -m eval.dowhy_check synthetic
    %USERPROFILE%/venvs/visr-dowhy/Scripts/python.exe -m eval.dowhy_check plant --data eval/cache/dowhy

- `synthetic`: random models with 8 nodes, linear or nonlinear, and an outlier of 4 to 6 spreads in
  the noise of one node. Both methods use the mechanisms that DoWhy fits. Ours is the static form of
  `cf.py`: reset a node's noise, carry the change downstream, and name the node that removes the
  most trouble at the alarmed nodes. In these models a source node is a modelled node with a noise
  of its own, so the normal values have it at its median (`free_roots`).
- `plant`: DoWhy-GCM as it is published, on one sample with no time history. The input folder holds
  `manifest.json` (the documents, the fit days, and per validation fault run its view, the first
  alarms and the results of `cf-c3` and the graph rule), the views and `models.pkl`, copied from
  forge into `eval/cache/dowhy/` (ignored by git and Syncthing). The graph of tags comes from the
  documents. PLC commands and controller outputs are source nodes, and the cooling water cycle is
  cut at the return from compressor-1 to cool-1. DoWhy fits a gradient-boosting regressor with
  additive noise per node on the 24 fit days, one sample every 30 s.

Results (`eval/results/<UTC time>-dowhy-<part>/`): `twin/README.md` and LOG-124.

## Changes of 2026-11-16 (the audit of the overhaul)

**A missing input (the gap rule).** A sample of an input that is not a finite number takes the last
good value of that input in the model's filters. The values before the first good one take that first
value. The node does not judge the samples of the gap, and it does not judge as many samples after the
gap, at most the longest filter time constant (2 h). After that it judges again. Before this rule one
missing sample stayed in the filters to the end of the run. The rule is in `twin/node_model.py`
(`fill_gaps`, `gap_ok`) and is the same in the stream (`live/engine.py`). A run with no missing input
gives the numbers it gave before.

**A limit on the sums (`--cap`, off by default).** With no limit, a strong fault builds a sum that
takes hours to fall back to 0 after the fault ends, and the alarm stays on for that time. A campaign
does not show this, because a fault stays on to the end of its run. `--cap 2` holds each sum at 2 x
its limit. The limits themselves still come from the sums with no cap. To measure it: a campaign with
`--cap 2` against the same campaign without it, on the tuning split, then on the validation split.

**New alarms after the onset.** An alarm that is already on at the onset counted as the first alarm of
the fault. The report keeps those columns and adds two. "Found by a new alarm after the onset" counts
a fault only when an alarm of its root machine goes on after the onset (`detected_new`,
`delay_new_s` in `report.json`; `on_at_onset` lists the machines that were in alarm at the onset). For
a control, "Normal runs with a new alarm in the same window" is the share of the split's normal runs
in which some machine starts to alarm between that onset and the end of the run (`baseline_new`). The
effect of a control is its rate less this baseline.

**A constant feature.** A feature that is constant in the fit days (a state that only the limit days
have) gets the scale 1 in the model, not 1e-9. `VISR_CONST_SCALE=0` gives the old scale back, to
compare two scores.

**Blind faults.** `python -m eval.blind` draws faults from the physical parameters of the plant models
and not from the registry, with placebos for a chance baseline. Its module text has the rules.

**The plant fixes (branch `audit-fixes`, second part).** `plant/model/README.md` has the list
("Changes of 2026-11-16"). They change the plant output, so the cache key changes and every campaign
needs a new simulation. Three of them change what a score means:

- A latched protection state is reset by an operator after its cause is gone. A short event no longer
  takes a machine out to the end of the run.
- The conveyor jam (F3) acts through the motor model. The stall current is the motor's own.
- An F15 run is the normal day with only the plate strength changed.

`record` stops with an error when the documents name a tag that the plant does not give. Before, such
a tag was a column with no values.

**The cache key and line endings.** `plant_version` and `view_version` read the model files with the
line endings made equal (CRLF read as LF). Two checkouts of one commit now have one key, whatever the
line endings on disk.

**F16 is a fault of cold-1 (2026-11-16).** The registry had F16 (a tight engine) as a control case
with no root. cold-1 measures the torque that F16 changes, so an alarm of cold-1 was a correct finding
that the report counted as a false alarm. The root of F16 is now cold-1, and the fault table scores it
as the other faults. It is a product fault, not a machine fault: give its row apart from F1 to F13
when a total is compared with a campaign before this date. The control cases are F14 and F15.
