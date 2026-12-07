"""Delete the day cache and view cache files of old plant and view versions (audit OP-1).

The cache key of a day (eval/nodes.py `_cache_path`) ends with `plant_version()`, and with
`multi_version()` after it for a run with several faults. The key of a view ends with `view_version()`,
and `multi_version()` in the same way. A plant change makes new keys, and nothing reads the old files
again. They stay on disk until something deletes them: 38.9 GB on forge on 2026-12-05.

    python -m eval.prune_cache            list what a deletion would remove (nothing is deleted)
    python -m eval.prune_cache --delete   delete the files of old versions

The tool reads the key stored in each file. It keeps every file of the current versions, and it keeps a
file whose key it cannot read. It stops before it deletes anything when a folder has files but none of
the current versions (a wrong checkout, or a cache that another tree wrote). VISR_CACHE_DIR and
VISR_VIEW_DIR choose the folders, as for eval/nodes.py.
"""
import argparse
import ast
import glob
import json
import os
import sys

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for p in (ROOT, os.path.join(ROOT, "plant")):
    if p not in sys.path:
        sys.path.insert(0, p)

from eval import nodes as N                                          # noqa: E402


def version_of(path):
    """The last item of the key stored in a cache file: the version part."""
    with np.load(path) as z:
        return ast.literal_eval(json.loads(str(z["meta"]))["key"])[-1]


def plan(folder, keep):
    """Sort the .npz files of one folder: (keep, delete, unreadable), each a list of (path, bytes)."""
    kept, old, bad = [], [], []
    for p in sorted(glob.glob(os.path.join(folder, "*.npz"))):
        size = os.path.getsize(p)
        try:
            v = version_of(p)
        except Exception:                       # never delete a file whose key cannot be read
            bad.append((p, size))
            continue
        (kept if v in keep else old).append((p, size))
    return kept, old, bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--delete", action="store_true", help="delete the files of old versions (default: list only)")
    a = ap.parse_args(argv)
    pv, vv, mv = N.plant_version(), N.view_version(), N.multi_version()
    print(f"current versions: plant {pv}, view {vv}, multi {mv}")
    folders = (("days", N.CACHE_DIR, {pv, pv + mv}), ("views", N._view_dir(), {vv, vv + mv}))
    plans = []
    for label, folder, keep in folders:
        kept, old, bad = plan(folder, keep)
        if (old or bad) and not kept:
            print(f"{label} ({folder}): {len(old) + len(bad)} files and none of the current versions. "
                  "Nothing deleted: check the checkout and the versions.", file=sys.stderr)
            return 2
        plans.append((label, folder, kept, old, bad))
    for label, folder, kept, old, bad in plans:
        gb = lambda xs: sum(s for _, s in xs) / 1e9                  # noqa: E731
        print(f"{label} ({folder}): keep {len(kept)} files ({gb(kept):.1f} GB), "
              f"{'delete' if a.delete else 'would delete'} {len(old)} files ({gb(old):.1f} GB), "
              f"unreadable (kept) {len(bad)}")
        if a.delete:
            for p, _ in old:
                os.remove(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
