"""The cache prune tool (eval/prune_cache.py, audit OP-1) on a cache made in a temporary folder."""
import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from eval import nodes as N                                           # noqa: E402
from eval import prune_cache as P                                     # noqa: E402


def _file(folder, name, version):
    os.makedirs(folder, exist_ok=True)
    key = repr((60000, 6.0, None, version))
    path = os.path.join(folder, name)
    np.savez_compressed(path, meta=np.asarray(json.dumps({"key": key, "info": {}, "kinds": {}})))
    return path


@pytest.fixture
def cache(tmp_path, monkeypatch):
    days, views = str(tmp_path / "cache"), str(tmp_path / "cache" / "view")
    monkeypatch.setattr(N, "CACHE_DIR", days)
    monkeypatch.setenv("VISR_VIEW_DIR", views)
    monkeypatch.setattr(N, "plant_version", lambda: "PV")
    monkeypatch.setattr(N, "view_version", lambda: "VV")
    monkeypatch.setattr(N, "multi_version", lambda: "-multi-M")
    return days, views


def test_lists_by_default_and_deletes_only_old_versions(cache):
    days, views = cache
    keep = [_file(days, "a.npz", "PV"), _file(days, "b.npz", "PV-multi-M"), _file(views, "c.npz", "VV")]
    old = [_file(days, "d.npz", "OLDPV"), _file(views, "e.npz", "OLDVV-multi-M")]
    bad = os.path.join(days, "f.npz")
    with open(bad, "wb") as fh:
        fh.write(b"not a cache file")
    assert P.main([]) == 0                                  # list only
    assert all(os.path.exists(p) for p in keep + old + [bad])
    assert P.main(["--delete"]) == 0
    assert all(os.path.exists(p) for p in keep + [bad])     # current versions and unreadable files stay
    assert not any(os.path.exists(p) for p in old)


def test_stops_when_no_current_file_is_found(cache):
    days, views = cache
    _file(views, "c.npz", "VV")
    stale = _file(days, "d.npz", "OLDPV")
    assert P.main(["--delete"]) == 2                        # a wrong checkout must not empty the cache
    assert os.path.exists(stale)
