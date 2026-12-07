# dashboard

The VISR dashboard is a Next.js **static export** (no Node server at runtime) served by nginx.
nginx also proxies `/api/` to the in-cluster API gateway (`api.aiops.svc:8088`), so the browser uses
one origin (no CORS, no second exposed port). The page fetches live data from `/api/*`.

## The console (LOG-120 to LOG-122: Prototype B)

The console is calm by default. The 3D floor (the Shop look) fills the screen, and boxed,
translucent windows sit on it: the top bar, Verdict (top left), the vitals window with the dock (bottom), and Attention (top
right, only while a station is abnormal). An abnormal state brings its notification, a marker over
the station and a glyph in the vitals window. Recovery takes them out again: the item shows
"Recovering" for 2 min of plant time, then it leaves. An alarm blinks until someone acknowledges it,
and an acknowledged alarm leaves at once when it recovers. There is no close button on an item.
Everything else is in a drawer at the right, one click or one key away: 1 Stations, 2 Events,
3 Parts, 4 Tags, 5 Trends, 6 Energy, and Legend. The settings icon in the top bar opens Settings.
Esc closes the floor view or the overlay, then the drawer, then the selection.

Overlays (the top bar, "Overlay"): Power, Air, Water, Gas and Flow show one network of the plant
sim on the floor, in the manner of the Dyson Sphere Program power view. The other stations fade, a
line runs from each source to each user, and each member shows one value (kW, pressure,
temperatures, gas flow, or the tracked IDs at a station). The topology comes from
`plant/model/plant.py` and `plant/model/flow.py` (`app/ui/data/networks.js`). The sim has no cable,
pipe or conveyor routes, so the lines are a schematic. A small window at the top centre names the
overlay. Labels that would overlap move apart.

Rules (ideas.md 22.6, the design language of Dyson Sphere Program and EVE Online from
`references/ui_2026-10-18/research_hud_references.md`):

- Windows are boxed: a 1 px border, square corners, hard edges. The fill is 88 % with a 10 px
  blur of the floor behind it. The setting "Window fill: Solid" makes it opaque.
- Names, states, tags and values are plain text, never in a box. Acknowledge is the one boxed
  button. Other commands are blue text. Tooltips are small windows (`data-hint`), not the browser
  title.
- Gray and ink for normal. Red (square) and orange (filled triangle, ink outline) for the abnormal
  only, on the glyph and on the abnormal value. Blue for commands, the active choice and selection.
- On the floor: a marker with a stalk and a halo label over each abnormal station, four corner ticks
  for the selection, a dashed path for "Show on the floor".
- Sentence case and tabular numerals. No glow, gradients, shadows or uppercase labels.
- Every graph is a Grafana panel (operator order, LOG-122), never a chart of the console's own:
  the attention items, Inspect (the vital, or any value picked in its table) and Trends. The
  panel is the dashboard `visr-console` of the preview Grafana, on the same origin (`/grafana/`),
  in Grafana's own default look and the console's light or dark theme. Its window is relative
  (`from=now-15m` or `now-30m`, `to=now`) with `refresh=5s`, so it keeps scrolling. The frame URL
  holds no time, so a re-render of the console never reloads it. Without Grafana (the dev server),
  a graph shows one line that says where Grafana runs.

Clocks: with the preview on forge, the console reads `/api/clock` and plays the recording on the
wall clock, with the anchor and the speed of the replay exporter. Grafana draws the same values on
the same wall clock, so a panel and the console show the same moment. The top bar then shows the
time of day and has no pause or speeds. Without `/api/clock` (the dev server), the browser replays
the recording with pause and speeds, and the clock shows the plant time.

Live mode (2026-10-22, `live/README.md`): when `/api/live/plant/clock` answers, the console runs on
the live plant instead of a recording. It loads the floor recording of the plant service
(`GET /floor`, the same form as `replay.json`), appends the new part every second
(`Replay.append`), and shows the plant time of the newest sample. The verdict comes from the engine
service (`/api/live/engine/state`, every 2 s; `liveVerdict` in `app/ui/data/model.js`). The verdict shows
every open incident with a named root (audit C-1, 2026-12-06): the primary one leads (the first one with
a machine in alarm now, else the newest), and the others follow newest first, each with its root, path
and first action. Every root is an alarm item, and the camera follows the newest incident. With no
answer for 10 s (`STALE_S`), an engine error, a warm-up, or a lag over 60 s (`BEHIND_S`), the
verdict says "no verdict" and does not show the plant as normal. Machines in alarm before a root is
named are alarm items at once. With no new plant rows for 15 s (`PLANT_STALE_S`) the verdict says "no
new plant data" and the status line says so. The console keeps the last 6 h of plant time
(`Replay.trim`, `LIVE_KEEP_S`), so its event log shows that window. When the plant service starts a
new run (another seed, or its time goes back) or its rows do not continue, the console starts a new
session by itself after 3 s; it does not need a reload. `node --test dashboard/tests/verdict.test.mjs
dashboard/tests/replay-trim.test.mjs` checks the verdict states and the trim.
The incidents go into the event log. The display
bands come from the first 2 h of rows (the lead of the run). There is no mock verdict, no pause and
no speed choice. The dev server proxies `/api/live/plant` and `/api/live/engine` to the plant and
engine services on the laptop (`next.config.mjs`, `VISR_PLANT`, `VISR_ENGINE`); the preview's nginx
proxies them on forge (GET only).

| Path | What |
|---|---|
| `app/page.jsx`, `app/ui/UiApp.jsx` | The console: the top bar, the verdict, attention, the vitals window, the dock and the drawers |
| `app/ui/FloorHud.jsx` | The floor HUD: markers, selection ticks and readout, the hover tip, the fault path, the overlay lines and labels, labels that move apart. It follows the camera on every frame (`onFrame`, `anchorOf`). |
| `app/ui/data/networks.js` | The overlays: power, air, water, gas and the material flow, with their sources in the plant model |
| `app/ui/useReplayModel.js` | One clock (the live plant, the server clock or the browser replay): the plant recording, the mock verdict overlay, the floor scenes, the view-model to React twice a second, acknowledged alarms, `timeOf` |
| `app/ui/data/model.js` | The view-model: areas, the vital value per station, display bands, attention rules, acknowledgment, the hold (`HOLD_S`), the event log, the mock verdict, the engine's verdict in live mode (`liveVerdict`, `incidentLog`) |
| `app/ui/Glyph.jsx`, `app/ui/styles/` | Status shapes, tokens (light and dark, with contrast figures), the stylesheet |
| `app/floor/` | The 3D floor (LOG-119). Console hooks: `hud` (no sprite plates or floor brackets, a fainter grid), `onFrame`, `anchorOf`, `setRoles`, `setFocusSet`, `frame`. Floor themes: `shop`, `shopDark` (the Dark theme), `console` (old look, `/floor-lab` only). |

The prototype runs on the plant recording (`plant/floor/replay.py` writes
`public/floor/replay.json`) and on a MOCK verdict (an air header loss at compressor-1 from 08:00,
recovery at 09:00). The top bar says both. Do not ship `/` to the box before the overhaul API
serves the same view-model.

URL parameters: `theme=light|dark`, `mode=live|energy`,
`drawer=stations|events|parts|tags|trends|energy|legend|settings|inspect`, `sel=<station or ID>`,
`show=1` (open the floor view of the verdict), `overlay=power|air|water|gas|flow`,
`fill=glass|solid` (the window fill),
`chamfer=0|1` (the cut drawer corner),
`floor=dark|light` (the floor of the Dark theme), `t=<seconds after the recording start>`,
`speed=<n>`, `pause=1`, `verdict=steady` (no mock verdict). The browser keeps the theme and the
settings (`visr.theme`, `visr.ui`), so pass `theme` and `chamfer` for repeatable screenshots.

### The console preview on forge

The preview runs the console without the API, the cluster or a login, as three Docker containers on
the network `visr-preview`:

| Container | What |
|---|---|
| `visr-replay` | `deploy/preview/replay-exporter.mjs` on `node:22-slim`: the plant recording played on the wall clock. It is Grafana's datasource: it answers the Prometheus query API (`/api/v1/query_range`, `/api/v1/query`) for the selector `visr_value{tag="<tag>"}`, computed from the recording for each panel's window. It also serves `/clock` for the console and `/metrics` for a real Prometheus later. It uses the console's own modules (`app/floor/replay.js`, `applyOverlay`), mounted read-only, so Grafana shows the values that the console shows. |
| `visr-grafana` | Grafana with the datasource and the dashboard `visr-console` (`deploy/preview/grafana/`), anonymous viewer, embedding on, served from `/grafana/`, no update checks, a random admin password that nobody keeps |
| `visr-console-preview` | The static export (`Dockerfile.preview`). Its nginx (`nginx.preview.conf`) proxies `/grafana/` and `/api/clock` on the same origin. |

There is no Prometheus container: the Prometheus image of the k3s store had lost its packed layers,
and the replay can answer the queries of the panels directly. The Grafana image comes from the
paused k3s stack. Copy it into Docker once (the script reads the k3s store files and does not start
k3s):

```bash
ssh -t forge 'sudo python3 ~/VISR_Overhaul/deploy/k3s-images-to-docker.py'
```

Then, on forge (the plant recording must be in `public/floor/`, Syncthing copies it):

```bash
bash ~/VISR_Overhaul/deploy/console-preview.sh
```

The script builds `visr-overhaul/console:<date-time>` and replaces the three containers. Only the
console publishes a port: 3121 on the Tailscale address of forge (not on the LAN). The replay clock
starts when the script runs, at `VISR_START` seconds into the recording (default 0). The mock
incident starts at 3600 s and recovers at 7200 s, so `VISR_START=3300` shows it five minutes after
the start. Each Grafana panel shows only its own window (15 or 30 min); the window is full at once,
because the replay computes the past values of the recording. The containers have no restart policy.
`STOP=1 bash ~/VISR_Overhaul/deploy/console-preview.sh` removes them. `GRAFANA_IMAGE`, `VISR_SPEED`
and `VISR_MOCK` override the defaults. The script does not touch k3s, the local registry or any image
or namespace of the main stack.

`LIVE=1 bash ~/VISR_Overhaul/deploy/console-preview.sh` runs the same preview on the live plant. The
plant service (`--floor`) and the engine service (the newest `eval/results/*/live-pack.pkl`, or
`VISR_PACK`) run as the containers `visr-live-plant` and `visr-live-engine` on the preview network
(image `visr-overhaul/live:<tag>`, `live/Dockerfile`). Their ports are published on forge's
127.0.0.1 only (9110 and 9111). `LIVE=1 LIVE_VENV=1` runs them instead from `~/visr-venv`, in the
screen sessions of the same names (logs `/var/tmp/visr-live-*.log`), on the docker0 address
(172.17.0.1). The replay exporter serves the live plant to Grafana (`VISR_LIVE`). `VISR_SEED`
(default 60000, a validation day), `VISR_SPEED` (default 1) and `VISR_FAULTS` (for example
`"F6:0.5:900"`, seconds after the warm-up) set the run. The plant warms up first (9 h of plant time
at full speed, a few minutes on forge). A fault during the run comes from a shell on forge (in the
venv mode, use 172.17.0.1 instead of 127.0.0.1). The console's origin does not serve the fault log
(audit CO-7, CO-10):

```bash
curl -X POST http://127.0.0.1:9110/fault -H "Content-Type: application/json" -d '{"fid": "F6", "severity": 0.5}'
```

## Two-screen prototype (2026-12-05, updated 2026-12-06)

The UI study of 2026-12-05 (private, version 2) sets two screens, one browser tab on each. A third page
holds the energy ledger and the owner's view.

| Route | Screen | What |
|---|---|---|
| `/map` | 1, in front | The plant map: a fixed overview with the verdict, the alarms, the functional map, the plant-wide values, the next 60 min (the demand block, the tariff band, the waste now, maintenance) and four fixed Grafana trends. Each stop shows its value as a shape: the normal band, the alarm limits, the present value and an arrow to the value in 5 min at the present rate. |
| `/workspace` | 2, beside it | The console of `/` (the 3D floor, the windows and the drawers), linked to the map. The lenses Energy, Cost and Maintenance put a ledger value over each machine. |
| `/energy` | either | Energy and maintenance in three views: "Today" (today so far, the plan against the baseline, the loads against their models, the maintenance schedule, the machines, the plan, the months, the bill and carbon, four Grafana panels), "Flows" (where the electricity goes, with and without the plan) and "Comparisons" (this month and this year against earlier periods, Grafana panels 9 to 15). |

The routes have no trailing slash. The static export writes `map.html`, `workspace.html` and
`energy.html`, and the preview's nginx serves `/<route>` from `<route>.html`.

`app/map/MapApp.jsx` draws the map, `app/map/layouts.js` holds the two layouts, and `app/ui/sync.js` links
the tabs (a BroadcastChannel). A click on a stop selects the machine on both screens and opens it in the
workspace. An acknowledgment on either screen acknowledges on both. "Open the workspace" opens the second tab,
on the other screen where the browser has the Window Management API.

The map page is a grid that fills the window. Only the map drawing scales: its 1440 x 620 design box fits its
cell, so each station keeps its place. The windows keep the console's text sizes. Below 1100 px of width or
600 px of height the page stacks in one column and scrolls.

URL parameters of `/map`: `proto=1` (show the layout and shape choices of the prototype), `layout=m1|m2` (lines or areas), `shape=s1|s2` (track or bullet),
`theme=light|dark`, `sel=<station>`, `src=replay` (the recording with the mock incident, also on `/` and
`/workspace`), `t=<seconds after the recording start>`, `speed=<n>`. On `/workspace`,
`overlay=energy|cost|maint` opens a lens. On every page, `demo=1` turns on demo mode (below).

### Keyboard control (2026-12-06)

Every command that a demo needs has a key, so a script can run the pages (`video/README.md` has the
recorder and the key table). `app/ui/keys.js` holds the rules: a key clicks the first visible control with
its `data-key` attribute, so a key press runs the same code as a mouse click. `]` and `[` ring the next and
the previous window (`data-spot`). `/` opens "Go to a machine" (`app/ui/GoTo.jsx`) on the map and in the
workspace. Keys never act while the operator types in a field. Demo mode (`demo=1`) rings the control that a
key clicks, keeps links in the same tab (one recorded tab), and hides the prototype choices of the map.

### Energy and maintenance (`/energy`)

`app/energy/EnergyApp.jsx` reads `GET /api/live/energy/today` every 10 s and `GET /api/live/energy/owner`
every 30 s (energy/README.md). It needs the live plant: the recording has no ledger. The windows:

| Window | What it shows |
|---|---|
| Today | import kWh, billed kVAh, maximum demand against the contract, power factor, load factor, the bill so far, the average and the marginal rate, carbon by scope, the waste now, the energy per unit of each line |
| Against the baseline | the effect of the whole plan on the projected year: electricity per unit, emissions per unit (scope 1 + 2), grid import and the bill, in percent. The page computes these from `owner.plan` and `owner.year`: efficiency measures are the steps with a kWh saving, except solar. They are upper bounds, as the plan's savings are. |
| Loads against their baselines | each load's kWh, the expected kWh, x normal, z, the model (accepted or refused) and the waste in Rs per hour |
| Maintenance schedule | each part by due date, with health, cost, downtime and the evidence on hover |
| Machines | condition and reason, health, operating cost per hour and per cycle, the idle share of the energy |
| Plan: repairs and upgrades | capex, saving a year, CO2, payback, break even and NPV of each measure, ranked by payback |
| Months | metered and projected months: MWh, bill, maximum kVA, scope 1 and 2, the year, the GHG Protocol CSV |
| Bill and carbon | the bill terms of today pro rata and the carbon by scope |
| Grafana | import, bill, waste and carbon (dashboard "VISR energy", panels 1, 2, 3 and 8) |

Minimal text (operator, 2026-12-06): the windows carry no explanatory notes, because the operator and
the owner learn the terms in their training. Visual cues replace the text: an arrow gives the direction
against the model (green better, red worse; on a machine in alarm or watch, the condition colour), a bar
gives a share (part health, contract demand, idle energy), a dimmed row is projected or has no accepted
model, a bold month is metered, "≤" marks an upper-bound saving, the plan's row order is its payback rank,
and a negative NPV is red. The details (z, the evidence, the sources, the assumed prices, the tariff
order) stay in the hover titles.

The view "Flows" (`app/energy/Flows.jsx`, data from `flowsOf` in `app/energy/compare.js`) is a flow
diagram of the period held (or today): the grid import and the engine-test dyno's feed-back feed the site
network, the network feeds the groups of loads of `energy/report.py` and the losses, and each group its five
largest loads. Key U shows the bands in rupees (the ledger's cost shares), key P applies the plan: each
measure's yearly saving cuts its load by the same share of the load's yearly energy, solar takes part of the
grid import, and the cut goes to "saved by the plan" (upper bounds). The bands move between the states with
CSS transitions. It is a diagram of one period, like the plant map; the graphs of the page stay Grafana.

The view "Comparisons" holds Grafana panels 9 to 15 of "VISR energy" and a table of the same numbers. Both
come from `comparisons` in `app/energy/compare.js`: this month at the present rate (the hours held scaled
to the month's operating hours), the same month of the baseline year, last month and the average month;
the baseline year, this year's forecast and this year with the plan. A month that the ledger has not held is
the baseline's projection, and the labels say so. The preview's replay exporter imports the same module
and serves the numbers as `visr_energy_cmp_*` and `visr_energy_month_mwh`
(deploy/preview/replay-exporter.mjs).

To run it on the laptop with the live plant and Grafana of the forge preview:

```bash
cd dashboard
VISR_PREVIEW=http://100.93.123.48:3121 npx next dev -p 3000
```

`VISR_PREVIEW` makes the dev server take `/api/live/*` and `/grafana/*` from the preview's nginx. Without
it, the dev server proxies the plant and the engine on the laptop as before. Headless Edge sometimes draws
the Grafana frames blank, so check the trends in a real browser. A slow Tailscale link makes the 3 MB floor
recording take a long time through the dev server: check `tailscale status` first.

## Floor prototype (LOG-119)

The page `/floor-lab` plays a plant recording on the new 3D floor. It is a prototype for the
operator's pick of a look (ideas.md section 20). The console does not use it yet.

1. Record a run: `python plant/floor/replay.py --seed 3 --hours 4 --warmup-h 3`. The script writes
   `dashboard/public/floor/replay.json` (gitignored).
2. Start the dev build and open `http://localhost:3000/floor-lab`.

URL parameters: `theme=shop|console`, `t=<seconds after the warm-up>`, `speed=<n>`, `pause=1`,
`view=site|frame|cross|ced|engine|plan`, `labels=1`, `ids=1`, `sel=<station or ID>`, `debug=1`.

A hidden browser tab pauses WebGL frames. For screenshots, use headless Edge with
`--headless=new --enable-unsafe-swiftshader --use-angle=swiftshader --virtual-time-budget=20000`.

## Local development (laptop)

```bash
cd dashboard
npm ci
npm run dev      # http://localhost:3000, plays public/floor/replay.json
npm run build    # writes the static export to out/
```

## Build and deploy (box)

This console does not deploy to the box yet. The box's console is the main stack's
(`skn/dashboard:v0.1`, built from the main folder). In this tree `make push` refuses the name `skn`
and the tag `v0.1`, and the deploy scripts refuse to run (`.visr-overhaul`, audit DP-1): a push from
here would replace the main stack's console with this one, which cannot show the plant from its
production image (audit CO-6). On forge, look at this console with `deploy/console-preview.sh`
(its own image names, port 3121 on the Tailscale address).

The text below describes the main stack's console as the box runs it. Create the `visr-auth` and
`visr-tls` Secrets before the first deploy; the readiness probe fails closed without them
(`PIVOT_SETUP.md` step 5.0, run from the main folder).

Open `https://<node-ip>:30443`. Port 30080 only redirects to HTTPS. Log in as `viewer` to look, or
as `operator` to execute and restore actions and to add, load, run, stop, or remove PLCs. Faults
run from the fault shell on the box, never from the console. The node IP includes the box's Tailscale address, and
there is no public ingress.
