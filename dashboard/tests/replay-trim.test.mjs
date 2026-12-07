// Replay.trim (app/floor/replay.js, audit CO-3): the live console keeps a window of plant time, and the
// row of a time stays the same after a trim.
//   node --test dashboard/tests/replay-trim.test.mjs
import assert from "node:assert/strict";
import test from "node:test";

import { Replay } from "../app/floor/replay.js";

const DT = 2;
function rec(n) {
  const rows = Array.from({ length: n }, (_, i) => [i, 100 + i]);
  return {
    meta: { t_start: 0, t_end: n * DT },
    items: { FR1: { type: "frame" }, FR2: { type: "frame" } },
    states: [[0, "press-1", "idle"], [10, "press-1", "bend"], [5000, "press-1", "idle"]],
    values: { tags: ["a.p_kw", "b.oil_c"], t0: DT, dt: DT, rows },
    events: [[1, "new", "FR1", null, "rivet-1", {}], [20, "ship", "FR1", null, null, {}], [30, "new", "FR2", null, "rivet-1", {}]],
  };
}

test("trim keeps the window, and each time keeps its row", () => {
  const r = new Replay(rec(5000));           // 10,000 s of rows
  r.snapshotAt(r.t1);                        // apply every event (live mode runs forward)
  const before = r.values(9000)["a.p_kw"];
  r.trim(2000);                              // keep the last 2,000 s
  assert.ok(r.rows.length <= 1001 && r.rows.length >= 999, `rows ${r.rows.length}`);
  assert.equal(r.values(9000)["a.p_kw"], before);
  assert.ok(Math.abs(r.vT0 - 8000) <= DT);
  // FR1 shipped long before the cut: its history and metadata go; FR2 is still in the line: it stays
  assert.equal(r.historyOf("FR1").length, 0);
  assert.equal(r.items.FR1, undefined);
  assert.ok(r.historyOf("FR2").length > 0);
  // the state at the cut stays known: the last change before the cut (idle at 5,000 s) stays, the older
  // ones (idle at 0, bend at 10) go
  assert.equal(r.state("press-1", 8500).word, "idle");
  assert.deepEqual(r.st["press-1"], [[5000, "idle"]]);
});

test("append after a trim continues the rows", () => {
  const r = new Replay(rec(5000));
  r.snapshotAt(r.t1);
  r.trim(2000);
  const k = r.rows.length;
  r.append({ states: [], events: [], items: {}, meta: { t_end: r.t1 + 2 * DT },
    values: { tags: ["a.p_kw", "b.oil_c"], t0: r.vT0 + k * DT, dt: DT, rows: [[1, 2], [3, 4]] } });
  assert.equal(r.rows.length, k + 2);
  assert.throws(() => r.append({ states: [], events: [], items: {}, meta: { t_end: r.t1 + 10 },
    values: { tags: [], t0: r.vT0 + (k + 5) * DT, dt: DT, rows: [[0, 0]] } }), /do not continue/);
});
