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
