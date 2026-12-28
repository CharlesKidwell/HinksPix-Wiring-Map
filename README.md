# HinksPix Wiring Map

**See how your HinksPix controllers are wired, find problems, test ports and fix them, from one easy page.**

Made for **HinksPix** pixel controllers used with **xLights**. It reads your xLights show folder and asks
each HinksPix controller for its setup, then shows it in plain English:

> Controller → port → long-range cable → smart receiver → output → your props, with pixel counts.

Not made by, or affiliated with, HinksPix or xLights. See *Disclaimer* below.

---

## New in 1.1 (please update from 1.0)

- **Fixed: light type on older controllers (PRO V1/V2).** Saving a port in 1.0 also cleared the light type
  (for example WS2811) on that whole group of 16 ports. 1.1 keeps every port's type. If you saved port
  changes on a V1/V2 with 1.0, open the controller's own port page and check the type column, or run Upload
  Output from xLights.
- **New: Restart button.** The controller only uses port changes after a restart, so the page now offers one
  after each save. It refuses while a show is playing.
- **Fixed: false "no data arriving" messages** while a show was playing.

## What it does

| | |
|---|---|
| 🗺️ **Wiring map** | Every controller, port, long-range port, smart receiver (16-port LR, 4-port, AC) and output, with the xLights props and pixel counts on each. |
| 🔎 **Find a prop** | Type a prop name and it jumps to the port and receiver output it's on. |
| ❤️ **Health** | Online/offline, show data arriving per universe, temperatures, power voltages, network errors. |
| 🚨 **Problems** | Errors, warnings and "check" items: pixel counts or start channels that don't match xLights, brightness differences, ports with no prop, props on ports with no board fitted, and more. |
| 🛠️ **One-click fixes** | Sets a port to what xLights expects, one problem or all at once. |
| 💡 **Blink test** | Light any port red, green, blue, white or all four to find a bad pixel or cable. Stops by itself. |
| 🎚️ **Change a port** | Brightness, gamma, pixel count, start channel, direction, colour order, null pixels. |
| 🛟 **A port died?** | Move a dead port's lights to a spare port (or swap two) so the show runs tonight. |
| ↩️ **Undo** | Every change is backed up first; restore any group of 16 ports exactly as it was. |

**Safety built in:** practice mode by default · backup before every change · reads the setting back to
confirm · warns if a show is playing · refuses bad values and overlapping channels · tests stop on their own
· smart receiver settings are never changed · everything is logged in `control log.txt` · only works from
your own PC (it listens on 127.0.0.1 with a secret link).

## What you need

- A **Windows** PC on the same network as your controllers (Mac/Linux: see below).
- **Python 3**, free from <https://www.python.org/downloads/>. During install tick **"Add python.exe to PATH"**.
  Nothing else to install.
- Your **xLights show folder** (the one with `xlights_networks.xml` in it).
- **HinksPix** controllers (PRO / EasyLights style web interface). Other brands still appear on the map from
  your xLights layout, but without live status, tests or fixes.

You do **not** need Claude or any AI to use it.

## How to use it

1. Download the latest release and unzip this folder anywhere (for example `Documents\HinksPix-Wiring-Map`).
2. Double-click **`Open wiring map.cmd`** for a look-only map. It never changes your controllers.
3. Or double-click **`Open wiring map (with controls).cmd`** for the map with tests and changes.
   Keep the black window open while you use it; close it when done.
   - It starts in **practice mode**: try every button, nothing is sent. What *would* be sent is written to
     `control log.txt`.
   - When you're ready, press **Turn on live controls** on the *Test / change a port* tab.
4. The first time, it asks for your show folder (it suggests the one xLights used last) and remembers it.
   To pick another later, run the launcher with `--change-folder`.

### Important: xLights "Full Control"

If your controllers are set to **Full xLights Control** in xLights, the next **Upload Output** from
xLights puts back whatever xLights has. So after any change or emergency port move made here, make the
same change in xLights (or don't upload until you have). The page reminds you.

### Good habits

- Test and change things **outside show hours**. A blink test takes over those lights.
- Don't change settings here while someone is changing them on the controller's own web page.
- Backups are in the `backups` folder. Restore from the *Undo* section.

## Mac / Linux

Open a terminal in this folder and run:

```
python3 -I hinksmap.py                  # look-only map, then open "HinksPix wiring map.html"
python3 -I hinkscontrol.py --practice   # map with controls (practice mode first)
```

## Files

| File | What it is |
|---|---|
| `hinksmap.py` | Reads xLights + the controllers (read-only), runs the checks, builds the page. |
| `hinkscontrol.py` | The control helper: tests, changes, fixes, moves, undo. |
| `template.html` | The page design. |
| `claude-skill\` | Optional: for people who use Claude Code, a skill so Claude can build and explain the map. |
| `settings.json`, `backups\`, `control log.txt`, `HinksPix wiring map.html` | Made on your PC when you run it. Don't share them: they contain your controller addresses and layout. |

## How it talks to the controllers

It uses the same requests the controller's own web pages use (`GetInfo.cgi` rows). Reading uses rows
below 2000. The Restart button uses row 1111. Tests use row 2020 after opening the test page for that group of ports, and saving a group
of 16 ports uses rows 3041–3045. Smart receiver rows are never written. HinksPix does not publish these,
so a **firmware update could change them**. If something looks wrong after an update, use the look-only
map and report it.

## Disclaimer

This is a free hobby tool, provided **as is, with no warranty** (see `LICENSE`). It is not made by,
endorsed by, or affiliated with HinksPix or xLights. You use it at your own risk: check what it is going to
do before pressing a button, test outside show hours, and keep your own backups of your controller
configuration.
