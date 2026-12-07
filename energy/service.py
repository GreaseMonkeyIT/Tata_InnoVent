#!/usr/bin/env python3
"""The live energy ledger: the ledger on the live plant service (live/plant_service.py, GET /meters).

The service polls the meter readings of the plant service, closes each 30 min block when its readings
are in, and keeps the closed blocks of the plant's present day and the day before. The open block is
built again on each request. With a baseline (the campaign.json of `python -m energy campaign`), each
load gets its x normal and its excess, and the excess of the last closed block gives the waste now in
rupees per hour. A load is in the waste now only when its model is accepted (baseline.py) and the
excess of that block is at least Z_WASTE times the model's RMSE: the 3-sigma limit of a Shewhart
control chart (ISO 7870-2). The residuals of a least-squares model average 0, so without a limit about
half of the loads showed a waste at any time (audit EN-3, 2026-12-05). The list is ranked by the
excess, the largest first.

    python -m energy.service --plant http://127.0.0.1:9110 --port 9112 [--baseline <campaign.json>]

HTTP (JSON unless noted):
    GET /today        the plant's present day so far: energy, demand, power factor, the bill pro rata,
                      the carbon, the energy by group, the significant energy uses, and with a baseline
                      the x normal and the excess of each load and the waste now (Rs per hour)
    GET /blocks?since=t   the closed blocks that start at or after calendar second t
    GET /owner        the owner's view of the blocks held (today and the day before, owner.py): health,
                      maintenance, operating cost, the plan with break even, the monthly carbon report,
                      the savings check
    GET /health, /maintenance, /plan, /carbon   parts of /owner (machines, parts, measures, months)
    GET /carbon.csv   the GHG Protocol rows of the monthly report (text/csv)
    GET /metrics      Prometheus text for Grafana: visr_energy_* gauges
    GET /healthz      "ok"
"""
import argparse
import json
import os
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for p in (ROOT, os.path.join(ROOT, "plant")):
    if p not in sys.path:
        sys.path.insert(0, p)

from energy import baseline as B                                      # noqa: E402
from energy import clock as CK                                        # noqa: E402
from energy import ledger as L                                        # noqa: E402
from energy import meters as M                                        # noqa: E402
from energy import owner as OW                                        # noqa: E402
from energy import year as Y                                          # noqa: E402
from energy import report as RP                                       # noqa: E402
from energy import tariff as T                                        # noqa: E402

PORT = 9112
POLL_S = 2.0
KEEP_DAYS = 2
Z_WASTE = 3.0                  # one block's excess in units of the model's RMSE (Shewhart 3-sigma, EN-3)
OWNER_CACHE_S = 10.0           # the owner's view is built at most this often (it reads every block held)


def _get(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read())


class LiveLedger:
    """The ledger state, fed with meter rows (i, plant s, values) in order."""

    def __init__(self, info, topo, tariff, contract_kva, base=None, tod=False, factory=0, exact=False,
                 policy="reported"):
        self.clock = CK.Clock(info["day_of_year"], info["t_day0_h"])
        self.topo, self.tariff, self.contract_kva, self.base, self.tod = topo, tariff, contract_kva, base, tod
        self.policy = policy
        self.reader = M.Reader(factory, exact=exact)
        self.tags = None
        self.rows = []              # the rows from the base of the open block on
        self.closed = []            # closed blocks, oldest first
        self.warmup_s = info["warmup_s"]

    def feed(self, tags, rows):
        if self.tags is None:
            self.tags = tags
        for r in rows:
            if r[1] < self.warmup_s:            # the lead: keep only the last row as a base
                self.rows = [r]
                continue
            self.rows.append(r)
        self._close()

    def _blocks(self, rows):
        cols = {t: [r[2][k] for r in rows] for k, t in enumerate(self.tags)}
        return L.build(cols, [r[1] for r in rows], self.clock, self.topo, self.reader, start=1)

    def _close(self):
        """Close every block whose end the readings have passed. A block's last row stays as the base of
        the next one."""
        while len(self.rows) > 1:
            b0 = int(self.clock.abs_s(self.rows[1][1]) // L.BLOCK_S)
            end = (b0 + 1) * L.BLOCK_S
            k = next((j for j, r in enumerate(self.rows) if self.clock.abs_s(r[1]) >= end), None)
            if k is None:
                return
            got = [b for b in self._blocks(self.rows[:k]) if b["start"] == b0 * L.BLOCK_S]
            self.closed += got
            self.rows = self.rows[k - 1:]
            day0 = self.today_start() - (KEEP_DAYS - 1) * 86400.0
            self.closed = [b for b in self.closed if b["start"] >= day0]

    def open_block(self):
        return self._blocks(self.rows) if len(self.rows) > 1 else []

    def now_abs(self):
        return self.clock.abs_s(self.rows[-1][1]) if self.rows else None

    def today_start(self):
        t = self.now_abs()
        return None if t is None else (t // 86400.0) * 86400.0

    def today(self):
        t0 = self.today_start()
        if t0 is None:
            return {"waiting": True}
        bl = [b for b in self.closed if b["start"] >= t0] + [b for b in self.open_block() if b["start"] >= t0]
        if not bl:
            return {"waiting": True}
        s = RP.summarize(bl, self.topo, self.tariff, self.contract_kva, tod=self.tod, policy=self.policy)
        out = {"date": CK.date_of(t0), "now": self.now_abs(), "hour": CK.hour_of_day(self.now_abs()),
               "summary": s}
        if self.base:
            machines = sorted(self.base["machines"])
            asm = B.assess(self.base, bl, machines)
            last = [b for b in self.closed if b.get("full")][-1:]
            now = B.assess(self.base, last, machines) if last else None
            rs = T.marginal_rs_per_kwh(last, self.tariff, self.tod) or 0.0 if last else 0.0     # audit EN-7
            waste = {}
            if now:
                cand = [(v["excess_kwh"], m) for m, v in now["machines"].items()
                        if v["accepted"] and v["z"] is not None and v["z"] >= Z_WASTE]     # EN-2, EN-3
                air = now.get("air")
                if air and air["accepted"] and air["z"] is not None and air["z"] >= Z_WASTE:
                    cand.append((air["excess_kwh"], "compressed air (leaks)"))
                for e, m in sorted(cand, reverse=True):
                    waste[m] = e * 2.0 * rs                            # one block of 30 min: x 2 per hour
            out.update({"assessment": asm, "waste_rs_per_h": waste, "waste_block": last[0]["start"] if last else None})
        return out

    def owner(self):
        """The owner's view of every block held (owner.py). The projected year is made once per ledger."""
        bl = self.closed + [b for b in self.open_block() if not self.closed or b["start"] > self.closed[-1]["start"]]
        if not bl:
            return {"waiting": True}
        if self.base and getattr(self, "_proj", None) is None:
            self._proj = Y.projected(self.base, self.tariff, self.contract_kva, self.tod,
                                     OW.CD.load_book()["economics"], self.policy)
        return OW.view(bl, self.topo, self.tariff, self.contract_kva, tod=self.tod, base=self.base,
                       factory=self.reader.factory_seed, policy=self.policy, proj=getattr(self, "_proj", None) or {})


class Service:
    def __init__(self, plant_url, args):
        self.url = plant_url.rstrip("/")
        self.args = args
        self.lock = threading.Lock()
        self.ledger = None
        self.next = 0
        self.run_id = None          # the plant run the ledger reads (GET /meters "run")
        self.error = None
        self.stop = threading.Event()

    def _start(self):
        info = _get(f"{self.url}/info")
        from eval.nodes import new_plant
        topo = M.topology(new_plant(info["seed"]))
        base, cd = None, self.args.contract_kva
        if self.args.baseline:
            with open(self.args.baseline, encoding="utf-8") as fh:
                camp = json.load(fh)
            base = camp["baseline"]
            cd = cd or camp.get("contract_kva")
        self.ledger = LiveLedger(info, topo, T.load_tariff(self.args.licensee), cd or 450.0, base, self.args.tod,
                                 self.args.factory, self.args.exact, getattr(self.args, "carbon_policy", "reported"))

    def run(self):
        while not self.stop.is_set():
            try:
                if self.ledger is None:
                    self._start()
                got = _get(f"{self.url}/meters?from={self.next}")
                if self.restarted(got):
                    continue
                if got["rows"]:
                    with self.lock:
                        self.ledger.feed(got["tags"], got["rows"])
                    self.next = got["next"]
                    self.error = None
                    if len(got["rows"]) >= 3600:
                        continue                   # catching up: no wait
            except Exception as e:                 # the plant service is down or restarting: try again
                self.error = str(e)
            self.stop.wait(POLL_S)

    def restarted(self, got):
        """True when the plant service runs a new run: its run id changed, or (a plant service with no run
        id) its newest sample is below the samples already read. The ledger then starts again on the new
        run with its calendar, seed and topology. Before this check the old ledger waited with no error,
        then took the new run's rows into the old blocks (audit EN-4)."""
        run = got.get("run")
        if run is not None and self.run_id is None:
            self.run_id = run
        new = (run is not None and run != self.run_id) or (
            run is None and got.get("newest") is not None and got["newest"] < self.next - 1)
        if new:
            with self.lock:
                self.ledger, self.next, self.run_id = None, 0, None
            self.error = "the plant service started a new run: the ledger starts again"
        return new

    def today(self):
        with self.lock:
            return self.ledger.today() if self.ledger else {"waiting": True, "error": self.error}

    def owner(self):
        now = time.monotonic()
        with self.lock:
            if self.ledger is None:
                return {"waiting": True, "error": self.error}
            c = getattr(self, "_owner", None)
            if c and c[0] is self.ledger and now - c[1] < OWNER_CACHE_S:
                return c[2]
            v = self.ledger.owner()
            self._owner = (self.ledger, now, v)
            return v

    def blocks(self, since):
        with self.lock:
            return [b for b in (self.ledger.closed if self.ledger else []) if b["start"] >= since]

    def metrics(self):
        d = self.today()
        out = []

        def g(name, help_, value, labels=""):
            if value is None:
                return
            out.append(f"# HELP {name} {help_}")
            out.append(f"# TYPE {name} gauge")
            out.append(f"{name}{labels} {float(value)!r}")

        s = d.get("summary")
        if s:
            b, e = s["bill"], s["carbon"]
            g("visr_energy_today_kwh", "Import today so far (kWh).", s["incomer"]["kwh"])
            g("visr_energy_today_kvah", "Billed units today so far (kVAh).", s["incomer"]["kvah"])
            g("visr_energy_today_rs", "The bill today so far, demand charge pro rata (Rs).", b["total"])
            g("visr_energy_today_co2_kg", "Scope 1 and 2 today so far (kg CO2).", e["total_kg"])
            g("visr_energy_md_kva", "The highest 30 min demand today (kVA).", s["md_kva"])
            g("visr_energy_pf", "The power factor today (kWh / kVAh).", s["pf"])
            g("visr_energy_rest_kwh", "The rest of today's energy balance (kWh).", s["balance"]["rest_kwh"])
        out += ["# HELP visr_energy_waste_rs_per_h The waste now of a load, from the last closed block (Rs per hour).",
                "# TYPE visr_energy_waste_rs_per_h gauge"]                                    # audit EN-14
        for m, rs in d.get("waste_rs_per_h", {}).items():
            out.append(f'visr_energy_waste_rs_per_h{{load="{m}"}} {float(rs)!r}')
        out += ["# HELP visr_energy_x_normal Actual over expected energy of a load today; model: accepted or refused.",
                "# TYPE visr_energy_x_normal gauge"]
        for m, v in (d.get("assessment") or {}).get("machines", {}).items():
            fit = "accepted" if v.get("accepted") else "refused"         # the baseline acceptance (EN-2)
            out.append(f'visr_energy_x_normal{{load="{m}",model="{fit}"}} {float(v["x_normal"])!r}')
        o = self.owner()
        hl = o.get("health")
        if hl:
            level = {"normal": 0, "watch": 1, "alarm": 2}
            out += ["# HELP visr_energy_health_pct The lowest health of a machine's wear parts (%).",
                    "# TYPE visr_energy_health_pct gauge"]
            out += [f'visr_energy_health_pct{{asset="{a}"}} {float(m["health_pct"])!r}'
                    for a, m in hl["machines"].items() if m["health_pct"] is not None]
            out += ["# HELP visr_energy_condition A machine's condition: 0 normal, 1 watch, 2 alarm.",
                    "# TYPE visr_energy_condition gauge"]
            out += [f'visr_energy_condition{{asset="{a}"}} {level[m["condition"]]}' for a, m in hl["machines"].items()]
            out += ["# HELP visr_energy_operating_rs_per_h A machine's energy and maintenance cost (Rs per hour).",
                    "# TYPE visr_energy_operating_rs_per_h gauge"]
            out += [f'visr_energy_operating_rs_per_h{{asset="{a}"}} {float(m["operating_rs_per_h"])!r}'
                    for a, m in hl["machines"].items() if m["operating_rs_per_h"] is not None]
            out += ["# HELP visr_energy_maintenance_days Days to a part's next maintenance.",
                    "# TYPE visr_energy_maintenance_days gauge"]
            out += [f'visr_energy_maintenance_days{{asset="{p["asset"]}",part="{p["part"]}"}} {float(p["days_to_due"])!r}'
                    for p in hl["parts"] if p.get("days_to_due") is not None]
        pl = o.get("plan")
        if pl:
            out += ["# HELP visr_energy_plan_saving_rs_year The saving a year of a step of the plan (Rs).",
                    "# TYPE visr_energy_plan_saving_rs_year gauge"]
            out += [f'visr_energy_plan_saving_rs_year{{step="{m["id"]}"}} {float(m["saving_rs_year"] or 0.0)!r}'
                    for m in pl["measures"]]
        return "\n".join(out) + "\n"


def handler(svc):
    class H(BaseHTTPRequestHandler):
        timeout = 10

        def _send(self, code, body, ctype="application/json"):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/healthz":
                return self._send(200, "ok\n", "text/plain")
            if u.path == "/today":
                return self._send(200, json.dumps(svc.today(), default=str))
            if u.path == "/blocks":
                try:
                    since = float(parse_qs(u.query).get("since", ["0"])[0])
                except ValueError:
                    return self._send(400, json.dumps({"error": "since must be a number"}))
                return self._send(200, json.dumps(svc.blocks(since), default=str))
            if u.path in ("/owner", "/health", "/maintenance", "/plan", "/carbon"):
                o = svc.owner()
                if o.get("waiting") or u.path == "/owner":
                    return self._send(200, json.dumps(o, default=str))
                part = {"/health": lambda: {"machines": o["health"]["machines"], "hours": o["health"]["hours"]},
                        "/maintenance": lambda: {"parts": o["health"]["parts"], "missing_prices": o["missing_prices"]},
                        "/plan": lambda: o["plan"], "/carbon": lambda: o["year"]}[u.path]()
                return self._send(200, json.dumps(part, default=str))
            if u.path == "/carbon.csv":
                o = svc.owner()
                if not o.get("year"):
                    return self._send(503, json.dumps({"waiting": True}))
                return self._send(200, Y.ghg_csv(o["year"]), "text/csv")
            if u.path == "/metrics":
                return self._send(200, svc.metrics(), "text/plain; version=0.0.4")
            self._send(404, json.dumps({"error": "not found"}))

        def log_message(self, *_):
            pass

    return H


def main(argv=None):
    ap = argparse.ArgumentParser(description="The live energy ledger (energy/README.md).")
    ap.add_argument("--plant", default="http://127.0.0.1:9110", help="the live plant service")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--baseline", help="campaign.json of `python -m energy campaign`")
    ap.add_argument("--licensee", default=None, choices=T.licensees(), help="default: the demo plant's licensee")
    ap.add_argument("--contract-kva", type=float, default=None)
    ap.add_argument("--tod", action=argparse.BooleanOptionalAction, default=None,
                    help="the time-of-day tariff (default: the state file's choice)")
    ap.add_argument("--carbon-policy", default="reported", choices=["reported", "confirmed"])
    ap.add_argument("--factory", type=int, default=0)
    ap.add_argument("--exact", action="store_true")
    a = ap.parse_args(argv)
    t = T.load_tariff(a.licensee)
    a.licensee = t["licensee"]
    if a.tod is None:
        a.tod = t["tod_default"]
    svc = Service(a.plant, a)
    threading.Thread(target=svc.run, daemon=True).start()
    srv = ThreadingHTTPServer((a.host, a.port), handler(svc))
    srv.daemon_threads = True
    print(f"live energy ledger on http://{a.host}:{srv.server_address[1]}, plant {a.plant}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        svc.stop.set()
    return 0


if __name__ == "__main__":
    sys.exit(main())
