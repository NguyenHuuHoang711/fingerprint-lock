"""
Test hub Nha An Toan: dang nhap + vai tro, giao thuc ESP32 cua, them/xoa van tay tu app, quyen LAN/tunnel,
coi dung chung voi module nuoc.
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
KA, KB = CFG["reader_key"].encode(), CFG["lock_key"].encode()
TUN = {"Cf-Ray": "abc", "Cf-Connecting-Ip": "203.0.113.9"}
NAT = {"X-Nat": "1"}


def H(k, m):
    return hmac.new(k, m.encode(), hashlib.sha256).hexdigest()


def client_at(ip):
    return TestClient(app, client=(ip, 40000), headers=NAT)


@pytest.fixture
def lan(login):
    """Quan tri vien dang nhap tu mot may trong mang nha."""
    with client_at("192.168.1.50") as c:
        yield login(c)


@pytest.fixture
def local(login):
    """Quan tri vien dang nhap tu 127.0.0.1; them header Cloudflare = truy cap qua tunnel."""
    with client_at("127.0.0.1") as c:
        yield login(c)


@pytest.fixture
def anon():
    with client_at("192.168.1.77") as c:
        yield c


@pytest.fixture(autouse=True)
def reset():
    nat._fails.clear()
    nat._blocked.clear()
    yield
    if nat.svc:
        nat.svc.silence_intrusion()
        nat.svc.cancel_job()


_ctr = [1000]


def nxt():
    _ctr[0] = max(_ctr[0], nat.svc.last_ctr if nat.svc else 0) + 1
    return _ctr[0]


def scan(c, ok, fid, conf=80, ctr=None, key=KA):
    ctr = nxt() if ctr is None else ctr
    o = "1" if ok else "0"
    return c.post("/scan", data={"ok": o, "id": fid, "conf": conf, "ctr": ctr,
                                 "sig": H(key, f"scan|{o}|{fid}|{conf}|{ctr}")})


def poll(c, v2=False, headers=None, fw="combo-test", lt=None):
    nonce = os.urandom(6).hex()
    q = {"nonce": nonce, "sig": H(KB, "poll|" + nonce)}
    if v2:
        q.update(v="2", fw=fw)
    if lt is not None:
        q.update(lt=str(lt), ls=H(KB, f"lt|{nonce}|{lt}"))
    return nonce, c.get("/poll", params=q, headers=headers or {})


def lines(r):
    return {ln.split()[0]: ln.split() for ln in r.text.split("\n")}


def report(c, job, step, key=KA):
    ctr = nxt()
    return c.post("/job", data={"job": job, "step": step, "ctr": ctr, "sig": H(key, f"job|{job}|{step}|{ctr}")})


def make_user(c, username, role="member", **kw):
    r = c.post("/api/admin/users", json={"username": username, "name": username.title(), "role": role,
                                         "password": "pass-" + username + "-1", **kw})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------- dang nhap ----------------
def test_api_requires_login_and_csrf_header(anon, lan):
    assert anon.get("/api/water").status_code == 401
    assert anon.get("/api/auth/state").json()["user"] is None
    assert lan.get("/api/water").status_code == 200
    with TestClient(app, client=("192.168.1.50", 40000)) as raw:      # khong co X-Nat
        raw.cookies = lan.cookies
        assert raw.post("/api/lock/open").status_code == 403


def test_setup_only_once(anon, lan):
    r = anon.post("/api/auth/setup", json={"code": CFG["web_pin"], "username": "hacker", "password": "x" * 10})
    assert r.status_code == 409


def test_login_lockout_per_ip(lan):
    with client_at("192.168.1.66") as bad:
        for _ in range(5):
            assert bad.post("/api/auth/login", json={"username": "admin", "password": "sai"}).status_code == 401
        assert bad.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"}).status_code == 429
    assert lan.get("/api/auth/me").status_code == 200          # nguoi khac khong anh huong


def test_logout_and_password_change(lan, login):
    make_user(lan, "lan")
    with client_at("192.168.1.80") as c:
        login(c, "lan", "pass-lan-1")
        assert c.post("/api/auth/password", json={"old": "sai", "new": "moi-moi-123"}).status_code == 401
        assert c.post("/api/auth/password", json={"old": "pass-lan-1", "new": "ngan"}).status_code == 400
        assert c.post("/api/auth/password", json={"old": "pass-lan-1", "new": "moi-moi-123"}).status_code == 200
        assert c.get("/api/auth/me").status_code == 200          # phien moi duoc cap lai
        assert c.post("/api/auth/logout").status_code == 200
        assert c.get("/api/auth/me").status_code == 401
        login(c, "lan", "moi-moi-123")


# ---------------- vai tro ----------------
def test_roles(lan, login):
    make_user(lan, "member1")
    make_user(lan, "guest1", role="guest")
    with client_at("192.168.1.81") as m:
        login(m, "member1", "pass-member1-1")
        assert m.get("/api/water").status_code == 200
        assert m.post("/api/lock/open").status_code == 200
        assert m.post("/api/siren/mute").status_code == 200
        assert m.get("/api/admin/users").status_code == 403
        assert m.post("/api/water/scenario", data={"id": "normal"}).status_code == 403
    with client_at("192.168.1.82") as g:
        login(g, "guest1", "pass-guest1-1")
        st = g.get("/api/lock/status").json()
        assert st["me"]["role"] == "guest" and st["events"] == []
        assert g.post("/api/lock/open").status_code == 200
        assert g.get("/api/water").status_code == 403
        assert g.get("/api/history").status_code == 403


def test_expired_guest_and_disabled_user(lan, login):
    u = make_user(lan, "khach", role="guest", valid_until=time.time() + 3600)
    with client_at("192.168.1.83") as g:
        login(g, "khach", "pass-khach-1")
        assert lan.post(f"/api/admin/users/{u['id']}", json={"valid_until": time.time() - 1}).status_code == 200
        assert g.get("/api/lock/status").status_code == 401      # het han -> mat phien ngay
        r = g.post("/api/auth/login", json={"username": "khach", "password": "pass-khach-1"})
        assert r.status_code == 401


def test_last_admin_is_protected(lan):
    me = lan.get("/api/auth/me").json()
    assert lan.post(f"/api/admin/users/{me['id']}", json={"role": "member"}).status_code == 400
    assert lan.post(f"/api/admin/users/{me['id']}/delete").status_code == 400


# ---------------- giao thuc thiet bi ----------------
def test_full_open_flow_with_owner_name(lan):
    assert scan(lan, True, 3).text == "queued"                  # ID 3: tu allowed_ids cu -> gan cho admin
    nonce, r = poll(lan)
    kind, cid, sig = r.text.split()
    assert kind == "open" and sig == H(KB, f"open|{nonce}|{cid}")
    assert lan.post("/ack", data={"cmd": cid, "nonce": nonce, "sig": H(KB, f"ack|{nonce}|{cid}")}).text == "ok"
    assert poll(lan)[1].text == "none"
    st = lan.get("/api/lock/status").json()
    assert st["door"] == "open"
    assert any("Quản trị" in e["text"] for e in st["events"] if e["kind"] == "open")


def test_denied_and_bad_signature(lan):
    assert scan(lan, True, 9).text == "denied"
    assert scan(lan, False, 0).text == "denied"
    assert scan(lan, True, 3, key=b"sai").status_code == 401


def test_replay_is_rejected_with_counter_hint(lan):
    base = nxt() + 100
    scan(lan, False, 0, ctr=base)
    r = scan(lan, True, 3, ctr=base - 50)
    assert r.status_code == 409 and r.text == f"replay {base}"
    _ctr[0] = base


def test_poll_v1_plain_v2_signed(lan):
    _, r1 = poll(lan)
    assert "\n" not in r1.text
    nonce, r2 = poll(lan, v2=True)
    ln = lines(r2)
    assert ln["none"] and ln["alarm"][1] == "0" and ln["alarm"][2] == H(KB, f"alarm|{nonce}|0")
    assert lan.get("/api/admin/devices").json()["door"]["firmware"] == "combo-test"


# ---------------- them / xoa van tay tu app ----------------
def test_enroll_finger_from_app(lan, login):
    u = make_user(lan, "bo1")
    poll(lan, v2=True)                                           # board v2 online
    r = lan.post("/api/admin/fingers/enroll", json={"user_id": u["id"], "label": "Ngón trỏ phải", "fid": 12})
    assert r.status_code == 200, r.text
    job = r.json()["id"]
    assert lan.post("/api/admin/fingers/enroll", json={"user_id": u["id"]}).status_code == 409   # dang ban
    nonce, pr = poll(lan, v2=True)
    j = lines(pr)["job"]
    assert j[1:4] == ["enroll", str(job), "12"] and j[4] == H(KB, f"job|{nonce}|enroll|{job}|12")
    assert report(lan, job, "start").text == "ok"
    assert "job" not in lines(poll(lan, v2=True)[1])           # da nhan -> khong gui lai
    assert report(lan, job, "place1").text == "ok"
    assert lan.get("/api/admin/fingers/job").json()["job"]["msg"] == "Đặt ngón tay lên cảm biến"
    assert report(lan, job, "x", key=b"sai").status_code == 400
    assert report(lan, job, "place2", key=b"sai").status_code == 401
    assert scan(lan, True, 12).text == "denied"                 # chua xong -> chua mo
    for s in ("lift", "place2", "done"):
        assert report(lan, job, s).text == "ok"
    fs = {f["fid"]: f for f in lan.get("/api/admin/fingers").json()["fingers"]}
    assert fs[12]["name"] == "Bo1" and fs[12]["label"] == "Ngón trỏ phải"
    assert scan(lan, True, 12).text == "queued"
    poll(lan)                                                    # lay lenh mo cho sach

    # xoa: quyen bi thu hoi ngay, board nhan viec xoa khoi cam bien
    d = lan.post("/api/admin/fingers/12/delete").json()
    assert d["removed"] == 1 and d["sensor_delete_queued"] is True
    assert scan(lan, True, 12).text == "denied"
    j2 = lines(poll(lan, v2=True)[1])["job"]
    assert j2[1] == "delete" and j2[3] == "12"
    assert report(lan, int(j2[2]), "deleted").text == "ok"


def test_enroll_failure_and_board_without_v2(lan):
    u = make_user(lan, "me1")
    nat.svc.siren_hw_seen = 0                                    # board cu / offline
    assert lan.post("/api/admin/fingers/enroll", json={"user_id": u["id"]}).status_code == 409
    poll(lan, v2=True)
    job = lan.post("/api/admin/fingers/enroll", json={"user_id": u["id"]}).json()["id"]
    report(lan, job, "start")
    report(lan, job, "fail_mismatch")
    j = lan.get("/api/admin/fingers/job").json()["job"]
    assert j["state"] == "failed" and "không khớp" in j["msg"]


def test_assign_existing_id_and_user_delete_revokes(lan):
    u = make_user(lan, "cu1")
    assert lan.post("/api/admin/fingers/assign", json={"fid": 20, "user_id": u["id"]}).status_code == 200
    assert scan(lan, True, 20).text == "queued"
    poll(lan)
    assert lan.post(f"/api/admin/users/{u['id']}/delete").json()["revoked_fingers"] == [20]
    assert scan(lan, True, 20).text == "denied"


# ---------------- tunnel ----------------
def test_tunnel_blocks_device_paths_and_docs(local):
    assert poll(local, headers=TUN)[1].status_code == 404
    assert local.post("/job", data={}, headers=TUN).status_code == 404
    assert local.get("/docs", headers=TUN).status_code == 404
    assert poll(local)[1].status_code == 200


def test_tunnel_control_allowed_admin_denied(local):
    st = local.get("/api/lock/status", headers=TUN).json()
    assert st["remote"] is True and st["can_open"] is True and st["can_admin"] is False
    assert local.post("/api/lock/open", headers=TUN).status_code == 200
    assert local.post("/api/water/valve", data={"action": "OPEN", "mode": "AUTO"}, headers=TUN).status_code == 200
    assert local.post("/api/siren/mute", headers=TUN).status_code == 200
    assert local.post("/api/auth/sessions/revoke", json={"sid": "x"}, headers=TUN).status_code == 200
    for path in ("/api/admin/users", "/api/admin/fingers/enroll", "/api/water/scenario", "/api/siren/test",
                 "/api/scenarios/activate", "/api/baseline/reset"):
        assert local.post(path, json={}, headers=TUN).status_code == 403, path
    assert local.post("/api/auth/setup", json={}, headers=TUN).status_code in (403, 409)


def test_cloudflare_header_from_lan_peer_is_remote(lan):
    assert poll(lan, headers=TUN)[1].status_code == 404
    assert lan.post("/api/admin/users", json={}, headers=TUN).status_code == 403
    with client_at("192.168.1.90") as bad:                     # doi Cf-Connecting-Ip khong ne duoc khoa
        for i in range(5):
            bad.post("/api/auth/login", json={"username": "admin", "password": "sai"},
                     headers={"Cf-Ray": "x", "Cf-Connecting-Ip": f"10.9.9.{i}"})
        assert bad.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"}).status_code == 429


# ---------------- coi dung chung ----------------
def _alarm(c):
    nonce, r = poll(c, v2=True)
    a = lines(r)["alarm"]
    assert a[2] == H(KB, f"alarm|{nonce}|{a[1]}")
    return int(a[1])


def test_water_alarm_drives_door_board_siren(lan):
    re_ = nat.services["rule_engine"]
    re_.state.alarm_muted = False
    re_.state.alarm_active = True
    try:
        assert _alarm(lan) == 1
        st = lan.get("/api/lock/status").json()["siren"]
        assert st["active"] and st["hw_online"]
        assert lan.post("/api/siren/mute").status_code == 200
        assert re_.state.alarm_muted is True and _alarm(lan) == 0
    finally:
        re_.set_alarm_mute(False)
        re_.state.alarm_active = False


def test_intrusion_after_repeated_wrong_fingers(lan):
    for _ in range(5):
        scan(lan, False, 0)
    assert _alarm(lan) == 2
    lan.post("/api/siren/mute")
    assert _alarm(lan) == 0


def test_siren_test_is_short(lan):
    assert lan.post("/api/siren/test").status_code == 200
    assert _alarm(lan) == 3
    nat.svc.test_until = time.time() - 1
    assert _alarm(lan) == 0


# ---------------- app ----------------
def test_app_shell_served(anon, lan):
    r = anon.get("/")
    assert r.status_code == 200 and "Nhà An Toàn" in r.text and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert anon.get("/manifest.json").json()["short_name"] == "Nhà An Toàn"
    assert anon.get("/static/icon-192.png").status_code == 200
    w = lan.get("/api/water").json()
    assert "online" in w and w["simulated"] is True


def test_enroll_never_overwrites_unknown_sensor_slot(lan):
    u = make_user(lan, "slot")
    poll(lan, v2=True)
    first = lan.get("/api/admin/fingers").json()["next_free"]
    job = lan.post("/api/admin/fingers/enroll", json={"user_id": u["id"]}).json()
    assert job["fid"] == first
    poll(lan, v2=True)
    report(lan, job["id"], "start")
    report(lan, job["id"], "fail_used")                       # o tren cam bien da co van tay cu
    j = lan.get("/api/admin/fingers/job").json()["job"]
    assert j["state"] == "queued" and j["fid"] != first        # hub tu chuyen sang o trong ke tiep
    assert lan.get("/api/admin/fingers").json()["next_free"] != first
    lan.post("/api/admin/fingers/job/cancel")


# ---------------- tin cay thap, thong bao, lab ----------------
def test_low_confidence_is_reported_with_id(lan):
    ctr = nxt()
    r = lan.post("/scan", data={"ok": "0", "id": 3, "conf": 41, "ctr": ctr, "sig": H(KA, f"scan|0|3|41|{ctr}")})
    assert r.text == "denied"
    ev = lan.get("/api/history?n=1").json()["events"][-1]
    assert "gần khớp ID 3" in ev["text"] and "(41)" in ev["text"]


def test_notifications_unread_and_own_actions_excluded(lan, login):
    make_user(lan, "noti")
    with client_at("192.168.1.91") as m:
        login(m, "noti", "pass-noti-1")
        m.post("/api/notifications/read", json={})
        assert m.get("/api/lock/status").json()["notif_unread"] == 0
        scan(lan, False, 0)
        scan(lan, False, 0)
        m.post("/api/lock/open")                                  # viec cua chinh minh: khong bao
        lan.post("/api/lock/open")                                # nguoi khac mo cua: co bao
        st = m.get("/api/lock/status").json()
        assert st["notif_unread"] == 3 and st["notif_alerts"] == 2
        items = m.get("/api/notifications").json()["items"]
        assert items[0]["kind"] == "open" and "Quản trị" in items[0]["text"]
        assert items[1]["text"] == "Vân tay không khớp" and items[1]["count"] == 2   # gop tin giong nhau
        assert m.post("/api/notifications/read", json={"ts": items[0]["ts"]}).status_code == 200
        assert m.get("/api/lock/status").json()["notif_unread"] == 0
        poll(lan)


def test_lab_runs_isolated_and_all_pass(lan):
    before = (nat.svc.last_ctr, len(nat.acc.list_users()), nat.svc.cmd)
    lst = lan.get("/api/admin/lab").json()["scenarios"]
    assert len(lst) >= 15
    one = lan.post("/api/admin/lab/run", json={"id": "enroll_app"}).json()
    assert one["passed"] and one["steps"][0]["lcd"]
    out = lan.post("/api/admin/lab/run", json={"id": "all"}).json()
    assert out["passed"] == out["total"], [r["id"] for r in out["results"] if not r["passed"]]
    after = (nat.svc.last_ctr, len(nat.acc.list_users()), nat.svc.cmd)
    assert before == after                                       # khong cham hub that
    assert lan.post("/api/admin/lab/run", json={"id": "khong-co"}).status_code == 404


def test_lab_blocked_for_members_and_tunnel(lan, local, login):
    make_user(lan, "labm")
    with client_at("192.168.1.92") as m:
        login(m, "labm", "pass-labm-1")
        assert m.post("/api/admin/lab/run", json={"id": "unknown"}).status_code == 403
    assert local.post("/api/admin/lab/run", json={"id": "unknown"}, headers=TUN).status_code == 403



# ---------------- den phong, che do im lang, 3 mau ----------------
def test_room_light_remote_and_signed_ack(local):
    poll(local, v2=True, fw="combo-2.3")
    r = local.post("/api/lights/set", json={"on": True, "level": 70, "timer": 15}, headers=TUN)   # tu xa duoc
    assert r.status_code == 200 and r.json()["output"] == 70 and r.json()["off_in"] > 800
    nonce, pr = poll(local, v2=True, fw="combo-2.3", lt=0)
    ln = lines(pr)["light"]
    assert ln[1:3] == ["70", "1"] and ln[3] == H(KB, f"light|{nonce}|70|1")
    poll(local, v2=True, fw="combo-2.3", lt=70)
    assert local.get("/api/lights").json()["synced"] is True
    nonce = "abc"                                             # bao do sang sai chu ky -> bo qua
    local.get("/poll", params={"nonce": nonce, "sig": H(KB, "poll|abc"), "v": "2", "fw": "combo-2.3", "lt": "5", "ls": "x"})
    assert local.get("/api/lights").json()["hw_level"] == 70
    assert "light" not in lines(poll(local, v2=True)[1])     # firmware cu: khong gui dong den
    local.post("/api/lights/set", json={"on": False})
    assert local.post("/api/lights/set", json={"level": "x"}).status_code == 400


def test_light_auto_on_when_door_opens_at_night(lan, monkeypatch):
    lan.post("/api/lights/set", json={"on": False, "auto_door": True})
    monkeypatch.setattr(type(nat.svc), "is_dark", staticmethod(lambda: True))
    scan(lan, True, 3)
    nonce, r = poll(lan)
    cid = r.text.split()[1]
    lan.post("/ack", data={"cmd": cid, "nonce": nonce, "sig": H(KB, f"ack|{nonce}|{cid}")})
    L = lan.get("/api/lights").json()
    assert L["on"] and L["auto"] and 170 <= L["off_in"] <= 180
    lan.post("/api/lights/set", json={"on": False})


def test_quiet_mode(lan, login):
    poll(lan, v2=True, fw="combo-2.3")
    assert lan.post("/api/siren/quiet", json={"minutes": 60}).json()["quiet"] is True
    for _ in range(5):
        scan(lan, False, 0)
    nonce, r = poll(lan, v2=True, fw="combo-2.3")
    ln = lines(r)
    assert ln["alarm"][1] == "2" and ln["quiet"][1] == "1" and ln["quiet"][2] == H(KB, f"quiet|{nonce}|1")
    st = lan.get("/api/lock/status").json()["siren"]
    assert st["active"] and not st["sounding"]
    assert lines(poll(lan, v2=True, fw="combo-2.2")[1])["alarm"][1] == "0"   # firmware cu: khong gui lenh hu
    assert lan.post("/api/siren/quiet", json={"minutes": 99999}).status_code == 400
    lan.post("/api/siren/quiet", json={"minutes": 0})
    assert lines(poll(lan, v2=True, fw="combo-2.3")[1])["quiet"][1] == "0"
    nat.svc.silence_intrusion()


def test_valid_finger_silences_siren(lan):
    for _ in range(5):
        scan(lan, False, 0)
    assert _alarm(lan) == 2
    assert scan(lan, True, 3).text == "queued"
    assert _alarm(lan) == 0
    assert any("Tắt còi bằng vân tay" in e["text"] for e in lan.get("/api/history?n=5").json()["events"])
    poll(lan)


def test_three_templates_per_finger_with_new_firmware(lan):
    u = make_user(lan, "ba1")
    poll(lan, v2=True, fw="combo-2.3")
    j = lan.post("/api/admin/fingers/enroll", json={"user_id": u["id"], "label": "cái"}).json()
    assert j["rounds"] == 3
    fids = []
    for rnd in (1, 2, 3):
        nonce, pr = poll(lan, v2=True, fw="combo-2.3")
        jl = lines(pr)["job"]
        assert jl[1] == f"enroll{rnd}" and jl[4] == H(KB, f"job|{nonce}|{jl[1]}|{jl[2]}|{jl[3]}")
        for s in ("start", "place1", "lift", "place2", "done"):
            report(lan, int(jl[2]), s)
        fids.append(int(jl[3]))
    mine = [f["fid"] for f in lan.get("/api/admin/fingers").json()["fingers"] if f["user_id"] == u["id"]]
    assert sorted(mine) == sorted(fids) and len(set(fids)) == 3
    for f in fids:
        lan.post(f"/api/admin/fingers/{f}/delete")
    seen = set()
    for _ in range(6):                                          # hang doi xoa: lan luot tung o
        jl = lines(poll(lan, v2=True, fw="combo-2.3")[1]).get("job")
        if jl:
            seen.add(int(jl[3]))
            report(lan, int(jl[2]), "start")
            report(lan, int(jl[2]), "deleted")
    assert seen == set(fids)
