"""
Moi test chay voi thu muc du lieu tam: config/khoa/PIN gia, db rieng -> khong dung du lieu that trong data/.
Phai dat bien moi truong TRUOC khi import config/server.
"""
import json
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="nat-test-")
TEST_PIN = "test-pin-123"
TEST_CFG = {
    "port": 8088,
    "reader_key": "reader-test-key",
    "lock_key": "lock-test-key",
    "web_pin": TEST_PIN,
    "allowed_ids": [3],
    "allow_open_via_tunnel": True,
    "allow_admin_via_tunnel": False,
}
os.environ["NAT_DATA_DIR"] = _TMP
os.environ["NAT_CONFIG"] = os.path.join(_TMP, "config.json")
os.environ["SWG_DB_PATH"] = os.path.join(_TMP, "water.db")
os.environ.setdefault("SWG_MQTT_PORT", "18830")   # khong tranh cong 1883 voi hub dang chay that
with open(os.environ["NAT_CONFIG"], "w", encoding="utf-8") as f:
    json.dump(TEST_CFG, f)

import pytest

ADMIN = {"username": "admin", "name": "Quản trị", "password": "admin-pass-123"}


@pytest.fixture
def login():
    """login(client[, username, password]): tao quan tri vien dau tien neu can, roi dang nhap (cookie)."""
    def _login(client, username=ADMIN["username"], password=ADMIN["password"]):
        if client.get("/api/auth/state").json()["setup_needed"]:
            r = client.post("/api/auth/setup", json={**ADMIN, "code": TEST_PIN}, headers={"X-Nat": "1"})
            assert r.status_code == 200, r.text
        r = client.post("/api/auth/login", json={"username": username, "password": password}, headers={"X-Nat": "1"})
        assert r.status_code == 200, r.text
        return client
    return _login
