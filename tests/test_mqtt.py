"""Broker Mosquitto: tai khoan/ACL sinh tu hub, cau noi HubLink (khong can broker that), lenh app qua MQTT."""
import json
import os
import tempfile

from lock.mqtt_accounts import MqttAccounts, mosq_hash, mosq_verify, app_user
from lock.mqtt_link import HubLink
from tests.test_hub import local  # noqa: F401  (fixture dung chung)

# chuoi do chinh mosquitto_passwd 2.1 sinh ra cho mat khau "testpass123"
REAL = ("$7$20000$B1GbbNhpMqQcpfaTp3SDsKD+y//sFhZTalfK/CGK9QHOpXDgTI8m3dgGoKJUTOmf32zqGlBm3LaJ7FbvOIY3tg==$"
        "k70Z9dGBZy6e0r3zJmvsvfOslN78WhjrH0B2p8+rBEMRTiR8lO+mcrII/OE6FlaiQC2rWvgBeM3L4KK3a6+5qw==")


def test_hash_compatible_with_mosquitto_passwd():
    assert mosq_verify("testpass123", REAL)
    assert not mosq_verify("sai", REAL)
    h = mosq_hash("abc")
    assert h.startswith("$7$20000$") and mosq_verify("abc", h)


def test_acl_per_role_and_inactive_excluded():
    d = tempfile.mkdtemp()
    m = MqttAccounts(d)
    for u in ("bo", "khach", "cu"):
        m.app_password(u)
    users = [{"username": "bo", "role": "admin", "active": True},
             {"username": "khach", "role": "guest", "active": True},
             {"username": "cu", "role": "member", "active": False}]
    assert m.write(users) is True
    assert m.write(users) is False                 # khong doi -> khong ghi, khong nap lai broker
    acl = open(m.acl_path).read()
    passwd = open(m.passwd_path).read()
    assert "user app.bo\ntopic read nat/state/#\ntopic read nat/events" in acl
    kh = acl.split("user app.khach\n")[1].split("\n\n")[0]
    assert "nat/state/door" in kh and "nat/events" not in kh and "nat/state/#" not in kh
    assert "topic write nat/app/khach/req" in kh
    assert "app.cu" not in acl and "app.cu:" not in passwd     # bi khoa: khong dang nhap broker
    assert passwd.count(":$7$") == 5                            # hub, door-01, water-01, bo, khach
    assert oct(os.stat(m.creds_path).st_mode)[-3:] == "600"
    assert "creds" not in os.listdir(m.broker_dir)              # container chi thay passwd/acl/certs


class FakeClient:
    def __init__(self):
        self.out = []

    def publish(self, topic, payload, qos=0, retain=False):
        self.out.append((topic, payload, qos, retain))


def _link(svc, acc):
    m = MqttAccounts(tempfile.mkdtemp())
    link = HubLink(svc, acc, m, lambda *a: {"ok": True}, None, "127.0.0.1", 1)
    link.c = FakeClient()
    link.connected = True
    return link


def test_door_rpc_over_mqtt_reuses_signed_protocol(local):
    from server.routes import hub as nat
    from tests.test_hub import H, KB
    link = _link(nat.svc, nat.acc)
    nonce = "n" + os.urandom(4).hex()
    link._door_request("poll", f"rid={nonce}&v=2&fw=combo-3.0&nonce={nonce}&sig={H(KB, 'poll|' + nonce)}")
    topic, payload, qos, _ = link.c.out[-1]
    assert topic == "nat/door/door-01/res" and qos == 1
    head, body = payload.split("\n", 1)
    assert head == f"{nonce} 200" and body.startswith("none")
    assert nat.svc.transport == "mqtt"
    link._door_request("poll", "rid=x&nonce=abc&sig=gia")
    assert link.c.out[-1][1].startswith("x 401")
    n = len(link.c.out)
    link._door_request("poll", "nonce=abc")                    # thieu rid: bo qua
    assert len(link.c.out) == n


def test_kick_when_command_queued_and_states_retained(local):
    from server.routes import hub as nat
    link = _link(nat.svc, nat.acc)
    link.tick()
    link.c.out.clear()
    link.tick()
    assert not any(t.endswith("/kick") for t, *_ in link.c.out)      # khong doi -> khong danh thuc
    assert not link.c.out                                            # trang thai khong doi -> khong gui lai
    nat.svc.queue_open("kiem thu")
    link.tick()
    topics = [t for t, *_ in link.c.out]
    assert "nat/door/door-01/kick" in topics
    retained = {t: p for t, p, q, r in link.c.out if r}
    assert "nat/state/history" in retained and json.loads(retained["nat/state/history"])["events"]
    nat.svc.cmd = None


def test_app_action_roles(local, login):
    from server.routes import hub as nat
    login(local)
    local.post("/api/admin/users", json={"username": "khach1", "name": "Khách", "role": "guest",
                                         "password": "guest-pass-123"}, headers={"X-Nat": "1"})
    assert nat.app_action("khach1", "door.open", {})["ok"]
    nat.svc.cmd = None
    r = nat.app_action("khach1", "light.set", {"on": True})
    assert not r["ok"] and "quyền" in r["error"]
    assert not nat.app_action("khong-co", "ping", {})["ok"]
    assert nat.app_action("admin", "light.set", {"on": True, "level": 30})["result"]["output"] == 30
    assert not nat.app_action("admin", "light.set", {"level": 300})["ok"]
    assert not nat.app_action("admin", "rm -rf", {})["ok"]
    nat.app_action("admin", "light.set", {"on": False})


def test_app_login_needs_broker(local, login):
    r = local.post("/api/app/login", json={"username": "admin", "password": "admin-pass-123"}, headers={"X-Nat": "1"})
    assert r.status_code == 503                     # che do broker nhung san: khong cap tai khoan MQTT
