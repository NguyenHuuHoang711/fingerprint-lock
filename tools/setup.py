#!/usr/bin/env python3
"""
Tao data/config.json (khoa bi mat + PIN ngau nhien) cho hub Nha An Toan.  Chay 1 lan:   python tools/setup.py

  * Khong ghi de config.json neu da co (them --force de tao lai).
  * Khoa/PIN sinh bang module `secrets` (an toan ma hoa), KHONG dua len git.
  * python tools/setup.py --firmware   hoi WiFi + IP host roi tao secrets.h cho cac sketch trong firmware/.
"""
import getpass, json, os, secrets, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = os.environ.get("NAT_CONFIG", os.path.join(ROOT, "data", "config.json"))


def esc(s):
    return s.replace("\\", "\\\\").replace('"', '\\"')


def mqtt_pass():
    """Mat khau MQTT cua board cua (door-01): tao boi broker/start.sh trong data/mqtt/creds.json."""
    p = os.path.join(os.path.dirname(CFG), "mqtt", "creds.json")
    try:
        return json.load(open(p, encoding="utf-8"))["devices"]["door-01"]
    except (OSError, ValueError, KeyError):
        print("  CHU Y: chua co broker (chay broker/start.sh truoc) -> MQTT_PASS de trong, sua tay sau")
        return ""


def make_firmware_secrets():
    """Hoi WiFi + IP host, roi tao secrets.h cho 3 sketch trong thu muc firmware/."""
    cfg = json.load(open(CFG, encoding="utf-8"))
    print("\nTao secrets.h cho firmware (WiFi phai la 2.4GHz).")
    ssid = input("Ten WiFi (SSID): ")
    wpass = getpass.getpass("Mat khau WiFi (an khi go): ")
    host = input("IP may chay host trong mang WiFi (vd 192.168.1.20): ").strip()
    head = ('// Thong tin rieng tu - KHONG chia se / KHONG dua len git.\n#pragma once\n'
            f'#define WIFI_SSID "{esc(ssid)}"\n#define WIFI_PASS "{esc(wpass)}"\n'
            f'#define HOST_IP   "{host}"\n#define HOST_PORT {cfg.get("port", 8088)}\n')
    out = {
        "esp32_combo": head + f'#define READER_KEY "{cfg["reader_key"]}"\n#define LOCK_KEY   "{cfg["lock_key"]}"\n'
                       + f'#define MQTT_PASS  "{mqtt_pass()}"\n',
        "esp32_reader": head + f'#define DEVICE_KEY "{cfg["reader_key"]}"\n',
        "esp32_lock_node": head + f'#define DEVICE_KEY "{cfg["lock_key"]}"\n',
    }
    for name, text in out.items():
        d = os.path.join(ROOT, "firmware", name)
        if os.path.isdir(d):
            with open(os.path.join(d, "secrets.h"), "w", encoding="utf-8") as f:
                f.write(text)
            print("  da tao", os.path.join(d, "secrets.h"))
        else:
            print("  KHONG tim thay thu muc", name)


def main():
    if "--firmware" in sys.argv:
        if not os.path.exists(CFG):
            print("Chua co config.json - chay  python tools/setup.py  truoc.")
            return
        make_firmware_secrets()
        return
    force = "--force" in sys.argv
    if os.path.exists(CFG) and not force:
        print("config.json da ton tai - giu nguyen. Dung --force neu muon tao lai (se doi ca khoa va PIN).")
        return
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"          # bo ky tu de nham (0/o, 1/l/i)
    cfg = {
        "port": 8088,
        "reader_key": secrets.token_hex(24),
        "lock_key": secrets.token_hex(24),
        "web_pin": "".join(secrets.choice(alphabet) for _ in range(10)),
        "allowed_ids": [3],
        "allow_open_via_tunnel": True,
        "allow_admin_via_tunnel": False,
    }
    os.makedirs(os.path.dirname(CFG), exist_ok=True)
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    try:
        os.chmod(CFG, 0o600)
    except OSError:
        pass
    print("Da tao", CFG)
    print("Ma cai dat (de tao tai khoan quan tri dau tien trong app):", cfg["web_pin"])
    print("Tiep theo (tuy chon):  python tools/setup.py --firmware   de tao secrets.h cho cac board.")


if __name__ == "__main__":
    main()
