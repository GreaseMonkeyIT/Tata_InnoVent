"""Checks of the live energy ledger: fed in chunks, it closes the same blocks as the batch ledger; the
plant service keeps the ledger's readings beside the engine's; the two services end to end over HTTP."""
import argparse
import json
import os
import sys
import threading
import time
import urllib.request

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "plant"))

from energy import clock as CK                                        # noqa: E402
from energy import ledger as L                                        # noqa: E402
from energy import meters as M                                        # noqa: E402
from energy import service as ES                                      # noqa: E402
from energy import tariff as T                                        # noqa: E402
from energy.tests.test_ledger import TOPO, synthetic                   # noqa: E402
from live import plant_service as PS                                  # noqa: E402

N = PS.N


def test_live_ledger_closes_the_batch_blocks():
    cols, times = synthetic(n=5 * 1800 + 300)
    tags = sorted(cols)
    rows = [(i, t, [cols[k][i] for k in tags]) for i, t in enumerate(times)]
    info = {"day_of_year": 0, "t_day0_h": 0.0, "warmup_s": 0.0}
    led = ES.LiveLedger(info, TOPO, T.load_tariff("TSL"), 100.0, exact=True)
    for a in range(0, len(rows), 700):
        led.feed(tags, rows[a:a + 700])
    batch = L.build(cols, times, CK.Clock(0, 0.0), TOPO, M.Reader(exact=True), start=1)
    assert [b["start"] for b in led.closed] == [b["start"] for b in batch[:5]]
    for got, want in zip(led.closed, batch[:5]):
        for k in ("kwh", "kvah", "kvarh"):
            assert got["incomer"][k] == pytest.approx(want["incomer"][k], rel=1e-12)
        assert got["loads"] == pytest.approx(want["loads"], rel=1e-12)
        assert got["kva"] == pytest.approx(want["kva"], rel=1e-12)
    assert led.open_block()[0]["start"] == batch[5]["start"]
    assert led.today()["summary"]["incomer"]["kwh"] == pytest.approx(sum(b["incomer"]["kwh"] for b in batch), rel=1e-9)


def test_waste_now_needs_an_accepted_model_and_three_sigma():
    # audit EN-2 and EN-3: a refused model gives no waste, and a small excess (under 3 x RMSE) is no waste
    cols, times = synthetic(n=3 * 1800 + 300)
    tags = sorted(cols)
    rows = [(i, t, [cols[k][i] for k in tags]) for i, t in enumerate(times)]
    info = {"day_of_year": 0, "t_day0_h": 0.0, "warmup_s": 0.0}

    def model(expect, rmse, cv, k):
        return {"coef": [expect] + [0.0] * k, "base_c": 20.0, "rmse": rmse, "cv_rmse": cv, "nmbe": 0.0}
    press = (40.0 * 600 + 5.0 * 1200) / 3600            # kWh per block of the synthetic press-1
    lights = 20.0 * 0.5
    cases = [({"press-1": model(press - 0.4, 0.1, 0.1, 3), "lights-fab": model(lights - 0.1, 0.1, 0.1, 2)},
              ["press-1"]),                                         # z 4 is waste, z 1 is not
             ({"press-1": model(press - 0.4, 0.1, 0.4, 3), "lights-fab": model(lights - 0.1, 0.1, 0.1, 2)},
              [])]                                                  # press-1 refused (CV 40 %)
    for machines, want in cases:
        led = ES.LiveLedger(info, TOPO, T.load_tariff("TSL"), 100.0, base={"machines": machines}, exact=True)
        led.feed(tags, rows)
        got = led.today()
        assert list(got["waste_rs_per_h"]) == want
        asm = got["assessment"]["machines"]
        assert asm["press-1"]["accepted"] is (machines["press-1"]["cv_rmse"] <= 0.25)


def test_ledger_starts_again_on_a_new_plant_run():
    # audit EN-4: a restarted plant service counts its samples from 0 again
    svc = ES.Service("http://127.0.0.1:1", argparse.Namespace())
    svc.ledger, svc.next = object(), 5000
    assert not svc.restarted({"run": "60000-1", "newest": 5100, "rows": []})
    assert svc.run_id == "60000-1" and svc.ledger is not None
    assert svc.restarted({"run": "60000-2", "newest": 40, "rows": []})          # a new run id
    assert svc.ledger is None and svc.next == 0 and svc.run_id is None and "new run" in svc.error
    svc.ledger, svc.next = object(), 5000                                       # a plant service with no run id
    assert not svc.restarted({"newest": 5100, "rows": []})
    assert svc.restarted({"newest": 40, "rows": []})
    assert svc.ledger is None and svc.next == 0


@pytest.fixture
def short(monkeypatch):
    monkeypatch.setattr(N, "WARMUP_S", 120.0)
    monkeypatch.setattr(N, "_VERSION", [])


def test_plant_service_keeps_the_ledger_readings(short):
    pl = PS.LivePlant(60000)
    while pl.p.t < N.WARMUP_S + 300.0:
        pl.step()
    assert pl.meter_tags == M.ledger_tags(pl.p.tags())
    assert len(pl.meter_samples) == len(pl.samples)
    assert [r[0] for r in pl.meter_samples] == [r[0] for r in pl.samples]
    k = pl.meter_tags.index("incomer-1.energy_kwh")
    # the last sample is at most one sample old: under 1 s at the site's 1 MW class, 0.3 kWh
    assert pl.meter_samples[-1][2][k] == pytest.approx(pl.p.tags()["incomer-1.energy_kwh"], abs=0.3)
    svc = PS.Service(pl)
    got = svc.samples(0, 10, meters=True)                   # the run's identity (audit EN-4)
    assert got["seed"] == 60000 and got["run"] == svc.run_id and got["newest"] == pl.n - 1
    assert PS.Service(pl).run_id != svc.run_id
    assert "run" not in svc.samples(0, 10)                  # /samples keeps its form


def _free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_two_services_end_to_end(short, monkeypatch):
    """The plant at 200 x real time, the ledger polls GET /meters, /today and /metrics answer."""
    svc = PS.Service(PS.LivePlant(60000), speed=200.0)
    threading.Thread(target=svc.run, daemon=True).start()
    pport, eport = _free_port(), _free_port()
    srv = PS.make_server(svc, "127.0.0.1", pport)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    args = argparse.Namespace(baseline=None, contract_kva=500.0, licensee="TSUISL", tod=False, factory=0, exact=False)
    es = ES.Service(f"http://127.0.0.1:{pport}", args)
    monkeypatch.setattr(ES, "POLL_S", 0.5)                 # set back after the test (audit EN-13)
    threading.Thread(target=es.run, daemon=True).start()
    from http.server import ThreadingHTTPServer
    esrv = ThreadingHTTPServer(("127.0.0.1", eport), ES.handler(es))
    threading.Thread(target=esrv.serve_forever, daemon=True).start()
    try:
        deadline, got = time.time() + 60.0, None
        while time.time() < deadline:
            got = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{eport}/today", timeout=5).read())
            if got.get("summary") and got["summary"]["incomer"]["kwh"] > 1.0:
                break
            time.sleep(0.5)
        assert got and got.get("summary"), got
        assert got["summary"]["bill"]["licensee"] == "TSUISL"
        text = urllib.request.urlopen(f"http://127.0.0.1:{eport}/metrics", timeout=5).read().decode()
        assert "visr_energy_today_kwh" in text
    finally:
        svc.stop.set()
        es.stop.set()
        srv.shutdown()
        esrv.shutdown()
