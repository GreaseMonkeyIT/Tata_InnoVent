// plant.mjs: start or clear a fault in the live plant of the preview, for a video take (2026-12-06).
//
//   node video/plant.mjs fault F6 0.6        start fault F6 at severity 0.6 now
//   node video/plant.mjs clear F6            the operator clears it
//   node video/plant.mjs faults              the fault log
//
// The plant service (live/plant_service.py) takes POST /fault and /fault/clear on 127.0.0.1:9110 of the
// preview host only (the preview's nginx refuses them), so this runs curl there over SSH. VISR_SSH sets
// the SSH host (default forge). The engine does not know about the fault: it has to find it.
import { spawnSync } from "node:child_process";

const HOST = process.env.VISR_SSH || "forge";
const PLANT = "http://127.0.0.1:9110";
const [cmd, fid, sev] = process.argv.slice(2);
let remote;
if (cmd === "fault" && fid && sev) remote = `curl -s -X POST -H 'content-type: application/json' -d '{"fid":"${fid}","severity":${Number(sev)}}' ${PLANT}/fault`;
else if (cmd === "clear" && fid) remote = `curl -s -X POST -H 'content-type: application/json' -d '{"fid":"${fid}"}' ${PLANT}/fault/clear`;
else if (cmd === "faults") remote = `curl -s ${PLANT}/faults`;
else { console.error("usage: node video/plant.mjs fault <F1..F16> <severity 0..1> | clear <fid> | faults"); process.exit(2); }
if (fid && !/^F\d{1,2}$/i.test(fid)) { console.error(`not a fault id: ${fid}`); process.exit(2); }
const r = spawnSync("ssh", ["-o", "ConnectTimeout=10", HOST, remote], { encoding: "utf8" });
process.stdout.write(`${(r.stdout || "").trim()}\n`);
if (r.status !== 0) { process.stderr.write(r.stderr || ""); process.exit(r.status || 1); }
