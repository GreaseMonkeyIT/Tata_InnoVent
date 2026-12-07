"""The live trim of the floor recording (plant/floor/replay.py FloorRecorder.trim, audit LV-3)."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from floor.replay import FloorRecorder                                 # noqa: E402


def _recorder():
    rec = FloorRecorder.__new__(FloorRecorder)          # no plant: only the lists that trim and segment use
    rec.p = SimpleNamespace(t=500.0)
    rec.tags, rec.rows, rec.row_t, rec.trimmed = ["x"], [[1], [2]], [300.0, 400.0], False
    rec.states = [[10.0, "press-1", "idle"], [20.0, "cnc-1", "run"], [150.0, "press-1", "bend"],
                  [350.0, "cnc-1", "idle"]]
    rec.tr = SimpleNamespace(
        events=[[50.0, "arrive", "FR1", "a", "b", {}], [120.0, "ship", "FR1", "b", None, {}],
                [320.0, "arrive", "FR2", "a", "b", {}]],
        items={"FR1": {"type": "frame"}, "FR2": {"type": "frame"}, "FR3": {"type": "frame"}},
        where={"FR2": "b", "FR3": "c"})
    return rec


def test_trim_drops_old_events_and_keeps_the_last_state_of_each_station():
    rec = _recorder()
    rec.trim(300.0)
    assert [e[2] for e in rec.tr.events] == ["FR2"]
    assert rec.states == [[20.0, "cnc-1", "run"], [150.0, "press-1", "bend"], [350.0, "cnc-1", "idle"]]
    seg = rec.segment()
    assert set(seg["items"]) == {"FR2", "FR3"}          # named by a kept event, or still on the floor
    assert set(rec.tr.items) == {"FR1", "FR2", "FR3"}   # kept in memory: new IDs stay unique


def test_without_a_trim_the_segment_keeps_every_item():
    rec = _recorder()
    assert set(rec.segment()["items"]) == {"FR1", "FR2", "FR3"}
