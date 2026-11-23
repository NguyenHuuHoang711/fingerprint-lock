"""
Module cua van tay + coi bao dong dung chung cho Nha An Toan.

Giao thuc voi ESP32 (giu nguyen tu ban hub cu, firmware khong phai doi):
  POST /scan  ok,id,conf,ctr,sig   sig = HMAC(reader_key, "scan|ok|id|conf|ctr"), ctr tang dan
  GET  /poll  nonce,sig[,v=2]       sig = HMAC(lock_key, "poll|nonce")
       tra:   "none"  |  "open <cmd> HMAC(lock_key,'open|nonce|cmd')"
       v=2 them dong 2: "alarm <code> HMAC(lock_key,'alarm|nonce|code')"
              code 0 = im lang, 1 = nuoc nguy hiem, 2 = dot nhap, 3 = thu coi
  POST /ack   cmd,nonce,sig         sig = HMAC(lock_key, "ack|nonce|cmd")
"""
import hashlib
import hmac
import json
import os
import threading
import time

import config

CMD_TTL = 8            # giay: lenh mo het han neu khoa khong lay
OPEN_SHOW = 3.5        # giay hien "dang mo" sau khi khoa xac nhan
MAX_MEM = 500
INTRUSION_FAILS, INTRUSION_WINDOW, INTRUSION_SIREN = 5, 120, 30   # 5 lan sai / 2 phut -> hu coi 30 giay
SIREN_TEST_S = 3
ALARM_NONE, ALARM_WATER, ALARM_INTRUSION, ALARM_TEST = 0, 1, 2, 3
ALARM_VI = {0: "Im lặng", 1: "Nước nguy hiểm", 2: "Nghi đột nhập", 3: "Đang thử còi"}


def hmac_hex(key: bytes, msg: str) -> str:
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


class LockService:
    def __init__(self, cfg_path: str = None, events_path: str = None):
        self.cfg_path = cfg_path or config.HUB_CONFIG_PATH
        self.events_path = events_path or config.EVENTS_PATH
        self.cfg = json.load(open(self.cfg_path, encoding="utf-8"))
        self.key_a = self.cfg["reader_key"].encode()
        self.key_b = self.cfg["lock_key"].encode()
        self.pin = self.cfg["web_pin"]
        self.allowed = set(self.cfg.get("allowed_ids", [3]))
        self.open_via_tunnel = self.cfg.get("allow_open_via_tunnel", True)
        self.admin_via_tunnel = self.cfg.get("allow_admin_via_tunnel", False)
        self.lock = threading.Lock()
        self.last_ctr, self.cmd, self.next_cmd = -1, None, 1
        self.last_poll = self.last_scan = self.last_open = 0.0
        self.siren_hw_seen = 0.0           # lan cuoi board co coi (v=2) hoi lenh
        self.fail_times = []
        self.intrusion_until = 0.0
        self.test_until = 0.0
        self.water_alarm = lambda: False   # app.py gan ham doc trang thai coi cua module nuoc
        self.events = []
        self._load_history()

    # ---------- nhat ky chung (cua + nuoc) ----------
    def _load_history(self):
        if not os.path.exists(self.events_path):
            return
        try:
            for ln in open(self.events_path, encoding="utf-8").read().splitlines()[-MAX_MEM:]:
                e = json.loads(ln)
                self.events.append({"ts": e["ts"], "kind": e.get("kind", "info"), "text": e["text"],
                                    "src": e.get("src", "lock")})
        except Exception as ex:
            print("Khong doc duoc lich su cu:", ex)

    def log(self, text: str, kind: str = "info", src: str = "lock"):
        ev = {"ts": time.time(), "kind": kind, "text": text, "src": src}
        with self.lock:
            self.events.append(ev)
            self.events = self.events[-MAX_MEM:]
        os.makedirs(os.path.dirname(self.events_path), exist_ok=True)
        with open(self.events_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        print(f"[{time.strftime('%H:%M:%S')}] ({src}/{kind}) {text}", flush=True)

    def history(self, n: int):
        with self.lock:
            return list(self.events[-n:])

    # ---------- coi bao dong dung chung ----------
    def alarm_code(self) -> int:
        now = time.time()
        if self.test_until > now:
            return ALARM_TEST
        try:
            if self.water_alarm():
                return ALARM_WATER
        except Exception:
            pass
        if self.intrusion_until > now:
            return ALARM_INTRUSION
        return ALARM_NONE

    def _note_fail(self):
        now = time.time()
        trip = False
        with self.lock:
            self.fail_times = [t for t in self.fail_times if now - t < INTRUSION_WINDOW] + [now]
            if len(self.fail_times) >= INTRUSION_FAILS and self.intrusion_until <= now:
                self.intrusion_until = now + INTRUSION_SIREN
                self.fail_times = []
                trip = True
        if trip:
            self.log(f"Canh bao dot nhap: {INTRUSION_FAILS} lan van tay sai trong {INTRUSION_WINDOW // 60} phut, hu coi",
                     "warn")

    def silence_intrusion(self):
        with self.lock:
            was = self.intrusion_until > time.time() or self.test_until > time.time()
            self.intrusion_until = self.test_until = 0.0
            self.fail_times = []
        return was

    def test_siren(self):
        self.test_until = time.time() + SIREN_TEST_S

    def siren_status(self):
        code = self.alarm_code()
        return {"code": code, "label": ALARM_VI[code], "active": code != ALARM_NONE,
                "hw_online": time.time() - self.siren_hw_seen < 15,
                "intrusion_left": max(0, round(self.intrusion_until - time.time()))}

    # ---------- mo cua ----------
    def queue_open(self, who: str) -> int:
        with self.lock:
            cid = self.next_cmd
            self.next_cmd += 1
            self.cmd = {"id": cid, "expires": time.time() + CMD_TTL}
        self.log(f"Lenh mo cua #{cid} ({who})", "open")
        return cid

    def set_allowed(self, ids):
        with self.lock:
            self.allowed = set(ids)
            self.cfg["allowed_ids"] = sorted(ids)
            tmp = self.cfg_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, indent=2)
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self.cfg_path)
        self.log("Danh sach ID cho phep: " + ", ".join(map(str, sorted(ids))))

    def status(self):
        now = time.time()
        t = time.localtime()
        midnight = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))
        with self.lock:
            today = {"open": 0, "fail": 0, "warn": 0}
            for e in self.events:
                if e["ts"] >= midnight and e["kind"] in today:
                    today[e["kind"]] += 1
            return {
                "reader_ago": (now - self.last_scan) if self.last_scan else None,
                "lock_ago": (now - self.last_poll) if self.last_poll else None,
                "door": "open" if now - self.last_open < OPEN_SHOW else "closed",
                "last_open_ts": self.last_open or None,
                "allowed": sorted(self.allowed),
                "today": today,
                "events": self.events[-20:],
            }

    # ---------- giao thuc thiet bi ----------
    def handle_scan(self, f: dict):
        """Tra (http_code, text)."""
        try:
            ok, fid, conf, ctr = f["ok"], int(f["id"]), int(f["conf"]), int(f["ctr"])
        except (KeyError, ValueError):
            return 400, "bad"
        if not hmac.compare_digest(f.get("sig", ""), hmac_hex(self.key_a, f"scan|{ok}|{fid}|{conf}|{ctr}")):
            self.log("CANH BAO: tin /scan sai chu ky (co the co nguoi gia mao)", "warn")
            self._note_fail()
            return 401, "bad"
        with self.lock:
            last = self.last_ctr
            replay = ctr <= last
            self.last_scan = time.time()
            if not replay:
                self.last_ctr = ctr
        if replay:
            self.log(f"Bo dem thiet bi lech ({ctr} <= {last}), da bao thiet bi cap nhat")
            return 409, f"replay {last}"
        if ok != "1":
            self.log("Van tay sai", "fail")
            self._note_fail()
            return 200, "denied"
        if fid not in self.allowed:
            self.log(f"Van tay ID {fid} khong nam trong danh sach cho phep", "fail")
            self._note_fail()
            return 200, "denied"
        with self.lock:
            self.fail_times = []
        self.queue_open(f"van tay ID {fid}, tin cay {conf}")
        return 200, "queued"

    def handle_poll(self, q: dict):
        nonce, sig = q.get("nonce", ""), q.get("sig", "")
        if not nonce or len(nonce) > 64 or not hmac.compare_digest(sig, hmac_hex(self.key_b, "poll|" + nonce)):
            return 401, "bad"
        now = time.time()
        with self.lock:
            self.last_poll = now
            if q.get("v") == "2":
                self.siren_hw_seen = now
            cmd = self.cmd
            if cmd and cmd["expires"] < now:
                self.cmd = cmd = None
        if cmd:
            cid = cmd["id"]
            line = "open %d %s" % (cid, hmac_hex(self.key_b, "open|%s|%d" % (nonce, cid)))
        else:
            line = "none"
        if q.get("v") == "2":
            code = self.alarm_code()
            line += "\nalarm %d %s" % (code, hmac_hex(self.key_b, "alarm|%s|%d" % (nonce, code)))
        return 200, line

    def handle_ack(self, f: dict):
        try:
            cid, nonce = int(f["cmd"]), f["nonce"]
        except (KeyError, ValueError):
            return 400, "bad"
        if not hmac.compare_digest(f.get("sig", ""), hmac_hex(self.key_b, f"ack|{nonce}|{cid}")):
            return 401, "bad"
        with self.lock:
            if self.cmd and self.cmd["id"] == cid:
                self.cmd = None
            self.last_open = time.time()
        self.log(f"Khoa da mo (lenh #{cid})")
        return 200, "ok"
