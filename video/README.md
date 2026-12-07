# video

Tools that record the console for a demo video. The console runs from key presses alone, so a script can drive it. The recorder sends the keys over the Chrome DevTools protocol to a headless browser and encodes the page's own frames. It needs no mouse, no window focus and no screen capture.

| File | Purpose |
|---|---|
| `serve.mjs` | Serves the console build of this computer (`dashboard/out`) and forwards `/api/*` and `/grafana/*` to a preview (`deploy/console-preview.sh`). Also serves the title card at `/card`. |
| `record.mjs` | Records the snippets of a shot list: one MP4 file and one SRT subtitle file for each snippet. |
| `plant.mjs` | Starts or clears a fault in the live plant of the preview over SSH, for a take that shows a fault. |
| `card.html` | The title card. Its text comes from the query string. |
| `record.ps1`, `layout.ps1` | The older desktop recorder of the proof-of-concept video (ffmpeg screen capture of a visible window). |

## Requirements

- Node 22 or later.
- ffmpeg. On Windows: `winget install Gyan.FFmpeg`. `record.mjs` finds the winget copy, or set `FFMPEG`.
- Chrome for Testing in `video/.browser`:

  ```
  npx @puppeteer/browsers install chrome@stable --path video/.browser
  ```

  Do not point the recorder at your own Edge or Chrome. A new profile of those browsers is linked to the Windows account and starts a sign-in and a sync. Chrome for Testing has no such link. `BROWSER` selects another build.
- SSH access to the preview host, only for `plant.mjs` (`VISR_SSH`, default `forge`).

## Record

1. Build the console: `npm run build` in `dashboard`.
2. Start the server: `node video/serve.mjs` (options `--port 3130`, `--preview http://<host>:<port>`).
3. Record: `node video/record.mjs <shots.json> [--only S01,S02] [--replace] [--headed] [--fps 30]`.

`--list` prints the snippets of a shot list. A take that exists stays: the new take gets the suffix `-2`, `-3`, and so on. `--replace` overwrites it. Each run appends the time of each step to `cues.log` in the output folder.

The console pages build their model from the plant rows that the plant service holds. On a slow link this takes up to a minute after the page opens, so give the map and the workspace a `settle` of about 70 s.

## The shot list

```json
{ "base": "http://127.0.0.1:3130", "viewport": [1920, 1080], "out": "takes", "gap": 2.5,
  "shots": [
    { "id": "S01", "title": "Plant map", "url": "/map?theme=light&demo=1", "settle": 70,
      "steps": [ { "cap": "A subtitle.", "for": 6 }, { "key": "]" }, { "key": "/" }, { "type": "compressor" }, { "key": "Enter" } ] },
    { "id": "C01", "title": "A card", "card": { "t": "Title", "s": "Subtitle", "l": "line one|line two", "f": "footer" } }
  ] }
```

The steps:

| Step | Effect |
|---|---|
| `{ "cap": "text", "for": 6 }` | A subtitle from now for 6 s. The shot waits that long, unless `"hold": false`. |
| `{ "key": "x" }` | One key press, then the gap (default 2.5 s, or `"gap"` on the step). |
| `{ "type": "text" }` | Text, one character every 0.12 s. |
| `{ "wait": 4 }` | A pause in seconds. |
| `{ "until": "<js>", "timeout": 300, "every": 1 }` | Waits until a page expression is true. The expression can be a promise. |
| `{ "goto": "/energy" }` | Opens another page, then waits `settle` seconds. |
| `{ "click": "<css>" }` | A mouse click at the centre of the first match. |
| `{ "scroll": "<css>", "by": 400 }` | Scrolls an element. |
| `{ "shell": "<command>" }` | Runs a command on this computer, for example `node video/plant.mjs fault F6 0.6`. |
| `{ "mark": "name" }` | A line in `cues.log` only. |

`before` holds steps that run before the recording starts, for example a wait until the energy ledger reports a value.

## The console keys

The pages handle these keys (`dashboard/app/ui/keys.js`). With `?demo=1`, a key also rings the control that it clicks, links stay in the same tab, and the prototype choices of the plant map hide.

| Page | Keys |
|---|---|
| All | `]` and `[` ring the next and the previous window. `T` switches the theme. |
| Plant map (`/map`) | `/` goes to a machine. `A` acknowledges. `W` opens the workspace. `E` opens energy and maintenance. `Esc` clears the selection. |
| Workspace (`/workspace`) | `1` to `6` open a drawer. `/` goes to a machine. `O` shows the next overlay, `L` the next lens. `F` shows the root cause on the floor, `I` inspects it, `A` acknowledges. `R` turns the camera slowly. `M` opens the plant map, `E` energy and maintenance. `Esc` closes the floor view, the drawer, then the selection. |
| Energy and maintenance (`/energy`) | `1` to `3` select the view (today, flows, comparisons). In the flows view, `U` switches between kWh and rupees, `P` applies the plan, `D` switches the period. `M` opens the plant map, `W` the workspace. |

## The local server and the preview

The preview's nginx allows GET only, and the plant service takes fault commands on the preview host only. So `plant.mjs` sends them over SSH. A take that starts a fault must clear it again.

The server keeps Grafana's application files (`/grafana/public/`) in `video/.cache`. It also rewrites the preview's origin in Grafana's HTML, so the embedded panels load through this server. `video/.cache`, `video/.browser` and `video/takes` are not in git and not synchronized.
