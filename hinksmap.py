"""HinksPix wiring map: reads every controller in an xLights show folder, asks each HinksPix
controller's web page for its port + smart receiver setup (read-only), matches the xLights
props to ports / receivers / outputs, and writes one self-contained HTML page.

usage: python -I hinksmap.py "<show folder>" "<output.html>" [--offline]
"""
import json, sys, re, os, time, datetime, http.client, urllib.request, xml.etree.ElementTree as ET

SHOW = ""          # set by main() or by hinkscontrol.py
OFFLINE = "--offline" in sys.argv
HERE = os.path.dirname(os.path.abspath(__file__))

RX_TYPES = ["Smart 4 Port", "Smart 16 Port LR", "Smart 16 AC", "Smart 64x64 Matrix", "Smart 128x128 Matrix"]


# ---------------------------------------------------------------- controller web page (read only)


def get(ip, row, timeout=6):
    """Read-only: the controller's own web page asks GetInfo.cgi for rows < 2000 the same way."""
    if OFFLINE:
        return None
    # One kept-alive connection per controller, one request at a time: the embedded server
    # takes ~1 s to accept a new connection and cannot handle parallel requests.
    for attempt in (1, 2):
        conn = CONNS.get(ip)
        try:
            if conn is None:
                conn = CONNS[ip] = http.client.HTTPConnection(ip, timeout=timeout)
            conn.request("GET", "/GetInfo.cgi", headers={"ROW": str(row), "Connection": "keep-alive"})
            r = conn.getresponse()
            body = r.read().decode("utf-8", "replace").strip()
            return body if r.status == 200 else None
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            CONNS.pop(ip, None)
            if attempt == 2 or row == 1100:
                return None
    return None


CONNS = {}


def parse_status(s):
    out = {}
    if not s:
        return out
    f = s.split(",")
    for i in range(0, len(f) - 1, 2):
        out[f[i]] = f[i + 1].strip()
    return out


def parse_univ(s):
    u = {}
    if s:
        f = [x for x in s.split(",") if x.strip() != ""]
        for i in range(0, len(f) - 2, 3):
            try:
                u[int(f[i])] = [int(f[i + 1]), int(f[i + 2])]
            except ValueError:
                pass
    return u


def read_controller(ip):
    info = {"online": False, "ports": {}, "smart": {}, "status": {}, "univ": {}, "univ2": {}}
    common = get(ip, 1100, timeout=4)
    if common is None:
        return info
    info["online"] = True
    info["common"] = parse_status(common)
    info["brightOpts"] = [x for x in (get(ip, 1002) or "").split(",") if x.strip()]
    info["gammaOpts"] = [x for x in (get(ip, 1003) or "").split(",") if x.strip()]
    info["rgbOpts"] = (get(ip, 1001) or "").split(",")[0::2]
    info["status"] = parse_status(get(ip, 906))
    info["univ"] = parse_univ(get(ip, 907))
    first_look = time.time()
    for row in (1041, 1042, 1043, 1044, 1045):
        d = get(ip, row)
        if not d or "," not in d:
            continue
        for line in d.split("|"):
            f = line.split(",")
            if len(f) >= 10 and f[0].isdigit():
                info["ports"][int(f[0])] = {"start": int(f[2]), "pixels": int(f[3]), "end": int(f[4]),
                                            "dir": f[5], "rgb": f[6], "null": f[7],
                                            "bright": f[8], "gamma": f[9]}
    for bank, base in enumerate((1050, 1060, 1070, 1080, 1090)):
        for k in range(4):
            d = get(ip, base + k)
            if not d or "," not in d:
                continue
            rows = []
            for line in d.split("|"):
                f = line.split(",")
                if len(f) >= 6 and f[0].isdigit():
                    rows.append({"bid": int(f[0]), "type": int(f[1]), "sp": [int(x) for x in f[2:6]]})
            if rows:
                info["smart"][bank * 16 + k * 4 + 1] = rows
    if info["univ"]:       # second look: are packet counts going up? Too soon after the first = false alarms
        time.sleep(max(0, 1.5 - (time.time() - first_look)))
        info["univ2"] = parse_univ(get(ip, 907))
    return info


# ---------------------------------------------------------------- xLights layout
def ival(m, *keys):
    for k in keys:
        v = m.get(k)
        if v not in (None, ""):
            try:
                return int(float(v))
            except ValueError:
                pass
    return 0


def node_count(m):
    da = m.get("DisplayAs", "")
    if da == "Custom":
        pc = ival(m, "PixelCount")
        if pc:
            return pc
        s = set()
        comp = m.get("CustomModelCompressed")
        if comp:
            for part in comp.split(";"):
                if part.strip():
                    s.add(part.split(",")[0])
        else:
            data = m.get("CustomModel") or ""
            cm = m.find("CustomModelData")
            if not data and cm is not None:
                data = cm.text or ""
            for v in re.split(r"[,;|]", data):
                if v.strip().isdigit():
                    s.add(v.strip())
        return len(s)
    if da == "Window Frame":
        return ival(m, "TopNodes", "parm1") + ival(m, "BottomNodes", "parm3") + 2 * ival(m, "SideNodes", "parm2")
    strings = ival(m, "NumStrings", "parm1") or 1
    per = ival(m, "NodesPerString", "parm2")
    if da == "Poly Line":
        strings = ival(m, "PolyStrings") or 1
    return strings * per


def chans_per_node(m):
    st = m.get("StringType", "RGB Nodes")
    if st.startswith("Single Color") or "Strobe" in st or st.startswith("Node Single"):
        return 1
    if "4 Channel" in st or "RGBW" in st or "WRGB" in st:
        return 4
    return 3


def read_show():
    nets = ET.parse(os.path.join(SHOW, "xlights_networks.xml")).getroot()
    lay = ET.parse(os.path.join(SHOW, "xlights_rgbeffects.xml")).getroot()
    ctrls = []
    for c in nets.findall("Controller"):
        ctrls.append({"name": c.get("Name"), "ip": c.get("IP") or "", "vendor": c.get("Vendor") or "",
                      "model": c.get("Model") or "", "protocol": c.get("Protocol") or "",
                      "active": c.get("ActiveState", "Active"),
                      "fullControl": c.get("FullxLightsControl", "") .upper() == "TRUE",
                      "universes": [int(n.get("BaudRate")) for n in c.findall("network")
                                    if (n.get("BaudRate") or "").isdigit()],
                      "univSize": max([int(n.get("MaxChannels") or 0) for n in c.findall("network")] + [0])})
    props = []
    for m in lay.find("models").findall("model"):
        cc = m.find("ControllerConnection")
        sc = m.get("StartChannel", "")
        mm = re.match(r"!(.+):(\d+)$", sc)
        g = (lambda k: cc.get(k) if cc is not None else None)
        n = node_count(m)
        props.append({
            "name": m.get("name"), "type": m.get("DisplayAs"),
            "controller": m.get("Controller") or (mm.group(1) if mm else ""),
            "port": int(g("Port")) if g("Port") and g("Port").isdigit() else None,
            "protocol": g("Protocol") or "",
            "sr": int(g("SmartRemote")) if g("SmartRemote") and g("SmartRemote").isdigit() else 0,
            "cascade": int(g("SRMaxCascade")) if g("SRMaxCascade") and g("SRMaxCascade").isdigit() else 1,
            "srtype": g("SmartRemoteType") or "",
            "start": int(mm.group(2)) if mm else None, "startRaw": sc,
            "pixels": n, "chans": n * chans_per_node(m),
            "brightness": g("Brightness") or "",
            "strings": string_sizes(m, n), "cpn": chans_per_node(m),
        })
    return ctrls, props


def string_sizes(m, total):
    """Pixels on each physical string of a prop (xLights sends string 1 to its port, string 2 to the next...)."""
    da = m.get("DisplayAs", "")
    if da == "Custom":
        k = ival(m, "CustomStrings")
        if k > 1:
            st = [ival(m, f"NodeStart{i}") or 0 for i in range(1, k + 1)]
            if all(st):
                return [(st[i + 1] if i + 1 < k else total + 1) - st[i] for i in range(k)]
            return [total // k] * k
        return [total]
    if da in ("Window Frame",):
        return [total]
    k = ival(m, "PolyStrings") if da == "Poly Line" else ival(m, "NumStrings", "parm1")
    if k > 1 and total:
        return [total // k] * k
    return [total]


def pieces_of(props):
    """Split every prop into one piece per string, each on its own port / smart-remote slot."""
    out = []
    for p in props:
        sizes = p["strings"] or [p["pixels"]]
        ch = p["start"]
        n = len(sizes)
        for i, px in enumerate(sizes):
            q = dict(p)
            q["pixels"], q["chans"], q["part"], q["of"] = px, px * p["cpn"], i + 1, n
            q["start"] = ch
            if p["port"]:
                if p["sr"]:
                    cas = max(1, p["cascade"])
                    q["port"], q["sr"] = p["port"] + i // cas, p["sr"] + i % cas
                else:
                    q["port"] = p["port"] + i
            q["cascade"] = 1
            if ch:
                ch += px * p["cpn"]
            out.append(q)
    return out


# ---------------------------------------------------------------- build the map
def split_stream(rows, port_pixels):
    """For one LR stream: list of receivers, each with outputs {num, port, startPixel, pixels}."""
    receivers = []
    i = 0
    while i < len(rows):
        r = rows[i]
        if r["type"] in (1, 2):           # 16 output receiver uses 4 board-id rows
            group = rows[i:i + 4]
            receivers.append({"bid": r["bid"], "type": r["type"], "rows": group, "kind": 16})
            i += 4
        else:
            receivers.append({"bid": r["bid"], "type": r["type"], "rows": [r], "kind": 4})
            i += 1
    # pixel counts: on each of the 4 stream ports the outputs are chained in start-pixel order
    entries = {}  # (row index, k) -> count
    for k in range(4):
        used = sorted([(r["sp"][k], ri) for ri, r in enumerate(rows) if r["sp"][k] > 0])
        tot = port_pixels[k]
        for j, (sp, ri) in enumerate(used):
            nxt = used[j + 1][0] if j + 1 < len(used) else tot + 1
            entries[(ri, k)] = max(0, nxt - sp)
    ri = 0
    for rx in receivers:
        outs = []
        for gi, r in enumerate(rx["rows"]):
            for k in range(4):
                num = (gi + 1 + 4 * k) if rx["kind"] == 16 else (k + 1)
                outs.append({"out": num, "k": k, "row": ri + gi, "startPixel": r["sp"][k],
                             "pixels": entries.get((ri + gi, k), 0)})
        ri += len(rx["rows"])
        outs.sort(key=lambda o: o["out"])
        rx["outputs"] = outs
        del rx["rows"]
    return receivers


def checks(c, web, mine, ctrls):
    """Return issues: level = error (real fault), warning (likely problem), check (may be on purpose)."""
    out = []
    def add(level, where, text, fix="", action=None):
        """action = a change the control helper can make on the controller to fix it:
        {"label", "ports": [..], "changes": {field: value}, "risk": optional warning}"""
        out.append({"level": level, "where": where, "text": text, "fix": fix, "action": action})
    ip = c["ip"]
    if c["active"] != "Active":
        add("check", "Controller", f"Set to '{c['active']}' in xLights, so xLights sends it no data.",
            "xLights > Controllers tab > select it > set Active.")
    dup = [o["name"] for o in ctrls if o is not c and o["ip"] and o["ip"] == ip]
    if dup:
        add("error", "Controller", f"Same IP address {ip} as {', '.join(dup)}.", "Give each controller its own IP.")
    if c["hinks"] and not web["online"]:
        add("error", "Connection", f"No answer from {ip}. Controller off, unplugged, wrong IP, or this PC is on another network.",
            f"Check power and the network cable, then open http://{ip} in a browser.")
    if not c["hinks"]:
        add("check", "Controller", "Not a HinksPix: shown from the xLights layout only (no live check).")
    if not web["online"]:
        return out
    st = web["status"]
    # universes
    have = web["univ"]
    for u in c["universes"]:
        if u not in have:
            add("error", f"Universe {u}", "xLights sends this universe but the controller is not set up for it.",
                "Upload the config from xLights (Controllers tab > Upload Output), or add the universe on the controller's E131 page.")
    for u, (cnt, err) in have.items():
        if err:
            add("warning", f"Universe {u}", f"{err} errors received (bad or out-of-order packets).",
                "Often Wi-Fi, a bad cable/switch, or two senders at once. Counters can be reset on the controller's Status page.")
        if u not in c["universes"]:
            add("check", f"Universe {u}", "Controller listens for it but xLights does not send it.")
    moving = [u for u, v in have.items() if web["univ2"].get(u, v)[0] > v[0]]
    if have and not moving:
        add("check", "Connection", "No E1.31 data arriving right now (packet counts are not going up). Normal when no show or test is playing.")
    elif have and len(moving) < len([u for u in have if u in c["universes"]]):
        idle = [u for u in have if u in c["universes"] and u not in moving]
        add("warning", "Connection", f"Data arriving on some universes but not on {fmt_range(idle)}.",
            "Check that the player sends every universe, and that nothing else is sending to this controller.")
    eth = st.get("J", "")
    m = re.search(r"No Buffer Avail <(\d+)>", eth)
    if m and int(m.group(1)) > 0:
        add("warning", "Network", f"Controller ran out of network buffers {m.group(1)} times (too much data at once).",
            "Use unicast instead of multicast, lower the frame rate, or keep other traffic off the show network.")
    for t, v in re.findall(r"(\w+) (\d+)F", st.get("G", "")):
        if int(v) >= 150:
            add("error" if int(v) >= 170 else "warning", "Temperature", f"{t} is {v}°F.", "Give the box shade and air flow; check the fan.")
    for t, v in re.findall(r"(\w+) ([\d.]+)v", st.get("H", "")):
        v = float(v)
        nominal = 5 if v < 7 else 12 if v < 18 else 24
        if v < nominal * 0.92:
            add("warning", "Power", f"{t} is {v} V (low for a {nominal} V supply).", "Check the supply, its wiring and the fuses.")
    # boards: is there hardware behind the ports xLights uses?
    BOARD = {0: "no board", 1: "local ports", 2: "long-range (smart receiver) ports", 3: "AC ports", 4: "AC ports"}
    boards = c.get("boards") or {}
    for b, kind in sorted(boards.items()):
        lo, hi = (b - 1) * 16 + 1, b * 16
        here = [p for p in mine if p["port"] and lo <= p["port"] <= hi]
        direct = sorted({p["name"] for p in here if not p["sr"]})
        smart = sorted({p["name"] for p in here if p["sr"]})
        if kind == 0 and here:
            add("error", f"Ports {lo}-{hi}", f"No board is fitted for ports {lo}-{hi}, but xLights puts {', '.join(sorted({p['name'] for p in here}))} there. They can't light.",
                "Move these props to ports that have a board (in xLights), or fit the board.")
        elif kind == 0 and any((web["ports"].get(n) or {}).get("pixels") for n in range(lo, hi + 1)):
            add("check", f"Ports {lo}-{hi}", f"No board is fitted for ports {lo}-{hi}, but the controller still has pixels set on some of them (they go nowhere).")
        elif kind == 2 and direct:
            add("check", f"Ports {lo}-{hi}", f"These are {BOARD[2]}, but xLights has {', '.join(direct)} on a port with no Smart Remote set.",
                "If it hangs on a smart receiver, set its Smart Remote in xLights so the right receiver output is used, then Upload Output.")
        elif kind == 1 and smart:
            add("warning", f"Ports {lo}-{hi}", f"These are {BOARD[1]}, but xLights puts {', '.join(smart)} on a smart receiver there.",
                "In xLights clear the Smart Remote for these props, or move them to long-range ports.")
    # ports
    ports = web["ports"]
    for s in c["streams"]:
        for pt in s["ports"]:
            w, pn = pt["web"], pt["port"]
            pp = sorted([p for p in mine if p["port"] == pn], key=lambda p: p["start"] or 0)
            if s["smart"]:
                continue
            if w is None:
                if pp:
                    add("error", f"Port {pn}", "xLights uses this port but the controller has no such port.")
                continue
            fits = pt["xl"] <= c.get("maxPix", 680)
            xs = pp[0]["start"] if pp else None
            if pp and not w["pixels"]:
                add("error", f"Port {pn}", f"xLights has {', '.join(p['name'] for p in pp)} here but the controller port is set to 0 pixels: these props will not light.",
                    "Upload Output from xLights, or use the Fix button to set the port to xLights' values.",
                    {"label": f"Set port {pn} to start channel {xs}, {pt['xl']} pixels (as xLights)", "ports": [pn],
                     "changes": {"start": xs, "pixels": pt["xl"]}} if fits and xs else None)
            elif w["pixels"] and not pp:
                add("check", f"Port {pn}", f"Controller sends {w['pixels']} pixels but no xLights prop is on this port.",
                    "Fine if something is plugged in that xLights doesn't know about; otherwise set it to 0.",
                    {"label": f"Turn port {pn} off (0 pixels)", "ports": [pn], "changes": {"pixels": 0},
                     "risk": "If lights are plugged into this port that xLights doesn't know about, they will go dark."})
            elif pp and w["pixels"] != pt["xl"]:
                add("warning", f"Port {pn}", f"Pixel count differs: controller {w['pixels']}, xLights props add up to {pt['xl']}.",
                    "The controller config is out of date. Upload Output from xLights, or use the Fix button.",
                    {"label": f"Set port {pn} to {pt['xl']} pixels (as xLights)", "ports": [pn],
                     "changes": {"pixels": pt["xl"]}} if fits else None)
            if pp and w["pixels"] and xs and xs != w["start"]:
                add("error", f"Port {pn}", f"Start channel differs: controller {w['start']}, xLights {xs} ({pp[0]['name']}). Props will show the wrong lights.",
                    "Upload Output from xLights, or use the Fix button.",
                    {"label": f"Set port {pn} start channel to {xs} (as xLights)", "ports": [pn], "changes": {"start": xs}})
            for p in pp:
                if p["brightness"] and w["pixels"] and p["brightness"] != w["bright"]:
                    opts = c.get("brightOpts") or []
                    act, note = None, ""
                    if p["brightness"] in opts:
                        act = {"label": f"Set port {pn} brightness to {p['brightness']}% (as xLights)", "ports": [pn], "changes": {"bright": p["brightness"]}}
                    elif opts:
                        near = sorted(opts, key=lambda o: abs(int(o) - int(p["brightness"])))
                        if abs(int(near[0]) - int(p["brightness"])) != abs(int(near[1]) - int(p["brightness"])):
                            act = {"label": f"Set port {pn} brightness to {near[0]}% (nearest to xLights' {p['brightness']}%)", "ports": [pn], "changes": {"bright": near[0]}}
                        note = f" The controller only offers {', '.join(opts)}%, so {p['brightness']}% can't match exactly."
                    add("check", f"Port {pn}", f"{p['name']} brightness is {p['brightness']}% in xLights, the port is {w['bright']}% on the controller.{note}",
                        "Upload Output from xLights to make them match, or use the Fix button.", act)
                    break
        if s["smart"]:
            for rx in s["smart"]:
                for o in rx["outputs"]:
                    pn = s["first"] + o["k"]
                    spans = False   # props are already split per string
                    if rx.get("fromXL"):
                        continue
                    if o.get("props") and not o["pixels"] and not spans:
                        add("error", f"Port {pn} → receiver ID {rx['bid']} output {o['out']}",
                            f"xLights has {', '.join(x['name'] for x in o['props'])} here but the controller sends 0 pixels to this output.",
                            "Upload Output from xLights.")
                    elif o["pixels"] and not o.get("props"):
                        add("check", f"Port {pn} → receiver ID {rx['bid']} output {o['out']}",
                            f"Controller sends {o['pixels']} pixels but no xLights prop is on this output.")
                    elif o.get("props") and not spans and o["pixels"] != o.get("xl", 0):
                        add("warning", f"Port {pn} → receiver ID {rx['bid']} output {o['out']}",
                            f"Pixel count differs: controller {o['pixels']}, xLights {o.get('xl', 0)}.", "Upload Output from xLights.")
    # xLights side
    for p in mine:
        if p["port"] and not p["pixels"]:
            add("check", p["name"], "Prop has 0 pixels in xLights.")
    spans = sorted([(p["start"], p["start"] + p["chans"] - 1, p["name"]) for p in mine if p["start"] and p["chans"]])
    for a, b in zip(spans, spans[1:]):
        if b[0] <= a[1]:
            add("warning", "Channels", f"{a[2]} and {b[2]} share channels {b[0]}-{min(a[1], b[1])}: both light from the same data.",
                "Fine for copies on purpose; otherwise move one so they don't overlap.")
    total = c["univSize"] * len(c["universes"])
    used = max([e for _, e, _ in spans] + [0])
    if total and used > total:
        add("error", "Channels", f"Props use channels up to {used} but xLights only sends {total} ({len(c['universes'])} universes).",
            "Add universes for this controller in xLights.")
    return out


def fmt_range(nums):
    nums = sorted(nums)
    parts, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        parts.append(str(nums[i]) if i == j else f"{nums[i]}-{nums[j]}")
        i = j + 1
    return ", ".join(parts)


def build():
    ctrls, props = read_show()
    for c in ctrls:
        whole = [p for p in props if p["controller"] == c["name"]]
        mine = pieces_of(whole)          # one entry per string, on its own port / slot
        ref = lambda p: {"name": p["name"], "part": p["part"], "of": p["of"], "px": p["pixels"]}
        is_hinks = "hinks" in c["vendor"].lower()
        web = read_controller(c["ip"]) if (is_hinks and c["ip"]) else {"online": False, "ports": {}, "smart": {}, "status": {}, "univ": {}, "univ2": {}}
        c["hinks"] = is_hinks
        c["online"] = web["online"]
        c["propCount"] = len(whole)
        c["pixelTotal"] = sum(p["pixels"] for p in whole)
        nports = max([0] + list(web["ports"].keys()) + [p["port"] or 0 for p in mine])
        nports = ((nports + 15) // 16) * 16 if nports else 0
        streams = []
        port = 1
        while port <= nports:
            ports = []
            for k in range(4):
                pn = port + k
                wp = web["ports"].get(pn)
                pp = sorted([p for p in mine if p["port"] == pn], key=lambda p: (p["start"] or 0))
                ports.append({"port": pn, "web": wp, "props": [ref(p) for p in pp if not p["sr"]],
                              "xl": sum(p["pixels"] for p in pp)})
            s = {"first": port, "ports": ports, "smart": None}
            rows = web["smart"].get(port)
            sr_props = [p for p in mine if p["port"] and port <= p["port"] < port + 4 and p["sr"]]
            if rows:
                s["smart"] = split_stream(rows, [(pt["web"] or {}).get("pixels", 0) for pt in ports])
            elif sr_props:   # xLights says receivers, controller did not answer: build from xLights
                kind16 = any("16" in p["srtype"] for p in sr_props)
                n = max(p["sr"] for p in sr_props)
                if kind16:
                    s["smart"] = [{"bid": b * 4, "type": 1, "kind": 16, "fromXL": True, "outputs": [
                        {"out": gi + 1 + 4 * k, "k": k, "row": b * 4 + gi, "startPixel": 0, "pixels": 0}
                        for gi in range(4) for k in range(4)]} for b in range((n + 3) // 4)]
                else:
                    s["smart"] = [{"bid": b, "type": 0, "kind": 4, "fromXL": True, "outputs": [
                        {"out": k + 1, "k": k, "row": b, "startPixel": 0, "pixels": 0} for k in range(4)]}
                        for b in range(n)]
            if s["smart"]:
                for rx in s["smart"]:
                    for o in rx["outputs"]:
                        pn = port + o["k"]
                        row = o["row"]
                        hits = [ref(p) for p in sorted(sr_props, key=lambda p: (p["start"] or 0))
                                if p["port"] == pn and p["sr"] - 1 == row]
                        o["props"] = hits
                        o["xl"] = sum(h["px"] for h in hits)
            if any(pt["web"] and pt["web"]["pixels"] for pt in ports) or any(pt["xl"] for pt in ports) or s["smart"]:
                streams.append(s)
            port += 4
        c["streams"] = streams
        c["unassigned"] = [p["name"] for p in whole if not p["port"]]
        c["status"] = web["status"]
        c["maxPix"] = 1024 if web.get("common", {}).get("P") == "1" else 680   # same limit as the controller page
        # board in each group of 16 (controller page: A=1-16, B=17-32, C=33-48, X=49-64, Y=65-80;
        # 0 none, 1 local SPI ports, 2 long-range (smart receivers), 3 AC 16, 4 AC 24)
        cm = web.get("common", {})
        c["boards"] = {b: int(cm[k]) for b, k in ((1, "A"), (2, "B"), (3, "C"), (4, "X"), (5, "Y"))
                       if (cm.get(k) or "").isdigit()}
        for k in ("brightOpts", "gammaOpts", "rgbOpts"):
            c[k] = web.get(k, [])
        c["univ"] = {u: v + [web["univ2"].get(u, v)[0] - v[0]] for u, v in web["univ"].items()}
        c["issues"] = checks(c, web, mine, ctrls)
    noctrl = [p["name"] for p in props if not p["controller"] or p["controller"] not in {c["name"] for c in ctrls}]
    pinfo = {p["name"]: {k: p[k] for k in ("type", "pixels", "start", "chans", "port", "sr", "cascade", "srtype")} for p in props}
    return {"show": SHOW, "made": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "controllers": ctrls, "props": pinfo, "noController": noctrl}


def render(data, control=None):
    tpl = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    return (tpl.replace("/*__DATA__*/null", json.dumps(data))
               .replace("/*__CONTROL__*/null", json.dumps(control)))


SETTINGS = os.path.join(HERE, "settings.json")


def is_show(d):
    return bool(d) and os.path.isfile(os.path.join(d, "xlights_networks.xml"))


def xlights_last_dir():
    """The show folder xLights opened last (Windows registry / Mac+Linux config file), or ""."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Xlights") as k:
            return winreg.QueryValueEx(k, "LastDir")[0]
    except Exception:
        pass
    for f in ("~/Library/Preferences/xLights Preferences", "~/.xLights"):
        try:
            for line in open(os.path.expanduser(f), encoding="utf-8", errors="ignore"):
                if line.startswith("LastDir="):
                    return line.split("=", 1)[1].strip()
        except OSError:
            pass
    return ""


def find_show(arg=None, ask_again=False):
    """Show folder: the one given, else the one remembered in settings.json, else ask (suggesting xLights' last one)."""
    if arg and not arg.startswith("--"):
        if not is_show(arg):
            sys.exit(f"'{arg}' is not an xLights show folder (no xlights_networks.xml in it).")
        return arg
    try:
        saved = json.load(open(SETTINGS)).get("show", "")
    except Exception:
        saved = ""
    if is_show(saved) and not ask_again:
        return saved
    guess = saved if is_show(saved) else xlights_last_dir()
    print("Which xLights show folder? (the one with xlights_networks.xml in it)", flush=True)
    picked = ""
    try:
        import tkinter, tkinter.filedialog
        root = tkinter.Tk(); root.withdraw(); root.attributes("-topmost", True)
        picked = tkinter.filedialog.askdirectory(title="Pick your xLights show folder", initialdir=guess or os.path.expanduser("~"))
        root.destroy()
    except Exception:
        picked = input(f"Show folder [{guess}]: ").strip().strip('"') or guess
    picked = os.path.normpath(picked) if picked else ""
    if not is_show(picked):
        sys.exit(f"'{picked or 'nothing'}' is not an xLights show folder (no xlights_networks.xml in it). Run again and pick the show folder.")
    json.dump({"show": picked}, open(SETTINGS, "w"), indent=1)
    print("Show folder:", picked, "(remembered; run with --change-folder to pick another)", flush=True)
    return picked


def main():
    global SHOW
    args = [a for a in sys.argv[1:]]
    pos = [a for a in args if not a.startswith("--")]
    SHOW = find_show(pos[0] if pos else None, "--change-folder" in args)
    out = pos[1] if len(pos) > 1 else os.path.join(HERE, "HinksPix wiring map.html")
    data = build()
    open(out, "w", encoding="utf-8").write(render(data))
    print("wrote", out)
    for c in data["controllers"]:
        print(f'  {c["name"]} {c["ip"]} online={c["online"]} props={c["propCount"]} streams={len(c["streams"])}')


if __name__ == "__main__":
    main()
