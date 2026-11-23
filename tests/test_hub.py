"""
Test hub Nha An Toan: giao thuc ESP32 cua, PIN, quyen LAN/tunnel, coi dung chung voi module nuoc.
"""
import hashlib
import hmac
import json
import os
import time

import pytest
from fastapi.testclient import TestClient

from server.app import app
from server.routes import hub as nat

CFG = json.load(open(os.environ["NAT_CONFIG"]))
PIN = CFG["web_pin"]
KA, KB = CFG["reader_key"].encode(), CFG["lock_key"].encode()
TUN = {"Cf-Ray": "abc", "Cf-Connecting-Ip": "203.0.113.9"}


def H(k, m):
    return hmac.new(k, m.encode(), hashlib.sha256).hexdigest()


@pytest.fixture
def lan():
    with TestClient(app, client=("192.168.1.50", 40000)) as c:
        yield c


@pytest.fixture
def local():
    """Ket noi tu 127.0.0.1 - khi co header Cloudflare thi duoc coi la qua tunnel."""
    with TestClient(app, client=("127.0.0.1", 40001)) as c:
        yield c


@pytest.fixture(autouse=True)
def reset():
    nat._fails.clear()
    nat._blocked.clear()
    yield
    if nat.svc:
        nat.svc.silence_intrusion()


_ctr = [1000]


def scan(c, ok, fid, conf=80, ctr=None, key=KA):
    if ctr is None:
        _ctr[0] += 1
        ctr = _ctr[0]
    o = "1" if ok else "0"
    return c.post("/scan", data={"ok": o, "id": fid, "conf": conf, "ctr": ctr,
                                 "sig": H(key, f"scan|{o}|{fid}|{conf}|{ctr}")})


def poll(c, v2=False, headers=None):
    nonce = os.urandom(6).hex()
    q = {"nonce": nonce, "sig": H(KB, "poll|" + nonce)}
    if v2:
        q["v"] = "2"
    return nonce, c.get("/poll", params=q, headers=headers or {})


# ---------------- giao thuc thiet bi ----------------
def test_full_open_flow(lan):
    assert scan(lan, True, 3).text == "queued"
    nonce, r = poll(lan)
    kind, cid, sig = r.text.split()
    assert kind == "open" and sig == H(KB, f"open|{nonce}|{cid}")
    a = lan.post("/ack", data={"cmd": cid, "nonce": nonce, "sig": H(KB, f"ack|{nonce}|{cid}")})
    assert a.text == "ok"
    assert poll(lan)[1].text == "none"
    st = lan.get("/api/lock/status", headers={"X-Pin": PIN}).json()
    assert st["door"] == "open"


def test_denied_ids_and_bad_signature(lan):
    assert scan(lan, True, 9).text == "denied"          # khong trong danh sach
    assert scan(lan, False, 0).text == "denied"         # van tay la
    assert scan(lan, True, 3, key=b"sai").status_code == 401
    assert poll(lan)[1].text == "none"


def test_replay_is_rejected_with_counter_hint(lan):
    scan(lan, False, 0, ctr=5000)
    r = scan(lan, True, 3, ctr=4000)
    assert r.status_code == 409 and r.text == "replay 5000"
    _ctr[0] = 5000


def test_poll_v1_has_no_alarm_line_v2_is_signed(lan):
    _, r1 = poll(lan)
    assert "\n" not in r1.text
    nonce, r2 = poll(lan, v2=True)
    first, second = r2.text.split("\n")
    _, code, sig = second.split()
    assert first == "none" and code == "0" and sig == H(KB, f"alarm|{nonce}|0")


# ---------------- PIN ----------------
def test_api_needs_pin_and_locks_out_per_ip(lan, local):
    assert lan.get("/api/water").status_code == 401                             # khong PIN = 1 lan sai
    for _ in range(3):
        assert lan.get("/api/water", headers={"X-Pin": "sai"}).status_code == 401
    assert lan.get("/api/water", headers={"X-Pin": "sai"}).status_code == 401   # lan thu 5 -> khoa
    assert lan.get("/api/water", headers={"X-Pin": PIN}).status_code == 429     # dung PIN van bi khoa
    assert local.get("/api/water", headers={"X-Pin": PIN}).status_code == 200   # IP khac khong anh huong


# ---------------- tunnel ----------------
def test_tunnel_blocks_device_paths_and_docs(local):
    assert poll(local, headers=TUN)[1].status_code == 404
    assert local.post("/scan", data={}, headers=TUN).status_code == 404
    assert local.get("/docs", headers=TUN).status_code == 404
    assert poll(local)[1].status_code == 200          # cung may, khong qua tunnel -> la thiet bi hop le


def test_tunnel_control_allowed_admin_denied(local):
    h = {**TUN, "X-Pin": PIN}
    st = local.get("/api/lock/status", headers=h).json()
    assert st["remote"] is True and st["can_open"] is True and st["can_admin"] is False
    assert local.post("/api/lock/open", headers=h).status_code == 200
    assert local.post("/api/water/valve", data={"action": "OPEN", "mode": "AUTO"}, headers=h).status_code == 200
    assert local.post("/api/siren/mute", headers=h).status_code == 200
    for path in ("/api/lock/allowed", "/api/water/scenario", "/api/siren/test", "/api/scenarios/activate",
                 "/api/baseline/reset", "/api/actuators/sample/trigger"):
        assert local.post(path, headers=h).status_code == 403, path
    assert local.post("/api/khong-ton-tai", headers=h).status_code == 403


def test_cloudflare_header_from_lan_peer_is_treated_as_remote(lan):
    # vd hub chay trong Docker: cloudflared khong den tu 127.0.0.1 nhung van phai bi coi la tu xa
    assert poll(lan, headers=TUN)[1].status_code == 404
    assert lan.post("/api/lock/allowed", data={"ids": "3"}, headers={**TUN, "X-Pin": PIN}).status_code == 403
    # va khong the doi Cf-Connecting-Ip de ne khoa PIN
    for i in range(5):
        lan.get("/api/water", headers={"X-Pin": "sai", "Cf-Ray": "x", "Cf-Connecting-Ip": f"10.9.9.{i}"})
    assert lan.get("/api/water", headers={"X-Pin": PIN}).status_code == 429


def test_allowed_ids_validation(lan):
    h = {"X-Pin": PIN}
    assert lan.post("/api/lock/allowed", data={"ids": ""}, headers=h).status_code == 400
    assert lan.post("/api/lock/allowed", data={"ids": "0,200"}, headers=h).status_code == 400
    assert lan.post("/api/lock/allowed", data={"ids": "3,5"}, headers=h).json() == {"allowed": [3, 5]}
    assert lan.post("/api/lock/allowed", data={"ids": "3"}, headers=h).status_code == 200


# ---------------- coi dung chung ----------------
def _alarm(c):
    nonce, r = poll(c, v2=True)
    _, code, sig = r.text.split("\n")[1].split()
    assert sig == H(KB, f"alarm|{nonce}|{code}")
    return int(code)


def test_water_alarm_drives_door_board_siren(lan):
    re_ = nat.services["rule_engine"]
    re_.state.alarm_muted = False
    re_.state.alarm_active = True                    # he thong nuoc dang bao dong
    try:
        assert _alarm(lan) == 1
        st = lan.get("/api/lock/status", headers={"X-Pin": PIN}).json()["siren"]
        assert st["active"] and st["hw_online"]
        assert lan.post("/api/siren/mute", headers={"X-Pin": PIN}).status_code == 200
        assert re_.state.alarm_muted is True
        assert _alarm(lan) == 0
    finally:
        re_.set_alarm_mute(False)
        re_.state.alarm_active = False


def test_intrusion_after_repeated_wrong_fingers(lan):
    for _ in range(5):
        scan(lan, False, 0)
    assert _alarm(lan) == 2
    lan.post("/api/siren/mute", headers={"X-Pin": PIN})
    assert _alarm(lan) == 0


def test_siren_test_is_short(lan):
    assert lan.post("/api/siren/test", headers={"X-Pin": PIN}).status_code == 200
    assert _alarm(lan) == 3
    nat.svc.test_until = time.time() - 1
    assert _alarm(lan) == 0


# ---------------- app ----------------
def test_app_shell_served(lan):
    r = lan.get("/")
    assert r.status_code == 200 and "Nhà An Toàn" in r.text and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert lan.get("/manifest.json").json()["short_name"] == "Nhà An Toàn"
    assert lan.get("/static/icon-192.png").status_code == 200
    w = lan.get("/api/water", headers={"X-Pin": PIN}).json()
    assert "online" in w and w["simulated"] is True
