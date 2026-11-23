"""
Hub Nha An Toan trong FastAPI: bao ve (PIN, LAN/tunnel), app di dong, module cua, coi dung chung, va
API rut gon cho app ve module nuoc.

Quy tac truy cap:
  * /scan /poll /ack (ESP32 cua): chi mang noi bo, qua tunnel cloudflared -> 404.
  * /api/*: can header X-Pin. Sai 5 lan / 10 phut -> khoa IP do 15 phut.
  * Qua tunnel: lenh "dieu khien an toan" (mo cua, van, tat coi) theo allow_open_via_tunnel;
    lenh "quan tri" (van tay, kich ban, mau, thu coi...) theo allow_admin_via_tunnel; POST khac -> 403.
"""
import hmac
import json
import os
import time
from typing import Any, Dict
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response

import config
from lock.service import LockService

router = APIRouter()
services: Dict[str, Any] = {}        # gan tu server/app.py (chung voi api.py)
svc: LockService = None              # tao trong lifespan

PIN_FAILS, PIN_WINDOW, PIN_BLOCK = 5, 600, 900
_fails: Dict[str, list] = {}
_blocked: Dict[str, float] = {}

DEVICE_PATHS = {"/scan", "/poll", "/ack"}
LAN_ONLY = {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}
CONTROL_POST = {"/api/lock/open", "/api/actuators/valve", "/api/actuators/alarm",
                "/api/water/valve", "/api/water/alarm", "/api/siren/mute"}
ADMIN_POST = {"/api/lock/allowed", "/api/scenarios/activate", "/api/scenarios/inject", "/api/sensors/config",
              "/api/baseline/reset", "/api/actuators/sample/trigger", "/api/actuators/sample/reset",
              "/api/water/sample", "/api/water/scenario", "/api/siren/test"}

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
SW_JS = """const C='nat-v2', SHELL=['/','/manifest.json','/static/icon-192.png','/static/icon-512.png','/static/icon.svg'];
self.addEventListener('install',e=>{self.skipWaiting();e.waitUntil(caches.open(C).then(c=>c.addAll(SHELL)).catch(()=>{}));});
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==C).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);
  if(e.request.method!=='GET'||u.origin!==location.origin||u.pathname.startsWith('/api/'))return;
  e.respondWith(fetch(e.request).then(r=>{const cp=r.clone();caches.open(C).then(c=>c.put(e.request,cp));return r;})
    .catch(()=>caches.match(e.request).then(r=>r||new Response('Mat ket noi toi hub',{status:503,headers:{'Content-Type':'text/plain; charset=utf-8'}}))));
});"""


def init_hub(app_services: Dict[str, Any], lock_service: LockService):
    global services, svc
    services = app_services
    svc = lock_service


# ---------------- bao ve ----------------
def via_tunnel(request: Request) -> bool:
    # Co header Cloudflare tu BAT KY nguon nao -> coi la tu xa (an toan ca khi chay trong Docker, noi
    # cloudflared khong den tu 127.0.0.1). Nguoi trong LAN gia header chi tu ha quyen cua chinh minh.
    return bool(request.headers.get("cf-ray") or request.headers.get("cf-connecting-ip"))


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "?"
    # Chi tin IP trong header khi ket noi den tu chinh may nay (cloudflared), de khong ai doi IP gia ma ne khoa PIN.
    if via_tunnel(request) and peer in ("127.0.0.1", "::1"):
        return request.headers.get("cf-connecting-ip", "tunnel")
    return peer


def _pin_check(request: Request):
    ip, now = client_ip(request), time.time()
    if _blocked.get(ip, 0) > now:
        return PlainTextResponse("locked", 429)
    if hmac.compare_digest(request.headers.get("x-pin", "").encode(), svc.pin.encode()):
        _fails.pop(ip, None)
        return None
    recent = [t for t in _fails.get(ip, []) if now - t < PIN_WINDOW] + [now]
    if len(recent) >= PIN_FAILS:
        _blocked[ip] = now + PIN_BLOCK
        recent = []
        svc.log(f"Canh bao: IP {ip} nhap sai PIN nhieu lan, khoa 15 phut", "warn")
    _fails[ip] = recent
    return PlainTextResponse("pin", 401)


async def guard(request: Request, call_next):
    path, tun = request.url.path, via_tunnel(request)
    request.state.tunnel = tun
    if tun and (path in DEVICE_PATHS or path in LAN_ONLY):
        return PlainTextResponse("not found", 404)
    if path.startswith("/api/"):
        if svc is None:
            return PlainTextResponse("dang khoi dong", 503)
        denied = _pin_check(request)
        if denied:
            return denied
        if tun and request.method not in ("GET", "HEAD"):
            if path in CONTROL_POST:
                if not svc.open_via_tunnel:
                    return PlainTextResponse("dieu khien tu xa dang tat", 403)
            elif path in ADMIN_POST:
                if not svc.admin_via_tunnel:
                    return PlainTextResponse("chi lam duoc trong mang noi bo", 403)
            else:
                return PlainTextResponse("khong cho phep qua tunnel", 403)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if path.startswith("/api/") or path in DEVICE_PATHS:
        resp.headers["Cache-Control"] = "no-store"
    return resp


async def form(request: Request) -> dict:
    raw = (await request.body())[:2048].decode(errors="replace")
    return {k: v[0] for k, v in parse_qs(raw).items()}


def who(request: Request) -> str:
    return "tu xa" if request.state.tunnel else "app"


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
    return PlainTextResponse(text, code)


@router.post("/ack", include_in_schema=False)
async def dev_ack(request: Request):
    code, text = svc.handle_ack(await form(request))
    return PlainTextResponse(text, code)


# ---------------- cua ----------------
@router.get("/api/lock/status")
async def lock_status(request: Request):
    st = svc.status()
    tun = request.state.tunnel
    st.update({"remote": tun, "can_open": (not tun) or svc.open_via_tunnel,
               "can_admin": (not tun) or svc.admin_via_tunnel, "siren": svc.siren_status()})
    return st


@router.post("/api/lock/open")
async def lock_open(request: Request):
    svc.queue_open("tu xa qua tunnel, app" if request.state.tunnel else "app trong mang noi bo")
    return PlainTextResponse("queued")


@router.post("/api/lock/allowed")
async def lock_allowed(request: Request):
    f = await form(request)
    try:
        ids = {int(x) for x in f.get("ids", "").split(",") if x.strip()}
    except ValueError:
        return PlainTextResponse("bad", 400)
    if not ids or any(i < 1 or i > 127 for i in ids):
        return PlainTextResponse("can it nhat 1 ID, moi ID tu 1 den 127", 400)
    svc.set_allowed(ids)
    return {"allowed": sorted(ids)}


@router.get("/api/history")
async def history(n: int = 200):
    return {"events": svc.history(max(1, min(n, 500)))}


# ---------------- coi dung chung ----------------
@router.post("/api/siren/mute")
async def siren_mute(request: Request):
    re_ = services.get("rule_engine")
    water = bool(re_ and re_.state.alarm_active and not re_.state.alarm_muted)
    if water:
        re_.set_alarm_mute(True)
    intr = svc.silence_intrusion()
    svc.log(f"Tat coi bao dong ({who(request)})" if (water or intr) else f"Tat coi: coi dang im ({who(request)})", "info")
    return PlainTextResponse("ok")


@router.post("/api/siren/test")
async def siren_test(request: Request):
    svc.test_siren()
    svc.log(f"Thu coi bao dong ({who(request)})")
    return PlainTextResponse("ok")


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
        text = ("Mo" if f["action"] == "OPEN" else "Dong") + f" van nuoc ({w}, che do {mode})"
    elif act == "alarm" and f.get("muted") in ("0", "1"):
        re_.set_alarm_mute(f["muted"] == "1")
        text = ("Tat tieng" if f["muted"] == "1" else "Bat lai") + f" coi bao nuoc ({w})"
    elif act == "sample" and f.get("op") in ("trigger", "reset"):
        if f["op"] == "trigger":
            pkt, ev = services.get("last_packet"), services.get("last_evaluation")
            readings = {k: r.model_dump() for k, r in pkt.readings.items()} if pkt else {}
            re_.trigger_sample_manually(readings, anomaly_score=ev.anomaly_score if ev else 0.0, status="MANUAL_COMMAND")
            text = f"Lay mau nuoc ({w})"
        else:
            re_.reset_sample_vial()
            text = f"Dat lai binh mau ({w})"
    elif act == "scenario" and f.get("id", "").replace("_", "").isalnum():
        if not sim.scenario_mgr.activate_scenario(f["id"]):
            return PlainTextResponse("khong co kich ban nay", 404)
        text = f"Mo phong kich ban nuoc: {f['id']}"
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
            svc.log(f"Nuoc: {WATER_VI[cur]}", "info" if lvl == 0 else ("warn" if lvl < 3 else "fail"), "water")
        if cur == "NORMAL" and re_.state.alarm_muted:
            re_.set_alarm_mute(False)
            svc.log("Coi nuoc tu bat lai vi nuoc da binh thuong", "info", "water")
        prev = cur
