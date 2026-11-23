"""
Server duy nhat cua Nha An Toan: module nuoc (Smart Water Guardian) + cua van tay + coi dung chung + app.
"""
import asyncio
import os
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

import config
from core.database import WaterDatabase
from core.anomaly_detector import WaterAnomalyDetector
from core.rule_engine import WaterRuleEngine
from core.event_bus import bus
from core.models import TelemetryPacket, AnomalyEvaluation
from simulator.water_simulator import WaterSimulator
from mqtt_broker.embedded_broker import EmbeddedMQTTBroker
from mqtt_broker.client import MQTTBridge
from server.routes.api import router as api_router, init_services
from server.routes.ws import hub
from server.routes import hub as nat
from lock.service import LockService
from lock.accounts import Accounts

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s"
)
logger = logging.getLogger("App")

# Shared state container
app_state = {
    "db": None,
    "detector": None,
    "rule_engine": None,
    "simulator": None,
    "broker": None,
    "mqtt_bridge": None,
    "last_evaluation": None,
    "last_packet": None,
    "lock": None
}


async def on_telemetry_raw(packet: TelemetryPacket):
    detector: WaterAnomalyDetector = app_state["detector"]
    rule_engine: WaterRuleEngine = app_state["rule_engine"]
    db: WaterDatabase = app_state["db"]

    evaluation, enriched_packet = detector.evaluate(packet)
    app_state["last_evaluation"] = evaluation
    app_state["last_packet"] = enriched_packet

    # Save to SQLite time-series
    readings_dict = {k: r.model_dump() for k, r in enriched_packet.readings.items()}
    db.record_telemetry(
        timestamp=enriched_packet.timestamp,
        device_id=enriched_packet.device_id,
        readings_dict=readings_dict,
        anomaly_score=evaluation.anomaly_score,
        status=evaluation.status.value
    )

    # Process safety rules and actuators
    rule_engine.process_evaluation(evaluation, enriched_packet)

    # Broadcast live update to all WebSocket clients
    payload = {
        "type": "TELEMETRY_UPDATE",
        "timestamp": enriched_packet.timestamp,
        "device_id": enriched_packet.device_id,
        "readings": readings_dict,
        "anomaly_score": evaluation.anomaly_score,
        "status": evaluation.status.value,
        "is_electrical_hazard": evaluation.is_electrical_hazard,
        "critical_factors": evaluation.critical_factors,
        "sensor_diagnostics": evaluation.sensor_diagnostics,
        "recommended_actions": evaluation.recommended_actions,
        "ml_prediction": evaluation.ml_prediction,
        "actuators": rule_engine.state.model_dump(),
        "active_scenario": app_state["simulator"].scenario_mgr.get_active_scenario()
    }
    await hub.broadcast(payload)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Khoi dong Nha An Toan...")
    os.makedirs(config.DATA_DIR, exist_ok=True)

    # 0. Module cua van tay + coi dung chung
    accounts = Accounts(os.path.join(config.DATA_DIR, "hub.db"))
    lock_svc = LockService(accounts=accounts)
    app_state["lock"] = lock_svc

    # 1. Database
    db = WaterDatabase()
    app_state["db"] = db

    # 2. Anomaly Engine & Rule Engine
    detector = WaterAnomalyDetector()
    rule_engine = WaterRuleEngine(db)
    app_state["detector"] = detector
    app_state["rule_engine"] = rule_engine

    # 3. Embedded MQTT Broker (allows real ESP32 on port 1883)
    broker = EmbeddedMQTTBroker(host=config.MQTT_BIND, port=config.MQTT_PORT)
    await broker.start()
    app_state["broker"] = broker

    # 4. MQTT Bridge client
    mqtt_bridge = MQTTBridge(broker_host=config.MQTT_HOST, broker_port=config.MQTT_PORT)
    await mqtt_bridge.start()
    app_state["mqtt_bridge"] = mqtt_bridge

    # 5. Physics Simulator
    simulator = WaterSimulator(publish_interval=1.0)
    simulator.mqtt_client = mqtt_bridge.client
    app_state["simulator"] = simulator

    # Inject dependencies into API routes
    init_services(app_state)
    # Coi tren board cua keu khi he thong nuoc bao dong (chua bi tat tieng)
    lock_svc.water_alarm = lambda: rule_engine.state.alarm_active and not rule_engine.state.alarm_muted

    def _water_mute():
        if rule_engine.state.alarm_active and not rule_engine.state.alarm_muted:
            rule_engine.set_alarm_mute(True)
            return True
        return False
    lock_svc.water_mute = _water_mute
    nat.init_hub(app_state, lock_svc, accounts)

    # 6. Subscribe anomaly detection pipeline to telemetry events
    bus.subscribe("telemetry_raw", on_telemetry_raw)

    # Start simulation loop
    await simulator.start()
    watcher = asyncio.create_task(nat.water_watch_loop())
    lock_svc.log(f"Hub khoi dong tai cong {config.SERVER_PORT}")

    yield

    watcher.cancel()

    logger.info("Dung Nha An Toan...")
    await simulator.stop()
    await mqtt_bridge.stop()
    if broker:
        await broker.stop()


app = FastAPI(
    title="Nha An Toan API",
    description="Cua van tay + giam sat an toan nguon nuoc. Moi /api/* can header X-Pin.",
    version="2.0.0",
    lifespan=lifespan
)

# Bao ve: PIN cho /api/*, chan duong thiet bi va /docs qua tunnel, gioi han quyen tu xa
app.middleware("http")(nat.guard)

app.include_router(nat.router)
app.include_router(api_router)
app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")
