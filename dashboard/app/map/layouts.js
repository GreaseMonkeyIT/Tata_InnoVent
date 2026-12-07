// The two layouts of the plant map (2026-12-05 prototype, private UI study v2 section 7). Coordinates are
// in the map's own space, 1440 x 600. The topology comes from app/ui/data/networks.js (the plant sim's
// feeders, air, water and gas users) and the areas from app/ui/data/model.js (AREAS).
//
//   M1 lines   the plant as a transit map: the material flow as lines (cross members, frame line, cranes,
//              engine line) and each utility as its own line with its users as stops. A station that is
//              on two lines (compressor-1 on air and water) is one machine: selecting it marks both.
//   M2 areas   the plant by function: the areas of the console as blocks in flow order, their stations as
//              stops, the utilities as one block of sources.
//
// A stop: { name, x, y, tag } where `tag` is the value the stop shows on that line (default: the
// station's vital). A line: { id, title, kind: "main" | "util", tx, ty, stops, via, end }. `via` adds
// path points after the last stop (a branch that joins another line). `end` is a terminal label.

const row = (y, xs, names, tags = {}) => names.map((name, i) => ({ name, x: xs[i], y, tag: tags[name] }));

export const M1 = {
  id: "m1",
  title: "Lines",
  sections: [{ y: 14, text: "Material" }, { y: 302, text: "Utilities" }],
  lines: [
    { id: "cross", title: "Cross member cell", kind: "main", tx: 20, ty: 54,
      stops: row(50, [210, 330, 450, 570, 690], ["plasma-1", "press-1", "press-2", "weld-1", "weld-2"]), via: [[760, 120]] },
    { id: "frame", title: "Frame line", kind: "main", tx: 20, ty: 124,
      stops: row(120, [210, 450, 760, 900, 1030, 1140, 1250], ["pierce-1", "lmp-1", "blast-1", "ced-1", "rivet-1", "qa-scanner-1", "conveyor-1"]),
      end: { x: 1350, text: "frames", count: "frames" } },
    { id: "cranes", title: "Cranes", kind: "main", tx: 20, ty: 194, stops: row(190, [1030, 1140], ["crane-1", "crane-2"]) },
    { id: "engine", title: "Engine line", kind: "main", tx: 20, ty: 264,
      stops: row(260, [210, 330, 450, 570, 690, 810, 930, 1050], ["pallet-1", "washer-1", "cool-station", "leak-1", "tight-1", "tight-2", "cold-1", "hot-1"]),
      end: { x: 1170, text: "engines", count: "engines" } },
    { id: "power", title: "Power", kind: "util", tx: 20, ty: 349,
      stops: row(345, [210, 330, 450, 570], ["incomer-1", "tr-1", "psu-a", "psu-b"], { "incomer-1": "incomer-1.p_kw", "tr-1": "tr-1.load_pct", "psu-a": "psu-a.voltage_v", "psu-b": "psu-b.voltage_v" }) },
    { id: "power2", title: "", kind: "util", tx: 0, ty: 0, from: [210, 345], via0: [[285, 420]],
      stops: row(420, [330, 450], ["tr-2", "psu-c"], { "tr-2": "tr-2.load_pct", "psu-c": "psu-c.voltage_v" }) },
    { id: "air", title: "Air", kind: "util", tx: 20, ty: 499,
      stops: row(495, [210, 450], ["compressor-1", "plasma-1"], { "compressor-1": "compressor-1.pressure_barg", "plasma-1": "plasma-1.arc_a" }), mid: "air header" },
    { id: "gas", title: "Gas", kind: "util", tx: 640, ty: 499,
      stops: row(495, [760, 880], ["gas-1", "ced-1"], { "gas-1": "gas-1.header_kpa", "ced-1": "ced-1.tank_gas_m3h" }) },
    { id: "water", title: "Water", kind: "util", tx: 20, ty: 574,
      stops: row(570, [210, 330, 450, 570, 690], ["cool-1", "compressor-1", "press-1", "lmp-1", "hot-1"], { "cool-1": "cool-1.supply_c", "compressor-1": "compressor-1.element_c", "press-1": "press-1.oil_c", "lmp-1": "lmp-1.oil_c", "hot-1": "hot-1.load_pct" }) },
    { id: "bath", title: "Bath loop", kind: "util", tx: 780, ty: 574,
      stops: row(570, [900, 1010], ["chiller-1", "ced-1"], { "chiller-1": "chiller-1.lwt_c", "ced-1": "ced-1.bath_c" }) },
  ],
  blocks: [],
  arrows: [],
  plantWide: { x: 1090, y: 318, w: 330, h: 300 },
};

export const M2 = {
  id: "m2",
  title: "Areas",
  sections: [],
  lines: [
    { id: "side", kind: "main", stops: row(95, [90, 210, 330], ["pierce-1", "lmp-1", "blast-1"]) },
    { id: "cross1", kind: "main", stops: [{ name: "plasma-1", x: 90, y: 245 }, { name: "press-1", x: 210, y: 210 }, { name: "weld-1", x: 330, y: 210 }] },
    { id: "cross2", kind: "main", from: [90, 245], stops: [{ name: "press-2", x: 210, y: 285 }, { name: "weld-2", x: 330, y: 285 }] },
    { id: "ced", kind: "main", stops: [{ name: "ced-1", x: 560, y: 175 }] },
    { id: "front", kind: "main", stops: row(95, [770, 890, 1010], ["rivet-1", "qa-scanner-1", "conveyor-1"]) },
    { id: "cranes", kind: "main", stops: row(250, [830, 970], ["crane-1", "crane-2"]) },
    { id: "engine", kind: "main", stops: row(420, [90, 215, 340, 465, 590, 715, 840, 965], ["pallet-1", "washer-1", "cool-station", "leak-1", "tight-1", "tight-2", "cold-1", "hot-1"]) },
    { id: "u-power", kind: "util", stops: row(550, [90, 215, 340], ["incomer-1", "tr-1", "tr-2"], { "incomer-1": "incomer-1.p_kw" }) },
    { id: "u-air", kind: "util", stops: row(550, [500], ["compressor-1"]) },
    { id: "u-water", kind: "util", stops: row(550, [650, 775], ["cool-1", "chiller-1"]) },
    { id: "u-gas", kind: "util", stops: row(550, [935], ["gas-1"]) },
  ],
  blocks: [
    { title: "Frame line, side members", x: 20, y: 20, w: 400, h: 125 },
    { title: "Cross member cell", x: 20, y: 160, w: 400, h: 175 },
    { title: "CED paint line", x: 460, y: 20, w: 200, h: 315 },
    { title: "Frame assembly", x: 700, y: 20, w: 400, h: 125 },
    { title: "Cranes", x: 700, y: 160, w: 400, h: 175 },
    { title: "Engine line", x: 20, y: 350, w: 1080, h: 115 },
    { title: "Utilities: power, air, water, gas", x: 20, y: 480, w: 1080, h: 115 },
  ],
  arrows: [[[420, 95], [460, 95]], [[420, 247], [460, 247]], [[660, 95], [700, 95]]],
  plantWide: { x: 1130, y: 20, w: 290, h: 575 },
};

export const LAYOUTS = { m1: M1, m2: M2 };
