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

lock = threading.Lock()
state = {
    "last_ctr": -1, "cmd": None, "next_cmd": 1,
    "last_poll": 0.0, "last_scan": 0.0, "last_open": 0.0,
    "events": [], "fails": {}, "blocked": {},
}


def hmac_hex(key: bytes, msg: str) -> str:
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


def load_history():
    if not os.path.exists(LOG_FILE):
        return
    try:
        for ln in open(LOG_FILE, encoding="utf-8").read().splitlines()[-MAX_MEM:]:
            e = json.loads(ln)
            state["events"].append({"ts": e["ts"], "kind": e.get("kind", "info"), "text": e["text"]})
    except Exception as ex:
        print("Khong doc duoc lich su cu:", ex)


def log(text: str, kind: str = "info"):
    ev = {"ts": time.time(), "kind": kind, "text": text}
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


def today_counts():
    t = time.localtime()
    midnight = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
    c = {"open": 0, "fail": 0, "warn": 0}
    for e in state["events"]:
        if e["ts"] >= midnight and e["kind"] in c:
            c[e["kind"]] += 1
    return c


MANIFEST = json.dumps({
    "name": "Khoa van tay", "short_name": "Khoa", "start_url": "/", "scope": "/", "display": "standalone",
    "background_color": "#0b0e14", "theme_color": "#0b0e14", "lang": "vi",
    "icons": [
        {"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
        {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
    ],
})
SW_JS = """self.addEventListener('install',e=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{
  if(e.request.mode==='navigate'){
    e.respondWith(fetch(e.request).catch(()=>new Response('Mat ket noi toi host',{headers:{'Content-Type':'text/plain; charset=utf-8'}})));
  }
});"""
CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; connect-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'")


class Handler(BaseHTTPRequestHandler):
    server_version = "LockHost/3"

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
    port = CFG.get("port", 8088)
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    log(f"Host chay tai cong {port}", "info")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
