// ===== BAN MO PHONG WOKWI (web) - sinh tu firmware/water/esp32_smart_water_guardian.ino =====
// Bien tro thay cac dau do analog; cong tac gat = ro dien; chip-ads1115 = ADC ngoai. Khong co bi mat that.
#define WOKWI 1
#define WOKWI_OFFLINE 1
/*
 * Smart Water Guardian - ESP32 Firmware
 * 
 * Hardware:
 *  - ESP32 DevKit V1 (Wi-Fi 2.4GHz)
 *  - Analog pH Sensor (GPIO 34)
 *  - Analog TDS / EC Sensor (GPIO 35)
 *  - Analog Turbidity Sensor (GPIO 32)
 *  - DS18B20 Digital Temperature Sensor (GPIO 4)
 *  - Optocoupled Electrical Leakage Sensor (GPIO 14)
 *  - Relay 1: Solenoid Water Valve (GPIO 26)
 *  - Relay 2: Solenoid Sample Preservation Vial (GPIO 27)
 *  - Buzzer Siren (GPIO 25)
 *  - ORP probe transmitter (GPIO 33), Free-chlorine transmitter (GPIO 36/VP), NH4+ ISE transmitter (GPIO 39/VN)
 *  - ADS1115 16-bit I2C ADC @0x48 (SDA 21, SCL 22): A0 = NO3- ISE, A1 = UV254 absorbance
 *    (ESP32 chi co 6 chan ADC1 dung duoc khi bat WiFi -> 2 kenh con lai qua ADC ngoai)
 *  => du 10 chi so nuoc (pH, EC, TDS, do duc, ORP, clo du, nhiet do, NH4+, NO3-, UV254) + ro dien
 * 
 * MQTT Topics:
 *  - Publish Telemetry: "water/telemetry"
 *  - Subscribe Valve Cmd: "water/cmd/valve"
 *  - Subscribe Sample Cmd: "water/cmd/sample"
 *  - Subscribe Alarm Cmd: "water/cmd/alarm"
 */

#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <Wire.h>
#include <Adafruit_ADS1X15.h>

// Wi-Fi & MQTT: dat trong secrets.h (khong dua len git). Broker Mosquitto bat buoc dang nhap:
// tai khoan "water-01", mat khau trong data/mqtt/creds.json cua hub; ACL chi cho ghi water/telemetry,
// water/status/#, doc water/cmd/#.
#if __has_include("secrets.h")
#include "secrets.h"
#endif
#ifndef WIFI_SSID
#define WIFI_SSID "YOUR_WIFI_SSID"
#define WIFI_PASS "YOUR_WIFI_PASSWORD"
#endif
#ifndef MQTT_HOST
#define MQTT_HOST "192.168.1.100"          // IP may chay hub + broker
#endif
#ifndef MQTT_PASS
#define MQTT_PASS "doi-trong-secrets-h"
#endif
// Mo phong Wokwi (wokwi/water): WiFi Wokwi-GUEST, may that = host.wokwi.internal; bien tro thay cam bien analog
#ifdef WOKWI
#undef WIFI_SSID
#undef WIFI_PASS
#undef MQTT_HOST
#define WIFI_SSID "Wokwi-GUEST"
#define WIFI_PASS ""
#define MQTT_HOST "host.wokwi.internal"
#endif
const char* MQTT_SERVER = MQTT_HOST;
const int   MQTT_PORT = 1883;
const char* MQTT_USER = "water-01";
const char* DEVICE_ID = "water-guardian-node-01";

// Pin Definitions
#define PIN_PH               34
#define PIN_TDS              35
#define PIN_TURBIDITY        32
#define PIN_ONEWIRE_TEMP     4
#define PIN_LEAK_SENSOR      14
#define PIN_RELAY_VALVE      26
#define PIN_RELAY_SAMPLE     27
#define PIN_BUZZER           25
#define PIN_ORP              33
#define PIN_CHLORINE         36   // VP, ADC1_CH0
#define PIN_NH4              39   // VN, ADC1_CH3
#define ADS_CH_NO3           0
#define ADS_CH_UV254         1

// Sensors & Communication Objects
OneWire oneWire(PIN_ONEWIRE_TEMP);
DallasTemperature tempSensor(&oneWire);
WiFiClient espClient;
PubSubClient mqttClient(espClient);
Adafruit_ADS1115 ads;
bool adsOk = false;

// Actuator States
bool valveOpen = true;
bool samplePreserved = false;
bool alarmActive = false;
unsigned long lastTelemetryTime = 0;
const unsigned long TELEMETRY_INTERVAL_MS = 1000;

// Forward Declarations
void setupWiFi();
void reconnectMQTT();
void mqttCallback(char* topic, byte* payload, unsigned int length);
float readPH();
float readTDS(float temperature);
float readTurbidity();
float readTemperature();
bool  readElectricalLeak();
float readORP();
float readChlorine();
float readNH4();
float readNO3();
float readUV254();
void  publishTelemetry();

void setup() {
  Serial.begin(115200);
  delay(1000);
  Serial.println("\n[SWG] Smart Water Guardian ESP32 Node Booting...");

  // Actuator Pin Modes
  pinMode(PIN_RELAY_VALVE, OUTPUT);
  pinMode(PIN_RELAY_SAMPLE, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LEAK_SENSOR, INPUT_PULLDOWN);
  analogSetAttenuation(ADC_11db);          // ADC 0..3.3 V
  Wire.begin(21, 22);
  adsOk = ads.begin(0x48);
  if (adsOk) ads.setGain(GAIN_ONE);        // +-4.096 V, 0.125 mV/bit
  Serial.printf("[ADS1115] %s\n", adsOk ? "OK (NO3-, UV254)" : "KHONG THAY -> NO3-/UV254 bao OFFLINE");

  // Initial State: Valve OPEN (Relay active LOW or HIGH depending on module)
  digitalWrite(PIN_RELAY_VALVE, HIGH);
  digitalWrite(PIN_RELAY_SAMPLE, LOW);
  digitalWrite(PIN_BUZZER, LOW);

  // Init Temperature Sensor
  tempSensor.begin();

  // Setup Wi-Fi & MQTT
  setupWiFi();
  espClient.setTimeout(2);                 // toi da 2 s moi lan noi broker (mac dinh co the chan lau)
  mqttClient.setSocketTimeout(2);
  mqttClient.setServer(MQTT_SERVER, MQTT_PORT);
  mqttClient.setBufferSize(2200);          // goi telemetry 11 chi so ~1.6 KB; mac dinh PubSubClient chi 256 byte -> mat goi
  mqttClient.setCallback(mqttCallback);
}

void loop() {
  // 1) AN TOAN TRUOC: ro dien -> ngat van ngay, khong cho mang/broker
  if (readElectricalLeak()) {
    if (valveOpen) {
      digitalWrite(PIN_RELAY_VALVE, LOW); // Immediate Close
      digitalWrite(PIN_BUZZER, HIGH);     // Immediate Siren
      valveOpen = false;
      alarmActive = true;
      Serial.println("[EMERGENCY] LOCAL ELECTRICAL LEAK DETECTED! Closed valve immediately!");
    }
  }

  // 2) Mang: khong chan vong lap. WiFi tu noi lai; broker thu lai gian dan 5 s -> 60 s,
  //    moi lan thu toi da ~2 s (setTimeout), de vong lap van kiem tra ro dien lien tuc.
  static unsigned long lastWifiTry = 0, lastMqttTry = 0, mqttBackoff = 5000;
  if (WiFi.status() != WL_CONNECTED) {
    if (millis() - lastWifiTry > 10000) { lastWifiTry = millis(); WiFi.reconnect(); }
  } else if (!mqttClient.connected()) {
#ifdef WOKWI_OFFLINE
    // wokwi.com ban mien phi khong vao duoc broker trong nha -> chi chay mach + luat an toan tai cho
    static bool told = false;
    if (!told) { told = true; Serial.println("[MQTT] Mo phong web: khong co broker, chay luat an toan tai cho"); }
    if (false)
#endif
    if (millis() - lastMqttTry > mqttBackoff) {
      lastMqttTry = millis();
      reconnectMQTT();
      mqttBackoff = mqttClient.connected() ? 5000 : min(mqttBackoff * 2, 60000UL);
    }
  } else {
    mqttClient.loop();
  }

  // Periodic Telemetry Publishing
  unsigned long now = millis();
  if (now - lastTelemetryTime >= TELEMETRY_INTERVAL_MS) {
    lastTelemetryTime = now;
    publishTelemetry();
  }
}

void setupWiFi() {
  Serial.printf("[WIFI] Connecting to %s...", WIFI_SSID);
  WiFi.mode(WIFI_STA);
#ifdef WOKWI
  WiFi.begin(WIFI_SSID, WIFI_PASS, 6);
#else
  WiFi.begin(WIFI_SSID, WIFI_PASS);
#endif

  int attempts = 0;
  while (WiFi.status() != WL_CONNECTED && attempts < 20) {
    delay(500);
    Serial.print(".");
    attempts++;
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("\n[WIFI] Connected! IP: %s\n", WiFi.localIP().toString().c_str());
  } else {
    Serial.println("\n[WIFI] Connection failed. Running in offline fallback mode.");
  }
}

void reconnectMQTT() {
  while (!mqttClient.connected()) {
    Serial.print("[MQTT] Attempting connection to broker...");
    // LWT: mat ket noi -> broker tu bao "offline" (giu lai) tren water/status/node
    if (mqttClient.connect(DEVICE_ID, MQTT_USER, MQTT_PASS, "water/status/node", 1, true, "offline")) {
      mqttClient.publish("water/status/node", "online", true);
      Serial.println("connected!");
      mqttClient.subscribe("water/cmd/#");
    } else {
      Serial.printf("failed, rc=%d (5 = sai mat khau). Thu lai sau 5 giay\n", mqttClient.state());
      break;
    }
  }
}

void mqttCallback(char* topic, byte* payload, unsigned int length) {
  String topicStr = String(topic);
  String message = "";
  for (unsigned int i = 0; i < length; i++) {
    message += (char)payload[i];
  }
  Serial.printf("[MQTT] Message arrived [%s]: %s\n", topicStr.c_str(), message.c_str());

  if (topicStr == "water/cmd/valve") {
    if (message.indexOf("CLOSE") >= 0) {
      digitalWrite(PIN_RELAY_VALVE, LOW);
      valveOpen = false;
      Serial.println("[ACTUATOR] Valve CLOSED by MQTT command");
    } else if (message.indexOf("OPEN") >= 0) {
      digitalWrite(PIN_RELAY_VALVE, HIGH);
      valveOpen = true;
      Serial.println("[ACTUATOR] Valve OPENED by MQTT command");
    }
  } else if (topicStr == "water/cmd/sample") {
    digitalWrite(PIN_RELAY_SAMPLE, HIGH);
    delay(2000); // Trigger solenoid vial filler for 2 seconds
    digitalWrite(PIN_RELAY_SAMPLE, LOW);
    samplePreserved = true;
    Serial.println("[ACTUATOR] Water sample locked into vial!");
  } else if (topicStr == "water/cmd/alarm") {
    if (message.indexOf("true") >= 0 || message.indexOf("MUTE") >= 0) {
      digitalWrite(PIN_BUZZER, LOW);
      alarmActive = false;
    } else {
      digitalWrite(PIN_BUZZER, HIGH);
      alarmActive = true;
    }
  }
}

// Sensor Readings with Analog ADC Calibration
float readPH() {
  int raw = analogRead(PIN_PH);
  float voltage = raw * (3.3 / 4095.0);
  // Standard pH-4502C calibration curve: pH = 7.0 + ((2.5 - voltage) * 3.5)
  float ph = 7.0 + ((2.5 - voltage) * 3.5);
  return constrain(ph, 0.0, 14.0);
}

float readTemperature() {
  tempSensor.requestTemperatures();
  float t = tempSensor.getTempCByIndex(0);
  if (t < -50.0 || t > 100.0) return 27.5; // Fallback to nominal if unplugged
  return t;
}

float readTDS(float temperature) {
  int raw = analogRead(PIN_TDS);
  float voltage = raw * (3.3 / 4095.0);
  // Temperature compensation formula
  float compensationCoeff = 1.0 + 0.02 * (temperature - 25.0);
  float compVoltage = voltage / compensationCoeff;
  float tds = (133.42 * compVoltage * compVoltage * compVoltage - 255.86 * compVoltage * compVoltage + 857.39 * compVoltage) * 0.5;
  return max(0.0f, tds);
}

float readTurbidity() {
  int raw = analogRead(PIN_TURBIDITY);
  // Cam bien ra 0..4.5 V -> cau chia 10k/20k (x2/3) vao ADC; nhan lai 1.5 de ra dien ap cam bien
  float voltage = raw * (3.3 / 4095.0) * 1.5;
  if (voltage < 2.5) return 3000.0;        // ngoai vung duong cong: rat duc
  // Standard turbidity sensor equation (e.g. DFRobot SEN0189)
  float ntu = -1120.4 * voltage * voltage + 5742.3 * voltage - 4352.9;
  return constrain(ntu, 0.0, 3000.0);
}

// Bo chuyen doi (transmitter) cua cac dau do hoa chat ra 0..3.3 V tuyen tinh theo thang do:
static float adcVolt(int pin) { return analogRead(pin) * (3.3 / 4095.0); }
float readORP()      { return (adcVolt(PIN_ORP) - 1.65) / 1.65 * 2000.0; }   // -2000..+2000 mV
float readChlorine() { return adcVolt(PIN_CHLORINE) / 3.3 * 5.0; }           // 0..5 mg/L clo du
float readNH4()      { return adcVolt(PIN_NH4) / 3.3 * 2.0; }                // 0..2 mg/L amoni
float readNO3() {                                                              // 0..50 mg/L nitrat
  if (!adsOk) return NAN;
  return constrain(ads.computeVolts(ads.readADC_SingleEnded(ADS_CH_NO3)), 0.0, 3.3) / 3.3 * 50.0;
}
float readUV254() {                                                            // 0..0.5 /cm
  if (!adsOk) return NAN;
  return constrain(ads.computeVolts(ads.readADC_SingleEnded(ADS_CH_UV254)), 0.0, 3.3) / 3.3 * 0.5;
}

bool readElectricalLeak() {
  return digitalRead(PIN_LEAK_SENSOR) == HIGH;
}

static void addReading(JsonObject readings, const char* key, float value, const char* unit, float scale,
                       const char* status = "LIVE") {
  JsonObject r = readings[key].to<JsonObject>();
  r["sensor"] = key;
  bool ok = !isnan(value);
  r["value"] = ok ? round(value * scale) / scale : 0.0;
  r["unit"] = unit;
  r["source"] = "hardware";
  r["status"] = ok ? status : "OFFLINE";
}

void publishTelemetry() {
  float temp = readTemperature();
  float ph = readPH();
  float tds = readTDS(temp);
  float ec = tds * 2.0; // Approximation: EC (uS/cm) ~ 2 * TDS (ppm)
  float turbidity = readTurbidity();
  float orp = readORP(), cl = readChlorine(), nh4 = readNH4(), no3 = readNO3(), uv = readUV254();
  bool leak = readElectricalLeak();

  // JSON khop schema backend (core/models.py TelemetryPacket), du 11 chi so
  JsonDocument doc;
  doc["device_id"] = DEVICE_ID;
  doc["wifi_rssi"] = WiFi.RSSI();
  doc["firmware_version"] = "1.3.0-esp32-10ch";
  JsonObject readings = doc["readings"].to<JsonObject>();
  addReading(readings, "ph", ph, "pH", 100);
  addReading(readings, "ec", ec, "uS/cm", 10);
  addReading(readings, "tds", tds, "ppm", 10);
  addReading(readings, "turbidity", turbidity, "NTU", 100);
  addReading(readings, "orp", orp, "mV", 1);
  addReading(readings, "chlorine", cl, "mg/L", 100, "BETA");
  addReading(readings, "temperature", temp, "degC", 10);
  addReading(readings, "nh4", nh4, "mg/L", 1000, "BETA");
  addReading(readings, "no3", no3, "mg/L", 10, "BETA");
  addReading(readings, "uv254", uv, "cm-1", 1000, "BETA");
  addReading(readings, "electrical_leak", leak ? 1.0 : 0.0, "state", 1);

  static char jsonBuffer[2048];
  size_t n = serializeJson(doc, jsonBuffer, sizeof(jsonBuffer));
  bool sent = mqttClient.connected() && mqttClient.publish("water/telemetry", (const uint8_t*)jsonBuffer, n, false);
  Serial.printf("[DO] pH %.2f | EC %.0f | TDS %.0f ppm | duc %.1f NTU | ORP %.0f mV | Clo %.2f | %.1f C\n",
                ph, ec, tds, turbidity, orp, cl, temp);
  Serial.printf("     NH4 %.3f | NO3 %.1f | UV254 %.3f | ro dien %s | van %s -> %s (%u byte)\n",
                nh4, no3, uv, leak ? "CO" : "khong", valveOpen ? "MO" : "DONG",
                sent ? "da gui MQTT" : "chua gui (mat broker)", (unsigned)n);
}
