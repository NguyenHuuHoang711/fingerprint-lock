"""
Tai khoan, phien dang nhap va van tay gan voi nguoi (SQLite: data/hub.db).

Vai tro:  guest (khach: chi mo cua, co the het han)  <  member (thanh vien)  <  admin (quan tri)
Mat khau: scrypt (n=2^14, r=8, p=1) + salt rieng.  Phien: token ngau nhien, DB chi luu SHA-256 cua token.
"""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time

ROLES = ("guest", "member", "admin")
RANK = {r: i for i, r in enumerate(ROLES)}
SESSION_TTL = 30 * 86400          # 30 ngay, gia han khi dung
USERNAME_RE = re.compile(r"^[a-z0-9._-]{2,32}$")
MIN_PASSWORD = 8
_DUMMY = None


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${h.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, h = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(h) // 2)
        return hmac.compare_digest(got.hex(), h)
    except (ValueError, TypeError):
        return False


def _tok_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AccountError(ValueError):
    pass


class Accounts:
    def __init__(self, path: str):
        self.path = path
        self.lock = threading.Lock()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with self._db() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS users(
              id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
              role TEXT NOT NULL, pw TEXT NOT NULL, disabled INTEGER NOT NULL DEFAULT 0,
              valid_until REAL, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(
              tok TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created REAL, seen REAL, expires REAL,
              ip TEXT, ua TEXT);
            CREATE TABLE IF NOT EXISTS fingers(
              fid INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, label TEXT, created REAL);
            """)
            cols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
            if "notif_seen" not in cols:
                c.execute("ALTER TABLE users ADD COLUMN notif_seen REAL NOT NULL DEFAULT 0")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    def _db(self):
        c = sqlite3.connect(self.path, timeout=5)
        c.row_factory = sqlite3.Row
        return c

    # ---------------- nguoi dung ----------------
    @staticmethod
    def _active(u) -> bool:
        return bool(u) and not u["disabled"] and (u["valid_until"] is None or u["valid_until"] > time.time())

    @staticmethod
    def public(u) -> dict:
        return {"id": u["id"], "username": u["username"], "name": u["name"], "role": u["role"],
                "disabled": bool(u["disabled"]), "valid_until": u["valid_until"],
                "active": Accounts._active(u), "created": u["created"]}

    def has_users(self) -> bool:
        with self._db() as c:
            return c.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None

    def get(self, uid):
        with self._db() as c:
            return c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

    def by_username(self, username):
        with self._db() as c:
            return c.execute("SELECT * FROM users WHERE username=?", ((username or "").strip().lower(),)).fetchone()

    def list_users(self):
        with self._db() as c:
            rows = c.execute("SELECT * FROM users ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'member' THEN 1 ELSE 2 END, name").fetchall()
            counts = dict(c.execute("SELECT user_id, COUNT(*) FROM fingers GROUP BY user_id").fetchall())
        return [dict(self.public(u), fingers=counts.get(u["id"], 0)) for u in rows]

    def _validate(self, username=None, name=None, role=None, password=None):
        if username is not None and not USERNAME_RE.match(username):
            raise AccountError("Tên đăng nhập 2–32 ký tự: chữ thường, số, . _ -")
        if name is not None and not (1 <= len(name.strip()) <= 40):
            raise AccountError("Tên hiển thị 1–40 ký tự")
        if role is not None and role not in ROLES:
            raise AccountError("Vai trò không hợp lệ")
        if password is not None and len(password) < MIN_PASSWORD:
            raise AccountError(f"Mật khẩu tối thiểu {MIN_PASSWORD} ký tự")

    def create_user(self, username, name, role, password, valid_until=None):
        username = (username or "").strip().lower()
        self._validate(username, name, role, password)
        with self.lock, self._db() as c:
            if c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                raise AccountError("Tên đăng nhập đã có người dùng")
            cur = c.execute("INSERT INTO users(username,name,role,pw,valid_until,created) VALUES(?,?,?,?,?,?)",
                            (username, name.strip(), role, hash_password(password), valid_until, time.time()))
            return self.public(c.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone())

    def _admins_left(self, c, excluding):
        return c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND disabled=0 AND id<>?",
                         (excluding,)).fetchone()[0]

    def update_user(self, uid, name=None, role=None, disabled=None, valid_until="keep", password=None):
        self._validate(None, name, role, password)
        with self.lock, self._db() as c:
            u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not u:
                raise AccountError("Không tìm thấy người dùng")
            losing_admin = u["role"] == "admin" and ((role and role != "admin") or disabled)
            if losing_admin and self._admins_left(c, uid) == 0:
                raise AccountError("Phải còn ít nhất một quản trị viên đang hoạt động")
            if name is not None:
                c.execute("UPDATE users SET name=? WHERE id=?", (name.strip(), uid))
            if role is not None:
                c.execute("UPDATE users SET role=? WHERE id=?", (role, uid))
            if disabled is not None:
                c.execute("UPDATE users SET disabled=? WHERE id=?", (1 if disabled else 0, uid))
            if valid_until != "keep":
                c.execute("UPDATE users SET valid_until=? WHERE id=?", (valid_until, uid))
            if password is not None:
                c.execute("UPDATE users SET pw=? WHERE id=?", (hash_password(password), uid))
            if disabled or password is not None or role is not None:
                c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))    # buoc dang nhap lai
            return self.public(c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone())

    def delete_user(self, uid):
        with self.lock, self._db() as c:
            u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not u:
                raise AccountError("Không tìm thấy người dùng")
            if u["role"] == "admin" and self._admins_left(c, uid) == 0:
                raise AccountError("Không thể xóa quản trị viên cuối cùng")
            fids = [r[0] for r in c.execute("SELECT fid FROM fingers WHERE user_id=?", (uid,))]
            c.execute("DELETE FROM fingers WHERE user_id=?", (uid,))
            c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            c.execute("DELETE FROM users WHERE id=?", (uid,))
            return u["name"], fids

    def authenticate(self, username, password):
        global _DUMMY
        with self._db() as c:
            u = c.execute("SELECT * FROM users WHERE username=?", ((username or "").strip().lower(),)).fetchone()
        if not u:
            _DUMMY = _DUMMY or hash_password("x" * 12)
            check_password(password or "", _DUMMY)          # can bang thoi gian, khong lo ten dang nhap
            return None
        if not check_password(password or "", u["pw"]) or not self._active(u):
            return None
        return u

    def set_notif_seen(self, uid, ts):
        with self.lock, self._db() as c:
            c.execute("UPDATE users SET notif_seen=MAX(notif_seen, ?) WHERE id=?", (float(ts), uid))

    # ---------------- phien ----------------
    def new_session(self, uid, ip="", ua=""):
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self.lock, self._db() as c:
            c.execute("DELETE FROM sessions WHERE expires < ?", (now,))
            c.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?,?)",
                      (_tok_hash(token), uid, now, now, now + SESSION_TTL, ip[:64], ua[:160]))
        return token

    def session_user(self, token):
        if not token:
            return None, None
        th, now = _tok_hash(token), time.time()
        with self._db() as c:
            s = c.execute("SELECT * FROM sessions WHERE tok=?", (th,)).fetchone()
            if not s or s["expires"] < now:
                return None, None
            u = c.execute("SELECT * FROM users WHERE id=?", (s["user_id"],)).fetchone()
            if not self._active(u):
                return None, None
            if now - s["seen"] > 60:
                c.execute("UPDATE sessions SET seen=?, expires=? WHERE tok=?", (now, now + SESSION_TTL, th))
        return u, th[:12]

    def list_sessions(self, uid):
        with self._db() as c:
            rows = c.execute("SELECT * FROM sessions WHERE user_id=? AND expires>? ORDER BY seen DESC",
                             (uid, time.time())).fetchall()
        return [{"sid": r["tok"][:12], "created": r["created"], "seen": r["seen"], "ip": r["ip"], "ua": r["ua"]}
                for r in rows]

    def revoke_session(self, uid, sid):
        with self.lock, self._db() as c:
            return c.execute("DELETE FROM sessions WHERE user_id=? AND substr(tok,1,12)=?", (uid, sid)).rowcount

    def revoke_others(self, uid, keep_sid):
        with self.lock, self._db() as c:
            return c.execute("DELETE FROM sessions WHERE user_id=? AND substr(tok,1,12)<>?", (uid, keep_sid)).rowcount

    # ---------------- van tay ----------------
    def list_fingers(self):
        with self._db() as c:
            rows = c.execute("""SELECT f.fid, f.label, f.created, u.id AS uid, u.name, u.role, u.disabled, u.valid_until
                                FROM fingers f JOIN users u ON u.id=f.user_id ORDER BY f.fid""").fetchall()
        return [{"fid": r["fid"], "label": r["label"], "created": r["created"], "user_id": r["uid"],
                 "name": r["name"], "role": r["role"],
                 "active": not r["disabled"] and (r["valid_until"] is None or r["valid_until"] > time.time())}
                for r in rows]

    def fingers_of(self, uid):
        return [f for f in self.list_fingers() if f["user_id"] == uid]

    def free_fid(self, skip=()):
        with self._db() as c:
            used = {r[0] for r in c.execute("SELECT fid FROM fingers")} | set(skip)
        return next((i for i in range(1, 128) if i not in used), None)

    def add_finger(self, fid, uid, label=""):
        if not (1 <= int(fid) <= 127):
            raise AccountError("ID vân tay từ 1 đến 127")
        with self.lock, self._db() as c:
            if not c.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone():
                raise AccountError("Không tìm thấy người dùng")
            c.execute("INSERT OR REPLACE INTO fingers VALUES(?,?,?,?)", (int(fid), uid, (label or "")[:40], time.time()))

    def remove_finger(self, fid):
        with self.lock, self._db() as c:
            return c.execute("DELETE FROM fingers WHERE fid=?", (int(fid),)).rowcount

    def finger_access(self, fid):
        """(duoc mo?, ten chu, ly do neu khong)."""
        with self._db() as c:
            r = c.execute("""SELECT f.label, u.* FROM fingers f JOIN users u ON u.id=f.user_id WHERE f.fid=?""",
                          (int(fid),)).fetchone()
        if not r:
            return False, None, "chưa gán cho ai"
        if r["disabled"]:
            return False, r["name"], "tài khoản đang bị khóa"
        if r["valid_until"] is not None and r["valid_until"] <= time.time():
            return False, r["name"], "đã hết hạn"
        return True, r["name"], ""

    def migrate_allowed(self, ids, uid):
        """Chuyen danh sach allowed_ids cu thanh van tay cua quan tri vien dau tien."""
        with self._db() as c:
            if c.execute("SELECT 1 FROM fingers LIMIT 1").fetchone():
                return
        for fid in ids:
            self.add_finger(fid, uid, "Vân tay cũ")
