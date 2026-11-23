"""
Kiem thu broker Mosquitto (minh chung cho phan Server).

Chay broker RIENG cho kiem thu (container nat-mosquitto-test, cong 28831/28841/29011, du lieu tam) voi
DUNG tep cau hinh broker/mosquitto.conf va DUNG cach sinh passwd/acl cua hub, roi kiem:
  dang nhap, phan quyen topic, QoS 1, retain, nhieu client, LWT, TLS, WebSocket, khoi dong lai giu retain.
Khong dung toi broker/hub that. Ket qua in ra man hinh + ghi docs/broker-test-log.txt.

    .venv/bin/python tools/broker_test.py
"""
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import paho.mqtt.client as mqtt  # noqa: E402

from lock.mqtt_accounts import MqttAccounts, app_user  # noqa: E402

NAME = "nat-mosquitto-test"
P_MQTT, P_TLS, P_WS = 28831, 28841, 29011
LOG = []


def say(s):
    line = time.strftime("%H:%M:%S ") + s
    print(line, flush=True)
    LOG.append(line)


def sh(*a, check=True):
    return subprocess.run(a, capture_output=True, text=True, check=check)


class C:
    """Client paho dong bo hoa cho kiem thu."""
    def __init__(self, user=None, pw=None, cid=None, transport="tcp", port=P_MQTT, tls_ca=None, will=None):
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid or f"t-{os.urandom(3).hex()}",
                             transport=transport, protocol=mqtt.MQTTv311)
        if user:
            self.c.username_pw_set(user, pw)
        if tls_ca:
            self.c.tls_set(ca_certs=tls_ca, cert_reqs=ssl.CERT_REQUIRED)
        if will:
            self.c.will_set(*will)
        self.rc, self.msgs, self.suback, self.puback = None, [], None, set()
        self.ev = threading.Event()
        self.c.on_connect = lambda c, u, f, rc, p=None: (setattr(self, "rc", rc), self.ev.set())
        self.c.on_message = lambda c, u, m: self.msgs.append((m.topic, m.payload.decode(), m.qos, m.retain))
        self.c.on_subscribe = lambda c, u, mid, rcs, p=None: setattr(self, "suback", [int(getattr(r, "value", r)) for r in rcs])
        self.c.on_publish = lambda c, u, mid, rc=None, p=None: self.puback.add(mid)
        self.port = port

    def connect(self, timeout=5):
        try:
            self.c.connect("127.0.0.1", self.port, keepalive=5)
        except OSError as e:
            self.rc = f"loi socket {e}"
            return self.rc
        self.c.loop_start()
        self.ev.wait(timeout)
        return self.rc

    def sub(self, topic, qos=1):
        self.suback = None
        self.c.subscribe(topic, qos)
        for _ in range(40):
            if self.suback is not None:
                break
            time.sleep(0.05)
        return self.suback

    def pub(self, topic, payload, qos=1, retain=False):
        info = self.c.publish(topic, payload, qos=qos, retain=retain)
        info.wait_for_publish(3)
        return info.mid

    def wait_msgs(self, n=1, t=2.0):
        end = time.time() + t
        while time.time() < end and len(self.msgs) < n:
            time.sleep(0.05)
        return self.msgs

    def close(self):
        self.c.disconnect()
        self.c.loop_stop()


def rc_ok(rc):
    return rc is not None and not isinstance(rc, str) and (rc == 0 or getattr(rc, "value", None) == 0)


RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    say(("ĐẠT  " if ok else "LỖI  ") + name + (f"  [{detail}]" if detail else ""))


def start_broker(data):
    m = MqttAccounts(data)
    m.ensure()
    for u in ("bo", "khach"):
        m.app_password(u)
    users = [{"username": "bo", "role": "admin", "active": True},
             {"username": "khach", "role": "guest", "active": True},
             {"username": "het-han", "role": "member", "active": False}]
    m.app_password("het-han")
    m.write(users)
    env = dict(os.environ, NAT_DATA_DIR=data, SWG_MQTT_PORT=str(P_MQTT), NAT_MQTT_TLS_PORT=str(P_TLS),
               NAT_MQTT_WS_PORT=str(P_WS), NAT_MQTT_CONTAINER=NAME)
    subprocess.run([os.path.join(ROOT, "broker", "start.sh")], env=env, capture_output=True, check=True, cwd=ROOT)
    for _ in range(50):
        t = C("hub", m.device_password("hub"))
        if rc_ok(t.connect(1)):
            t.close()
            break
        time.sleep(0.2)
    return m


def main():
    data = tempfile.mkdtemp(prefix="nat-broker-test-")
    say(f"Broker kiem thu: container {NAME}, MQTT :{P_MQTT}, TLS :{P_TLS}, WebSocket :{P_WS}")
    m = start_broker(data)
    hub_pw, door_pw = m.device_password("hub"), m.device_password("door-01")
    bo_pw, kh_pw = m.app_password("bo"), m.app_password("khach")
    ca = os.path.join(data, "mqtt", "broker", "certs", "ca.crt")
    try:
        # 1. Xac thuc
        check("Khong mat khau (anonymous) bi tu choi", not rc_ok(C().connect()), f"rc={C().connect()}")
        check("Sai mat khau bi tu choi", not rc_ok(C("hub", "sai-mat-khau").connect()))
        check("Tai khoan app bi khoa/het han khong dang nhap duoc",
              not rc_ok(C(app_user("het-han"), m.app_password("het-han")).connect()))
        hub = C("hub", hub_pw, cid="nat-hub-test")
        check("Hub dang nhap dung mat khau", rc_ok(hub.connect()))
        bo = C(app_user("bo"), bo_pw)
        kh = C(app_user("khach"), kh_pw)
        door = C("door-01", door_pw, cid="door-01",
                 will=("nat/door/door-01/status", "offline", 1, True))
        check("App (bo, khach) + board cua dang nhap", rc_ok(bo.connect()) and rc_ok(kh.connect()) and rc_ok(door.connect()))

        # 2. Retain: hub phat trang thai giu lai, client vao sau van nhan ngay
        hub.pub("nat/state/door", '{"door":"closed"}', qos=1, retain=True)
        late = C(app_user("bo"), bo_pw)
        late.connect()
        late.sub("nat/state/door")
        got = late.wait_msgs(1)
        check("Retain: client vao sau nhan trang thai cuoi", got and got[0][3] is True and "closed" in got[0][1],
              f"nhan {got[:1]}")
        late.close()

        # 3. QoS 1: SUBACK cap QoS 1, tin den voi QoS 1, PUBACK ve nguoi gui
        hub.sub("nat/app/+/req", 1)
        sa = bo.sub("nat/app/bo/res", 1)
        check("QoS 1: broker cap QoS 1 khi dang ky", sa == [1], f"suback={sa}")
        mid = bo.pub("nat/app/bo/req", '{"id":"1","action":"ping"}', qos=1)
        hub.wait_msgs(1)
        check("QoS 1: hub nhan yeu cau cua app voi QoS 1 + PUBACK",
              any(t == "nat/app/bo/req" and q == 1 for t, _, q, _ in hub.msgs) and mid in bo.puback,
              f"tin={hub.msgs[-1:]}")

        # 4. ACL: khong ghi ho nguoi khac, khach khong xem duoc nhat ky, board khong doc trang thai nha
        n0 = len(hub.msgs)
        kh.pub("nat/app/bo/req", '{"id":"x","action":"door.open"}', qos=1)
        time.sleep(0.6)
        check("ACL: khach KHONG gui lenh duoi ten nguoi khac (nat/app/bo/req)", len(hub.msgs) == n0)
        kh.pub("nat/app/khach/req", '{"id":"2","action":"door.open"}', qos=1)
        hub.wait_msgs(n0 + 1)
        check("ACL: khach gui duoc yeu cau cua chinh minh", len(hub.msgs) == n0 + 1)
        hub.pub("nat/events", '{"text":"Mo cua"}', qos=1)
        sa_k = kh.sub("nat/events", 1)
        kh.msgs.clear()
        hub.pub("nat/events", '{"text":"Mo cua lan 2"}', qos=1)
        time.sleep(0.6)
        check("ACL: khach khong doc duoc nhat ky (nat/events)", not kh.msgs, f"suback={sa_k}")
        sa_d = door.sub("nat/state/#", 1)
        door.msgs.clear()
        hub.pub("nat/state/siren", '{"code":0}', qos=1, retain=True)
        time.sleep(0.6)
        check("ACL: board cua khong doc duoc trang thai nha", not door.msgs, f"suback={sa_d}")
        n0 = len(hub.msgs)
        hub.sub("nat/door/door-01/req/#", 1)
        bo.pub("nat/door/door-01/req/scan", "rid=1&ok=1&id=3", qos=1)
        time.sleep(0.6)
        check("ACL: app KHONG gia mao duoc board cua", len(hub.msgs) == n0)

        # 5. Nhieu client dong thoi
        many = [C(app_user("bo"), bo_pw, cid=f"app-bo-{i}") for i in range(12)]
        ok = all(rc_ok(x.connect()) for x in many)
        for x in many:
            x.sub("nat/events", 1)
            x.msgs.clear()
        hub.pub("nat/events", '{"text":"phat cho 12 client"}', qos=1)
        time.sleep(1)
        recv = sum(1 for x in many if x.msgs)
        check("12 client ket noi dong thoi deu nhan tin", ok and recv == 12, f"{recv}/12")
        for x in many:
            x.close()

        # 6. LWT: board mat dien -> broker tu bao offline (giu lai)
        hub.sub("nat/door/door-01/status", 1)
        door.pub("nat/door/door-01/status", "online combo-3.0", qos=1, retain=True)
        time.sleep(0.4)
        door.c._sock.close() if door.c._sock else None       # rut "day mang" dot ngot, khong gui DISCONNECT
        door.c.loop_stop()
        hub.msgs.clear()
        end = time.time() + 12
        while time.time() < end and not any(t.endswith("/status") and p == "offline" for t, p, _, _ in hub.msgs):
            time.sleep(0.2)
        check("LWT: board mat ket noi -> broker phat 'offline'",
              any(t.endswith("/status") and p == "offline" for t, p, _, _ in hub.msgs))

        # 7. TLS 8883 + WebSocket 9001
        t = C("hub", hub_pw, port=P_TLS, tls_ca=ca)
        check("TLS (8883): ket noi ma hoa, xac minh chung chi CA rieng", rc_ok(t.connect()))
        t.close()
        bad = C("hub", hub_pw, port=P_TLS, tls_ca=certifi_or_system())
        check("TLS: client khong tin CA cua nha thi khong ket noi duoc", not rc_ok(bad.connect(3)))
        w = C(app_user("bo"), bo_pw, transport="websockets", port=P_WS)
        okw = rc_ok(w.connect())
        if okw:
            w.sub("nat/state/door")
            okw = bool(w.wait_msgs(1))
        check("WebSocket (9001): app dang nhap + nhan retain", okw)
        w.close()

        # 8. Khoi dong lai broker: tin retain con nguyen (persistence)
        hub.close(); bo.close(); kh.close()
        sh("podman", "restart", "-t", "3", NAME)
        time.sleep(2)
        r = C(app_user("bo"), bo_pw)
        for _ in range(30):
            if rc_ok(r.connect(1)):
                break
            time.sleep(0.3)
        r.sub("nat/state/door")
        check("Persistence: khoi dong lai broker van giu trang thai retain", bool(r.wait_msgs(1, 3)))
        r.close()

        # 9. Nap lai tai khoan khong can khoi dong lai (SIGHUP)
        m2_pw = m.app_password("moi")
        m.write([{"username": "bo", "role": "admin", "active": True},
                 {"username": "khach", "role": "guest", "active": True},
                 {"username": "moi", "role": "member", "active": True}])
        sh("podman", "kill", "--signal", "HUP", NAME)
        time.sleep(1)
        check("Them tai khoan app moi: nap lai bang SIGHUP, dang nhap duoc ngay", rc_ok(C(app_user("moi"), m2_pw).connect()))
        logs = sh("podman", "logs", "--tail", "400", NAME).stdout + sh("podman", "logs", "--tail", "400", NAME).stderr
        denied = [ln for ln in logs.splitlines() if "denied" in ln.lower() or "not authorised" in ln.lower()]
        say("--- Trich nhat ky broker (podman logs): tu choi ket noi / truy cap ---")
        for ln in denied[-8:]:
            say("  " + ln.strip())
    finally:
        sh("podman", "rm", "-f", "-t", "2", NAME, check=False)
        shutil.rmtree(data, ignore_errors=True)
    n_ok = sum(ok for _, ok in RESULTS)
    say(f"KET QUA: {n_ok}/{len(RESULTS)} DAT")
    os.makedirs(os.path.join(ROOT, "docs"), exist_ok=True)
    with open(os.path.join(ROOT, "docs", "broker-test-log.txt"), "w", encoding="utf-8") as f:
        f.write("Kiem thu broker Mosquitto - Nha An Toan (tools/broker_test.py)\n" + time.strftime("%Y-%m-%d %H:%M:%S") + "\n\n")
        # khong ghi IP mang nha vao tai lieu
        f.write(re.sub(r"\b\d{1,3}(\.\d{1,3}){3}\b", "<ip>", "\n".join(LOG)) + "\n")
    return 0 if n_ok == len(RESULTS) else 1


def certifi_or_system():
    try:
        import certifi
        return certifi.where()
    except ImportError:
        return ssl.get_default_verify_paths().cafile or "/etc/ssl/certs/ca-certificates.crt"


if __name__ == "__main__":
    sys.exit(main())
