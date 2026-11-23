"""
Tai khoan + phan quyen topic cho broker Mosquitto (sinh tu dong tu tai khoan cua hub).

- data/mqtt/creds.json  (0600): mat khau ngau nhien cua hub, board cua, module nuoc va tung tai khoan app
- data/mqtt/broker/passwd: dinh dang mosquitto_passwd ($7$ = PBKDF2-SHA512), khong chua mat khau goc
- data/mqtt/broker/acl   : moi tai khoan chi duoc doc/ghi dung topic cua minh, theo vai tro
Moi khi danh sach nguoi dung doi (them, khoa, het han, doi vai tro) hub ghi lai 2 tep va bao broker nap lai (SIGHUP).
"""
import base64
import hashlib
import json
import os
import secrets
import subprocess
import threading

ITERATIONS = 20000          # giong mosquitto_passwd 2.x
DEVICES = ("hub", "door-01", "water-01")
CONTAINER = os.getenv("NAT_MQTT_CONTAINER", "nat-mosquitto")


def mosq_hash(password: str, salt: bytes = None) -> str:
    salt = salt or os.urandom(64)
    dk = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, ITERATIONS)
    return "$7$%d$%s$%s" % (ITERATIONS, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def mosq_verify(password: str, stored: str) -> bool:
    try:
        _, t, it, salt, dk = stored.split("$")
        return t == "7" and secrets.compare_digest(
            base64.b64encode(hashlib.pbkdf2_hmac("sha512", password.encode(), base64.b64decode(salt), int(it))).decode(), dk)
    except ValueError:
        return False


def app_user(username: str) -> str:
    """Ten dang nhap MQTT cua tai khoan app (tien to app. de khong trung ten thiet bi)."""
    return "app." + username


ACL_HEAD = """# SINH TU DONG boi hub (lock/mqtt_accounts.py) - sua tay se bi ghi de.
# Mac dinh: tai khoan khong co dong nao o day thi KHONG doc/ghi duoc topic nao.

# Hub: trung tam xu ly, toan quyen trong 2 nhanh nat/ va water/
user hub
topic readwrite nat/#
topic readwrite water/#

# Board cua (ESP32 van tay + khoa): chi gui yeu cau cua chinh no, chi nhan tra loi/danh thuc cua chinh no
user door-01
topic write nat/door/door-01/req/#
topic write nat/door/door-01/status
topic read nat/door/door-01/res
topic read nat/door/door-01/kick

# Module nuoc (ESP32 cam bien): gui so do, nhan lenh van/coi/lay mau
user water-01
topic write water/telemetry
topic write water/status/#
topic read water/cmd/#
"""

ROLE_TOPICS = {
    # khach: chi xem trang thai cua + mo cua (neu con han)
    "guest": ["nat/state/door"],
    "member": ["nat/state/#", "nat/events"],
    "admin": ["nat/state/#", "nat/events"],
}


class MqttAccounts:
    def __init__(self, data_dir: str):
        self.dir = os.path.join(data_dir, "mqtt")
        self.creds_path = os.path.join(self.dir, "creds.json")
        # chi thu muc broker/ duoc gan vao container (khong co creds.json o trong)
        self.broker_dir = os.path.join(self.dir, "broker")
        self.passwd_path = os.path.join(self.broker_dir, "passwd")
        self.acl_path = os.path.join(self.broker_dir, "acl")
        self.lock = threading.Lock()
        self._hashes = {}          # user -> (password, hash) de khong bam lai moi lan
        self._memo = None

    @staticmethod
    def exists(data_dir: str) -> bool:
        return os.path.exists(os.path.join(data_dir, "mqtt", "creds.json"))

    def _load(self) -> dict:
        try:
            with open(self.creds_path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save(self, c: dict):
        os.makedirs(self.dir, exist_ok=True)
        tmp = self.creds_path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(c, f, indent=1)
        os.replace(tmp, self.creds_path)

    def ensure(self) -> dict:
        with self.lock:
            c = self._load()
            c.setdefault("devices", {})
            c.setdefault("apps", {})
            changed = False
            for d in DEVICES:
                if d not in c["devices"]:
                    c["devices"][d] = secrets.token_urlsafe(18)
                    changed = True
            if changed or not os.path.exists(self.creds_path):
                self._save(c)
            return c

    def device_password(self, name: str) -> str:
        return self.ensure()["devices"][name]

    def app_password(self, username: str, rotate: bool = False) -> str:
        with self.lock:
            c = self._load()
            c.setdefault("devices", {})
            apps = c.setdefault("apps", {})
            if rotate or username not in apps:
                apps[username] = secrets.token_urlsafe(24)
                self._save(c)
            return apps[username]

    def forget_app(self, username: str):
        with self.lock:
            c = self._load()
            if c.get("apps", {}).pop(username, None) is not None:
                self._save(c)

    def _hash(self, user, pw):
        h = self._hashes.get(user)
        if not h or h[0] != pw:
            h = (pw, mosq_hash(pw))
            self._hashes[user] = h
        return h[1]

    def render(self, users) -> tuple:
        """users: danh sach dict {username, role, active}. Tra ve (passwd, acl)."""
        c = self.ensure()
        lines, acl = [], [ACL_HEAD]
        for d in DEVICES:
            lines.append(f"{d}:{self._hash(d, c['devices'][d])}")
        for u in users:
            name = u["username"]
            pw = c["apps"].get(name)
            if not pw or not u["active"]:
                continue                                    # tai khoan bi khoa/het han: khong dang nhap broker duoc
            mu = app_user(name)
            lines.append(f"{mu}:{self._hash(mu, pw)}")
            acl.append(f"\n# app: {name} ({u['role']})\nuser {mu}")
            for t in ROLE_TOPICS.get(u["role"], []):
                acl.append(f"topic read {t}")
            acl.append(f"topic write nat/app/{name}/req")
            acl.append(f"topic read nat/app/{name}/res")
        return "\n".join(lines) + "\n", "\n".join(acl) + "\n"

    def write(self, users) -> bool:
        """Ghi passwd + acl neu noi dung doi. Tra ve True neu da doi (can nap lai broker)."""
        passwd, acl = self.render(users)
        os.makedirs(self.broker_dir, exist_ok=True)
        changed = False
        if self._read(self.acl_path) != acl:
            self._put(self.acl_path, acl)
            changed = True
        old = self._read(self.passwd_path)
        # hash co muoi ngau nhien nen khong so chuoi: so theo ten + kiem lai mat khau
        if old is None or not self._same_passwd(old, users):
            self._put(self.passwd_path, passwd)
            changed = True
        return changed

    @staticmethod
    def _read(path):
        try:
            with open(path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return None

    @staticmethod
    def _put(path, text):
        tmp = path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)

    def _same_passwd(self, old: str, users) -> bool:
        c = self.ensure()
        want = dict(c["devices"])
        for u in users:
            if u["active"] and u["username"] in c["apps"]:
                want[app_user(u["username"])] = c["apps"][u["username"]]
        if self._memo == (old, want):
            return True
        have = dict(ln.split(":", 1) for ln in old.splitlines() if ":" in ln)
        ok = set(have) == set(want) and all(mosq_verify(want[k], have[k]) for k in want)
        if ok:
            self._memo = (old, want)
        return ok

    @staticmethod
    def reload_broker() -> bool:
        """Bao Mosquitto (container podman) nap lai passwd/acl. Khong co podman/container thi bo qua."""
        try:
            r = subprocess.run(["podman", "kill", "--signal", "HUP", CONTAINER],
                               capture_output=True, timeout=10)
            return r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False


if __name__ == "__main__":
    # Dung boi broker/start.sh: tao mat khau thiet bi + ghi passwd/acl tu tai khoan hien co
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import config
    from lock.accounts import Accounts
    acc = Accounts(os.path.join(config.DATA_DIR, "hub.db"))
    m = MqttAccounts(config.DATA_DIR)
    m.ensure()
    m.write(acc.list_users())
    print("da ghi", m.passwd_path, "va", m.acl_path)
