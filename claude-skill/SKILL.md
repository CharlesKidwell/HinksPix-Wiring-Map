---
name: hinkspix-wiring-map
description: Build an easy-to-read wiring map of an xLights show's HinksPix controllers - controller -> string/LR port -> smart receiver (16-port LR, 4-port, AC) -> outputs -> xLights props with pixel counts - plus connection status and an errors / warnings check (pixel or start-channel mismatches, missing universes, packet errors, temperature, voltage, unused ports). Use when someone asks to see, explain, map, document or check how their HinksPix controllers, receivers and ports are wired to xLights props, or to turn the HinksPix web page into something easier to understand. Works with any show folder and any number of controllers.
---

# HinksPix wiring map

One command reads the show folder and every HinksPix controller it lists, and writes a single
self-contained HTML page (opens in any browser, no server needed).

## Run it

```powershell
python -I "<skill dir>\scripts\hinksmap.py" "<xLights show folder>" "<output .html>"
```

- `<xLights show folder>` = the folder holding `xlights_networks.xml` and `xlights_rgbeffects.xml`.
- Add `--offline` to build from the xLights files only (no controller reads).
- Takes about a second. Then open the HTML file for the user.
- Set `PYTHONIOENCODING=utf-8` if printing to a Windows console.

## What it reads (READ-ONLY)

- `xlights_networks.xml`: every controller (name, IP, vendor, model, universes, full-control flag).
- `xlights_rgbeffects.xml`: every prop's controller, port, smart remote (SR), cascade, start channel,
  pixel count and strings. Multi-string props are split per string: string 1 on its port, string 2 on
  the next port (or, on a smart receiver with SRMaxCascade > 1, the next SR slot first).
- Each HinksPix controller's own web API, `GET /GetInfo.cgi` with header `ROW: <n>`, only rows the
  controller's own pages read: 1100 common, 906 status lines, 907 universe packet/error counts,
  1041-1045 port config (port,light type,start,pixels,end,dir,rgb,null,bright,gamma), 1050-1093 smart
  receiver rows (bid,type,start pixel for each of the 4 stream ports).
- NEVER send rows >= 2000, 910 or 1111 when only reading (they save config, install, reset counters, restart).
- One kept-alive connection per controller, one request at a time: the embedded server takes ~1 s
  per new connection and times out on parallel requests.

## How HinksPix smart receivers map (learned from the controller's PortConfig page)

- Every 4 string ports (1-4, 5-8, ...) = one LR stream. Smart rows for stream starting at port f come
  from ROW 1050+... (bank*10 + k): 1050-1053 = ports 1-4 / 5-8 / 9-12 / 13-16, 1060-1063 = 17-32, etc.
- Row type 1 (16-port LR) or 2 (16 AC) = a 16-output receiver that takes 4 rows (board IDs b..b+3).
  Row i, stream port k (0-3) -> receiver output `i + 1 + 4k`. So port f feeds outputs 1-4, f+1 feeds 5-8...
- Row type 0 = a 4-port receiver: one row per board, stream port k -> output k+1.
- xLights `SmartRemote` s = row s-1. Start pixel 0 = output not used. Pixels per output = gap to the
  next start pixel on the same stream port (last one runs to the port's pixel count).
- Receiver ID switches (as the controller page shows): 16-port = 2 switches of bid/4, 4-port = 4 switches
  of bid, lowest bit first, U = on, D = off.

## The page

Tabs per controller: Overview (connection, KPIs, status lines, universe chips, data-flow chains),
Ports 1-16 / 17-32 ..., All props, Problems (Error = real fault, Warning = probably wrong,
Check = may be on purpose, each with a plain fix), Test / change a port (step-by-step, links to the
controller's Test and Port pages, done through xLights when it has full control). Search box finds
any prop and jumps to it.

## Live controls (optional): `scripts\hinkscontrol.py`

```powershell
python -I "<skill dir>\scripts\hinkscontrol.py" "<show folder>" [--dry-run] [--port 8770] [--no-browser]
```

Runs a helper on 127.0.0.1 only and opens the map with live controls: blink-test ports (auto-stop
timer), change a port's brightness / gamma / pixel count / start channel / direction / colour order /
null pixels, one-click **Fix** buttons on the Problems tab, and Undo from backups. The page needs the
secret `?t=` token from the helper; POSTs also need the token header and same Origin.

Commands are exactly what the controller's own pages send:
- Test: GET `/Test_<bank>.html` (the controller remembers the bank), confirm ROW 909 says `C,<bank>`,
  then ROW 2020 DATA `P,<colour>,<16 flags>,` (colour 0 stop, 1 red, 2 green, 3 blue, 4 white, 5 RGBW).
- Save: ROW 3040+bank DATA = 16 lines `port,type,start,pixels,end,dir,rgb,null,bright,gamma|` + `||`.
  type = light type code (list in ROW 1000, 1 = WS2811). V1/V2 controllers hold 1 there, V3s show 0.
  ALWAYS send back what the controller had: before 2026-12-28 this tool wrote 0 and wiped it on a V1/V2.
- Reset: ROW 1111 restarts the controller (about 30 s). Port changes only work after it (the controller's
  own page: "Reset at END to Activate"); a port that had 0 pixels stays dark until then. `/api/reset`.
  End channel = start + pixels*3 - 1 (0 if no pixels). Smart receiver rows are NEVER written.
- Every save: validate (allowed brightness/gamma, max pixels 680 or 1024 when common P=1, no channel
  overlap) -> back up the bank to `backups\` -> write -> read back and compare. All logged in `control log.txt`.

Emergency move (`/api/move`): a dead LOCAL port's line (start, pixels, dir, rgb, null, bright, gamma)
is copied to a free local port and the dead one set to 0 pixels (or two ports in one bank swapped).
xLights keeps sending the same channels, so it works once the cable is moved. Board per bank comes from
ROW 1100 A/B/C/X/Y (0 none, 1 local, 2 long-range, 3/4 AC); moves refuse anything but type 1, because
receiver rows would have to move too. The map also flags props on banks with no board.

Rules for Claude when using it:
- Changing a controller is the user's call: confirm each live test/change with them, outside show hours.
  Check the player schedule first; the page also warns when E1.31 data is arriving.
- Verify new code with `--dry-run` first (logs the exact DATA, sends no writes).
- If xLights has FullxLightsControl, the next Upload Output overwrites controller-side changes: tell the
  user to make the same change in xLights.

## Limits

- Only HinksPix is read and controlled live; other vendors show from xLights data only.
- Problems that need an xLights layout change (wrong port on a prop, missing universe) stay as written
  steps; never edit xlights_rgbeffects.xml while xLights is open.
