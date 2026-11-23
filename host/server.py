#!/usr/bin/env python3
"""
Host trung gian + web app cho khoa van tay.
Chi dung Python 3 chuan (khong can pip install), chay duoc tren Windows / Linux / macOS.

  ESP32 doc van tay --POST /scan-->  HOST  <--GET /poll-- ESP32 khoa (relay)
                                       ^
                      Web app (dien thoai / may tinh), co the qua cloudflared (HTTPS)

Bao mat:
  * Tin tu thiet bi ky HMAC-SHA256 bang khoa rieng + bo dem tang dan (chong gia mao, chong phat lai).
  * Lenh mo cua gan voi nonce cua nut khoa va ky bang khoa cua no.
  * Cac duong cua THIET BI (/scan, /poll, /ack) chi nhan tu mang noi bo, KHONG nhan qua tunnel cloudflared.
  * Web app can PIN. Gioi han thu PIN THEO TUNG DIA CHI IP (5 lan sai / 10 phut -> khoa IP do 15 phut).
  * Qua tunnel: mo khoa duoc (neu bat), nhung KHONG doi duoc danh sach van tay (tru khi bat trong config).

Chay:  python server.py            (doc config.json; tao bang:  python tools/setup.py)
"""
import hmac, hashlib, json, os, threading, time
import urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE, "config.json")
CFG = json.load(open(CFG_PATH, encoding="utf-8"))
KEY_A = CFG["reader_key"].encode()
KEY_B = CFG["lock_key"].encode()
PIN = CFG["web_pin"]
ALLOWED_IDS = set(CFG.get("allowed_ids", [3]))
OPEN_VIA_TUNNEL = CFG.get("allow_open_via_tunnel", True)
ADMIN_VIA_TUNNEL = CFG.get("allow_admin_via_tunnel", False)
CMD_TTL = 8            # giay: lenh het han neu khoa khong lay
OPEN_SHOW = 3.5        # giay hien "dang mo" tren app sau khi khoa xac nhan
MAX_MEM = 500
LOG_FILE = os.path.join(BASE, "events.jsonl")
STATIC = os.path.join(BASE, "static")
STATIC_OK = {"icon-192.png": "image/png", "icon-512.png": "image/png", "icon.svg": "image/svg+xml"}

PIN_FAILS, PIN_WINDOW, PIN_BLOCK = 5, 600, 900   # 5 lan sai trong 10 phut -> khoa IP 15 phut

# Module nuoc (Smart Water Guardian) chay rieng, CHI nghe 127.0.0.1; hub la cua ngo duy nhat (co PIN).
WATER_URL = CFG.get("water_url", "http://127.0.0.1:8000").rstrip("/")
WATER_SIMULATED = CFG.get("water_simulated", True)   # chua co cam bien nuoc that -> ghi ro la mo phong
WATER_LEVELS = {"NORMAL": 0, "WARNING": 1, "ABNORMAL": 2, "SUSPECTED CONTAMINATION": 3, "ELECTRICAL HAZARD": 4}
WATER_VI = {"NORMAL": "Bình thường", "WARNING": "Cảnh báo nhẹ", "ABNORMAL": "Bất thường",
            "SUSPECTED CONTAMINATION": "Nghi ô nhiễm", "ELECTRICAL HAZARD": "Nguy hiểm rò điện"}

lock = threading.Lock()
state = {
    "last_ctr": -1, "cmd": None, "next_cmd": 1,
    "last_poll": 0.0, "last_scan": 0.0, "last_open": 0.0,
    "events": [], "fails": {}, "blocked": {},
    "water": None, "water_ts": 0.0, "water_status": None,
}


def hmac_hex(key: bytes, msg: str) -> str:
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


def load_history():
    if not os.path.exists(LOG_FILE):
        return
    try:
        for ln in open(LOG_FILE, encoding="utf-8").read().splitlines()[-MAX_MEM:]:
            e = json.loads(ln)
            state["events"].append({"ts": e["ts"], "kind": e.get("kind", "info"), "text": e["text"],
                                    "src": e.get("src", "lock")})
    except Exception as ex:
        print("Khong doc duoc lich su cu:", ex)


def log(text: str, kind: str = "info", src: str = "lock"):
    ev = {"ts": time.time(), "kind": kind, "text": text, "src": src}
    with lock:
        state["events"].append(ev)
        state["events"] = state["events"][-MAX_MEM:]
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    print(f"[{time.strftime('%H:%M:%S')}] ({kind}) {text}", flush=True)


def queue_open(who: str) -> int:
    with lock:
        cid = state["next_cmd"]
        state["next_cmd"] += 1
        state["cmd"] = {"id": cid, "expires": time.time() + CMD_TTL}
    log(f"Lenh mo cua #{cid} ({who})", "open")
    return cid


def save_allowed(ids):
    CFG["allowed_ids"] = sorted(ids)
    tmp = CFG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(CFG, f, indent=2)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, CFG_PATH)


def water_call(method, path, body=None, timeout=3):
    """Goi API module nuoc. Tra (code, obj) ; code 0 = khong ket noi duoc."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(WATER_URL + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode() or "null")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "null")
        except ValueError:
            return e.code, None
    except Exception:
        return 0, None


def water_loop():
    """Theo doi module nuoc moi 2 giay; ghi vao lich su chung khi trang thai doi."""
    while True:
        code, st = water_call("GET", "/api/status")
        _, tel = water_call("GET", "/api/telemetry/latest?limit=60") if code == 200 else (0, None)
        with lock:
            prev = state["water_status"]
            if code == 200 and st:
                state["water"] = {"status": st, "telemetry": tel or []}
                state["water_ts"] = time.time()
                cur = st.get("status", "NORMAL")
            else:
                cur = "OFFLINE" if prev not in (None, "OFFLINE") else prev
            state["water_status"] = cur
        if cur != prev and prev is not None:
            if cur == "OFFLINE":
                log("Mat ket noi module nuoc", "warn", "water")
            elif prev == "OFFLINE":
                log("Module nuoc ket noi lai", "info", "water")
            if cur in WATER_LEVELS:
                lvl = WATER_LEVELS[cur]
                kind = "info" if lvl == 0 else ("warn" if lvl < 3 else "fail")
                log(f"Nuoc: {WATER_VI[cur]}", kind, "water")
        time.sleep(2)


def water_summary():
    """Ban rut gon cho app: trang thai, diem bat thuong, ML, may chap hanh, chi so + lich su ngan."""
    with lock:
        w, ts = state["water"], state["water_ts"]
    if not w or time.time() - ts > 10:
        return {"online": False, "simulated": WATER_SIMULATED}
    st, tel = w["status"], w["telemetry"]
    series, latest = {}, {}
    for row in tel:
        for k, r in (row.get("readings") or {}).items():
            series.setdefault(k, []).append(round(r.get("value", 0), 3))
    if tel:
        for k, r in (tel[-1].get("readings") or {}).items():
            latest[k] = {"value": r.get("value"), "unit": r.get("unit"), "z": r.get("z_score"),
                         "dev": r.get("deviation_pct"), "stuck": r.get("is_stuck")}
    ml = st.get("ml_prediction") or {}
    return {
        "online": True, "simulated": WATER_SIMULATED,
        "status": st.get("status"), "status_vi": WATER_VI.get(st.get("status"), st.get("status")),
        "level": WATER_LEVELS.get(st.get("status"), 0),
        "score": st.get("anomaly_score"), "hazard": st.get("is_electrical_hazard"),
        "factors": st.get("critical_factors") or [], "actions": st.get("recommended_actions") or [],
        "ml": {"label": ml.get("predicted_label_vi"), "conf": ml.get("confidence_pct"),
               "score": ml.get("ml_anomaly_score"), "top": ml.get("top_features") or []},
        "actuators": st.get("actuators") or {},
        "scenario": (st.get("active_scenario") or {}).get("id"),
        "latest": latest, "series": {k: v[-40:] for k, v in series.items()},
    }


def today_counts():
    t = time.localtime()
    midnight = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
    c = {"open": 0, "fail": 0, "warn": 0}
    for e in state["events"]:
        if e["ts"] >= midnight and e["kind"] in c:
            c[e["kind"]] += 1
    return c


MANIFEST = json.dumps({
    "name": "Nhà An Toàn", "short_name": "Nhà An Toàn", "description": "Cửa vân tay và giám sát nước trong một app", "start_url": "/", "scope": "/", "display": "standalone",
    "background_color": "#0b0e14", "theme_color": "#0b0e14", "lang": "vi",
    "icons": [
        {"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
        {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
    ],
})
SW_JS = """const C='nat-v1', SHELL=['/','/manifest.json','/static/icon-192.png','/static/icon-512.png','/static/icon.svg'];
self.addEventListener('install',e=>{self.skipWaiting();e.waitUntil(caches.open(C).then(c=>c.addAll(SHELL)).catch(()=>{}));});
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==C).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);
  if(e.request.method!=='GET'||u.origin!==location.origin||u.pathname.startsWith('/api/'))return;  // du lieu song: khong cache
  e.respondWith(fetch(e.request).then(r=>{const cp=r.clone();caches.open(C).then(c=>c.put(e.request,cp));return r;})
    .catch(()=>caches.match(e.request).then(r=>r||new Response('Mat ket noi toi hub',{status:503,headers:{'Content-Type':'text/plain; charset=utf-8'}}))));
});"""
CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; connect-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'")


class Handler(BaseHTTPRequestHandler):
    server_version = "HomeHub/4"

    def log_message(self, fmt, *args):
        pass

    # ----- nguon goi: LAN hay qua cloudflared -----
    def via_tunnel(self) -> bool:
        local = self.client_address[0] in ("127.0.0.1", "::1")
        return local and bool(self.headers.get("Cf-Ray") or self.headers.get("Cf-Connecting-Ip"))

    def client_ip(self) -> str:
        if self.via_tunnel():
            return self.headers.get("Cf-Connecting-Ip", "tunnel")
        return self.client_address[0]

    def send(self, code, body, ctype="text/plain; charset=utf-8"):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(data)

    def js(self, code, obj):
        self.send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def device_only(self) -> bool:
        """Duong cua thiet bi: tu choi neu goi qua tunnel."""
        if self.via_tunnel():
            self.send(404, "not found")
            return False
        return True

    def pin_ok(self) -> bool:
        ip, now = self.client_ip(), time.time()
        with lock:
            if state["blocked"].get(ip, 0) > now:
                self.send(429, "locked")
                return False
        if hmac.compare_digest(self.headers.get("X-Pin", ""), PIN):
            with lock:
                state["fails"].pop(ip, None)
            return True
        tripped = False
        with lock:
            recent = [t for t in state["fails"].get(ip, []) if now - t < PIN_WINDOW] + [now]
            if len(recent) >= PIN_FAILS:
                state["blocked"][ip] = now + PIN_BLOCK
                recent, tripped = [], True
            state["fails"][ip] = recent
        if tripped:
            log(f"Canh bao: IP {ip} nhap sai PIN nhieu lan, khoa 15 phut", "warn")
        self.send(401, "pin")
        return False

    # ---------- GET ----------
    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            return self.send(200, open(os.path.join(BASE, "app.html"), encoding="utf-8").read(), "text/html; charset=utf-8")
        if u.path == "/manifest.json":
            return self.send(200, MANIFEST, "application/manifest+json")
        if u.path == "/sw.js":
            return self.send(200, SW_JS, "application/javascript")
        if u.path.startswith("/static/"):
            name = u.path[len("/static/"):]
            if name in STATIC_OK and os.path.exists(os.path.join(STATIC, name)):
                return self.send(200, open(os.path.join(STATIC, name), "rb").read(), STATIC_OK[name])
            return self.send(404, "not found")

        if u.path == "/api/status":
            if not self.pin_ok():
                return
            now, tun = time.time(), self.via_tunnel()
            with lock:
                body = {
                    "reader_ago": (now - state["last_scan"]) if state["last_scan"] else None,
                    "lock_ago": (now - state["last_poll"]) if state["last_poll"] else None,
                    "door": "open" if now - state["last_open"] < OPEN_SHOW else "closed",
                    "last_open_ts": state["last_open"] or None,
                    "allowed": sorted(ALLOWED_IDS),
                    "today": today_counts(),
                    "events": state["events"][-20:],
                    "remote": tun,
                    "can_open": (not tun) or OPEN_VIA_TUNNEL,
                    "can_admin": (not tun) or ADMIN_VIA_TUNNEL,
                }
            return self.js(200, body)

        if u.path == "/api/water":
            if not self.pin_ok():
                return
            return self.js(200, water_summary())

        if u.path == "/api/water/scenarios":
            if not self.pin_ok():
                return
            code, d = water_call("GET", "/api/scenarios")
            if code != 200:
                return self.send(502, "module nuoc khong phan hoi")
            return self.js(200, {"active": (d.get("active") or {}).get("id"),
                                 "list": [{"id": s["id"], "name": s["name"]} for s in d.get("scenarios", [])]})

        if u.path == "/api/history":
            if not self.pin_ok():
                return
            try:
                n = max(1, min(int(q.get("n", "200")), MAX_MEM))
            except ValueError:
                n = 200
            with lock:
                return self.js(200, {"events": state["events"][-n:]})

        if u.path == "/poll":          # nut khoa hoi lenh (chi mang noi bo)
            if not self.device_only():
                return
            nonce, sig = q.get("nonce", ""), q.get("sig", "")
            if not nonce or len(nonce) > 64 or not hmac.compare_digest(sig, hmac_hex(KEY_B, "poll|" + nonce)):
                return self.send(401, "bad")
            with lock:
                state["last_poll"] = time.time()
                cmd = state["cmd"]
                if cmd and cmd["expires"] < time.time():
                    state["cmd"] = cmd = None
            if not cmd:
                return self.send(200, "none")
            cid = cmd["id"]
            reply = hmac_hex(KEY_B, f"open|{nonce}|{cid}")
            return self.send(200, f"open {cid} {reply}")
        return self.send(404, "not found")

    # ---------- POST ----------
    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(min(n, 1024)).decode(errors="replace")
        f = {k: v[0] for k, v in parse_qs(raw).items()}

        if u.path == "/api/open":
            if not self.pin_ok():
                return
            if self.via_tunnel() and not OPEN_VIA_TUNNEL:
                return self.send(403, "mo khoa qua tunnel dang tat")
            queue_open("tu xa qua tunnel, app" if self.via_tunnel() else "app trong mang noi bo")
            return self.send(200, "queued")

        if u.path == "/api/allowed":
            if not self.pin_ok():
                return
            if self.via_tunnel() and not ADMIN_VIA_TUNNEL:
                return self.send(403, "khong doi duoc danh sach van tay qua tunnel")
            try:
                ids = {int(x) for x in f.get("ids", "").split(",") if x.strip()}
            except ValueError:
                return self.send(400, "bad")
            if not ids or any(i < 1 or i > 127 for i in ids):
                return self.send(400, "can it nhat 1 ID, moi ID tu 1 den 127")
            with lock:
                ALLOWED_IDS.clear()
                ALLOWED_IDS.update(ids)
            save_allowed(ids)
            log("Danh sach ID cho phep: " + ", ".join(map(str, sorted(ids))), "info")
            return self.js(200, {"allowed": sorted(ids)})

        if u.path.startswith("/api/water/"):
            if not self.pin_ok():
                return
            act, tun = u.path[len("/api/water/"):], self.via_tunnel()
            # van / coi = dieu khien an toan (theo allow_open_via_tunnel); kich ban mo phong + mau = quan tri
            if act in ("valve", "alarm"):
                if tun and not OPEN_VIA_TUNNEL:
                    return self.send(403, "dieu khien tu xa dang tat")
            elif tun and not ADMIN_VIA_TUNNEL:
                return self.send(403, "chi lam duoc trong mang noi bo")
            who = "tu xa" if tun else "app"
            if act == "valve" and f.get("action") in ("OPEN", "CLOSE"):
                body = {"action": f["action"], "mode": "MANUAL" if f.get("mode") == "MANUAL" else "AUTO"}
                code, _ = water_call("POST", "/api/actuators/valve", body)
                text = ("Mo" if f["action"] == "OPEN" else "Dong") + f" van nuoc ({who}, che do {body['mode']})"
            elif act == "alarm" and f.get("muted") in ("0", "1"):
                code, _ = water_call("POST", "/api/actuators/alarm", {"muted": f["muted"] == "1"})
                text = ("Tat tieng" if f["muted"] == "1" else "Bat lai") + f" coi bao nuoc ({who})"
            elif act == "sample" and f.get("op") in ("trigger", "reset"):
                code, _ = water_call("POST", "/api/actuators/sample/" + f["op"])
                text = ("Lay mau nuoc" if f["op"] == "trigger" else "Dat lai binh mau") + f" ({who})"
            elif act == "scenario" and f.get("id", "").replace("_", "").isalnum():
                code, _ = water_call("POST", "/api/scenarios/activate", {"scenario_id": f["id"]})
                text = f"Mo phong kich ban nuoc: {f['id']}"
            else:
                return self.send(400, "bad")
            if code != 200:
                return self.send(502, "module nuoc khong phan hoi")
            log(text, "info", "water")
            return self.send(200, "ok")

        if u.path == "/scan":
            if not self.device_only():
                return
            try:
                ok, fid, conf, ctr = f["ok"], int(f["id"]), int(f["conf"]), int(f["ctr"])
            except (KeyError, ValueError):
                return self.send(400, "bad")
            msg = f"scan|{ok}|{fid}|{conf}|{ctr}"
            if not hmac.compare_digest(f.get("sig", ""), hmac_hex(KEY_A, msg)):
                log("CANH BAO: tin /scan sai chu ky (co the co nguoi gia mao)", "warn")
                return self.send(401, "bad")
            with lock:
                last = state["last_ctr"]
                replay = ctr <= last
                state["last_scan"] = time.time()       # chu ky dung => thiet bi that
                if not replay:
                    state["last_ctr"] = ctr
            if replay:
                log(f"Bo dem thiet bi lech ({ctr} <= {last}), da bao thiet bi cap nhat", "info")
                return self.send(409, f"replay {last}")
            if ok != "1":
                log("Van tay sai", "fail")
                return self.send(200, "denied")
            if fid not in ALLOWED_IDS:
                log(f"Van tay ID {fid} khong nam trong danh sach cho phep", "fail")
                return self.send(200, "denied")
            queue_open(f"van tay ID {fid}, tin cay {conf}")
            return self.send(200, "queued")

        if u.path == "/ack":
            if not self.device_only():
                return
            try:
                cid, nonce = int(f["cmd"]), f["nonce"]
            except (KeyError, ValueError):
                return self.send(400, "bad")
            if not hmac.compare_digest(f.get("sig", ""), hmac_hex(KEY_B, f"ack|{nonce}|{cid}")):
                return self.send(401, "bad")
            with lock:
                if state["cmd"] and state["cmd"]["id"] == cid:
                    state["cmd"] = None
                state["last_open"] = time.time()
            log(f"Khoa da mo (lenh #{cid})", "info")
            return self.send(200, "ok")
        return self.send(404, "not found")


if __name__ == "__main__":
    load_history()
    if CFG.get("water_enabled", True):
        threading.Thread(target=water_loop, daemon=True).start()
    port = CFG.get("port", 8088)
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    log(f"Host chay tai cong {port}", "info")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
