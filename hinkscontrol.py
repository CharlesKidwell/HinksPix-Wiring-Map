"""HinksPix control helper: serves the wiring map on this PC and lets it TEST ports and CHANGE
port settings (brightness, gamma, pixel count, start channel, direction, colour order, null pixels)
on HinksPix controllers.

Sends exactly the commands the controller's own web pages send:
  test:  open /Test_<bank>.html (the controller remembers the bank), check ROW 909 says that bank,
         then ROW 2020 with DATA "P,<colour>,<16 port flags>,"   colour 0 = stop, 1 red, 2 green,
         3 blue, 4 white, 5 RGBW
  save:  ROW 3041..3045 (bank 1..5) with DATA = 16 port lines
         "port,type,start,pixels,end,dir,rgb,null,bright,gamma|" + "||"
         type = the light type code (list in ROW 1000, 1 = WS2811). The V1/V2 needs it; the V3 shows 0.
         It is always sent back exactly as the controller had it.
  reset: ROW 1111 (restarts the controller). Its port page says "Reset at END to Activate".
Smart receiver settings are never written.

Safety: listens on 127.0.0.1 only and needs the secret token in the page; backs up the bank before
every change (backups\\), logs every command (control log.txt), reads back to confirm, tests stop on
their own after a timer, warns when show data is arriving.

usage: python -I hinkscontrol.py ["<show folder>"] [--port 8770] [--dry-run | --practice] [--no-browser] [--change-folder]
  (no folder: uses the remembered one, or asks once)
  --dry-run   log the commands but send nothing that changes a controller (fixed)
  --practice  start like --dry-run, with a button on the page to turn live controls on
"""
import json, os, sys, time, secrets, threading, datetime, webbrowser, http.client, http.server, socketserver
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # -I leaves the script folder off the path
import hinksmap as hm

ARGS = sys.argv[1:]
PORT = int(ARGS[ARGS.index("--port") + 1]) if "--port" in ARGS else 8770
_pos = [a for i, a in enumerate(ARGS) if not a.startswith("--") and not (i and ARGS[i - 1] == "--port")]
SHOW = hm.find_show(_pos[0] if _pos else None, "--change-folder" in ARGS)
PRACTICE = "--practice" in ARGS          # may be switched to live from the page
DRY = "--dry-run" in ARGS or PRACTICE
HERE = os.path.dirname(os.path.abspath(__file__))
BACKUPS = os.path.join(HERE, "backups")
LOG = os.path.join(HERE, "control log.txt")
TOKEN = secrets.token_urlsafe(18)
ORIGIN = f"http://127.0.0.1:{PORT}"
COLOURS = {0: "stop", 1: "red", 2: "green", 3: "blue", 4: "white", 5: "RGBW"}
LOCK = threading.Lock()          # one controller conversation at a time
TIMERS = {}                      # (ip, bank) -> threading.Timer for automatic test stop
ACTIVE = {}                      # (ip, bank) -> {"ports": [...], "colour": n, "until": t}
hm.SHOW = SHOW
DATA = {"data": None}


def log(msg):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {'[DRY RUN] ' if DRY else ''}{msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def ctrl(name):
    for c in DATA["data"]["controllers"]:
        if c["name"] == name:
            return c
    raise ValueError(f"unknown controller {name}")


# ------------------------------------------------------------------ talking to the controller
def http_get(ip, path, row=None, data=None, timeout=8):
    """One request on a fresh connection (writes are rare; keep them simple and isolated)."""
    hm.CONNS.pop(ip, None)       # drop the reader's kept-alive connection so they never interleave
    c = http.client.HTTPConnection(ip, timeout=timeout)
    h = {}
    if row is not None:
        h["ROW"] = str(row)
    if data is not None:
        h["DATA"] = data
    c.request("GET", path, headers=h)
    r = c.getresponse()
    body = r.read().decode("utf-8", "replace").strip()
    c.close()
    return r.status, body


def read_bank(ip, bank):
    st, body = http_get(ip, "/GetInfo.cgi", 1040 + bank)
    if st != 200 or "," not in body:
        raise RuntimeError(f"could not read ports of bank {bank} (answer: {body[:40]!r})")
    lines = [l.split(",") for l in body.split("|") if l.count(",") >= 9]
    if len(lines) != 16:
        raise RuntimeError(f"expected 16 port lines for bank {bank}, got {len(lines)}")
    return lines


def light_type(c, bank, lines):
    """Type code to give a port that has none yet: the one this controller's other ports in use have.
    (0 on every used port, as xLights leaves it on the V3, stays 0.)"""
    def common(ls):
        t = [l[1] for l in ls if int(l[3]) > 0]
        return max(set(t), key=t.count) if t else None
    found = common(lines)
    for b, kind in sorted((c.get("boards") or {}).items()):
        if found is None and kind == 1 and b != bank:
            found = common(read_bank(c["ip"], b))
    return found or "0"


def show_playing(ip):
    """True if E1.31 packet counts are going up (a show or another sender is running)."""
    a = hm.parse_univ(http_get(ip, "/GetInfo.cgi", 907)[1])
    time.sleep(1.2)
    b = hm.parse_univ(http_get(ip, "/GetInfo.cgi", 907)[1])
    return any(b.get(u, v)[0] > v[0] for u, v in a.items())


def backup(c, bank, lines):
    os.makedirs(BACKUPS, exist_ok=True)
    fn = f"{c['name']} bank {bank} ({(bank - 1) * 16 + 1}-{bank * 16}) {datetime.datetime.now():%Y-%m-%d %H%M%S}.json"
    fn = "".join(ch for ch in fn if ch not in '<>:"/\\|?*')
    path = os.path.join(BACKUPS, fn)
    json.dump({"controller": c["name"], "ip": c["ip"], "bank": bank, "lines": lines,
               "saved": datetime.datetime.now().isoformat(timespec="seconds")}, open(path, "w"), indent=1)
    return fn


def write_bank(c, bank, lines, why):
    ds = "".join(",".join(l[:10]) + "|" for l in lines) + "||"
    log(f"WRITE {c['name']} ({c['ip']}) bank {bank} ROW {3040 + bank}: {why}")
    log(f"      DATA {ds}")
    if DRY:
        return "dry run - nothing sent"
    st, body = http_get(c["ip"], "/GetInfo.cgi", 3040 + bank, ds, timeout=15)
    return f"HTTP {st} {body[:60]}"


# ------------------------------------------------------------------ actions
def do_test(c, ports, colour, seconds):
    if colour not in COLOURS:
        raise ValueError("bad colour")
    banks = sorted({(p - 1) // 16 + 1 for p in ports})
    if len(banks) != 1:
        raise ValueError("pick ports from one group of 16 at a time (1-16, 17-32, ...)")
    bank = banks[0]
    flags = ["1" if (bank - 1) * 16 + i + 1 in ports else "0" for i in range(16)]
    ip = c["ip"]
    st, _ = http_get(ip, f"/Test_{bank}.html")
    st2, sel = http_get(ip, "/GetInfo.cgi", 909)
    which = hm.parse_status(sel).get("C")
    if str(which) != str(bank):
        raise RuntimeError(f"controller did not switch to ports {(bank - 1) * 16 + 1}-{bank * 16} (says board {which}); nothing sent")
    ds = f"P,{colour}," + ",".join(flags) + ","
    log(f"TEST {c['name']} ({ip}) ports {','.join(map(str, ports)) or '-'} {COLOURS[colour]}"
        + (f" for {seconds}s" if colour else "") + f"  ROW 2020 DATA {ds}")
    if not DRY:
        http_get(ip, "/GetInfo.cgi", 2020, ds)
    key = (ip, bank)
    if key in TIMERS:
        TIMERS.pop(key).cancel()
    if colour:
        ACTIVE[key] = {"ports": ports, "colour": colour, "until": time.time() + seconds, "controller": c["name"]}
        t = threading.Timer(seconds, auto_stop, (c["name"], bank, ports))
        t.daemon = True
        TIMERS[key] = t
        t.start()
    else:
        ACTIVE.pop(key, None)
    return {"ok": True, "msg": ("Test stopped" if not colour else f"Blinking {COLOURS[colour]} on port(s) {', '.join(map(str, ports))}; stops by itself in {seconds} s")
            + (" (dry run: nothing sent)" if DRY else "")}


def auto_stop(name, bank, ports):
    with LOCK:
        try:
            do_test(ctrl(name), ports, 0, 0)
            log(f"TEST auto-stopped {name} ports {ports}")
        except Exception as e:
            log(f"TEST auto-stop FAILED {name} ports {ports}: {e} - stop it on the controller's Test page")


FIELDS = {"start": 2, "pixels": 3, "dir": 5, "rgb": 6, "null": 7, "bright": 8, "gamma": 9}
CHECKED = (1, 2, 3, 5, 6, 7, 8, 9)       # read back after a save: light type + everything in FIELDS


def do_port(c, ports, changes):
    ip = c["ip"]
    bad = [k for k in changes if k not in FIELDS]
    if bad:
        raise ValueError(f"cannot change {bad}")
    allowed = {"bright": c.get("brightOpts") or [], "gamma": c.get("gammaOpts") or []}
    for k in ("bright", "gamma"):
        if k in changes and allowed[k] and str(changes[k]) not in allowed[k]:
            raise ValueError(f"{k} must be one of {', '.join(allowed[k])}")
    if "dir" in changes and str(changes["dir"]) not in ("0", "1"):
        raise ValueError("direction must be 0 (forward) or 1 (reverse)")
    if "rgb" in changes and not (0 <= int(changes["rgb"]) < max(1, len(c.get("rgbOpts") or [1] * 6))):
        raise ValueError("bad colour order")
    for k in ("start", "pixels", "null"):
        if k in changes and int(changes[k]) < 0:
            raise ValueError(f"{k} cannot be negative")
    if "pixels" in changes and int(changes["pixels"]) > c.get("maxPix", 680):
        raise ValueError(f"the controller allows at most {c.get('maxPix', 680)} pixels per port")
    def mutate(lines, before):
        what = []
        for i, l in enumerate(lines):
            pn = int(l[0])
            if pn not in ports:
                continue
            for k, v in changes.items():
                l[FIELDS[k]] = str(int(v))
            what.append(f"port {pn}: " + ", ".join(f"{k} {before[i][FIELDS[k]]} -> {l[FIELDS[k]]}" for k in changes))
        return what
    results = [apply_bank(c, bank, mutate) for bank in sorted({(p - 1) // 16 + 1 for p in ports})]
    return finish(c, results, "Saved")


def fix_end(l):
    start, pix = int(l[2]), int(l[3])
    if start == 0:
        l[3], pix = "0", 0
    l[4] = str(start + pix * 3 - 1 if pix > 0 else 0)   # all colour orders here are 3 channels


def apply_bank(c, bank, mutate):
    """Read one group of 16 ports fresh, change it, check, back up, save, read back."""
    ip = c["ip"]
    lines = read_bank(ip, bank)
    before = [list(l) for l in lines]
    what = mutate(lines, before)
    for l, b in zip(lines, before):
        if l != b:
            fix_end(l)
            if int(l[3]) > 0 and int(b[3]) == 0 and l[1] == "0":   # port newly put to use
                l[1] = light_type(c, bank, before)
    used = sorted((int(l[2]), int(l[4]), int(l[0])) for l in lines if int(l[3]) > 0)
    for a, b in zip(used, used[1:]):          # channels must not overlap inside the group
        if b[0] <= a[1]:
            raise ValueError(f"port {a[2]} (ch {a[0]}-{a[1]}) would overlap port {b[2]} (ch {b[0]}-{b[1]}); nothing sent")
    fn = backup(c, bank, before)
    res = write_bank(c, bank, lines, "; ".join(what))
    check = "not checked (dry run)"
    if not DRY:
        time.sleep(0.5)
        after = read_bank(ip, bank)
        diff = [f"port {a[0]} field {i}: wanted {w[i]}, controller has {a[i]}"
                for a, w in zip(after, lines) for i in CHECKED if a[i] != w[i]]
        check = "confirmed" if not diff else "MISMATCH: " + "; ".join(diff)
        log(f"      read back: {check}")
    return {"bank": bank, "backup": fn, "changed": what, "sent": res, "check": check}


def finish(c, results, word):
    return {"ok": all(r["check"] in ("confirmed", "not checked (dry run)") for r in results), "results": results,
            "restart": True,
            "msg": (word if not DRY else "Dry run: logged, nothing sent")
                   + (". xLights has full control of this controller: change it in xLights too, or the next Upload Output puts the old value back." if c.get("fullControl") else "")}


MOVE_FIELDS = (1, 2, 3, 5, 6, 7, 8, 9)   # light type, start, pixels, dir, rgb, null, bright, gamma (end is recomputed)


def do_move(c, src, dst, swap):
    """Emergency: send a failed port's data out of a spare port instead (or swap two ports).
    Controller only: xLights keeps sending the same channels, so the show works once the cable is moved."""
    if src == dst:
        raise ValueError("pick two different ports")
    boards = c.get("boards") or {}
    for p in (src, dst):
        kind = boards.get((p - 1) // 16 + 1)
        if kind != 1:
            what = {0: "has no board fitted", 2: "is a long-range (smart receiver) port", 3: "is an AC port", 4: "is an AC port"}.get(kind, "is on an unknown board")
            raise ValueError(f"port {p} {what}. Moves work only between local pixel ports; receiver outputs are not changed by this tool.")
    sb, db = (src - 1) // 16 + 1, (dst - 1) // 16 + 1
    s_line = next(l for l in read_bank(c["ip"], sb) if int(l[0]) == src)
    d_line = next(l for l in read_bank(c["ip"], db) if int(l[0]) == dst)
    if int(s_line[3]) == 0:
        raise ValueError(f"port {src} has no pixels set, so there is nothing to move")
    if not swap and int(d_line[3]) > 0:
        raise ValueError(f"port {dst} is in use ({d_line[3]} pixels). Pick a free port, or choose Swap.")
    new_dst = {i: s_line[i] for i in MOVE_FIELDS}
    new_src = {i: d_line[i] for i in MOVE_FIELDS} if swap else {3: "0"}
    label = f"{'swap' if swap else 'move'} port {src} ({s_line[3]} px, ch {s_line[2]}) {'<->' if swap else '->'} port {dst}"

    def setter(vals_by_port):
        def mutate(lines, before):
            for l in lines:
                for i, v in vals_by_port.get(int(l[0]), {}).items():
                    l[i] = v
            return [label]
        return mutate
    if sb == db:
        results = [apply_bank(c, sb, setter({dst: new_dst, src: new_src}))]
    else:   # spare port first, then the failed one
        if swap:
            raise ValueError("a swap works inside one group of 16 ports; for two groups, move each to a free port instead")
        results = [apply_bank(c, db, setter({dst: new_dst}))]
        results.append(apply_bank(c, sb, setter({src: new_src})))
    log(f"MOVE {c['name']}: {label}")
    r = finish(c, results, "Moved" if not swap else "Swapped")
    r["msg"] += (f" Now move the cable from port {src} to port {dst}" + (f" (and port {dst}'s cable to port {src})" if swap else "")
                 + ", restart the controller, then blink-test the new port. To undo: Restore the backups under Undo.")
    return r


def do_restore(c, fn):
    path = os.path.join(BACKUPS, os.path.basename(fn))
    b = json.load(open(path))
    if b["ip"] != c["ip"]:
        raise ValueError("that backup is for another controller")
    lines = [list(l) for l in b["lines"]]
    now = {l[0]: l for l in read_bank(c["ip"], b["bank"])}
    if all(l[1] == "0" for l in lines) and any(l[1] != "0" for l in now.values()):
        # a backup made after an old version of this tool had wiped the light types: don't bring that back
        kind = light_type(c, b["bank"], list(now.values()))
        for l in lines:
            l[1] = now[l[0]][1] if now[l[0]][1] != "0" else kind if int(l[3]) > 0 else "0"
        log("      backup has no light types: keeping the controller's own")
    backup(c, b["bank"], list(now.values()))
    res = write_bank(c, b["bank"], lines, f"restore {fn}")
    check = "not checked (dry run)"
    if not DRY:
        time.sleep(0.5)
        after = read_bank(c["ip"], b["bank"])
        check = "confirmed" if all(a[i] == w[i] for a, w in zip(after, lines) for i in CHECKED) else "MISMATCH - check the controller"
        log(f"      read back: {check}")
    return {"ok": check != "MISMATCH - check the controller", "restart": True, "msg": f"Restored {fn}: {res}, {check}"}


def do_reset(c, wait=75):
    """Restart the controller (same command as its own Reset) and wait until it answers again."""
    ip = c["ip"]
    if show_playing(ip):
        raise ValueError("show data is arriving, so the controller was not restarted. Stop the player first.")
    log(f"RESET {c['name']} ({ip}) ROW 1111")
    if DRY:
        return {"ok": True, "msg": "Dry run: logged, the controller was not restarted"}
    for key in [k for k in TIMERS if k[0] == ip]:       # a restart ends any test
        TIMERS.pop(key).cancel()
        ACTIVE.pop(key, None)
    t0 = time.time()
    try:
        http_get(ip, "/GetInfo.cgi", 1111, timeout=4)
    except Exception:
        pass                                            # it may restart before answering
    time.sleep(5)
    while time.time() - t0 < wait:
        try:
            if "," in http_get(ip, "/GetInfo.cgi", 1100, timeout=3)[1]:
                log(f"      {c['name']} is back after {time.time() - t0:.0f} s")
                return {"ok": True, "msg": f"{c['name']} restarted and is answering again. Saved port changes are now active."}
        except Exception:
            pass
        time.sleep(2)
    log(f"      {c['name']} NOT back after {wait} s")
    return {"ok": False, "msg": f"{c['name']} has not answered for {wait} seconds. Turn its power off, wait 30 seconds, and turn it back on."}


def list_backups(c):
    if not os.path.isdir(BACKUPS):
        return []
    out = []
    for fn in sorted(os.listdir(BACKUPS), reverse=True):
        if fn.endswith(".json"):
            try:
                b = json.load(open(os.path.join(BACKUPS, fn)))
                if b.get("ip") == c["ip"]:
                    out.append({"file": fn, "bank": b["bank"], "saved": b["saved"]})
            except Exception:
                pass
    return out[:40]


def refresh():
    hm.CONNS.clear()
    DATA["data"] = hm.build()


# ------------------------------------------------------------------ web server
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/index.html"):
            if f"t={TOKEN}" not in self.path:
                return self.send(403, "Open the link printed in the helper window.", "text/plain")
            with LOCK:
                page = hm.render(DATA["data"], {"token": TOKEN, "dry": DRY, "canGoLive": DRY and PRACTICE, "colours": COLOURS})
            return self.send(200, page, "text/html")
        return self.send(404, '{"error":"not found"}')

    def do_POST(self):
        if self.headers.get("X-Token") != TOKEN or self.headers.get("Origin") not in (ORIGIN, f"http://localhost:{PORT}"):
            return self.send(403, json.dumps({"ok": False, "msg": "refused: not from this map page"}))
        try:
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n) or b"{}")
            with LOCK:
                path = self.path
                if path == "/api/refresh":
                    refresh()
                    return self.send(200, json.dumps({"ok": True, "data": DATA["data"]}))
                if path == "/api/live":
                    global DRY
                    if not PRACTICE:
                        raise ValueError("this helper was started in dry-run mode; restart it without --dry-run")
                    DRY = False
                    log("LIVE controls turned on from the page")
                    return self.send(200, json.dumps({"ok": True}))
                c = ctrl(req.get("controller", ""))
                if not c.get("hinks") or not c.get("online"):
                    raise ValueError(f"{c['name']} is not an online HinksPix controller")
                if path == "/api/playing":
                    return self.send(200, json.dumps({"ok": True, "playing": show_playing(c["ip"]),
                                                      "active": [dict(v, bank=k[1]) for k, v in ACTIVE.items() if k[0] == c["ip"]]}))
                if path == "/api/backups":
                    return self.send(200, json.dumps({"ok": True, "backups": list_backups(c)}))
                if path == "/api/test":
                    res = do_test(c, [int(p) for p in req.get("ports", [])], int(req.get("colour", 0)),
                                  max(10, min(900, int(req.get("seconds", 120)))))
                elif path == "/api/port":
                    res = do_port(c, [int(p) for p in req["ports"]], req["changes"])
                elif path == "/api/move":
                    res = do_move(c, int(req["from"]), int(req["to"]), bool(req.get("swap")))
                elif path == "/api/restore":
                    res = do_restore(c, req["file"])
                elif path == "/api/reset":
                    res = do_reset(c)
                else:
                    return self.send(404, '{"ok":false,"msg":"unknown action"}')
                return self.send(200, json.dumps(res))
        except Exception as e:
            log(f"ERROR {self.path}: {e}")
            return self.send(200, json.dumps({"ok": False, "msg": str(e)}))


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def main():
    refresh()
    srv = Server(("127.0.0.1", PORT), H)
    url = f"{ORIGIN}/?t={TOKEN}"
    log(f"control helper started for {SHOW} on {ORIGIN}{' (practice mode)' if PRACTICE else ' (dry run)' if DRY else ''}")
    print(f"\nOpen: {url}\nKeep this window open while you use the controls. Close it to stop.\n", flush=True)
    if "--no-browser" not in ARGS:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for (ip, bank), v in list(ACTIVE.items()):     # never leave a test running
            auto_stop(v["controller"], bank, v["ports"])
        log("control helper stopped")


if __name__ == "__main__":
    main()
