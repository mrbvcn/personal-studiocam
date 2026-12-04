"""Segnapunti + regia: il server tiene lo stato (WebSocket) e inoltra il video del telefono a Twitch/YouTube/Facebook con ffmpeg."""
import asyncio, datetime, io, ipaddress, json, math, os, shutil, socket, ssl, sys, time, webbrowser
from aiohttp import web, WSMsgType
import qrcode, qrcode.image.svg
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import overlay as OVL  # server/overlay.py: grafica del tabellino disegnata sul computer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB, DATA = os.path.join(ROOT, "web"), os.path.join(ROOT, "data")
SAVE, CFGF, WM, OVERLAY = (os.path.join(DATA, n) for n in ("state.json", "config.json", "watermark.bin", "overlay.png"))
PORT, SPORT = 8000, 8443  # http: tabellone e controller; https: studio (la camera del telefono lo richiede)
_tasks = set()
def spawn(coro):
    """Avvia un compito in background tenendone un riferimento: senza, Python può eliminarlo a metà (e chiudere le pipe di ffmpeg)."""
    t = asyncio.ensure_future(coro); _tasks.add(t); t.add_done_callback(_tasks.discard); return t

PRESETS = {"FIBA": (10, 5), "NBA": (12, 5)}  # minuti: quarto, overtime
BASES = {"twitch": "rtmp://live.twitch.tv/app/", "youtube": "rtmp://a.rtmp.youtube.com/live2/",
         "facebook": "rtmps://live-api-s.facebook.com:443/rtmp/"}  # se una piattaforma cambia indirizzo, modificalo qui
FFMPEG = shutil.which("ffmpeg")
OV = dict(bug=True, bugpos="tl", wm=dict(show=True, pos="br", size=9, opacity=80, text="", ver=0, mime=""))
now = lambda: int(time.time() * 1000)

def period_ms(s):
    q, o = PRESETS[s["preset"]]
    return (q if s["period"] < 4 else o) * 60000

def new_state(preset="FIBA"):
    s = dict(names=["HOME", "GUEST"], score=[0, 0], fouls=[0, 0], timeouts=[0, 0], poss=-1,
             period=0, preset=preset, running=False, remaining=0, started=0, buzz=0, overlay=json.loads(json.dumps(OV)))
    s["remaining"] = period_ms(s)
    return s

def load():
    try:
        with open(SAVE) as f:
            s = json.load(f)
        s["running"] = False
        o = {**OV, **s.get("overlay", {})}; o["wm"] = {**OV["wm"], **o.get("wm", {})}; s["overlay"] = o
        return s
    except Exception:
        return new_state()

def load_cfg():
    c = dict(dest={k: dict(on=False, key="") for k in (*BASES, "custom", "local")}, video=dict(h=720, kbps=3500))
    try:
        with open(CFGF) as f: j = json.load(f)
        for k, v in j.get("dest", {}).items():
            if k in c["dest"]: c["dest"][k].update(v)
        c["video"].update(j.get("video", {}))
    except Exception: pass
    return c

def save_cfg():
    os.makedirs(DATA, exist_ok=True)
    with open(CFGF, "w") as f: json.dump(CFG, f)
    os.chmod(CFGF, 0o600)  # contiene le chiavi di stream

S, CFG, clients, timer, INGESTS = load(), load_cfg(), {}, None, set()
ST, proc = dict(live=False, since=0, err="", bitrate="", speed="", prev_on=True), None
STOPPED = set()  # flussi chiusi di proposito: un errore di ffmpeg dopo l'arresto voluto non va segnalato
PROC_MODE, GOLIVE_UNTIL = "", 0.0  # tipo di flusso in corso ("live" o "preview") e attesa del passaggio in diretta

def left():
    return max(0, S["remaining"] - (now() - S["started"])) if S["running"] else S["remaining"]

def stop():
    global timer
    S["remaining"], S["running"] = left(), False
    if timer: timer.cancel(); timer = None

def start():
    global timer
    if S["running"] or S["remaining"] <= 0: return
    S["started"], S["running"] = now(), True
    timer = asyncio.get_running_loop().call_later(S["remaining"] / 1000, lambda: spawn(finish()))

async def finish():
    if S["running"] and left() <= 100:
        S["remaining"], S["running"] = 0, False
        S["buzz"] += 1  # il display suona quando questo contatore cresce: un solo allarme per scadenza
        await commit()

def prev_wanted():
    """Il telefono manda l'anteprima solo se serve: Regia aperta, anteprima attiva e non si è (o si sta per andare) in diretta."""
    return bool(ST["prev_on"] and not ST["live"] and time.time() > GOLIVE_UNTIL and any(r == "regia" for r in clients.values()))

async def push():
    """Invia lo stato a tutti. Regia e studio ricevono anche i dati della diretta (le chiavi non escono mai: solo gli ultimi 4 caratteri)."""
    base = dict(state=S, now=now(), controllers=sum(r == "control" for r in clients.values()))
    full = dict(base, studios=sum(r == "studio" for r in clients.values()), stream=dict(ST, ffmpeg=bool(FFMPEG), video=CFG["video"], prevwant=prev_wanted(),
                dest={k: dict(on=d["on"], hint=d.get("key", "")[-4:]) for k, d in CFG["dest"].items()}))
    a, b = json.dumps(base), json.dumps(full)
    for w, r in list(clients.items()):
        try: await w.send_str(b if r in ("regia", "studio") else a)
        except Exception: pass

async def commit():
    os.makedirs(DATA, exist_ok=True)
    with open(SAVE, "w") as f: json.dump(S, f)
    await push()

async def cmd(name):
    n = 0
    for w, r in list(clients.items()):
        if r == "studio":
            try: await w.send_str(json.dumps(dict(cmd=name))); n += 1
            except Exception: pass
    return n

def bump(arr, i, d, hi=99):
    arr[i] = min(hi, max(0, arr[i] + d))

async def handle(ev):
    global S
    t, i = ev.get("t"), ev.get("team")
    d = 1 if ev.get("d", 1) > 0 else -1
    if i not in (0, 1): i = None
    if t == "toggle": stop() if S["running"] else start()
    elif t == "score" and i is not None: bump(S["score"], i, d * min(3, max(1, int(ev.get("n", 1)))), 199)
    elif t == "foul" and i is not None: bump(S["fouls"], i, d)
    elif t == "timeout" and i is not None: S["timeouts"][i] = (S["timeouts"][i] + 1) % 6
    elif t == "poss": S["poss"] = 0 if S["poss"] != 0 else 1
    elif t == "period":
        p = min(12, max(0, S["period"] + d))
        if p != S["period"]:
            stop(); S["period"] = p; S["remaining"] = period_ms(S)
            if d > 0: S["fouls"] = [0, 0]  # nuovo periodo: falli di squadra azzerati
    elif t == "settime":
        stop(); m = min(99, max(0, int(ev["min"]))); sec = min(59, max(0, int(ev["sec"])))
        S["remaining"] = (m * 60 + sec) * 1000
    elif t == "names": S["names"] = [str(n).strip().upper()[:14] or dflt for n, dflt in zip(ev["names"], ("HOME", "GUEST"))]
    elif t == "preset" and ev.get("name") in PRESETS: stop(); S["preset"] = ev["name"]; S["remaining"] = period_ms(S)
    elif t == "resetclock": stop(); S["remaining"] = period_ms(S)
    elif t == "newgame": stop(); ov = S["overlay"]; S = new_state(S["preset"]); S["overlay"] = ov
    elif t == "ov":  # sovraimpressione: tabellino e watermark
        o, w = S["overlay"], ev.get("wm") or {}
        if "bug" in ev: o["bug"] = bool(ev["bug"])
        if ev.get("bugpos") in ("tl", "tc"): o["bugpos"] = ev["bugpos"]
        if "show" in w: o["wm"]["show"] = bool(w["show"])
        if w.get("pos") in ("tr", "br", "tl", "bl"): o["wm"]["pos"] = w["pos"]
        for k, lo, hi in (("size", 3, 30), ("opacity", 10, 100)):
            if k in w: o["wm"][k] = min(hi, max(lo, int(w[k])))
        if "text" in w: o["wm"]["text"] = str(w["text"])[:40]
    elif t == "wmclear": S["overlay"]["wm"].update(ver=0, mime="")
    elif t == "cfg":  # destinazioni e qualità
        for k, v in (ev.get("dest") or {}).items():
            if k not in CFG["dest"]: continue
            if "on" in v: CFG["dest"][k]["on"] = bool(v["on"])
            if isinstance(v.get("key"), str) and v["key"].strip(): CFG["dest"][k]["key"] = v["key"].strip()
        vd = ev.get("video") or {}
        if vd.get("h") in (480, 720, 1080): CFG["video"]["h"] = vd["h"]
        if "kbps" in vd: CFG["video"]["kbps"] = min(8000, max(500, int(vd["kbps"])))
        save_cfg()
    elif t == "prev": ST["prev_on"] = bool(ev.get("on"))
    elif t == "golive":
        global GOLIVE_UNTIL
        ST["err"] = ""
        if not FFMPEG: ST["err"] = "ffmpeg non trovato sul computer (installalo con: brew install ffmpeg)"
        elif not outputs(): ST["err"] = "Nessuna destinazione attiva: attiva e compila almeno una piattaforma nella Regia"
        elif not await cmd("start"): ST["err"] = "Nessun telefono collegato: apri la pagina Studio sul telefono"
        else: GOLIVE_UNTIL = time.time() + 12  # il telefono chiude l'anteprima e apre il flusso della diretta
        if ST["err"] == "": asyncio.get_running_loop().call_later(12.5, lambda: spawn(push()))  # se la diretta non parte, l'anteprima riprende
    elif t == "stopstream":
        GOLIVE_UNTIL = 0.0
        await cmd("stop")
        for iw in list(INGESTS): spawn(iw.close())  # non dipende dal telefono: il flusso viene chiuso dal server
        await stop_ffmpeg()
    elif t == "flip": await cmd("flip")  # la regia gira la camera del telefono
    await commit()

# ---------- diretta: il telefono manda video a /ingest, ffmpeg lo ricodifica e lo spedisce ----------
def outputs():
    out = []
    for k, d in CFG["dest"].items():
        if not d["on"]: continue
        if k == "local":
            os.makedirs(os.path.join(DATA, "rec"), exist_ok=True)
            out.append(("matroska", os.path.join(DATA, "rec", time.strftime("%Y%m%d-%H%M%S") + ".mkv")))
        elif d["key"]: out.append(("flv", d["key"] if k == "custom" else BASES[k] + d["key"]))
    return out

def fmt(ms):  # come Conn.fmt in conn.js: sotto il minuto secondi e decimi
    if ms < 60000:
        t = int(ms // 100); return f"{t // 10}.{t % 10}"
    sec = math.ceil(ms / 1000); return f"{sec // 60}:{sec % 60:02d}"

def out_size():
    h = CFG["video"]["h"]; return (h * 16 // 9) // 2 * 2, h

def write_overlay(snap, tstr, W, H):
    im = OVL.render(snap, tstr, W, H, WM)
    tmp = OVERLAY + ".tmp"
    im.save(tmp, "PNG", compress_level=1); os.replace(tmp, OVERLAY)  # scrittura atomica: ffmpeg non legge mai un file a metà

PVENC = ["-an", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-profile:v", "baseline",
         "-level", "3.1", "-b:v", "1200k", "-maxrate", "1200k", "-bufsize", "1200k", "-g", "30", "-keyint_min", "30", "-sc_threshold", "0"]
PVMUX = ["-f", "mp4", "-movflags", "+frag_keyframe+empty_moov+default_base_moof"]

def ffmpeg_cmd(outs, audio, pvfd, W, H, preview=False):
    """Il telefono manda solo la ripresa. Qui si ritaglia in 16:9, si sovrappone il PNG del tabellino (riletto ogni 0,1 s),
    si ricodifica una volta sola per tutte le destinazioni e si estrae un'anteprima MJPEG per la Regia."""
    b = CFG["video"]["kbps"]
    c = [FFMPEG, "-hide_banner", "-loglevel", "warning", "-nostats", "-progress", "pipe:1",
         "-fflags", "+genpts+discardcorrupt", "-probesize", "4M", "-analyzeduration", "3M", "-i", "pipe:0",
         "-f", "image2", "-loop", "1", "-framerate", "10", "-i", OVERLAY]
    if preview:  # solo anteprima (non in diretta): ritaglio, tabellino e un unico video leggero per la Regia
        fc = (f"[0:v:0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps=30[b];"
              f"[b][1:v]overlay=0:0:format=auto:shortest=1,format=yuv420p[pv]")
        return c + ["-filter_complex", fc, "-map", "[pv]"] + PVENC + PVMUX + [f"pipe:{pvfd}"]
    if not audio: c += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
    fc = (f"[0:v:0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps=30[b];"
          f"[b][1:v]overlay=0:0:format=auto:shortest=1,format=yuv420p,split=2[m][p];"
          f"[p]scale=640:360,setsar=1,format=yuv420p[pv]")
    c += ["-filter_complex", fc, "-map", "[m]", "-map", "0:a:0" if audio else "2:a",
          "-c:v", "libx264", "-preset", "veryfast", "-b:v", f"{b}k", "-maxrate", f"{b}k", "-bufsize", f"{2 * b}k",
          "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
          "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2", "-af", "aresample=async=1:first_pts=0"]
    if not audio: c += ["-shortest"]
    if len(outs) == 1: c += ["-f", outs[0][0], outs[0][1]]
    else: c += ["-f", "tee", "|".join(f"[f={f}:onfail=ignore]{u}" for f, u in outs)]  # una destinazione che cade non ferma le altre
    # anteprima per la Regia: video leggero e sempre uguale (640x360, 30 fps) qualunque sia la qualità della diretta
    return c + ["-map", "[pv]"] + PVENC + PVMUX + [f"pipe:{pvfd}"]

async def start_ffmpeg(audio=True, mode="live"):
    global proc, PROC_MODE
    if not FFMPEG: return "ffmpeg non trovato sul computer (installalo con: brew install ffmpeg)"
    if proc: return "Diretta già in corso"
    preview = mode == "preview"
    outs = [] if preview else outputs()
    if not preview and not outs: return "Nessuna destinazione attiva: attiva e compila almeno una piattaforma nella Regia"
    W, H = (640, 360) if preview else out_size()
    loop = asyncio.get_running_loop()
    try: await loop.run_in_executor(None, write_overlay, json.loads(json.dumps(S)), fmt(left()), W, H)
    except Exception as e: return f"Errore nel disegno del tabellino: {e}"
    r_fd, w_fd = os.pipe()
    proc = await asyncio.create_subprocess_exec(*ffmpeg_cmd(outs, audio, w_fd, W, H, preview), stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, pass_fds=(w_fd,))
    os.close(w_fd)
    PROC_MODE = mode
    ST.update(err="", bitrate="", speed="")
    if not preview: ST.update(live=True, since=now())
    spawn(watch(proc)); spawn(preview_reader(r_fd)); spawn(overlay_loop(proc, W, H))

async def overlay_loop(p, W, H):
    """Riscrive il PNG del tabellino solo quando cambia qualcosa (punti, falli, cronometro...)."""
    loop, last = asyncio.get_running_loop(), None
    while proc is p:
        t = fmt(left())
        sig = json.dumps([S["names"], S["score"], S["fouls"], S["timeouts"], S["poss"], S["period"], S["overlay"], t])
        if sig != last:
            last = sig
            try: await loop.run_in_executor(None, write_overlay, json.loads(json.dumps(S)), t, W, H)
            except Exception as e: ST["err"] = f"tabellino: {e}"
        await asyncio.sleep(.1)

PV = dict(init=None)  # intestazione dell'anteprima, da dare a chi apre la Regia a diretta già avviata

PVQ = {}  # una piccola coda per ogni Regia: se un browser è lento si scartano i frammenti vecchi, la diretta non rallenta mai

async def pv_sender(cw, q):
    try:
        while True:
            data = await q.get()
            if data is None: return
            await asyncio.wait_for(cw.send_bytes(data), 8)
    except Exception:
        try: await cw.close()  # un lettore bloccato viene scollegato (la pagina si riconnette da sola)
        except Exception: pass

def to_one(cw, data):
    q = PVQ.get(cw)
    if q is None: q = PVQ[cw] = asyncio.Queue(maxsize=8); spawn(pv_sender(cw, q))
    if q.full():
        try: q.get_nowait()
        except Exception: pass
    q.put_nowait(data)

async def to_regia(data):
    for cw, r in list(clients.items()):
        if r == "regia": to_one(cw, data)

async def preview_reader(fd):
    """Legge il video di anteprima (fMP4) da ffmpeg e lo gira alla Regia: 'I'+intestazione, poi 'F'+frammenti da ~1 s."""
    loop, rd = asyncio.get_running_loop(), asyncio.StreamReader()
    tr, _ = await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(rd), os.fdopen(fd, "rb", 0))
    buf, init, moof = b"", b"", None
    try:
        while True:
            d = await rd.read(65536)
            if not d: break
            buf += d
            while len(buf) >= 8:
                size, kind = int.from_bytes(buf[:4], "big"), buf[4:8]
                if size == 1 and len(buf) >= 16: size = int.from_bytes(buf[8:16], "big")
                if size < 8: buf = b""; break
                if len(buf) < size: break
                box, buf = buf[:size], buf[size:]
                if kind in (b"ftyp", b"moov"):
                    init += box
                    if kind == b"moov": PV["init"] = init; await to_regia(b"I" + init)
                elif kind == b"moof": moof = box
                elif kind == b"mdat" and moof is not None: await to_regia(b"F" + moof + box); moof = None
    finally: PV["init"] = None; tr.close()

async def watch(p):
    global proc
    async def out():
        async for line in p.stdout:
            k, _, v = line.decode(errors="ignore").strip().partition("=")
            if k == "bitrate": ST["bitrate"] = v
            elif k == "speed": ST["speed"] = v
            elif k == "progress": await push()
    async def err():
        async for line in p.stderr:
            if p in STOPPED: continue
            t = line.decode(errors="ignore").strip()
            low = t.lower()
            if any(k in low for k in ("error", "invalid", "failed", "cannot", "unable", "refused", "denied", "no such", "not found", "broken pipe", "timed out")) \
                    and not any(x in low for x in ("thread message queue", "deprecated pixel format", "discarding stream metadata", "last message repeated")):  # solo errori veri
                ST["err"] = t[-200:]  # ultimo messaggio di ffmpeg
    await asyncio.gather(out(), err()); await p.wait()
    if proc is p:
        proc = None; ST["live"] = False
        if p.returncode and p not in STOPPED: ST["err"] = ST["err"] or f"ffmpeg terminato con errore {p.returncode}"
    STOPPED.discard(p)
    await push()

async def stop_ffmpeg():
    p = proc
    if p and p.returncode is None:
        STOPPED.add(p); ST["live"] = False; await push()  # la Regia vede subito "Offline" mentre ffmpeg chiude i file
        try: p.stdin.close()  # chiusura pulita: il file .mkv resta valido
        except Exception: pass
        try: await asyncio.wait_for(p.wait(), 15 if PROC_MODE == "live" else 3)  # alla diretta si lascia il tempo di chiudere bene il file
        except asyncio.TimeoutError: p.kill()

async def ingest(request):
    w = web.WebSocketResponse(max_msg_size=32 * 1024 * 1024, heartbeat=15)
    await w.prepare(request)
    mode = "preview" if request.query.get("mode") == "preview" else "live"
    if mode == "preview" and ST["live"]:
        await w.send_json(dict(error="Diretta in corso")); await w.close(); return w
    if proc and mode == "live" and PROC_MODE == "preview": await stop_ffmpeg()  # la diretta ha la precedenza sull'anteprima
    for _ in range(160):  # aspetta che il flusso precedente finisca di chiudersi
        if not proc: break
        await asyncio.sleep(.1)
    err = await start_ffmpeg(request.query.get("audio", "1") != "0", mode)
    if err:
        ST["err"] = err; await w.send_json(dict(error=err)); await w.close(); await push(); return w
    p = proc
    INGESTS.add(w)
    await w.send_json(dict(ok=True)); await push()
    try:
        async for m in w:
            if m.type == WSMsgType.BINARY: p.stdin.write(m.data); await p.stdin.drain()
    except Exception: pass
    finally:
        INGESTS.discard(w)
        if proc is p: await stop_ffmpeg()  # solo il proprio flusso: un'anteprima che si chiude in ritardo non deve fermare la diretta
    return w

# ---------- rete, pagine, watermark ----------
async def ws(request):
    role = request.query.get("role", "display")
    w = web.WebSocketResponse(heartbeat=15)
    await w.prepare(request)
    clients[w] = role
    await commit()
    if role == "regia" and PV["init"]: to_one(w, b"I" + PV["init"])
    async for m in w:
        if m.type == WSMsgType.TEXT and role in ("control", "regia"):
            try: await handle(json.loads(m.data))
            except Exception as e: print("evento non valido:", e)
    clients.pop(w, None)
    q = PVQ.pop(w, None)
    if q:
        while not q.empty(): q.get_nowait()
        q.put_nowait(None)
    await commit()
    return w

def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]; s.close(); return ip
    except Exception:
        return "127.0.0.1"

IP = lan_ip()
URLS = dict(control=f"http://{IP}:{PORT}/control/", regia=f"http://{IP}:{PORT}/regia/",
            display=f"http://{IP}:{PORT}/display/", studio=f"https://{IP}:{SPORT}/studio/")

def ssl_ctx():
    """Certificato autofirmato per l'IP della rete (rigenerato se l'IP cambia). Il telefono mostrerà un avviso la prima volta."""
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    cf, kf, tf = (os.path.join(DATA, n) for n in ("cert.pem", "key.pem", "cert.ip"))
    try: ok = open(tf).read() == IP and os.path.exists(cf) and os.path.exists(kf)
    except OSError: ok = False
    if not ok:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "basket-regia")])
        san = x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1")), x509.IPAddress(ipaddress.ip_address(IP))])
        t = datetime.datetime.now(datetime.timezone.utc)
        crt = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(t - datetime.timedelta(days=1)).not_valid_after(t + datetime.timedelta(days=365)).add_extension(san, False).sign(key, hashes.SHA256()))
        with open(cf, "wb") as f: f.write(crt.public_bytes(serialization.Encoding.PEM))
        with open(kf, "wb") as f: f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
        with open(tf, "w") as f: f.write(IP)
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain(cf, kf); return c

async def info(_): return web.json_response(dict(URLS, ffmpeg=bool(FFMPEG)))

async def qr(request):
    buf = io.BytesIO()
    qrcode.make(request.query.get("u") or URLS["control"], image_factory=qrcode.image.svg.SvgPathImage, border=1).save(buf)
    return web.Response(body=buf.getvalue(), content_type="image/svg+xml")

async def up_wm(request):
    data = await request.read()
    if not data or len(data) > 3_000_000 or not request.content_type.startswith("image/"): return web.Response(status=415, text="immagine non valida (max 3 MB)")
    with open(WM, "wb") as f: f.write(data)
    S["overlay"]["wm"].update(ver=now(), mime=request.content_type)
    await commit(); return web.Response(text="ok")

async def get_wm(_):
    if not os.path.exists(WM): raise web.HTTPNotFound()
    with open(WM, "rb") as f: return web.Response(body=f.read(), content_type=S["overlay"]["wm"]["mime"] or "image/png")

def page(name):
    async def h(_): return web.FileResponse(os.path.join(WEB, name, "index.html"))
    return h

async def buzzer(_):
    p = os.path.join(DATA, "Buzzer.wav")
    if not os.path.exists(p): raise web.HTTPNotFound()
    return web.FileResponse(p)

async def home(_): raise web.HTTPFound("/regia/")

app = web.Application(client_max_size=4 * 1024 ** 2)
app.add_routes([web.get("/", home), *[web.get(f"/{n}/", page(n)) for n in ("display", "control", "regia", "studio")],
                web.get("/ws", ws), web.get("/ingest", ingest), web.get("/info", info), web.get("/qr.svg", qr),
                web.get("/wm", get_wm), web.post("/wm", up_wm), web.get("/data/Buzzer.wav", buzzer)])
app.router.add_static("/shared", os.path.join(WEB, "shared"))  # /data NON è più pubblica: contiene chiavi e certificato

async def main():
    os.makedirs(DATA, exist_ok=True)
    r = web.AppRunner(app); await r.setup()
    await web.TCPSite(r, "0.0.0.0", PORT).start()
    await web.TCPSite(r, "0.0.0.0", SPORT, ssl_context=ssl_ctx()).start()
    print(f"\n  Regia:      {URLS['regia']}\n  Studio:     {URLS['studio']}  (sul telefono della camera)\n  Controller: {URLS['control']}  (punti)\n  Tabellone:  {URLS['display']}\n")
    if not FFMPEG: print("  ATTENZIONE: ffmpeg non trovato. Installalo con: brew install ffmpeg\n")
    webbrowser.open(f"http://localhost:{PORT}/regia/")
    await asyncio.Event().wait()

if __name__ == "__main__":
    try: asyncio.run(main())
    except KeyboardInterrupt: pass
