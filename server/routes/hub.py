"""
Hub Nha An Toan trong FastAPI: dang nhap + phan quyen, app di dong, module cua, coi dung chung,
quan tri (nguoi dung, van tay, thiet bi) va API rut gon cho app ve module nuoc.

Quy tac truy cap:
  * /scan /poll /ack /job (ESP32 cua): chi mang noi bo; co header Cloudflare -> 404.
  * /api/*: can phien dang nhap (cookie HttpOnly "nat_s"). POST phai co header "X-Nat: 1" (chong CSRF).
    Dang nhap sai 5 lan / 10 phut -> khoa IP do 15 phut.
  * Vai tro: guest (chi mo cua) < member (xem + dieu khien an toan) < admin (moi thu).
  * Qua tunnel: dieu khien an toan theo allow_open_via_tunnel; quan tri theo allow_admin_via_tunnel;
    tai khoan ca nhan (doi mat khau, dang xuat) luon duoc; tao quan tri vien dau tien chi trong LAN.
"""
import hmac
import json
import os
import platform
import time
from typing import Any, Dict
from urllib.parse import parse_qs

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response

import config
from lock.accounts import RANK, AccountError, Accounts
from lock.service import LockService

router = APIRouter()
services: Dict[str, Any] = {}        # gan tu server/app.py (chung voi api.py)
svc: LockService = None              # tao trong lifespan
acc: Accounts = None

COOKIE = "nat_s"
ROLE_VI = {"admin": "quản trị", "member": "thành viên", "guest": "khách"}
LOGIN_FAILS, LOGIN_WINDOW, LOGIN_BLOCK = 5, 600, 900
_fails: Dict[str, list] = {}
_blocked: Dict[str, float] = {}

DEVICE_PATHS = {"/scan", "/poll", "/ack", "/job"}
LAN_ONLY = {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}
PUBLIC_API = {"/api/auth/state", "/api/auth/login", "/api/auth/setup", "/api/app/login"}
SELF_POST = {"/api/auth/logout", "/api/auth/password", "/api/auth/sessions/revoke", "/api/notifications/read"}
GUEST_GET = {"/api/lock/status", "/api/auth/me", "/api/auth/sessions"}
CONTROL_POST = {"/api/lock/open", "/api/actuators/valve", "/api/actuators/alarm",
                "/api/water/valve", "/api/water/alarm", "/api/siren/mute", "/api/siren/quiet", "/api/lights/set"}
GUEST_POST = {"/api/lock/open"}
MEMBER_POST = CONTROL_POST - GUEST_POST

WATER_LEVELS = {"NORMAL": 0, "WARNING": 1, "ABNORMAL": 2, "SUSPECTED CONTAMINATION": 3, "ELECTRICAL HAZARD": 4}
WATER_VI = {"NORMAL": "Bình thường", "WARNING": "Cảnh báo nhẹ", "ABNORMAL": "Bất thường",
            "SUSPECTED CONTAMINATION": "Nghi ô nhiễm", "ELECTRICAL HAZARD": "Nguy hiểm rò điện"}

CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; connect-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'")
MANIFEST = {
    "name": "Nhà An Toàn", "short_name": "Nhà An Toàn", "description": "Cửa vân tay và giám sát nước trong một app",
    "start_url": "/", "scope": "/", "display": "standalone", "background_color": "#0a0d14",
    "theme_color": "#0a0d14", "lang": "vi",
    "icons": [{"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
              {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}],
}
SW_JS = """const C='nat-v3', SHELL=['/','/manifest.json','/static/icon-192.png','/static/icon-512.png','/static/icon.svg'];
self.addEventListener('install',e=>{self.skipWaiting();e.waitUntil(caches.open(C).then(c=>c.addAll(SHELL)).catch(()=>{}));});
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==C).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);
  if(e.request.method!=='GET'||u.origin!==location.origin||u.pathname.startsWith('/api/'))return;
  e.respondWith(fetch(e.request).then(r=>{const cp=r.clone();caches.open(C).then(c=>c.put(e.request,cp));return r;})
    .catch(()=>caches.match(e.request).then(r=>r||new Response('Mat ket noi toi hub',{status:503,headers:{'Content-Type':'text/plain; charset=utf-8'}}))));
});"""


def init_hub(app_services: Dict[str, Any], lock_service: LockService, accounts: Accounts):
    global services, svc, acc
    services, svc, acc = app_services, lock_service, accounts


# ---------------- bao ve ----------------
def via_tunnel(request: Request) -> bool:
    # Co header Cloudflare tu BAT KY nguon nao -> coi la tu xa (an toan ca khi chay trong Docker).
    return bool(request.headers.get("cf-ray") or request.headers.get("cf-connecting-ip"))


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "?"
    if via_tunnel(request) and peer in ("127.0.0.1", "::1"):
        return request.headers.get("cf-connecting-ip", "tunnel")
    return peer


def _blocked_resp(request: Request):
    if _blocked.get(client_ip(request), 0) > time.time():
        return PlainTextResponse("Nhập sai quá nhiều lần, thử lại sau ít phút", 429)
    return None


def _note_login_fail(request: Request, what: str):
    ip, now = client_ip(request), time.time()
    recent = [t for t in _fails.get(ip, []) if now - t < LOGIN_WINDOW] + [now]
    if len(recent) >= LOGIN_FAILS:
        _blocked[ip] = now + LOGIN_BLOCK
        recent = []
        svc.log(f"Cảnh báo: IP {ip} {what} sai nhiều lần, khóa 15 phút", "warn")
    _fails[ip] = recent


def required_role(method: str, path: str) -> str:
    if path.startswith("/api/admin/"):
        return "admin"
    if method in ("GET", "HEAD"):
        return "guest" if path in GUEST_GET else "member"
    if path in SELF_POST or path in GUEST_POST:
        return "guest"
    if path in MEMBER_POST:
        return "member"
    return "admin"


async def guard(request: Request, call_next):
    path, tun = request.url.path, via_tunnel(request)
    request.state.tunnel, request.state.user, request.state.sid = tun, None, None
    if tun and (path in DEVICE_PATHS or path in LAN_ONLY):
        return PlainTextResponse("not found", 404)
    if path.startswith("/api/"):
        if svc is None or acc is None:
            return PlainTextResponse("dang khoi dong", 503)
        post = request.method not in ("GET", "HEAD")
        if post and request.headers.get("x-nat") != "1":
            return PlainTextResponse("thieu header X-Nat", 403)          # chong CSRF
        if path not in PUBLIC_API:
            user, sid = acc.session_user(request.cookies.get(COOKIE))
            if not user:
                return PlainTextResponse("Cần đăng nhập", 401)
            request.state.user, request.state.sid = user, sid
            need = required_role(request.method, path)
            if RANK[user["role"]] < RANK[need]:
                return PlainTextResponse("Tài khoản của bạn không có quyền này", 403)
            if tun and post and path not in SELF_POST:
                if path in CONTROL_POST:
                    if not svc.open_via_tunnel:
                        return PlainTextResponse("Điều khiển từ xa đang tắt", 403)
                elif not svc.admin_via_tunnel:
                    return PlainTextResponse("Việc quản trị chỉ làm được trong mạng nhà", 403)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if path.startswith("/api/") or path in DEVICE_PATHS:
        resp.headers["Cache-Control"] = "no-store"
    return resp


async def form(request: Request) -> dict:
    raw = (await request.body())[:2048].decode(errors="replace")
    return {k: v[0] for k, v in parse_qs(raw).items()}


async def body_json(request: Request) -> dict:
    try:
        d = json.loads((await request.body())[:8192] or b"{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def who(request: Request) -> str:
    u = request.state.user
    name = u["name"] if u else "?"
    return f"{name}, từ xa" if request.state.tunnel else f"{name}, trong nhà"


def err(msg, code=400):
    return PlainTextResponse(str(msg), code)


def me(request: Request):
    u = request.state.user
    tun = request.state.tunnel
    d = Accounts.public(u)
    d.update(remote=tun, can_open=(not tun) or svc.open_via_tunnel,
             can_admin=u["role"] == "admin" and ((not tun) or svc.admin_via_tunnel))
    return d


def _set_cookie(resp: Response, request: Request, token: str):
    resp.set_cookie(COOKIE, token, max_age=30 * 86400, httponly=True, samesite="strict", path="/",
                    secure=via_tunnel(request) or request.url.scheme == "https")


# ---------------- app di dong ----------------
@router.get("/", include_in_schema=False)
async def app_page():
    return FileResponse(os.path.join(config.STATIC_DIR, "app.html"), media_type="text/html",
                        headers={"Content-Security-Policy": CSP, "Cache-Control": "no-cache"})


@router.get("/manifest.json", include_in_schema=False)
async def manifest():
    return JSONResponse(MANIFEST, media_type="application/manifest+json")


@router.get("/sw.js", include_in_schema=False)
async def service_worker():
    return Response(SW_JS, media_type="application/javascript", headers={"Cache-Control": "no-cache"})


# ---------------- ESP32 cua (chi LAN) ----------------
@router.post("/scan", include_in_schema=False)
async def dev_scan(request: Request):
    code, text = svc.handle_scan(await form(request))
    return PlainTextResponse(text, code)


@router.get("/poll", include_in_schema=False)
async def dev_poll(request: Request):
    code, text = svc.handle_poll(dict(request.query_params))
    if code == 200:
        svc.transport = "http"
    return PlainTextResponse(text, code)


@router.post("/ack", include_in_schema=False)
async def dev_ack(request: Request):
    code, text = svc.handle_ack(await form(request))
    return PlainTextResponse(text, code)


@router.post("/job", include_in_schema=False)
async def dev_job(request: Request):
    code, text = svc.handle_job_report(await form(request))
    return PlainTextResponse(text, code)


# ---------------- dang nhap ----------------
@router.get("/api/auth/state")
async def auth_state(request: Request):
    user, _ = acc.session_user(request.cookies.get(COOKIE))
    request.state.user = user
    return {"setup_needed": not acc.has_users(), "setup_allowed": not via_tunnel(request),
            "user": me(request) if user else None}


@router.post("/api/auth/setup")
async def auth_setup(request: Request):
    """Tao quan tri vien dau tien. Chi khi chua co ai, chi trong mang nha, can ma cai dat (PIN cu)."""
    if acc.has_users():
        return err("Đã có tài khoản, hãy đăng nhập", 409)
    if via_tunnel(request):
        return err("Chỉ tạo được tài khoản đầu tiên trong mạng nhà", 403)
    blocked = _blocked_resp(request)
    if blocked:
        return blocked
    d = await body_json(request)
    if not hmac.compare_digest(str(d.get("code", "")).encode(), svc.setup_code.encode()):
        _note_login_fail(request, "nhập mã cài đặt")
        return err("Mã cài đặt không đúng", 401)
    try:
        u = acc.create_user(d.get("username"), d.get("name") or "Quản trị", "admin", d.get("password") or "")
    except AccountError as e:
        return err(e)
    acc.migrate_allowed(sorted(svc.legacy_allowed), u["id"])
    svc.log(f"Tạo tài khoản quản trị đầu tiên: {u['name']} ({u['username']})")
    resp = JSONResponse({"ok": True})
    _set_cookie(resp, request, acc.new_session(u["id"], client_ip(request), request.headers.get("user-agent", "")))
    return resp


@router.post("/api/auth/login")
async def auth_login(request: Request):
    blocked = _blocked_resp(request)
    if blocked:
        return blocked
    d = await body_json(request)
    u = acc.authenticate(d.get("username"), d.get("password"))
    if not u:
        _note_login_fail(request, "đăng nhập")
        return err("Sai tên đăng nhập hoặc mật khẩu (hoặc tài khoản đã bị khóa / hết hạn)", 401)
    _fails.pop(client_ip(request), None)
    resp = JSONResponse({"ok": True})
    _set_cookie(resp, request, acc.new_session(u["id"], client_ip(request), request.headers.get("user-agent", "")))
    return resp


@router.post("/api/auth/logout")
async def auth_logout(request: Request):
    acc.revoke_session(request.state.user["id"], request.state.sid)
    resp = PlainTextResponse("ok")
    resp.delete_cookie(COOKIE, path="/")
    return resp


@router.get("/api/auth/me")
async def auth_me(request: Request):
    return me(request)


@router.post("/api/auth/password")
async def auth_password(request: Request):
    d, u = await body_json(request), request.state.user
    from lock.accounts import check_password
    if not check_password(d.get("old") or "", u["pw"]):
        _note_login_fail(request, "nhập mật khẩu cũ")
        return err("Mật khẩu hiện tại không đúng", 401)
    try:
        acc.update_user(u["id"], password=d.get("new") or "")
    except AccountError as e:
        return err(e)
    svc.log(f"{u['name']} đổi mật khẩu")
    resp = JSONResponse({"ok": True})
    _set_cookie(resp, request, acc.new_session(u["id"], client_ip(request), request.headers.get("user-agent", "")))
    return resp


@router.get("/api/auth/sessions")
async def auth_sessions(request: Request):
    return {"current": request.state.sid, "sessions": acc.list_sessions(request.state.user["id"])}


@router.post("/api/auth/sessions/revoke")
async def auth_revoke(request: Request):
    d, uid = await body_json(request), request.state.user["id"]
    n = acc.revoke_others(uid, request.state.sid) if d.get("all") else acc.revoke_session(uid, str(d.get("sid", "")))
    return {"revoked": n}


# ---------------- cua ----------------
@router.get("/api/lock/status")
async def lock_status(request: Request):
    st = svc.status()
    u = me(request)
    st.update({"remote": u["remote"], "can_open": u["can_open"], "can_admin": u["can_admin"],
               "siren": svc.siren_status(), "me": u, "my_fingers": acc.fingers_of(u["id"])})
    if u["role"] != "guest":
        st["light"] = svc.light_status()
    if u["role"] == "guest":
        st["events"], st["today"] = [], {}
    else:
        n = svc.notifications(u["id"], request.state.user["notif_seen"], limit=1)
        st["notif_unread"], st["notif_alerts"] = n["unread"], n["unread_alerts"]
    return st


# ---------------- thong bao ----------------
@router.get("/api/notifications")
async def notifications(request: Request):
    u = request.state.user
    return svc.notifications(u["id"], u["notif_seen"])


@router.post("/api/notifications/read")
async def notifications_read(request: Request):
    d = await body_json(request)
    try:
        ts = float(d.get("ts") or time.time())
    except (TypeError, ValueError):
        ts = time.time()
    acc.set_notif_seen(request.state.user["id"], min(ts, time.time()))
    return {"ok": True}


@router.post("/api/lock/open")
async def lock_open(request: Request):
    svc.queue_open(who(request).replace(", từ xa", ", từ xa qua app").replace(", trong nhà", ", app trong nhà"),
                   uid=request.state.user["id"])
    return PlainTextResponse("queued")


@router.get("/api/history")
async def history(n: int = 200):
    return {"events": svc.history(max(1, min(n, 500)))}


# ---------------- coi dung chung ----------------
def do_siren_mute(w: str, uid=None):
    re_ = services.get("rule_engine")
    water = bool(re_ and re_.state.alarm_active and not re_.state.alarm_muted)
    if water:
        re_.set_alarm_mute(True)
    intr = svc.silence_intrusion()
    svc.log(f"Tắt còi báo động ({w})" if (water or intr) else f"Bấm tắt còi khi còi đang im ({w})", uid=uid)


@router.post("/api/siren/mute")
async def siren_mute(request: Request):
    do_siren_mute(who(request), request.state.user["id"])
    return PlainTextResponse("ok")


@router.post("/api/siren/quiet")
async def siren_quiet(request: Request):
    try:
        return do_quiet((await body_json(request)).get("minutes", 0), who(request), request.state.user["id"])
    except ValueError as e:
        return err(e)


def do_quiet(minutes, w, uid):
    try:
        m = int(minutes)
    except (TypeError, ValueError):
        raise ValueError("Số phút không hợp lệ")
    if m not in (0, -1) and not 1 <= m <= 24 * 60:
        raise ValueError("Chọn từ 1 phút tới 24 giờ")
    if m != 0:
        svc.silence_all()                       # im lang = cung tat luon coi dang keu
    svc.set_quiet(m, w, uid)
    return svc.siren_status()


@router.get("/api/lights")
async def lights():
    return svc.light_status()


@router.post("/api/lights/set")
async def lights_set(request: Request):
    try:
        return do_light(await body_json(request), who(request), request.state.user["id"])
    except ValueError as e:
        return err(e)


def do_light(d, w, uid):
    kw = {}
    try:
        if "on" in d:
            kw["on"] = bool(d["on"])
        if d.get("level") is not None:
            kw["level"] = int(d["level"])
        if d.get("timer") is not None:
            kw["timer_min"] = int(d["timer"])
            if not 0 <= kw["timer_min"] <= 24 * 60:
                raise ValueError
        for k in ("auto_door", "alarm_flash"):
            if k in d:
                kw[k] = bool(d[k])
    except (TypeError, ValueError):
        raise ValueError("Giá trị không hợp lệ")
    if not kw:
        raise ValueError("Không có gì để đổi")
    if "level" in kw and not 0 <= kw["level"] <= 100:
        raise ValueError("Độ sáng 0–100")
    svc.set_light(who=w, uid=uid, **kw)
    return svc.light_status()


@router.post("/api/siren/test")
async def siren_test(request: Request):
    svc.test_siren()
    svc.log(f"Thử còi báo động ({who(request)})")
    return PlainTextResponse("ok")


# ---------------- quan tri: nguoi dung ----------------
def _valid_until(d):
    v = d.get("valid_until")
    if v in (None, "", 0):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        raise AccountError("Ngày hết hạn không hợp lệ")


@router.get("/api/admin/users")
async def admin_users():
    return {"users": acc.list_users()}


@router.post("/api/admin/users")
async def admin_user_create(request: Request):
    d = await body_json(request)
    try:
        u = acc.create_user(d.get("username"), d.get("name") or "", d.get("role") or "member",
                            d.get("password") or "", _valid_until(d))
    except AccountError as e:
        return err(e)
    svc.log(f"{request.state.user['name']} thêm tài khoản {u['name']} ({ROLE_VI[u['role']]})")
    return u


@router.post("/api/admin/users/{uid}")
async def admin_user_update(uid: int, request: Request):
    d = await body_json(request)
    try:
        kw = {k: d[k] for k in ("name", "role") if d.get(k)}
        if "disabled" in d:
            kw["disabled"] = bool(d["disabled"])
        if "valid_until" in d:
            kw["valid_until"] = _valid_until(d)
        if d.get("password"):
            kw["password"] = d["password"]
        if uid == request.state.user["id"] and (kw.get("disabled") or kw.get("role", "admin") != "admin"):
            return err("Không tự khóa hoặc tự hạ quyền chính mình")
        u = acc.update_user(uid, **kw)
    except AccountError as e:
        return err(e)
    names = {"name": "tên", "role": "vai trò", "disabled": "mở khóa" if not kw.get("disabled") else "khóa",
             "valid_until": "hạn dùng", "password": "mật khẩu"}
    what = ", ".join(names[k] for k in kw)
    svc.log(f"{request.state.user['name']} sửa tài khoản {u['name']} ({what})")
    return u


@router.post("/api/admin/users/{uid}/delete")
async def admin_user_delete(uid: int, request: Request):
    if uid == request.state.user["id"]:
        return err("Không tự xóa chính mình")
    try:
        name, fids = acc.delete_user(uid)
    except AccountError as e:
        return err(e)
    svc.log(f"{request.state.user['name']} xóa tài khoản {name}" + (f", thu hồi vân tay {fids}" if fids else ""))
    return {"ok": True, "revoked_fingers": fids}


# ---------------- quan tri: van tay ----------------
@router.get("/api/admin/fingers")
async def admin_fingers():
    return {"fingers": acc.list_fingers(), "next_free": acc.free_fid(svc.sensor_used), "job": svc.job_status(),
            "board_jobs": svc.device_info()["jobs"]}


@router.post("/api/admin/fingers/enroll")
async def admin_finger_enroll(request: Request):
    d = await body_json(request)
    u = acc.get(d.get("user_id"))
    if not u:
        return err("Chọn người sở hữu vân tay")
    fid = d.get("fid") or acc.free_fid(svc.sensor_used)
    try:
        fid = int(fid)
        if not 1 <= fid <= 127:
            raise ValueError
    except (TypeError, ValueError):
        return err("ID vân tay từ 1 đến 127")
    if not svc.device_info()["jobs"]:
        return err("Board cửa chưa sẵn sàng (offline hoặc firmware cũ chưa hỗ trợ đăng ký từ app)", 409)
    try:
        from lock.service import ENROLL_ROUNDS
        rounds = ENROLL_ROUNDS if svc.fw_has("multi") else 1
        j = svc.queue_job("enroll", fid, u["id"], (d.get("label") or "")[:40], u["name"], rounds)
    except ValueError as e:
        return err(e, 409)
    svc.log(f"{request.state.user['name']} bắt đầu thêm vân tay ID {fid} cho {u['name']}")
    return j


@router.post("/api/admin/fingers/assign")
async def admin_finger_assign(request: Request):
    """Gan mot ID da co san tren cam bien (dang ky bang Serial truoc day) cho mot nguoi."""
    d = await body_json(request)
    u = acc.get(d.get("user_id"))
    if not u:
        return err("Chọn người sở hữu vân tay")
    try:
        acc.add_finger(int(d.get("fid")), u["id"], d.get("label") or "")
    except (AccountError, TypeError, ValueError) as e:
        return err(e if isinstance(e, AccountError) else "ID vân tay từ 1 đến 127")
    svc.log(f"{request.state.user['name']} gán vân tay ID {d.get('fid')} cho {u['name']}")
    return {"ok": True}


@router.post("/api/admin/fingers/{fid}/delete")
async def admin_finger_delete(fid: int, request: Request):
    n = acc.remove_finger(fid)                   # thu hoi quyen NGAY, ke ca khi board offline
    svc.queue_delete(fid)                        # cam bien xoa khi board ranh / online lai
    online = svc.device_info()["jobs"]
    svc.log(f"{request.state.user['name']} xóa vân tay ID {fid}" + ("" if online else " (cảm biến sẽ xóa khi board online)"))
    return {"removed": n, "sensor_delete_queued": True, "board_online": online}


@router.get("/api/admin/fingers/job")
async def admin_finger_job():
    return {"job": svc.job_status()}


@router.post("/api/admin/fingers/job/cancel")
async def admin_finger_job_cancel():
    return {"cancelled": svc.cancel_job()}


# ---------------- quan tri: lab mo phong (nha ao rieng, khong cham thiet bi that) ----------------
_lab_last: Dict[str, Any] = {}


@router.get("/api/admin/lab")
async def admin_lab():
    from lock import lab
    return {"scenarios": lab.list_scenarios(), "last": _lab_last}


@router.post("/api/admin/lab/run")
async def admin_lab_run(request: Request):
    from starlette.concurrency import run_in_threadpool
    from lock import lab
    d = await body_json(request)
    sid = str(d.get("id") or "all")
    if sid == "all":
        out = await run_in_threadpool(lab.run_all)
        for r in out["results"]:
            _lab_last[r["id"]] = r
        svc.log(f"{request.state.user['name']} chạy lab mô phỏng: {out['passed']}/{out['total']} kịch bản đạt",
                "info" if out["passed"] == out["total"] else "warn")
        return out
    try:
        r = await run_in_threadpool(lab.run, sid)
    except KeyError:
        return err("Không có kịch bản này", 404)
    _lab_last[sid] = r
    return r


# ---------------- quan tri: thiet bi + he thong ----------------
@router.get("/api/admin/devices")
async def admin_devices():
    ev = services.get("last_evaluation")
    return {
        "door": svc.device_info(),
        "water": {"online": ev is not None, "simulated": os.getenv("NAT_WATER_REAL", "0") != "1",
                  "device_id": "water-guardian-node-01"},
        "hub": {"uptime": time.time() - svc.started, "port": config.SERVER_PORT, "python": platform.python_version(),
                "open_via_tunnel": svc.open_via_tunnel, "admin_via_tunnel": svc.admin_via_tunnel,
                "mqtt_bind": config.MQTT_BIND},
        "broker": services["hub_link"].info() if services.get("hub_link") else {"connected": False, "mode": "embedded"},
    }


# ---------------- nuoc (ban rut gon cho app) ----------------
def water_summary() -> dict:
    ev = services.get("last_evaluation")
    re_ = services.get("rule_engine")
    sim = services.get("simulator")
    db = services.get("db")
    if not (ev and re_ and db):
        return {"online": False, "simulated": True}
    tel = db.get_latest_telemetry(limit=60)
    series, latest = {}, {}
    for row in tel:
        for k, r in (row.get("readings") or {}).items():
            series.setdefault(k, []).append(round(r.get("value", 0), 3))
    if tel:
        for k, r in (tel[-1].get("readings") or {}).items():
            latest[k] = {"value": r.get("value"), "unit": r.get("unit"), "z": r.get("z_score"),
                         "dev": r.get("deviation_pct"), "stuck": r.get("is_stuck")}
    ml = ev.ml_prediction or {}
    st = ev.status.value
    return {
        "online": True,
        # Chua co cam bien nuoc that: trinh mo phong gan nhan "hardware/LIVE" nhung day la du lieu mo phong.
        "simulated": os.getenv("NAT_WATER_REAL", "0") != "1",
        "status": st, "status_vi": WATER_VI.get(st, st), "level": WATER_LEVELS.get(st, 0),
        "score": ev.anomaly_score, "hazard": ev.is_electrical_hazard,
        "factors": ev.critical_factors or [], "actions": ev.recommended_actions or [],
        "ml": {"label": ml.get("predicted_label_vi"), "conf": ml.get("confidence_pct"),
               "score": ml.get("ml_anomaly_score"), "top": ml.get("top_features") or []},
        "actuators": re_.state.model_dump(),
        "scenario": (sim.scenario_mgr.get_active_scenario() or {}).get("id") if sim else None,
        "latest": latest, "series": {k: v[-40:] for k, v in series.items()},
    }


@router.get("/api/water")
async def water():
    return water_summary()


@router.get("/api/water/scenarios")
async def water_scenarios():
    sim = services["simulator"]
    return {"active": (sim.scenario_mgr.get_active_scenario() or {}).get("id"),
            "list": [{"id": s["id"], "name": s["name"]} for s in sim.scenario_mgr.list_scenarios()]}


@router.post("/api/water/{act}")
async def water_act(act: str, request: Request):
    f, w = await form(request), who(request)
    re_, sim = services["rule_engine"], services["simulator"]
    if act == "valve" and f.get("action") in ("OPEN", "CLOSE"):
        mode = "MANUAL" if f.get("mode") == "MANUAL" else "AUTO"
        re_.set_valve(f["action"], mode=mode, source="APP_" + ("REMOTE" if request.state.tunnel else "LAN"))
        text = ("Mở" if f["action"] == "OPEN" else "Đóng") + f" van nước ({w}" + (", thủ công)" if mode == "MANUAL" else ", về tự động)")
    elif act == "alarm" and f.get("muted") in ("0", "1"):
        re_.set_alarm_mute(f["muted"] == "1")
        text = ("Tắt tiếng" if f["muted"] == "1" else "Bật lại") + f" còi báo nước ({w})"
    elif act == "sample" and f.get("op") in ("trigger", "reset"):
        if f["op"] == "trigger":
            pkt, ev = services.get("last_packet"), services.get("last_evaluation")
            readings = {k: r.model_dump() for k, r in pkt.readings.items()} if pkt else {}
            re_.trigger_sample_manually(readings, anomaly_score=ev.anomaly_score if ev else 0.0, status="MANUAL_COMMAND")
            text = f"Lấy mẫu nước kiểm nghiệm ({w})"
        else:
            re_.reset_sample_vial()
            text = f"Đặt lại bình lấy mẫu ({w})"
    elif act == "scenario" and f.get("id", "").replace("_", "").isalnum():
        if not sim.scenario_mgr.activate_scenario(f["id"]):
            return PlainTextResponse("khong co kich ban nay", 404)
        text = f"Chạy kịch bản mô phỏng nước: {f['id']} ({w})"
    else:
        return PlainTextResponse("bad", 400)
    svc.log(text, "info", "water")
    return PlainTextResponse("ok")


# ---------------- theo doi nuoc -> nhat ky chung ----------------
async def water_watch_loop():
    """Ghi lich su khi muc nuoc doi; tu bat lai coi nuoc khi nuoc tro ve binh thuong (tranh tat tieng vinh vien)."""
    import asyncio
    prev = None
    while True:
        await asyncio.sleep(2)
        ev, re_ = services.get("last_evaluation"), services.get("rule_engine")
        if not ev or not re_:
            continue
        cur = ev.status.value
        if prev is not None and cur != prev and cur in WATER_LEVELS:
            lvl = WATER_LEVELS[cur]
            svc.log(f"Nước: {WATER_VI[cur]}", "info" if lvl == 0 else ("warn" if lvl < 3 else "fail"), "water")
        if prev is not None and prev != "NORMAL" and cur == "NORMAL" and re_.state.alarm_muted:
            re_.set_alarm_mute(False)
            svc.log("Còi nước tự bật lại vì nước đã bình thường", "info", "water")
        prev = cur


# ---------------- app di dong (React Native) qua broker MQTT ----------------
APP_ACTIONS = {            # hanh dong -> vai tro toi thieu
    "door.open": "guest", "siren.mute": "member", "siren.quiet": "member", "siren.test": "member",
    "light.set": "member", "water.valve": "member", "water.mute": "member", "ping": "guest",
}


def app_action(username: str, action: str, args: dict) -> dict:
    """Yeu cau tu app qua MQTT (nat/app/<ten>/req). Kiem tra lai tai khoan + vai tro moi lan."""
    u = acc.by_username(username)
    if not u or not Accounts._active(u):
        return {"ok": False, "error": "Tài khoản đã bị khóa hoặc hết hạn"}
    need = APP_ACTIONS.get(action)
    if need is None:
        return {"ok": False, "error": "Không có lệnh này"}
    if RANK[u["role"]] < RANK[need]:
        return {"ok": False, "error": "Tài khoản của bạn không có quyền này"}
    w, uid = f"{u['name']}, app điện thoại", u["id"]
    try:
        if action == "ping":
            return {"ok": True, "result": {"ts": time.time()}}
        if action == "door.open":
            return {"ok": True, "result": {"cmd": svc.queue_open(w, uid=uid)}}
        if action == "siren.mute":
            do_siren_mute(w, uid)
            return {"ok": True, "result": svc.siren_status()}
        if action == "siren.quiet":
            return {"ok": True, "result": do_quiet(args.get("minutes", 0), w, uid)}
        if action == "siren.test":
            svc.test_siren()
            svc.log(f"Thử còi báo động ({w})", uid=uid)
            return {"ok": True}
        if action == "light.set":
            return {"ok": True, "result": do_light(args, w, uid)}
        re_ = services.get("rule_engine")
        if not re_:
            return {"ok": False, "error": "Module nước chưa chạy"}
        if action == "water.valve":
            a = args.get("action")
            if a not in ("OPEN", "CLOSE"):
                raise ValueError("action phải là OPEN hoặc CLOSE")
            mode = "MANUAL" if args.get("mode") == "MANUAL" else "AUTO"
            re_.set_valve(a, mode=mode, source="APP_MQTT")
            svc.log(("Mở" if a == "OPEN" else "Đóng") + f" van nước ({w}" + (", thủ công)" if mode == "MANUAL" else ", về tự động)"),
                    "info", "water", uid=uid)
            return {"ok": True}
        if action == "water.mute":
            m = bool(args.get("muted", True))
            re_.set_alarm_mute(m)
            svc.log(("Tắt tiếng" if m else "Bật lại") + f" còi báo nước ({w})", "info", "water", uid=uid)
            return {"ok": True}
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": False, "error": "Không có lệnh này"}


@router.post("/api/app/login")
async def app_login(request: Request):
    """App dien thoai: dang nhap 1 lan -> nhan tai khoan MQTT rieng (chi dung duoc topic cua minh)."""
    macc, link = services.get("mqtt_accounts"), services.get("hub_link")
    if not macc or not link:
        return err("Hub chưa chạy broker Mosquitto (xem broker/start.sh)", 503)
    blocked = _blocked_resp(request)
    if blocked:
        return blocked
    d = await body_json(request)
    u = acc.authenticate(d.get("username"), d.get("password"))
    if not u:
        _note_login_fail(request, "đăng nhập app")
        return err("Sai tên đăng nhập hoặc mật khẩu (hoặc tài khoản đã bị khóa / hết hạn)", 401)
    _fails.pop(client_ip(request), None)
    pw = macc.app_password(u["username"], rotate=bool(d.get("rotate")))
    await run_in_threadpool(link.sync_accounts)
    host = request.url.hostname or "127.0.0.1"
    tun = request.state.tunnel
    svc.log(f"{u['name']} đăng nhập app điện thoại" + (" (từ xa)" if tun else ""), uid=u["id"])
    return {
        "user": Accounts.public(u),
        "mqtt": {
            "url": (f"wss://{host}/mqtt" if tun else f"ws://{host}:{config.MQTT_WS_PORT}"),
            "proxy_url": f"{'wss' if tun else 'ws'}://{request.url.netloc}/mqtt",
            "username": "app." + u["username"], "password": pw,
            "client_id": f"app-{u['username']}-",
            "topics": {"state": "nat/state/#", "events": "nat/events",
                       "req": f"nat/app/{u['username']}/req", "res": f"nat/app/{u['username']}/res"},
        },
        "actions": sorted(a for a, r in APP_ACTIONS.items() if RANK[u["role"]] >= RANK[r]),
    }


@router.websocket("/mqtt")
async def mqtt_ws_proxy(ws: WebSocket):
    """Chuyen tiep MQTT-qua-WebSocket toi Mosquitto (cong 9001) de app/Wokwi dung duoc qua tunnel https.
    Broker van tu kiem tra mat khau + ACL; hub chi chuyen byte."""
    import asyncio
    import websockets
    if not services.get("hub_link"):
        await ws.close(code=1013)
        return
    await ws.accept(subprotocol="mqtt")
    try:
        async with websockets.connect(f"ws://127.0.0.1:{config.MQTT_WS_PORT}", subprotocols=["mqtt"],
                                      max_size=1 << 16, open_timeout=5) as up:
            async def a2b():
                while True:
                    m = await ws.receive()
                    if m["type"] == "websocket.disconnect":
                        return
                    data = m.get("bytes") if m.get("bytes") is not None else (m.get("text") or "").encode()
                    await up.send(data)

            async def b2a():
                async for m in up:
                    await ws.send_bytes(m if isinstance(m, bytes) else m.encode())
            tasks = [asyncio.create_task(a2b()), asyncio.create_task(b2a())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for x in pending:
                x.cancel()
    except (OSError, WebSocketDisconnect, Exception):           # noqa: BLE001
        pass
    finally:
        try:
            await ws.close()
        except Exception:                                       # noqa: BLE001
            pass
