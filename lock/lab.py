"""
Lab mo phong Nha An Toan.

Moi lan chay, lab dung mot "nha ao" rieng: LockService + Accounts voi khoa ngau nhien va thu muc tam, mot
board cua ao (VirtualBoard) noi dung giao thuc nhu firmware esp32_combo (kiem chu ky cua hub, bo dem
chong phat lai, LCD, relay, coi, cam bien AS608 voi cac o luu van tay), va khi can thi mot day chuyen nuoc
rieng (simulator + detector + rule engine + DB tam).

Lab KHONG BAO GIO cham vao board/relay/coi that hay du lieu that: khong dung data/config.json, khong goi
LockService cua hub dang chay. Moi kich ban tra ve tung buoc + ket qua kiem tra (DAT / HONG).
"""
import hashlib
import hmac
import json
import os
import secrets
import shutil
import tempfile
import time
import traceback

from lock.accounts import RANK, Accounts
from lock.service import ALARM_VI, LockService

FW = "lab-virtual"


def _h(key: bytes, msg: str) -> str:
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


class VirtualBoard:
    """Board cua ao: lam dung nhung gi firmware lam, ke ca tu choi lenh sai chu ky."""

    def __init__(self, house, v2=True):
        self.h, self.v2 = house, v2
        self.ka, self.kb = house.ka, house.kb
        self.ctr = 0
        self.lcd = ("Nha An Toan", "San sang")
        self.relay = False
        self.siren = 0
        self.slots = {}            # o cam bien -> ten ngon tay ao
        self.last_job = 0
        self.online = True
        self.fw = FW
        self.light = 0             # do sang den phong ao 0..100
        self.flash = False
        self.quiet = False

    @property
    def buzzer(self):
        """Coi ao co KEU that khong."""
        return self.siren != 0 and not self.quiet

    # ---- cam bien ao ----
    def search(self, finger):
        for slot, name in self.slots.items():
            if name == finger:
                return slot
        return None

    # ---- giao thuc ----
    def _next(self):
        self.ctr += 1
        return self.ctr

    def scan(self, finger, conf=95, forge=False, ctr=None):
        """Dat ngon tay 'finger' len cam bien ao. Tra ve (http code, text)."""
        slot = self.search(finger)
        ok = "1" if slot and conf >= 50 else "0"
        fid = slot or 0
        if slot and conf < 50:
            self.lcd = (f"Gan khop ID {slot}", f"Tin cay thap {conf}")
        c = self._next() if ctr is None else ctr
        sig = _h(b"khoa-gia" if forge else self.ka, f"scan|{ok}|{fid}|{conf if slot else 0}|{c}")
        code, text = self.h.svc.handle_scan({"ok": ok, "id": str(fid), "conf": str(conf if slot else 0),
                                             "ctr": str(c), "sig": sig})
        if code == 409 and text.startswith("replay "):
            self.ctr = int(text.split()[1])            # firmware tu dong bo lai bo dem
        if ok == "1" and text == "queued":
            self.lcd = ("Van tay hop le", "Dang mo cua...")
        elif ok == "0" and not (slot and conf < 50):
            self.lcd = ("Khong hop le", "")
        return code, text

    def report(self, jid, step):
        c = self._next()
        return self.h.svc.handle_job_report({"job": str(jid), "step": step, "ctr": str(c),
                                             "sig": _h(self.ka, f"job|{jid}|{step}|{c}")})

    def poll(self, finger_for_job=None):
        """Mot vong poll. Thuc hien lenh mo / coi / viec ma hub giao (neu chu ky dung)."""
        if not self.online:
            return None
        nonce = secrets.token_hex(6)
        q = {"nonce": nonce, "sig": _h(self.kb, "poll|" + nonce)}
        if self.v2:
            q.update(v="2", fw=self.fw, lt=str(self.light), ls=_h(self.kb, f"lt|{nonce}|{self.light}"))
        code, text = self.h.svc.handle_poll(q)
        if code != 200:
            return text
        lines = text.split("\n")
        first = lines[0].split()
        self.relay = False
        if first[0] == "open" and first[2] == _h(self.kb, f"open|{nonce}|{first[1]}"):
            self.relay = True
            self.lcd = ("Cua da mo", "")
            self.h.svc.handle_ack({"cmd": first[1], "nonce": nonce, "sig": _h(self.kb, f"ack|{nonce}|{first[1]}")})
        for ln in lines[1:]:
            p = ln.split()
            if p[0] == "alarm" and p[2] == _h(self.kb, f"alarm|{nonce}|{p[1]}"):
                self.siren = int(p[1])
                if self.siren == 1:
                    self.lcd = ("BAO DONG NUOC!", "Xem app/khoa van")
                elif self.siren == 2:
                    self.lcd = ("CANH BAO", "DOT NHAP!")
                elif self.siren == 3:
                    self.lcd = ("Thu coi bao dong", "")
            elif p[0] == "quiet" and p[2] == _h(self.kb, f"quiet|{nonce}|{p[1]}"):
                self.quiet = p[1] == "1"
            elif p[0] == "light" and p[3] == _h(self.kb, f"light|{nonce}|{p[1]}|{p[2]}"):
                self.light, self.flash = int(p[1]), p[2] == "1"
            elif p[0] == "job" and p[4] == _h(self.kb, f"job|{nonce}|{p[1]}|{p[2]}|{p[3]}"):
                jid, fid = int(p[2]), int(p[3])
                if jid > self.last_job:
                    self.last_job = jid
                    self._run_job(p[1], jid, fid, finger_for_job)
        return text

    def poll_job(self, finger, max_polls=8):
        """Poll lien tiep cho toi khi viec cua hub xong (them 3 mau = 3 viec noi nhau)."""
        for _ in range(max_polls):
            self.poll(finger_for_job=finger)
            j = self.h.svc.job_status()
            if not j or j["state"] in ("done", "failed"):
                return j
        return self.h.svc.job_status()

    def _run_job(self, jtype, jid, fid, finger):
        self.report(jid, "start")
        if jtype == "delete":
            self.slots.pop(fid, None)
            self.lcd = ("Da xoa van tay", f"ID {fid}")
            self.report(jid, "deleted")
            return
        if fid in self.slots:                          # khong ghi de o da co van tay
            self.lcd = (f"O ID {fid} da co", "van tay cu")
            self.report(jid, "fail_used")
            return
        for step, lcd in (("place1", ("Them van tay", f"ID {fid}: dat ngon")), ("lift", ("Tot! Nhac ngon", "tay ra")),
                          ("place2", ("Dat lai CUNG", "ngon tay do"))):
            self.lcd = lcd
            self.report(jid, step)
            if finger is None:                         # khong ai dat tay
                self.report(jid, "fail_timeout")
                self.lcd = ("Het thoi gian", "")
                return
        self.slots[fid] = finger
        self.lcd = ("Da luu van tay", f"ID {fid}")
        self.report(jid, "done")


class House:
    """Mot nha ao hoan toan tach biet."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="nat-lab-")
        self.ka, self.kb = secrets.token_hex(16).encode(), secrets.token_hex(16).encode()
        cfg = {"reader_key": self.ka.decode(), "lock_key": self.kb.decode(), "web_pin": secrets.token_hex(8),
               "allowed_ids": [], "allow_open_via_tunnel": True, "allow_admin_via_tunnel": False}
        path = os.path.join(self.dir, "config.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        self.acc = Accounts(os.path.join(self.dir, "hub.db"))
        self.svc = LockService(path, os.path.join(self.dir, "events.jsonl"), accounts=self.acc, quiet=True)
        self.board = VirtualBoard(self)
        self.water = None
        self.steps = []
        self.users = {}

    # ---- ghi lai buoc ----
    def snap(self):
        b = self.board
        return {"lcd": list(b.lcd), "relay": b.relay, "siren": b.siren, "siren_vi": ALARM_VI.get(b.siren, "?"),
                "buzzer": b.buzzer, "light": b.light}

    def do(self, text):
        self.steps.append({"kind": "do", "text": text, **self.snap()})

    def check(self, ok, text, got=None):
        self.steps.append({"kind": "check", "ok": bool(ok), "text": text,
                           "got": None if got is None else str(got)[:160], **self.snap()})
        return ok

    def last_log(self):
        return self.svc.events[-1]["text"] if self.svc.events else ""

    # ---- tien ich ----
    def person(self, username, name, role="member", **kw):
        u = self.acc.create_user(username, name, role, "lab-" + secrets.token_hex(6), **kw)
        self.users[username] = u
        return u

    def give_finger(self, username, finger, slot):
        """Gan san mot ngon tay (nhu da dang ky qua Serial roi gan ID trong app)."""
        self.board.slots[slot] = finger
        self.acc.add_finger(slot, self.users[username]["id"], finger)

    def water_pipeline(self):
        if self.water is None:
            from core.anomaly_detector import WaterAnomalyDetector
            from core.database import WaterDatabase
            from core.rule_engine import WaterRuleEngine
            from simulator.water_simulator import WaterSimulator
            sim = WaterSimulator(publish_interval=1.0)
            det = WaterAnomalyDetector()
            re_ = WaterRuleEngine(WaterDatabase(os.path.join(self.dir, "water.db")))
            self.water = (sim, det, re_)
            self.svc.water_alarm = lambda: re_.state.alarm_active and not re_.state.alarm_muted
        return self.water

    def run_water(self, scenario, seconds=30):
        sim, det, re_ = self.water_pipeline()
        sim.scenario_mgr.activate_scenario(scenario)
        ev = None
        for _ in range(seconds):                       # moi vong = 1 giay mo phong, chay ngay khong cho
            pkt = sim.generate_packet()
            ev, pkt = det.evaluate(pkt)
            re_.process_evaluation(ev, pkt)
        return ev, re_.state

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


# ---------------- kich ban ----------------
SCENARIOS = []


def scenario(sid, name, group, desc):
    def deco(fn):
        SCENARIOS.append({"id": sid, "name": name, "group": group, "desc": desc, "fn": fn})
        return fn
    return deco


@scenario("open_ok", "Vân tay đúng mở cửa", "Cửa", "Người có vân tay hợp lệ đặt tay, hub ra lệnh, relay mở, lịch sử ghi tên.")
def s_open_ok(h):
    h.person("me", "Mẹ")
    h.give_finger("me", "ngón trỏ của Mẹ", 5)
    h.do("Mẹ đặt ngón trỏ lên cảm biến")
    code, text = h.board.scan("ngón trỏ của Mẹ")
    h.check(text == "queued", "Hub chấp nhận và xếp lệnh mở", text)
    h.board.poll()
    h.check(h.board.relay, "Board nhận lệnh mở có chữ ký đúng, relay đóng mạch")
    h.check("Mẹ" in " ".join(e["text"] for e in h.svc.events), "Lịch sử ghi tên người mở", h.svc.events[-2]["text"])
    h.board.poll()
    h.check(not h.board.relay, "Lệnh chỉ chạy một lần, vòng poll sau relay nhả")


@scenario("unknown", "Vân tay lạ bị từ chối", "Cửa", "Một ngón tay không có trên cảm biến.")
def s_unknown(h):
    h.do("Người lạ đặt tay")
    code, text = h.board.scan("ngón tay người lạ")
    h.check(text == "denied", "Hub từ chối", text)
    h.board.poll()
    h.check(not h.board.relay, "Relay không mở")


@scenario("low_conf", "Khớp nhưng độ tin cậy thấp", "Cửa",
          "Ngón đúng nhưng đặt lệch: cảm biến tìm thấy với điểm thấp. Hub phải ghi rõ lý do, không ghi chung 'không khớp'.")
def s_low_conf(h):
    h.person("bo", "Bố")
    h.give_finger("bo", "ngón cái của Bố", 3)
    h.do("Bố đặt lệch ngón cái (điểm 35)")
    code, text = h.board.scan("ngón cái của Bố", conf=35)
    h.check(text == "denied", "Không mở khi điểm dưới ngưỡng", text)
    h.check("tin cậy thấp" in h.last_log() and "ID 3" in h.last_log(), "Lịch sử nói rõ: gần khớp ID 3, tin cậy thấp",
            h.last_log())
    h.do("Bố đặt lại cho ngay ngắn (điểm 90)")
    code, text = h.board.scan("ngón cái của Bố", conf=90)
    h.board.poll()
    h.check(h.board.relay, "Lần sau mở bình thường")


@scenario("locked_user", "Tài khoản bị khóa không mở được", "Cửa", "Quản trị khóa tài khoản: vân tay người đó hết tác dụng ngay.")
def s_locked(h):
    u = h.person("minh", "Minh")
    h.give_finger("minh", "ngón trỏ của Minh", 7)
    h.acc.update_user(u["id"], disabled=True)
    h.do("Quản trị khóa tài khoản Minh, Minh đặt tay")
    code, text = h.board.scan("ngón trỏ của Minh")
    h.check(text == "denied", "Hub từ chối", text)
    h.check("bị khóa" in h.last_log(), "Lịch sử ghi lý do: tài khoản đang bị khóa", h.last_log())


@scenario("guest_expired", "Khách hết hạn không mở được", "Cửa", "Khách được mở tới một thời điểm, quá giờ là hết.")
def s_guest(h):
    u = h.person("khach", "Cô Lan", role="guest", valid_until=time.time() + 3600)
    h.give_finger("khach", "ngón của Cô Lan", 9)
    h.do("Cô Lan đặt tay khi còn hạn")
    h.board.scan("ngón của Cô Lan")
    h.board.poll()
    h.check(h.board.relay, "Còn hạn: mở được")
    h.acc.update_user(u["id"], valid_until=time.time() - 1)
    h.do("Hết hạn, Cô Lan đặt tay lần nữa")
    code, text = h.board.scan("ngón của Cô Lan")
    h.board.poll()
    h.check(text == "denied" and not h.board.relay, "Hết hạn: bị từ chối", text)
    h.check("hết hạn" in h.last_log(), "Lịch sử ghi lý do: đã hết hạn", h.last_log())


@scenario("intrusion", "5 lần sai → còi đột nhập", "Cửa", "Ai đó thử liên tục: sau 5 lần sai trong 2 phút còi trên board cửa hú.")
def s_intrusion(h):
    for i in range(4):
        h.board.scan("ngón tay lạ %d" % i)
    h.board.poll()
    h.do("4 lần sai")
    h.check(h.board.siren == 0, "Chưa hú sau 4 lần", h.board.siren)
    h.board.scan("ngón tay lạ 5")
    h.board.poll()
    h.do("Lần sai thứ 5")
    h.check(h.board.siren == 2, "Còi hú mã 2 (nghi đột nhập)", h.board.siren)
    h.check(any(e["kind"] == "warn" and "đột nhập" in e["text"] for e in h.svc.events), "Có cảnh báo trong lịch sử")
    h.svc.silence_intrusion()
    h.board.poll()
    h.do("Chủ nhà bấm Tắt còi trên app")
    h.check(h.board.siren == 0, "Còi im", h.board.siren)


@scenario("replay", "Phát lại tin cũ bị chặn", "An toàn", "Kẻ gian ghi lại gói tin quét hợp lệ rồi gửi lại.")
def s_replay(h):
    h.person("me", "Mẹ")
    h.give_finger("me", "ngón của Mẹ", 5)
    h.board.scan("ngón của Mẹ")
    h.board.poll()
    old = h.board.ctr
    h.do("Gửi lại gói tin cũ (bộ đếm %d)" % old)
    code, text = h.board.scan("ngón của Mẹ", ctr=old)
    h.board.poll()
    h.check(code == 409 and not h.board.relay, "Hub từ chối tin trùng bộ đếm (409), cửa không mở", f"{code} {text}")
    code, text = h.board.scan("ngón của Mẹ")
    h.check(text == "queued", "Board thật tự đồng bộ bộ đếm, lần quét sau vẫn chạy", text)


@scenario("forged", "Tin giả mạo chữ ký", "An toàn", "Thiết bị lạ trong mạng gửi tin 'vân tay hợp lệ' với khóa sai.")
def s_forged(h):
    h.person("me", "Mẹ")
    h.give_finger("me", "ngón của Mẹ", 5)
    code, text = h.board.scan("ngón của Mẹ", forge=True)
    h.board.poll()
    h.check(code == 401 and not h.board.relay, "Hub từ chối (401), cửa không mở", f"{code} {text}")
    h.check(any("giả mạo" in e["text"] for e in h.svc.events), "Có cảnh báo giả mạo trong lịch sử")


@scenario("cmd_expiry", "Lệnh mở quá hạn khi board mất mạng", "An toàn",
          "Bấm mở trên app lúc board mất WiFi: lệnh tự hủy sau 8 giây, board có mạng lại cũng không mở bất ngờ.")
def s_expiry(h):
    h.board.online = False
    h.svc.queue_open("Bố, từ xa qua app")
    h.do("Bố bấm mở cửa lúc board mất mạng")
    h.svc.cmd["expires"] = time.time() - 1             # gia lap 8 giay troi qua
    h.board.online = True
    h.board.poll()
    h.do("10 giây sau board có mạng lại")
    h.check(not h.board.relay, "Cửa KHÔNG tự mở")


@scenario("enroll_app", "Thêm vân tay từ app", "Vân tay", "Quản trị bấm Thêm vân tay, người đó làm theo LCD, xong là mở được.")
def s_enroll(h):
    u = h.person("me", "Mẹ")
    h.board.poll()
    job = h.svc.queue_job("enroll", h.acc.free_fid(h.svc.sensor_used), u["id"], "trỏ phải", "Mẹ", rounds=1)
    h.do("Quản trị bấm Thêm vân tay cho Mẹ (bắt đầu ở ô ID %d)" % job["fid"])
    j = h.board.poll_job("ngón trỏ phải của Mẹ")
    h.check(j["state"] == "done", "Board làm đủ các bước, hub báo đã lưu", j["msg"])
    mine = [f["fid"] for f in h.acc.list_fingers() if f["user_id"] == u["id"]]
    h.check(len(mine) == 1, "Firmware cũ / board ảo mặc định: 1 mẫu", mine)
    h.board.scan("ngón trỏ phải của Mẹ")
    h.board.poll()
    h.check(h.board.relay, "Mẹ mở cửa được bằng ngón vừa thêm")


@scenario("enroll_timeout", "Thêm vân tay nhưng không ai đặt tay", "Vân tay", "Bấm thêm rồi bỏ đi: board hết giờ, app báo thất bại.")
def s_enroll_timeout(h):
    u = h.person("me", "Mẹ")
    h.board.poll()
    h.svc.queue_job("enroll", 4, u["id"], "", "Mẹ")
    h.board.poll(finger_for_job=None)
    j = h.svc.job_status()
    h.check(j["state"] == "failed" and "hết thời gian" in j["msg"], "App báo hết thời gian", j["msg"])
    h.check(not h.acc.list_fingers(), "Không gán vân tay nửa vời")


@scenario("enroll_occupied", "Không ghi đè vân tay cũ", "Vân tay",
          "Ô hub chọn đã có vân tay đăng ký qua Serial: board từ chối ghi đè, hub tự chuyển sang ô trống kế tiếp.")
def s_occupied(h):
    u = h.person("me", "Mẹ")
    h.board.slots[1] = "vân tay cũ không rõ chủ"
    h.board.slots[2] = "vân tay cũ khác"
    h.board.poll()
    fid = h.acc.free_fid(h.svc.sensor_used)
    h.svc.queue_job("enroll", fid, u["id"], "", "Mẹ", rounds=3)
    h.do("Hub chọn ô ID %d (trên cảm biến ô 1 và 2 đã có vân tay cũ)" % fid)
    j = h.board.poll_job("ngón của Mẹ")
    h.check(h.board.slots[1] == "vân tay cũ không rõ chủ" and h.board.slots[2] == "vân tay cũ khác",
            "Vân tay cũ còn nguyên")
    mine = sorted(f["fid"] for f in h.acc.list_fingers() if f["user_id"] == u["id"])
    h.check(j["state"] == "done" and mine == [3, 4, 5], "Hub tự bỏ qua ô có sẵn, lưu 3 mẫu vào ô 3, 4, 5", mine)


@scenario("enroll_three", "Mỗi ngón lưu 3 mẫu", "Vân tay",
          "Thêm một ngón = 3 lần đặt ở 3 tư thế (giữa, lệch trái, lệch phải), quét khớp mẫu nào cũng mở. "
          "Mẫu sau lỗi thì giữ các mẫu đã lưu.")
def s_three(h):
    u = h.person("me", "Mẹ")
    h.board.poll()
    h.svc.queue_job("enroll", h.acc.free_fid(), u["id"], "trỏ phải", "Mẹ", rounds=3)
    h.board.poll(finger_for_job="trỏ phải của Mẹ")
    j = h.svc.job_status()
    h.check(j["round"] == 2 and "TRÁI" in j["msg"], "Xong mẫu 1, app nhắc mẫu 2: lệch sang trái", j["msg"])
    j = h.board.poll_job("trỏ phải của Mẹ")
    mine = [f["fid"] for f in h.acc.list_fingers() if f["user_id"] == u["id"]]
    h.check(j["state"] == "done" and len(mine) == 3, "Lưu đủ 3 mẫu cho Mẹ", mine)
    h.check("3 mẫu" in h.last_log(), "Lịch sử ghi gọn một dòng", h.last_log())
    h.board.slots = {s: ("trỏ phải của Mẹ (lệch)" if s == mine[1] else n) for s, n in h.board.slots.items()}
    h.board.scan("trỏ phải của Mẹ (lệch)")
    h.board.poll()
    h.check(h.board.relay, "Đặt lệch vẫn khớp mẫu thứ 2, cửa mở")
    u2 = h.person("minh", "Minh")
    h.svc.queue_job("enroll", h.acc.free_fid(), u2["id"], "", "Minh", rounds=3)
    h.board.poll(finger_for_job="ngón của Minh")
    j = h.board.poll_job(None)                          # Minh bo di sau mau 1
    mine2 = [f["fid"] for f in h.acc.list_fingers() if f["user_id"] == u2["id"]]
    h.check(j["state"] == "failed" and len(mine2) == 1 and "vẫn dùng được" in j["msg"],
            "Bỏ dở sau mẫu 1: giữ 1 mẫu, app nói rõ", j["msg"])


@scenario("delete_finger", "Xóa vân tay khi board mất mạng", "Vân tay",
          "Xóa trên app phải thu hồi quyền mở ngay, board có mạng lại thì tự xóa khỏi cảm biến.")
def s_delete(h):
    u = h.person("minh", "Minh")
    h.give_finger("minh", "ngón của Minh", 6)
    h.board.online = False
    h.acc.remove_finger(6)
    h.svc.queue_delete(6)
    h.do("Quản trị xóa vân tay ID 6 lúc board mất mạng")
    h.board.online = True
    code, text = h.board.scan("ngón của Minh")
    h.check(text == "denied", "Minh đặt tay ngay sau đó: bị từ chối", text)
    h.board.poll()
    h.check(6 not in h.board.slots, "Board có mạng lại, tự xóa ID 6 khỏi cảm biến")


@scenario("old_firmware", "Board firmware cũ (v1)", "Thiết bị", "Board chưa nạp lại: vẫn mở cửa được, nhưng không có còi và không thêm vân tay từ app.")
def s_oldfw(h):
    h.board.v2 = False
    h.person("me", "Mẹ")
    h.give_finger("me", "ngón của Mẹ", 5)
    h.board.scan("ngón của Mẹ")
    text = h.board.poll()
    h.check(h.board.relay and "\n" not in text, "Mở cửa vẫn chạy, hub trả đúng 1 dòng kiểu cũ", text.split()[0])
    h.check(not h.svc.device_info()["jobs"], "Hub biết board không thêm vân tay từ app được")
    h.check(not h.svc.siren_status()["hw_online"], "App báo board chưa có còi")


@scenario("water_electric", "Rò điện → khóa van + còi cửa hú", "Nước + cửa",
          "Mô phỏng rò điện vào nước: van tự đóng, còi trên board cửa hú mã 1, tắt còi thì im.")
def s_water_elec(h):
    ev, st = h.run_water("normal", 10)
    h.board.poll()
    h.check(ev.status.value == "NORMAL" and h.board.siren == 0, "Nước bình thường, còi im", ev.status.value)
    ev, st = h.run_water("electrical_leak", 15)
    h.board.poll()
    h.do("Cảm biến phát hiện dòng rò")
    h.check(ev.status.value == "ELECTRICAL HAZARD", "Hệ nước kết luận: nguy hiểm rò điện", ev.status.value)
    h.check(st.valve_state == "CLOSED", "Van tự đóng", st.valve_state)
    h.check(h.board.siren == 1, "Còi trên board cửa hú mã 1 (nước)", h.board.siren)
    h.water[2].set_alarm_mute(True)
    h.board.poll()
    h.do("Bấm Tắt còi")
    h.check(h.board.siren == 0, "Còi im", h.board.siren)


@scenario("water_contam", "Nước nhiễm bẩn → khóa van, giữ mẫu", "Nước + cửa",
          "Mô phỏng nhiễm hóa chất: van khóa, bình lấy mẫu tự giữ nước để kiểm nghiệm.")
def s_water_contam(h):
    h.run_water("normal", 10)
    ev, st = h.run_water("mixed_contamination", 40)
    h.board.poll()
    h.do("Nước đổi chất lượng")
    h.check(ev.status.value in ("SUSPECTED CONTAMINATION", "ABNORMAL"), "Hệ nước phát hiện bất thường", ev.status.value)
    h.check(st.valve_state == "CLOSED", "Van đóng", st.valve_state)
    h.check(st.sample_preserved, "Đã giữ mẫu nước", st.sample_preserved)


@scenario("siren_priority", "Ưu tiên còi khi nhiều việc cùng lúc", "Nước + cửa",
          "Thử còi > nước nguy hiểm > nghi đột nhập: board luôn kêu đúng kiểu quan trọng nhất.")
def s_priority(h):
    flags = {"water": False}
    h.svc.water_alarm = lambda: flags["water"]
    for i in range(5):
        h.board.scan("lạ %d" % i)
    h.board.poll()
    h.check(h.board.siren == 2, "Chỉ đột nhập: mã 2", h.board.siren)
    flags["water"] = True
    h.board.poll()
    h.check(h.board.siren == 1, "Thêm báo nước: nước được ưu tiên (mã 1)", h.board.siren)
    h.svc.test_siren()
    h.board.poll()
    h.check(h.board.siren == 3, "Đang thử còi: mã 3", h.board.siren)


@scenario("roles", "Phân quyền tài khoản", "An toàn", "Khách chỉ mở cửa, thành viên điều khiển, chỉ quản trị đổi cấu hình.")
def s_roles(h):
    from server.routes.hub import required_role
    cases = [("guest", "POST", "/api/lock/open", True), ("guest", "GET", "/api/water", False),
             ("guest", "GET", "/api/history", False), ("member", "POST", "/api/water/valve", True),
             ("member", "POST", "/api/siren/mute", True), ("member", "POST", "/api/admin/users", False),
             ("member", "POST", "/api/water/scenario", False), ("admin", "POST", "/api/admin/fingers/enroll", True)]
    vi = {"guest": "Khách", "member": "Thành viên", "admin": "Quản trị"}
    for role, m, path, allowed in cases:
        got = RANK[role] >= RANK[required_role(m, path)]
        h.check(got == allowed, f"{vi[role]} {'được' if allowed else 'không được'} {m} {path}",
                "được" if got else "bị chặn")


@scenario("light_remote", "Bật tắt đèn phòng từ xa", "Đèn",
          "Bấm trên app: board nhận lệnh có chữ ký, đèn sáng đúng độ sáng, hub nhận được xác nhận từ board.")
def s_light(h):
    h.board.poll()
    h.svc.set_light(on=True, level=70, who="Mẹ, từ xa")
    h.board.poll()
    h.do("Mẹ bật đèn 70% từ xa")
    h.check(h.board.light == 70, "Đèn trên board sáng 70%", h.board.light)
    h.board.poll()
    h.check(h.svc.light_status()["synced"], "Hub nhận xác nhận đèn đã bật thật")
    h.svc.set_light(level=20, who="Mẹ")
    h.board.poll()
    h.check(h.board.light == 20, "Kéo thanh độ sáng: đèn dịu còn 20%", h.board.light)
    h.svc.set_light(on=False, who="Mẹ")
    h.board.poll()
    h.check(h.board.light == 0, "Tắt: đèn tắt", h.board.light)


@scenario("light_timer", "Hẹn giờ tắt đèn", "Đèn", "Bật đèn kèm 'tự tắt sau 15 phút': hết giờ đèn tự tắt, lịch sử ghi lại.")
def s_light_timer(h):
    h.svc.set_light(on=True, level=60, timer_min=15, who="Bố")
    h.board.poll()
    h.check(h.board.light == 60 and h.svc.light_status()["off_in"] > 800, "Đèn sáng, còn ~15 phút", h.svc.light_status()["off_in"])
    h.svc.light["off_at"] = time.time() - 1                # gia lap 15 phut troi qua
    h.board.poll()
    h.do("15 phút sau")
    h.check(h.board.light == 0, "Đèn tự tắt", h.board.light)
    h.check("hẹn giờ" in h.last_log(), "Lịch sử ghi: tự tắt theo hẹn giờ", h.last_log())


@scenario("light_auto_door", "Mở cửa buổi tối thì đèn tự sáng", "Đèn",
          "Tối về mở cửa bằng vân tay: đèn phòng tự bật 3 phút. Ban ngày thì không.")
def s_light_door(h):
    h.person("me", "Mẹ")
    h.give_finger("me", "ngón của Mẹ", 5)
    h.svc.is_dark = lambda: False
    h.board.scan("ngón của Mẹ")
    h.board.poll()
    h.board.poll()
    h.do("Mở cửa lúc ban ngày")
    h.check(h.board.light == 0, "Ban ngày: đèn không bật", h.board.light)
    h.svc.is_dark = lambda: True
    h.board.scan("ngón của Mẹ")
    h.board.poll()
    h.board.poll()
    h.do("Mở cửa lúc 19 giờ")
    h.check(h.board.light > 0, "Buổi tối: đèn tự sáng", h.board.light)
    h.check(170 <= (h.svc.light_status()["off_in"] or 0) <= 180, "Tự tắt sau 3 phút", h.svc.light_status()["off_in"])
    h.svc.set_light(auto_door=False, on=False, who="Mẹ")
    h.board.scan("ngón của Mẹ")
    h.board.poll()
    h.board.poll()
    h.check(h.board.light == 0, "Tắt tính năng này thì đèn không tự bật nữa", h.board.light)


@scenario("light_flash", "Đèn nháy khi báo động", "Đèn", "Còi hú thì board được phép nháy đèn phòng; tắt tùy chọn thì không.")
def s_light_flash(h):
    h.board.poll()
    h.check(h.board.flash, "Mặc định: được nháy khi báo động")
    h.svc.set_light(alarm_flash=False, who="Bố")
    h.board.poll()
    h.check(not h.board.flash, "Tắt tùy chọn: board không nháy")


@scenario("quiet_mode", "Chế độ im lặng", "Còi",
          "Bật im lặng 1 giờ: có đột nhập thì board vẫn báo trên LCD/app nhưng còi không kêu. Thử còi vẫn kêu.")
def s_quiet(h):
    h.svc.set_quiet(60, "Bố")
    for i in range(5):
        h.board.scan("lạ %d" % i)
    h.board.poll()
    h.do("Đang im lặng, có 5 lần vân tay sai")
    h.check(h.board.siren == 2, "Board vẫn biết đang báo đột nhập (LCD, LED)", h.board.siren)
    h.check(not h.board.buzzer, "Nhưng còi KHÔNG kêu")
    h.check(h.svc.siren_status()["active"] and not h.svc.siren_status()["sounding"], "App: đang báo, còi im")
    h.svc.silence_intrusion()
    h.svc.test_siren()
    h.board.poll()
    h.check(h.board.buzzer, "Bấm Thử còi trong lúc im lặng: vẫn kêu để kiểm tra")
    h.svc.test_until = 0
    h.svc.set_quiet(0, "Bố")
    for i in range(5):
        h.board.scan("lạ nữa %d" % i)
    h.board.poll()
    h.check(h.board.buzzer, "Bật lại còi: lần báo sau kêu bình thường")


@scenario("quiet_expires", "Im lặng tự hết hạn", "Còi", "Im lặng 15 phút: hết 15 phút còi hoạt động lại, không bị quên tắt mãi.")
def s_quiet_exp(h):
    h.svc.set_quiet(15, "Mẹ")
    h.check(h.svc.quiet_active(), "Đang im lặng")
    h.svc.quiet_until = time.time() - 1
    for i in range(5):
        h.board.scan("lạ %d" % i)
    h.board.poll()
    h.do("15 phút sau có đột nhập")
    h.check(h.board.buzzer, "Còi kêu lại bình thường")


@scenario("quiet_old_fw", "Im lặng với firmware cũ", "Còi", "Board 2.2 chưa hiểu lệnh 'quiet': hub không gửi lệnh hú, nên vẫn im.")
def s_quiet_old(h):
    h.board.fw = "combo-2.2"
    h.svc.set_quiet(-1, "Bố")
    for i in range(5):
        h.board.scan("lạ %d" % i)
    h.board.poll()
    h.check(h.board.siren == 0 and not h.board.buzzer, "Board cũ: không nhận lệnh hú", h.board.siren)
    h.check(h.svc.siren_status()["active"], "App vẫn báo đang có đột nhập")


@scenario("finger_silence", "Tắt còi bằng vân tay", "Còi",
          "Còi đang hú (nước hoặc đột nhập): người nhà quét vân tay hợp lệ là còi im, cửa vẫn mở.")
def s_finger(h):
    h.person("me", "Mẹ")
    h.give_finger("me", "ngón của Mẹ", 5)
    for i in range(5):
        h.board.scan("lạ %d" % i)
    h.board.poll()
    h.check(h.board.buzzer, "Còi đột nhập đang hú")
    h.board.scan("ngón của Mẹ")
    h.board.poll()
    h.do("Mẹ về quét vân tay")
    h.check(not h.board.buzzer and h.board.relay, "Còi im và cửa mở")
    h.check(any("Tắt còi bằng vân tay" in e["text"] for e in h.svc.events), "Lịch sử ghi ai tắt còi")
    flags = {"on": True}
    h.svc.water_alarm = lambda: flags["on"]
    h.svc.water_mute = lambda: (flags.update(on=False) or True)
    h.board.poll()
    h.check(h.board.siren == 1, "Báo nước đang hú")
    h.board.scan("ngón của Mẹ")
    h.board.poll()
    h.check(h.board.siren == 0, "Quét vân tay: tắt tiếng báo nước", h.board.siren)
    h.board.scan("ngón tay lạ")
    h.check(not any("lạ" in e["text"] and "Tắt còi" in e["text"] for e in h.svc.events), "Người lạ không tắt được")


def list_scenarios():
    return [{k: s[k] for k in ("id", "name", "group", "desc")} for s in SCENARIOS]


def run(sid):
    s = next((x for x in SCENARIOS if x["id"] == sid), None)
    if not s:
        raise KeyError(sid)
    h = House()
    t0 = time.time()
    err = None
    try:
        s["fn"](h)
    except Exception as e:                             # loi trong kich ban = HONG, kem ly do
        err = f"{type(e).__name__}: {e}"
        h.steps.append({"kind": "check", "ok": False, "text": "Kịch bản bị lỗi", "got": err, **h.snap()})
        traceback.print_exc()
    finally:
        h.close()
    checks = [x for x in h.steps if x["kind"] == "check"]
    return {"id": sid, "name": s["name"], "group": s["group"], "desc": s["desc"],
            "passed": bool(checks) and all(x["ok"] for x in checks), "checks": len(checks),
            "failed": sum(1 for x in checks if not x["ok"]), "steps": h.steps,
            "ms": round((time.time() - t0) * 1000), "error": err}


def run_all():
    res = [run(s["id"]) for s in SCENARIOS]
    return {"results": res, "passed": sum(r["passed"] for r in res), "total": len(res), "ts": time.time()}
