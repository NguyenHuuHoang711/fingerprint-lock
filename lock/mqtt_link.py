"""
Cau noi hub <-> broker Mosquitto.

Board cua (ESP32) noi chuyen voi hub QUA BROKER theo kieu hoi-dap, giu nguyen chu ky HMAC cua giao thuc cu:
  board -> nat/door/door-01/req/<poll|scan|ack|job>   noi dung: "rid=...&<cac truong cu>" (QoS 1)
  hub   -> nat/door/door-01/res                         noi dung: "<rid> <ma>\\n<tra loi da ky>" (QoS 1)
  hub   -> nat/door/door-01/kick                        "co viec moi" -> board hoi ngay, khong doi chu ky (QoS 0)
  board -> nat/door/door-01/status                      "online <fw>" / "offline" (retain, LWT)
Lenh mo cua / coi / den luon ky theo nonce ngau nhien do board vua tao -> phat lai tin cu khong co tac dung.

App (React Native) chi doc trang thai va gui yeu cau, hub kiem tra vai tro roi moi lam:
  hub -> nat/state/{hub,door,siren,light,water,history}  (retain, QoS 1)   hub -> nat/events (QoS 1)
  app -> nat/app/<ten>/req  {"id","action","args"}       hub -> nat/app/<ten>/res {"id","ok",...}
Broker chi cho moi tai khoan app ghi vao nat/app/<chinh-ten-minh>/req (xem data/mqtt/acl).
"""
import asyncio
import json
import logging
import time
from urllib.parse import parse_qsl

import paho.mqtt.client as mqtt

log = logging.getLogger("HubLink")


class HubLink:
    def __init__(self, svc, accounts, macc, app_action, water_fn, host, port, device="door-01"):
        self.svc, self.acc, self.macc = svc, accounts, macc
        self.app_action, self.water_fn = app_action, water_fn
        self.host, self.port, self.device = host, port, device
        self.loop = None
        self.connected = False
        self.sent = {}                 # topic -> payload da gui (chi gui lai khi doi)
        self.last_digest = None
        self.last_ev_ts = time.time()
        self.stats = {"door_req": 0, "app_req": 0, "kicks": 0, "since": time.time()}
        self.board = {"state": None, "fw": None, "ts": 0.0}
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="nat-hub", clean_session=True)
        c.username_pw_set("hub", macc.device_password("hub"))
        c.will_set("nat/state/hub", json.dumps({"online": False}), qos=1, retain=True)
        c.reconnect_delay_set(1, 10)
        c.on_connect, c.on_disconnect, c.on_message = self._on_connect, self._on_disconnect, self._on_message
        self.c = c

    # ---------------- ket noi ----------------
    def start(self, loop):
        self.loop = loop
        self.c.connect_async(self.host, self.port, keepalive=30)
        self.c.loop_start()

    def stop(self):
        try:
            self.c.publish("nat/state/hub", json.dumps({"online": False}), qos=1, retain=True)
            self.c.disconnect()
        finally:
            self.c.loop_stop()

    def _on_connect(self, client, userdata, flags, rc, properties=None):
        if rc != 0:
            log.warning("Broker tu choi hub: %s", rc)
            return
        self.connected = True
        self.sent.clear()                                   # gui lai toan bo trang thai retain
        client.subscribe([(f"nat/door/{self.device}/req/+", 1), (f"nat/door/{self.device}/status", 1),
                          ("nat/app/+/req", 1)])
        client.publish("nat/state/hub", json.dumps({"online": True, "since": time.time()}), qos=1, retain=True)
        log.info("Hub da noi broker %s:%s", self.host, self.port)

    def _on_disconnect(self, client, userdata, flags, rc, properties=None):
        self.connected = False
        log.warning("Hub mat ket noi broker (%s), tu noi lai...", rc)

    # ---------------- nhan tin ----------------
    def _on_message(self, client, userdata, msg):
        try:
            p = msg.topic.split("/")
            text = msg.payload.decode("utf-8", "replace")
            if p[1] == "door" and len(p) == 4 and p[3] == "status":
                parts = text.split()
                self.board = {"state": parts[0] if parts else None, "fw": parts[1] if len(parts) > 1 else None,
                              "ts": time.time()}
            elif p[1] == "door" and len(p) == 5 and p[3] == "req":
                self._door_request(p[4], text)
            elif p[1] == "app" and len(p) == 4 and p[3] == "req":
                self._app_request(p[2], text)
        except Exception:                                    # khong de mot tin hong lam chet vong lap
            log.exception("Loi xu ly tin %s", msg.topic)

    def _door_request(self, kind, text):
        handler = {"poll": self.svc.handle_poll, "scan": self.svc.handle_scan,
                   "ack": self.svc.handle_ack, "job": self.svc.handle_job_report}.get(kind)
        d = dict(parse_qsl(text, keep_blank_values=True))
        rid = d.pop("rid", "")
        if not handler or not rid or len(rid) > 64:
            return
        code, body = handler(d)
        self.svc.transport = "mqtt"
        self.stats["door_req"] += 1
        self.c.publish(f"nat/door/{self.device}/res", f"{rid} {code}\n{body}", qos=1)

    def _app_request(self, username, text):
        try:
            d = json.loads(text)
            rid, action, args = str(d.get("id", ""))[:40], str(d.get("action", "")), d.get("args") or {}
            if not isinstance(args, dict):
                raise ValueError
        except (ValueError, AttributeError):
            self.c.publish(f"nat/app/{username}/res", json.dumps({"ok": False, "error": "Yêu cầu không hợp lệ"}), qos=1)
            return
        self.stats["app_req"] += 1

        def run():                                          # chay tren vong lap chinh, nhu yeu cau REST
            try:
                res = self.app_action(username, action, args)
            except Exception as e:                           # noqa: BLE001
                log.exception("app action %s", action)
                res = {"ok": False, "error": f"Lỗi hub: {e.__class__.__name__}"}
            res["id"] = rid
            self.c.publish(f"nat/app/{username}/res", json.dumps(res, ensure_ascii=False), qos=1)
            self.tick(force_state=True)
        if self.loop:
            self.loop.call_soon_threadsafe(run)

    # ---------------- gui di ----------------
    def _put(self, topic, obj):
        s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        if self.sent.get(topic) != s:
            self.sent[topic] = s
            self.c.publish(topic, s, qos=1, retain=True)

    def board_online(self):
        return self.board["state"] == "online" or (time.time() - (self.svc.last_poll or 0) < 15)

    def tick(self, force_state=False):
        """Goi lien tuc tu vong lap chinh: danh thuc board khi co viec, phat trang thai khi doi."""
        if not self.connected:
            return
        svc = self.svc
        dg = svc.downlink_digest()
        if dg != self.last_digest:
            self.last_digest = dg
            self.c.publish(f"nat/door/{self.device}/kick", "1", qos=0)
            self.stats["kicks"] += 1
        st, now = svc.status(), time.time()
        dev = svc.device_info()
        self._put("nat/state/door", {
            "door": st["door"], "last_open_ts": st["last_open_ts"],
            "board": {"online": dev["online"], "fw": dev["firmware"], "transport": getattr(svc, "transport", None),
                      "link": self.board["state"]},
            "reader_ok": bool(st["reader_ago"] is not None and st["reader_ago"] < 3600)})
        sr = svc.siren_status()
        sr.pop("intrusion_left", None)
        self._put("nat/state/siren", sr)
        li = svc.light_status()
        li.pop("off_in", None)                               # app tu tinh tu off_at
        self._put("nat/state/light", li)
        self._put("nat/state/summary", {"today": st["today"]})
        evs = svc.history(30)
        new = [e for e in evs if e["ts"] > self.last_ev_ts]
        if new:
            self.last_ev_ts = new[-1]["ts"]
            for e in new:
                self.c.publish("nat/events", json.dumps(e, ensure_ascii=False), qos=1)
        if new or "nat/state/history" not in self.sent:
            self._put("nat/state/history", {"events": evs})

    def tick_water(self):
        if not self.connected or not self.water_fn:
            return
        w = self.water_fn()
        if w.get("online"):
            w = {k: v for k, v in w.items() if k != "series"} | {
                "series": {k: v[-30:] for k, v in (w.get("series") or {}).items()}}
        self._put("nat/state/water", w)

    def sync_accounts(self):
        """Ghi lai passwd/acl khi tai khoan doi; bao broker nap lai."""
        if self.macc.write(self.acc.list_users()):
            ok = self.macc.reload_broker()
            log.info("Cap nhat tai khoan broker (%s)", "da nap lai" if ok else "chua nap lai duoc")
            return True
        return False

    async def run(self):
        n = 0
        while True:
            await asyncio.sleep(0.1)
            n += 1
            try:
                self.tick()
                if n % 10 == 0:
                    self.tick_water()
                if n % 50 == 0:
                    await asyncio.get_running_loop().run_in_executor(None, self.sync_accounts)
            except Exception:                                # noqa: BLE001
                log.exception("HubLink tick")

    def info(self):
        return {"connected": self.connected, "host": self.host, "port": self.port, "board": self.board,
                **self.stats}
