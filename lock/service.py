"""
Module cua van tay + coi bao dong dung chung cho Nha An Toan.

Giao thuc voi ESP32 (tuong thich firmware cu):
  POST /scan  ok,id,conf,ctr,sig   sig = HMAC(reader_key, "scan|ok|id|conf|ctr"), ctr tang dan
  GET  /poll  nonce,sig[,v=2]       sig = HMAC(lock_key, "poll|nonce")
       dong 1: "none" | "open <cmd> HMAC(lock_key,'open|nonce|cmd')"
       v=2 them:
         "alarm <code> HMAC(lock_key,'alarm|nonce|code')"         0 im, 1 nuoc, 2 dot nhap, 3 thu coi
         "job <type> <jid> <fid> HMAC(lock_key,'job|nonce|type|jid|fid')"   type = enroll | delete
  POST /ack   cmd,nonce,sig         sig = HMAC(lock_key, "ack|nonce|cmd")
  POST /job   job,step,ctr,sig      sig = HMAC(reader_key, "job|job|step|ctr")  (chung bo dem voi /scan)
       step: start, place1, lift, place2, done, deleted, fail_<ly do>
"""
import hashlib
import hmac
import json
import os
import re
import threading
import time

import config

CMD_TTL = 8
OPEN_SHOW = 3.5
MAX_MEM = 500
INTRUSION_FAILS, INTRUSION_WINDOW, INTRUSION_SIREN = 5, 120, 30
SIREN_TEST_S = 3
ALARM_NONE, ALARM_WATER, ALARM_INTRUSION, ALARM_TEST = 0, 1, 2, 3
ALARM_VI = {0: "Im lặng", 1: "Nước nguy hiểm", 2: "Nghi đột nhập", 3: "Đang thử còi"}
JOB_PICKUP_S = 30      # board phai nhan viec trong 30 giay
JOB_IDLE_S = 40        # dang lam ma khong bao tien do qua 40 giay -> coi nhu that bai
STEP_RE = re.compile(r"^(start|place1|lift|place2|done|deleted|fail_[a-z0-9]{1,20})$")
STEP_VI = {"queued": "Đang chờ board nhận lệnh…", "start": "Board đã nhận lệnh",
           "place1": "Đặt ngón tay lên cảm biến", "lift": "Nhấc ngón tay ra",
           "place2": "Đặt lại cùng ngón tay đó", "done": "Đã lưu vân tay", "deleted": "Đã xóa khỏi cảm biến"}
FAIL_VI = {"timeout": "hết thời gian chờ ngón tay", "image1": "ảnh lần 1 không rõ", "image2": "ảnh lần 2 không rõ",
           "mismatch": "hai lần đặt không khớp", "store": "lưu vào cảm biến thất bại", "delete": "xóa thất bại",
           "sensor": "không thấy cảm biến", "used": "ô này trên cảm biến đã có vân tay cũ, hub sẽ chọn ô khác, bấm thử lại", "busy": "board đang bận", "id": "ID không hợp lệ"}


def hmac_hex(key: bytes, msg: str) -> str:
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


class LockService:
    def __init__(self, cfg_path: str = None, events_path: str = None, accounts=None, quiet: bool = False):
        self.cfg_path = cfg_path or config.HUB_CONFIG_PATH
        self.events_path = events_path or config.EVENTS_PATH
        self.cfg = json.load(open(self.cfg_path, encoding="utf-8"))
        self.key_a = self.cfg["reader_key"].encode()
        self.key_b = self.cfg["lock_key"].encode()
        self.setup_code = self.cfg["web_pin"]          # PIN cu = ma cai dat tai khoan quan tri dau tien
        self.legacy_allowed = set(self.cfg.get("allowed_ids", [3]))
        self.open_via_tunnel = self.cfg.get("allow_open_via_tunnel", True)
        self.admin_via_tunnel = self.cfg.get("allow_admin_via_tunnel", False)
        self.accounts = accounts
        self.quiet = quiet
        self.lock = threading.Lock()
        self.last_ctr, self.cmd, self.next_cmd = -1, None, 1
        self.last_poll = self.last_scan = self.last_open = 0.0
        self.siren_hw_seen = 0.0
        self.fw = ""
        self.fail_times = []
        self.intrusion_until = 0.0
        self.test_until = 0.0
        self.water_alarm = lambda: False
        self.job, self.next_job = None, 1
        self.sensor_used = set()      # o tren cam bien da co van tay nhung hub khong biet cua ai
        self.started = time.time()
        self.events = []
        self._load_history()

    # ---------- nhat ky chung ----------
    def _load_history(self):
        if not os.path.exists(self.events_path):
            return
        try:
            for ln in open(self.events_path, encoding="utf-8").read().splitlines()[-MAX_MEM:]:
                e = json.loads(ln)
                self.events.append({"ts": e["ts"], "kind": e.get("kind", "info"), "text": e["text"],
                                    "src": e.get("src", "lock"), "uid": e.get("uid")})
        except Exception as ex:
            print("Khong doc duoc lich su cu:", ex)

    def log(self, text: str, kind: str = "info", src: str = "lock", uid=None):
        ev = {"ts": time.time(), "kind": kind, "text": text, "src": src, "uid": uid}
        with self.lock:
            self.events.append(ev)
            self.events = self.events[-MAX_MEM:]
        os.makedirs(os.path.dirname(self.events_path), exist_ok=True)
        with open(self.events_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        if not self.quiet:
            print(f"[{time.strftime('%H:%M:%S')}] ({src}/{kind}) {text}", flush=True)

    def history(self, n: int):
        with self.lock:
            return list(self.events[-n:])

    def notifications(self, uid=None, seen: float = 0.0, limit: int = 60):
        """Su kien dang bao: canh bao/sai/mo cua (tru viec chinh nguoi do lam), gop cac tin giong nhau lien tiep."""
        with self.lock:
            evs = [e for e in self.events if e["kind"] in ("warn", "fail", "open") and (uid is None or e.get("uid") != uid)]
        out = []
        for e in reversed(evs):
            last = out[-1] if out else None
            if last and last["text"] == e["text"] and last["kind"] == e["kind"] and last["first_ts"] - e["ts"] < 600:
                last["count"] += 1
                last["first_ts"] = e["ts"]
                continue
            if len(out) >= limit:
                break
            out.append({"ts": e["ts"], "first_ts": e["ts"], "kind": e["kind"], "src": e["src"], "text": e["text"],
                        "count": 1, "unread": e["ts"] > seen, "level": "door" if e["kind"] == "open" else "alert"})
        unread = sum(1 for e in evs if e["ts"] > seen)
        alerts = sum(1 for e in evs if e["ts"] > seen and e["kind"] != "open")
        return {"items": out, "unread": unread, "unread_alerts": alerts}

    # ---------- coi ----------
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
            self.log(f"Nghi đột nhập: {INTRUSION_FAILS} lần vân tay sai trong {INTRUSION_WINDOW // 60} phút, còi đang hú",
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
    def queue_open(self, who: str, uid=None) -> int:
        with self.lock:
            cid = self.next_cmd
            self.next_cmd += 1
            self.cmd = {"id": cid, "expires": time.time() + CMD_TTL}
        self.log(f"Mở cửa: {who}", "open", uid=uid)
        return cid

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
                "today": today,
                "events": self.events[-20:],
            }

    def device_info(self):
        now = time.time()
        return {"online": bool(self.last_poll) and now - self.last_poll < 15,
                "last_poll_ago": (now - self.last_poll) if self.last_poll else None,
                "last_scan_ago": (now - self.last_scan) if self.last_scan else None,
                "protocol": "v2" if now - self.siren_hw_seen < 15 else ("v1" if self.last_poll else None),
                "firmware": self.fw or None, "siren": now - self.siren_hw_seen < 15,
                "jobs": now - self.siren_hw_seen < 15 and bool(self.fw), "counter": self.last_ctr}

    # ---------- viec cho board: dang ky / xoa van tay ----------
    def _expire_job(self):
        j, now = self.job, time.time()
        if not j or j["state"] in ("done", "failed"):
            return
        if j["state"] == "queued" and now - j["created"] > JOB_PICKUP_S:
            j.update(state="failed", msg="Board không nhận lệnh (offline hoặc firmware cũ)", updated=now)
        elif j["state"] == "running" and now - j["updated"] > JOB_IDLE_S:
            j.update(state="failed", msg="Board ngừng báo tiến độ", updated=now)

    def queue_job(self, jtype, fid, user_id=None, label="", user_name=""):
        with self.lock:
            self._expire_job()
            if self.job and self.job["state"] in ("queued", "running"):
                raise ValueError("Board đang làm một việc khác, đợi xong đã")
            jid = self.next_job
            self.next_job += 1
            now = time.time()
            self.job = {"id": jid, "type": jtype, "fid": int(fid), "user_id": user_id, "label": label,
                        "user_name": user_name, "state": "queued", "step": "queued",
                        "msg": STEP_VI["queued"], "created": now, "updated": now}
            return dict(self.job)

    def job_status(self):
        with self.lock:
            self._expire_job()
            return dict(self.job) if self.job else None

    def cancel_job(self):
        with self.lock:
            if self.job and self.job["state"] in ("queued", "running"):
                self.job.update(state="failed", msg="Đã hủy", updated=time.time())
                return True
        return False

    def handle_job_report(self, f: dict):
        try:
            jid, step, ctr = int(f["job"]), f["step"], int(f["ctr"])
        except (KeyError, ValueError):
            return 400, "bad"
        if not STEP_RE.match(step):
            return 400, "bad"
        if not hmac.compare_digest(f.get("sig", ""), hmac_hex(self.key_a, f"job|{jid}|{step}|{ctr}")):
            self.log("Cảnh báo: báo cáo /job sai chữ ký (có thể bị giả mạo)", "warn")
            return 401, "bad"
        with self.lock:
            last = self.last_ctr
            if ctr <= last:
                return 409, f"replay {last}"
            self.last_ctr = ctr
            j = self.job
            if not j or j["id"] != jid or j["state"] in ("done", "failed"):
                return 200, "stale"
            now = time.time()
            j["updated"], j["step"] = now, step
            if step.startswith("fail_"):
                why = step[5:]
                j.update(state="failed", msg="Thất bại: " + FAIL_VI.get(why, why))
            elif step in ("done", "deleted"):
                j.update(state="done", msg=STEP_VI[step])
            else:
                j.update(state="running", msg=STEP_VI.get(step, step))
            snap = dict(j)
        if snap["state"] == "done" and snap["type"] == "enroll" and self.accounts:
            self.accounts.add_finger(snap["fid"], snap["user_id"], snap["label"])
            self.log(f"Đã thêm vân tay ID {snap['fid']} cho {snap['user_name']}"
                     + (f" ({snap['label']})" if snap["label"] else ""))
        elif snap["state"] == "done" and snap["type"] == "delete":
            self.log(f"Đã xóa vân tay ID {snap['fid']} khỏi cảm biến")
        if snap["step"] == "fail_used":
            self.sensor_used.add(snap["fid"])
        if snap["state"] == "done" and snap["type"] == "delete":
            self.sensor_used.discard(snap["fid"])
        if snap["state"] == "failed":
            self.log(f"{'Thêm' if snap['type'] == 'enroll' else 'Xóa'} vân tay ID {snap['fid']} thất bại: "
                     f"{snap['msg'].replace('Thất bại: ', '')}", "warn")
        return 200, "ok"

    # ---------- giao thuc thiet bi ----------
    def _finger_allowed(self, fid):
        if self.accounts:
            return self.accounts.finger_access(fid)
        return (fid in self.legacy_allowed), None, "chưa gán cho ai"

    def handle_scan(self, f: dict):
        try:
            ok, fid, conf, ctr = f["ok"], int(f["id"]), int(f["conf"]), int(f["ctr"])
        except (KeyError, ValueError):
            return 400, "bad"
        if not hmac.compare_digest(f.get("sig", ""), hmac_hex(self.key_a, f"scan|{ok}|{fid}|{conf}|{ctr}")):
            self.log("Cảnh báo: tin quét vân tay sai chữ ký (có thể bị giả mạo)", "warn")
            self._note_fail()
            return 401, "bad"
        with self.lock:
            last = self.last_ctr
            replay = ctr <= last
            self.last_scan = time.time()
            if not replay:
                self.last_ctr = ctr
        if replay:
            self.log(f"Đầu đọc tự đồng bộ lại bộ đếm ({ctr} ≤ {last})")
            return 409, f"replay {last}"
        if ok != "1":
            if fid > 0:                       # firmware 2.2+: khop nhung do tin cay duoi nguong cua board
                _, owner, _ = self._finger_allowed(fid)
                self.log(f"Vân tay gần khớp ID {fid}" + (f" · {owner}" if owner else "") +
                         f" nhưng độ tin cậy thấp ({conf}), không mở", "fail")
            else:
                self.log("Vân tay không khớp", "fail")
            self._note_fail()
            return 200, "denied"
        allowed, owner, why = self._finger_allowed(fid)
        if not allowed:
            self.log(f"Vân tay ID {fid}" + (f" ({owner})" if owner else "") + f" không được mở: {why}", "fail")
            self._note_fail()
            return 200, "denied"
        with self.lock:
            self.fail_times = []
        self.queue_open(f"vân tay ID {fid}" + (f" · {owner}" if owner else "") + f" (tin cậy {conf})")
        return 200, "queued"

    def handle_poll(self, q: dict):
        nonce, sig = q.get("nonce", ""), q.get("sig", "")
        if not nonce or len(nonce) > 64 or not hmac.compare_digest(sig, hmac_hex(self.key_b, "poll|" + nonce)):
            return 401, "bad"
        now = time.time()
        v2 = q.get("v") == "2"
        with self.lock:
            self.last_poll = now
            if v2:
                self.siren_hw_seen = now
                fw = q.get("fw", "")
                if re.match(r"^[a-z0-9._-]{1,24}$", fw):
                    self.fw = fw
            cmd = self.cmd
            if cmd and cmd["expires"] < now:
                self.cmd = cmd = None
            self._expire_job()
            job = dict(self.job) if (v2 and self.job and self.job["state"] == "queued") else None
        if cmd:
            cid = cmd["id"]
            line = "open %d %s" % (cid, hmac_hex(self.key_b, "open|%s|%d" % (nonce, cid)))
        else:
            line = "none"
        if v2:
            code = self.alarm_code()
            line += "\nalarm %d %s" % (code, hmac_hex(self.key_b, "alarm|%s|%d" % (nonce, code)))
            if job:
                msg = "job|%s|%s|%d|%d" % (nonce, job["type"], job["id"], job["fid"])
                line += "\njob %s %d %d %s" % (job["type"], job["id"], job["fid"], hmac_hex(self.key_b, msg))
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
        self.log(f"Khóa đã mở (lệnh #{cid})")
        return 200, "ok"
