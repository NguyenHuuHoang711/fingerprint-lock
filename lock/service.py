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
QUIET_FOREVER = 4102444800.0     # "den khi bat lai" (nam 2100)
LIGHT_AUTO_S = 180               # tu bat den khi mo cua luc troi toi: sang 3 phut
ENROLL_ROUNDS = 3                # moi ngon luu 3 mau o 3 tu the -> quet de khop hon nhieu
ROUND_HINT = {2: "Mẫu 2/3: đặt lại ngón đó, hơi lệch sang TRÁI", 3: "Mẫu 3/3: đặt lại ngón đó, hơi lệch sang PHẢI"}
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
        self.transport = None         # "http" hoac "mqtt": duong board cua vua dung
        self.fail_times = []
        self.intrusion_until = 0.0
        self.test_until = 0.0
        self.water_alarm = lambda: False
        self.job, self.next_job = None, 1
        self.delete_queue = []
        self.sensor_used = set()      # o tren cam bien da co van tay nhung hub khong biet cua ai
        self.started = time.time()
        self.water_mute = lambda: False          # gan tu app: tat tieng coi nuoc, tra ve True neu dang keu
        self.quiet_until = 0.0
        self.light = {"on": False, "level": 80, "off_at": None, "auto_door": True, "alarm_flash": True, "auto": False}
        self.light_hw, self.light_hw_seen = None, 0.0
        self.state_path = os.path.join(os.path.dirname(self.events_path) or ".", "hub_state.json")
        self._load_state()
        self.events = []
        self._load_history()

    # ---------- trang thai luu lai (den, che do im lang) ----------
    def _load_state(self):
        try:
            d = json.load(open(self.state_path, encoding="utf-8"))
            self.quiet_until = float(d.get("quiet_until", 0))
            for k in self.light:
                if k in d.get("light", {}):
                    self.light[k] = d["light"][k]
        except (OSError, ValueError):
            pass

    def _save_state(self):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"quiet_until": self.quiet_until, "light": self.light}, f)
        os.replace(tmp, self.state_path)

    def fw_version(self):
        if self.fw == "lab-virtual":
            return (99, 0)
        m = re.match(r"^combo-(\d+)\.(\d+)", self.fw or "")
        return (int(m.group(1)), int(m.group(2))) if m else (0, 0)

    def fw_has(self, feature):
        """light / quiet / multi (3 mau moi ngon): firmware tu combo-2.3."""
        return self.fw_version() >= (2, 3)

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

    def quiet_active(self):
        return self.quiet_until > time.time()

    def set_quiet(self, minutes, who="", uid=None):
        if minutes == 0:
            self.quiet_until = 0.0
            self.log(f"Bật lại còi ({who})", uid=uid)
        else:
            self.quiet_until = QUIET_FOREVER if minutes < 0 else time.time() + minutes * 60
            self.log(f"Chế độ im lặng: còi không kêu " + ("đến khi bật lại" if minutes < 0 else f"trong {minutes} phút")
                     + f" ({who})", "warn", uid=uid)
        self._save_state()

    def silence_all(self):
        """Tat coi dang keu (dot nhap/thu coi + tat tieng nuoc). True neu co gi dang keu."""
        a = self.silence_intrusion()
        try:
            b = bool(self.water_mute())
        except Exception:
            b = False
        return a or b

    def buzzer_on(self):
        """Coi tren board co duoc KEU khong (khac voi 'dang bao dong')."""
        code = self.alarm_code()
        return code != ALARM_NONE and (code == ALARM_TEST or not self.quiet_active())

    def siren_status(self):
        code, now = self.alarm_code(), time.time()
        q = self.quiet_active()
        return {"code": code, "label": ALARM_VI[code], "active": code != ALARM_NONE,
                "sounding": self.buzzer_on(), "quiet": q,
                "quiet_until": (None if self.quiet_until >= QUIET_FOREVER else self.quiet_until) if q else None,
                "quiet_forever": q and self.quiet_until >= QUIET_FOREVER,
                "quiet_supported": self.fw_has("quiet"),
                "hw_online": now - self.siren_hw_seen < 15,
                "intrusion_left": max(0, round(self.intrusion_until - now))}

    # ---------- den phong ----------
    @staticmethod
    def is_dark():
        h = time.localtime().tm_hour
        return h >= 18 or h < 6

    def light_tick(self):
        off_at = self.light.get("off_at")
        if self.light["on"] and off_at and time.time() >= off_at:
            self.light.update(on=False, off_at=None, auto=False)
            self._save_state()
            self.log("Đèn phòng tự tắt theo hẹn giờ")

    def set_light(self, on=None, level=None, timer_min=None, auto_door=None, alarm_flash=None, who="", uid=None):
        L, said = self.light, []
        if level is not None:
            L["level"] = max(5, min(100, int(level)))
        if on is not None:
            L["on"], L["auto"] = bool(on), False
            if not on:
                L["off_at"] = None
            said.append(("Bật" if on else "Tắt") + " đèn phòng" + (f" {L['level']}%" if on else ""))
        elif level is not None:
            said.append(f"Đèn phòng {L['level']}%")
        if timer_min is not None:
            L["off_at"] = time.time() + int(timer_min) * 60 if int(timer_min) > 0 and L["on"] else None
            if L["off_at"]:
                said.append(f"tự tắt sau {int(timer_min)} phút")
        if auto_door is not None:
            L["auto_door"] = bool(auto_door)
            said.append(("Bật" if auto_door else "Tắt") + " tự sáng đèn khi mở cửa buổi tối")
        if alarm_flash is not None:
            L["alarm_flash"] = bool(alarm_flash)
            said.append(("Bật" if alarm_flash else "Tắt") + " nháy đèn khi báo động")
        self._save_state()
        if said:
            self.log(", ".join(said) + f" ({who})", uid=uid)

    def light_out(self):
        self.light_tick()
        return self.light["level"] if self.light["on"] else 0

    def light_status(self):
        out, now = self.light_out(), time.time()
        online = now - self.light_hw_seen < 15
        return {**self.light, "output": out, "supported": self.fw_has("light"), "online": online,
                "hw_level": self.light_hw if online else None, "synced": online and self.light_hw == out,
                "off_in": max(0, round(self.light["off_at"] - now)) if self.light.get("off_at") else None,
                "dark": self.is_dark()}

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
                "jobs": now - self.siren_hw_seen < 15 and bool(self.fw), "counter": self.last_ctr,
                "light": self.fw_has("light"), "quiet": self.fw_has("quiet"), "transport": self.transport}

    # ---------- viec cho board: dang ky / xoa van tay ----------
    def _expire_job(self):
        j, now = self.job, time.time()
        if not j or j["state"] in ("done", "failed"):
            return
        if j["state"] == "queued" and now - j["created"] > JOB_PICKUP_S:
            j.update(state="failed", msg="Board không nhận lệnh (offline hoặc firmware cũ)", updated=now)
        elif j["state"] == "running" and now - j["updated"] > JOB_IDLE_S:
            j.update(state="failed", msg="Board ngừng báo tiến độ", updated=now)

    def _new_job_locked(self, jtype, fid, user_id=None, label="", user_name="", rounds=1, round_=1, saved=None):
        jid = self.next_job
        self.next_job += 1
        now = time.time()
        self.job = {"id": jid, "type": jtype, "fid": int(fid), "user_id": user_id, "label": label,
                    "user_name": user_name, "state": "queued", "step": "queued", "rounds": rounds, "round": round_,
                    "saved": list(saved or []), "created": now, "updated": now,
                    "msg": STEP_VI["queued"] if round_ == 1 else ROUND_HINT.get(round_, STEP_VI["queued"])}
        return dict(self.job)

    def queue_job(self, jtype, fid, user_id=None, label="", user_name="", rounds=1):
        with self.lock:
            self._expire_job()
            if self.job and self.job["state"] in ("queued", "running"):
                raise ValueError("Board đang làm một việc khác, đợi xong đã")
            return self._new_job_locked(jtype, fid, user_id, label, user_name, rounds)

    def queue_delete(self, fid):
        """Xoa khoi cam bien: xep hang, board lam lan luot khi ranh (ke ca sau khi offline)."""
        with self.lock:
            if int(fid) not in self.delete_queue:
                self.delete_queue.append(int(fid))

    def _wire_type(self, j):
        """Ten viec gui board. Firmware 2.3+ hieu 'enroll<n>' (mau thu n / 3) de huong dan tren LCD."""
        if j["type"] == "enroll" and j.get("rounds", 1) > 1 and self.fw_has("multi"):
            return "enroll%d" % j["round"]
        return j["type"]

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
        enroll = snap["type"] == "enroll"
        who = snap["user_name"] + (f" ({snap['label']})" if snap["label"] else "")
        if snap["step"] == "fail_used":
            self.sensor_used.add(snap["fid"])
            if enroll and self._chain(snap, snap["round"], snap["saved"]):   # o co van tay cu: tu sang o khac
                return 200, "ok"
        if snap["state"] == "done" and enroll:
            if self.accounts:
                self.accounts.add_finger(snap["fid"], snap["user_id"], snap["label"])
            saved = snap["saved"] + [snap["fid"]]
            if snap["round"] < snap["rounds"] and self._chain(snap, snap["round"] + 1, saved):
                return 200, "ok"
            self.log(f"Đã thêm vân tay cho {who}: " + (f"{len(saved)} mẫu, ID {', '.join(map(str, saved))}"
                                                     if len(saved) > 1 else f"ID {saved[0]}"))
            with self.lock:
                if self.job and self.job["id"] == snap["id"]:
                    self.job.update(saved=saved, msg=f"Đã lưu {len(saved)} mẫu" if len(saved) > 1 else STEP_VI["done"])
        elif snap["state"] == "done":
            self.sensor_used.discard(snap["fid"])
            self.log(f"Đã xóa vân tay ID {snap['fid']} khỏi cảm biến")
        if snap["state"] == "failed":
            why = snap["msg"].replace("Thất bại: ", "")
            if enroll and snap["saved"]:
                msg = f"Đã lưu {len(snap['saved'])}/{snap['rounds']} mẫu (vẫn dùng được), mẫu {snap['round']} lỗi: {why}"
                with self.lock:
                    if self.job and self.job["id"] == snap["id"]:
                        self.job["msg"] = msg
                self.log(f"Thêm vân tay cho {who}: {msg}", "warn")
            else:
                self.log(f"{'Thêm' if enroll else 'Xóa'} vân tay ID {snap['fid']} thất bại: {why}", "warn")
        return 200, "ok"

    def _chain(self, snap, round_, saved):
        """Giao tiep mau thu round_ vao o trong ke tiep. False neu het o trong."""
        if not self.accounts:
            return False
        nf = self.accounts.free_fid(self.sensor_used | set(saved))
        if nf is None:
            return False
        with self.lock:
            if not self.job or self.job["id"] != snap["id"]:
                return False
            self._new_job_locked("enroll", nf, snap["user_id"], snap["label"], snap["user_name"],
                                 snap["rounds"], round_, saved)
        return True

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
        if self.alarm_code() in (ALARM_WATER, ALARM_INTRUSION) and self.silence_all():
            self.log(f"Tắt còi bằng vân tay ({owner or 'ID %d' % fid})")
        self.queue_open(f"vân tay ID {fid}" + (f" · {owner}" if owner else "") + f" (tin cậy {conf})")
        return 200, "queued"

    def downlink_digest(self):
        """Tom tat moi thu board can biet; doi -> hub danh thuc board qua MQTT (nat/door/<id>/kick)."""
        now = time.time()
        with self.lock:
            cmd = self.cmd["id"] if self.cmd and self.cmd["expires"] > now else 0
            job = self.job["id"] if self.job and self.job["state"] == "queued" else 0
            dq = len(self.delete_queue)
        return (cmd, job, dq, self.alarm_code(), self.quiet_active(), self.light_out(), bool(self.light["alarm_flash"]))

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
            if v2 and self.delete_queue and not (self.job and self.job["state"] in ("queued", "running")) \
                    and self.fw:
                self._new_job_locked("delete", self.delete_queue.pop(0))
            job = dict(self.job) if (v2 and self.job and self.job["state"] == "queued") else None
        if cmd:
            cid = cmd["id"]
            line = "open %d %s" % (cid, hmac_hex(self.key_b, "open|%s|%d" % (nonce, cid)))
        else:
            line = "none"
        if v2:
            lt, ls = q.get("lt", ""), q.get("ls", "")
            if lt.isdigit() and hmac.compare_digest(ls, hmac_hex(self.key_b, "lt|%s|%s" % (nonce, lt))):
                self.light_hw, self.light_hw_seen = int(lt), now
            code = self.alarm_code()
            quiet = 1 if (code != ALARM_TEST and self.quiet_active()) else 0
            if quiet and not self.fw_has("quiet"):
                code = ALARM_NONE                      # firmware cu khong hieu "quiet": khong gui lenh hu
            line += "\nalarm %d %s" % (code, hmac_hex(self.key_b, "alarm|%s|%d" % (nonce, code)))
            if self.fw_has("quiet"):
                line += "\nquiet %d %s" % (quiet, hmac_hex(self.key_b, "quiet|%s|%d" % (nonce, quiet)))
            if self.fw_has("light"):
                lv, fl = self.light_out(), 1 if self.light["alarm_flash"] else 0
                line += "\nlight %d %d %s" % (lv, fl, hmac_hex(self.key_b, "light|%s|%d|%d" % (nonce, lv, fl)))
            if job:
                wt = self._wire_type(job)
                msg = "job|%s|%s|%d|%d" % (nonce, wt, job["id"], job["fid"])
                line += "\njob %s %d %d %s" % (wt, job["id"], job["fid"], hmac_hex(self.key_b, msg))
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
        if self.light["auto_door"] and not self.light["on"] and self.is_dark():
            self.light.update(on=True, auto=True, off_at=time.time() + LIGHT_AUTO_S)
            self._save_state()
            self.log(f"Tự bật đèn phòng {LIGHT_AUTO_S // 60} phút vì mở cửa lúc trời tối")
        return 200, "ok"
