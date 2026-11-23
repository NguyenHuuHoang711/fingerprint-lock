"""
Kiem thu dau-cuoi qua broker: app dang nhap -> nhan tai khoan MQTT -> gui lenh mo cua -> board ao (noi MQTT
nhu ESP32 that) nhan lenh da ky -> bao da mo -> app thay trang thai cap nhat.

    .venv/bin/python tools/mqtt_e2e.py --hub http://127.0.0.1:8099 --user bo --password ... \
        --config <config.json cua hub do> --data <thu muc data cua hub do>
Board ao dung khoa cua hub trong config.json, mat khau MQTT door-01 trong data/mqtt/creds.json.
"""
import argparse
import hashlib
import hmac
import json
import os
import sys
import threading
import time
import urllib.request
from urllib.parse import urlencode, urlparse

import paho.mqtt.client as mqtt


def H(key, msg):
    return hmac.new(key.encode(), msg.encode(), hashlib.sha256).hexdigest()


class VirtualDoor:
    """Board cua ao noi qua MQTT, lam dung nhu firmware combo-3.x."""
    def __init__(self, host, port, password, reader_key, lock_key, dev="door-01"):
        self.kb, self.ka, self.dev = lock_key, reader_key, dev
        self.res, self.kicks, self.opened = {}, 0, []
        self.ev = threading.Event()
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=dev)
        c.username_pw_set(dev, password)
        c.will_set(f"nat/door/{dev}/status", "offline", 1, True)
        c.on_connect = self._conn
        c.on_message = self._msg
        c.connect(host, port, 15)
        c.loop_start()
        self.c = c
        self.ctr = int(time.time())

    def _conn(self, c, u, f, rc, p=None):
        c.subscribe([(f"nat/door/{self.dev}/res", 1), (f"nat/door/{self.dev}/kick", 0)])
        c.publish(f"nat/door/{self.dev}/status", "online virtual-3.0", 1, True)

    def _msg(self, c, u, m):
        if m.topic.endswith("/kick"):
            self.kicks += 1
            return
        head, _, body = m.payload.decode().partition("\n")
        rid, code = head.split()
        self.res[rid] = (int(code), body)
        self.ev.set()

    def rpc(self, kind, fields, rid, timeout=3):
        self.c.publish(f"nat/door/{self.dev}/req/{kind}", urlencode({"rid": rid, **fields}), 1)
        end = time.time() + timeout
        while time.time() < end:
            if rid in self.res:
                return self.res.pop(rid)
            time.sleep(0.02)
        return None, None

    def poll(self, lt=0):
        nonce = os.urandom(8).hex()
        r = self.rpc("poll", {"v": "2", "fw": "combo-3.0", "nonce": nonce, "sig": H(self.kb, "poll|" + nonce),
                              "lt": str(lt), "ls": H(self.kb, f"lt|{nonce}|{lt}")}, nonce)
        code, body = r
        if code != 200:
            return code, body
        first = body.split("\n")[0]
        if first.startswith("open "):
            _, cid, sig = first.split()
            if sig == H(self.kb, f"open|{nonce}|{cid}"):
                self.opened.append(int(cid))
                self.rpc("ack", {"cmd": cid, "nonce": nonce, "sig": H(self.kb, f"ack|{nonce}|{cid}")}, "a" + nonce)
        return code, body

    def scan(self, ok, fid, conf=90):
        self.ctr += 1
        f = {"ok": "1" if ok else "0", "id": str(fid), "conf": str(conf), "ctr": str(self.ctr)}
        f["sig"] = H(self.ka, f"scan|{f['ok']}|{fid}|{conf}|{self.ctr}")
        return self.rpc("scan", f, "s%d" % self.ctr)


class App:
    def __init__(self, hub, user, password):
        req = urllib.request.Request(hub + "/api/app/login", data=json.dumps({"username": user, "password": password}).encode(),
                                     headers={"Content-Type": "application/json", "X-Nat": "1"})
        self.login = json.load(urllib.request.urlopen(req, timeout=10))
        mq = self.login["mqtt"]
        u = urlparse(mq["url"])
        self.state, self.res = {}, {}
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=mq["client_id"] + os.urandom(3).hex(),
                        transport="websockets")
        c.username_pw_set(mq["username"], mq["password"])
        c.on_connect = lambda c, *_: c.subscribe([("nat/state/#", 1), (mq["topics"]["res"], 1)])
        c.on_message = self._msg
        c.connect(u.hostname, u.port, 15)
        c.loop_start()
        self.c, self.mq = c, mq

    def _msg(self, c, u, m):
        d = json.loads(m.payload)
        if m.topic.startswith("nat/state/"):
            self.state[m.topic[10:]] = d
        else:
            self.res[d.get("id")] = d

    def call(self, action, args=None, timeout=4):
        rid = os.urandom(4).hex()
        self.c.publish(self.mq["topics"]["req"], json.dumps({"id": rid, "action": action, "args": args or {}}), 1)
        end = time.time() + timeout
        while time.time() < end:
            if rid in self.res:
                return self.res.pop(rid)
            time.sleep(0.02)
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hub", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", default=os.getenv("NAT_E2E_PASSWORD"))
    ap.add_argument("--config", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--mqtt-port", type=int, default=1883)
    a = ap.parse_args()
    cfg = json.load(open(a.config))
    creds = json.load(open(os.path.join(a.data, "mqtt", "creds.json")))
    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print(("ĐẠT  " if ok else "LỖI  ") + name + (f"  [{detail}]" if detail else ""), flush=True)

    door = VirtualDoor("127.0.0.1", a.mqtt_port, creds["devices"]["door-01"], cfg["reader_key"], cfg["lock_key"])
    time.sleep(0.5)
    code, body = door.poll()
    check("Board ao hoi hub qua MQTT, tra loi da ky", code == 200 and body.startswith("none"), body.split("\n")[0])
    app = App(a.hub, a.user, a.password)
    check("App dang nhap -> nhan tai khoan MQTT rieng", app.mq["username"] == "app." + a.user, app.mq["url"])
    time.sleep(1.2)
    check("App nhan trang thai retain (door, siren, light, water)",
          all(k in app.state for k in ("door", "siren", "light", "water")), ",".join(sorted(app.state)))
    k0 = door.kicks
    t0 = time.time()
    r = app.call("door.open")
    check("App gui lenh mo cua, hub chap nhan", r and r.get("ok"), str(r))
    for _ in range(50):
        if door.kicks > k0:
            break
        time.sleep(0.02)
    check("Hub danh thuc board ngay (kick)", door.kicks > k0, f"{(time.time() - t0) * 1000:.0f} ms")
    door.poll()
    check("Board nhan lenh mo cua co chu ky dung + bao da mo", bool(door.opened), f"lenh #{door.opened[-1] if door.opened else '-'}, "
          f"{(time.time() - t0) * 1000:.0f} ms tu luc bam")
    time.sleep(0.8)
    check("App thay cua dang mo (trang thai cap nhat qua broker)", app.state.get("door", {}).get("door") == "open")
    r = app.call("light.set", {"on": True, "level": 40})
    check("App bat den 40%", r and r.get("ok") and r["result"]["output"] == 40)
    code, body = door.poll()
    check("Board nhan lenh den da ky", "\nlight 40 " in body)
    r = app.call("light.set", {"level": 500})
    check("Hub tu choi gia tri sai (do sang 500)", r and not r.get("ok"), r and r.get("error"))
    r = app.call("khong.co")
    check("Hub tu choi lenh la", r and not r.get("ok"))
    app.call("light.set", {"on": False})
    st, body = door.scan(False, 0)
    check("Board bao van tay sai qua MQTT", st == 200, body)
    replay = door.rpc("scan", {"ok": "1", "id": "3", "conf": "90", "ctr": "1", "sig": "gia"}, "replay1")
    check("Tin quet gia mao/sai chu ky bi tu choi", replay[0] in (401, 409), str(replay))
    door.c.loop_stop()
    door.c._sock.close() if door.c._sock else None
    time.sleep(1)
    print(f"KET QUA: {sum(results)}/{len(results)} DAT")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
