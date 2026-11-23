// ===== BAN MO PHONG WOKWI (web) - sinh tu firmware/esp32_combo/esp32_combo.ino =====
// Khong co secrets.h -> dung gia tri gia (khong dua bi mat that len mang).
// AS608 duoc thay bang 3 nut: Ngon A, Ngon B (da dang ky o ID 3, 4), Ngon la.
// WOKWI_OFFLINE: wokwi.com khong vao duoc hub trong nha -> hub gia lap tai cho (mo khoa, den, coi).
#define WOKWI 1
#define WOKWI_OFFLINE 1
// ESP32 COMBO: MOT board lam CA HAI vai - nut quet van tay (A) va nut khoa (B).
// Van di qua host that su: quet van tay -> gui /scan (ky khoa A) -> host ra lenh -> chinh board nay
// hoi /poll (ky khoa B) -> nhan lenh -> dong relay. Dung de thu ca chuoi khi chi co 1 board.
//
// Day (nhu ban 1 board): AS608 TX->16, RX->17, VCC->3V3 | LCD SDA 21, SCL 22 | Relay IN->26 | LED->330ohm->23 | Coi->19
// Lenh Serial (115200): e<id> dang ky | d<id> xoa | c dem | x roi xx xoa toan bo

// combo-3.0: noi chuyen voi hub QUA BROKER MQTT (Mosquitto), van giu chu ky HMAC theo nonce nhu ban HTTP.
//   gui  nat/door/door-01/req/<poll|scan|ack|job>   nhan nat/door/door-01/res (hoi-dap, QoS 1)
//   nhan nat/door/door-01/kick (hub bao co viec -> hoi ngay)  gui nat/door/door-01/status (retain + LWT "offline")
// USE_MQTT 0 = quay ve HTTP cu (/scan /poll /ack /job).
#define USE_MQTT 1

#include <WiFi.h>
#if USE_MQTT
#include <ArduinoMqttClient.h>
#else
#include <HTTPClient.h>
#endif
#include <Preferences.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include "mbedtls/md.h"

// ---------- Mo phong Wokwi (wokwi/README.md): bien dich voi -DWOKWI ----------
// Wokwi khong co cam bien van tay AS608 -> thay bang 3 nut bam (2 ngon "da biet" + 1 ngon la), cung API.
// Mang: WiFi "Wokwi-GUEST"; broker = may that qua Private Gateway (host.wokwi.internal).
#ifdef WOKWI
#define FINGERPRINT_OK 0x00
#define FINGERPRINT_NOFINGER 0x02
#define FINGERPRINT_IMAGEFAIL 0x03
#define FINGERPRINT_ENROLLMISMATCH 0x0A
#define FINGERPRINT_NOTFOUND 0x09
#define FINGERPRINT_BADLOCATION 0x0B
const int SIM_BTN_A = 32, SIM_BTN_B = 33, SIM_BTN_X = 25;   // ngon A, ngon B, ngon la
#ifndef SIM_SLOT_A
#define SIM_SLOT_A 3     // o tren "cam bien" ung voi ngon A (khop voi van tay da gan trong hub)
#endif
#ifndef SIM_SLOT_B
#define SIM_SLOT_B 4
#endif
class SimFinger {
 public:
  uint16_t fingerID = 0, confidence = 0, templateCount = 0;
  char db[128] = {0};          // o -> ngon ('A','B','X'), 0 = trong
  char buf[3] = {0, 0, 0};     // 2 bo dem anh
  char img = 0;
  void begin(uint32_t) {
    pinMode(SIM_BTN_A, INPUT_PULLUP); pinMode(SIM_BTN_B, INPUT_PULLUP); pinMode(SIM_BTN_X, INPUT_PULLUP);
    db[SIM_SLOT_A] = 'A'; db[SIM_SLOT_B] = 'B';
  }
  bool verifyPassword() { return true; }
  uint8_t getImage() {
    img = !digitalRead(SIM_BTN_A) ? 'A' : !digitalRead(SIM_BTN_B) ? 'B' : !digitalRead(SIM_BTN_X) ? 'X' : 0;
    return img ? FINGERPRINT_OK : FINGERPRINT_NOFINGER;
  }
  uint8_t image2Tz(uint8_t slot = 1) { if (!img) return FINGERPRINT_IMAGEFAIL; buf[slot] = img; return FINGERPRINT_OK; }
  uint8_t createModel() { return buf[1] && buf[1] == buf[2] ? FINGERPRINT_OK : FINGERPRINT_ENROLLMISMATCH; }
  uint8_t storeModel(uint16_t id) { if (id < 1 || id > 127) return FINGERPRINT_BADLOCATION; db[id] = buf[1]; return FINGERPRINT_OK; }
  uint8_t loadModel(uint16_t id) { return id < 128 && db[id] ? FINGERPRINT_OK : FINGERPRINT_BADLOCATION; }
  uint8_t deleteModel(uint16_t id) { if (id < 128) db[id] = 0; return FINGERPRINT_OK; }
  uint8_t emptyDatabase() { memset(db, 0, sizeof(db)); return FINGERPRINT_OK; }
  uint8_t getTemplateCount() { templateCount = 0; for (int i = 1; i < 128; i++) templateCount += db[i] != 0; return FINGERPRINT_OK; }
  uint8_t fingerSearch() {
    for (int i = 1; i < 128; i++) if (db[i] && db[i] == buf[1]) { fingerID = i; confidence = 140; return FINGERPRINT_OK; }
    return FINGERPRINT_NOTFOUND;
  }
};
#else
#include <Adafruit_Fingerprint.h>
#endif

#if __has_include("secrets.h")
#include "secrets.h"
#else
// Ban Wokwi tren web: KHONG dua bi mat that len mang. Gia tri gia -> mach van chay, hub se tu choi chu ky.
#define WIFI_SSID "Wokwi-GUEST"
#define WIFI_PASS ""
#define HOST_IP "host.wokwi.internal"
#define HOST_PORT 8088
#define READER_KEY "doi-trong-secrets-h"
#define LOCK_KEY "doi-trong-secrets-h"
#define MQTT_PASS "doi-trong-secrets-h"
#endif
#ifdef WOKWI
#undef WIFI_SSID
#undef WIFI_PASS
#undef HOST_IP
#define WIFI_SSID "Wokwi-GUEST"
#define WIFI_PASS ""
#define HOST_IP "host.wokwi.internal"
#endif

const int FP_RX_PIN = 16;
const int FP_TX_PIN = 17;
const int RELAY_PIN = 26;
const int LED_PIN = 23;        // LED NHAN: sang khi relay dong (vai khoa)
const int LED_SEND_PIN = 18;   // LED GUI : sang khi quet/gui len host, nhay khi van tay sai (vai doc van tay)
const int BUZZER_PIN = 19;
// Den phong mo phong: mac dinh dung LED NHAN (GPIO23). Cam them LED rieng (vd GPIO27 + 330 ohm) thi doi so nay
// de LED NHAN tiep tuc bao relay.
#ifdef WOKWI
const int LIGHT_PIN = 27;      // mo phong: "den trong nha" rieng (PWM), LED NHAN van bao relay khoa
#else
const int LIGHT_PIN = LED_PIN;
#endif
const bool BUZZER_ENABLED = false;   // false = tam tat coi cho tieng bip thuong (chi dung den LED)
const bool ALARM_BUZZER = true;      // coi BAO DONG dung chung (nuoc / dot nhap / thu) van keu du tat bip thuong
const unsigned long ALARM_STALE_MS = 5000;   // mat lien lac host qua lau -> tu tat coi
const char* FW_VERSION = "combo-3.0";
const char* DEVICE_ID = "door-01";       // = ten dang nhap MQTT, ACL chi cho dung topic nat/door/door-01/...
const int MQTT_PORT_NUM = 1883;
#if USE_MQTT && !defined(MQTT_PASS)
#error "Them #define MQTT_PASS vao secrets.h (mat khau door-01 trong data/mqtt/creds.json cua hub)"
#endif

const bool RELAY_ACTIVE_LOW = true;
const unsigned long OPEN_TIME_MS = 3000;
const unsigned long POLL_MS = USE_MQTT ? 1500 : 400;   // MQTT: hub "kick" khi co viec, hoi dinh ky chi de giu nhip
const int CONFIDENCE_MIN = 50;   // AS608 da tu loc khop; nguong nay chi chan khop qua yeu
const int MAX_FAILS = 3;

LiquidCrystal_I2C lcd(0x27, 16, 2);
#ifdef WOKWI
SimFinger finger;
#else
Adafruit_Fingerprint finger(&Serial2);
#endif
Preferences prefs;

bool sensorOk = false;
bool lcdOk = false;
int failCount = 0;
bool confirmWipe = false;

bool doorOpen = false;
unsigned long doorCloseAt = 0;
unsigned long lastPoll = 0;
unsigned long lastHostOk = 0;
long lastCmdId = 0;

// coi bao dong do hub dieu khien: 0 im, 1 nuoc nguy hiem, 2 dot nhap, 3 thu coi
int alarmCode = 0;
int lightLevel = 0;          // 0..100, hub quyet dinh
bool lightFlash = false;     // nhay den khi coi hu
bool quietMode = false;      // che do im lang: coi cam, LED/LCD van bao
int lightDuty = -1;
unsigned long alarmSeen = 0;
bool sirenOn = false;
unsigned long sirenFlip = 0;

// viec tu hub (dang ky / xoa van tay tu app)
long lastJobId = 0;
long pendJob = 0;
String pendType = "";
int pendFid = 0;

String lastL1, lastL2;
unsigned long holdUntil = 0;   // giu thong bao tam thoi, khong bi dong "cho" de len

// ---------- HMAC-SHA256 (RFC 2104) ----------
String hmacHex(const char* keyStr, const String& msg) {
  const mbedtls_md_info_t* info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  const uint8_t* key = (const uint8_t*)keyStr;
  size_t keyLen = strlen(keyStr);
  uint8_t k[64] = {0};
  if (keyLen > 64) mbedtls_md(info, key, keyLen, k);
  else memcpy(k, key, keyLen);

  uint8_t ipad[64], opad[64], inner[32], out[32];
  for (int i = 0; i < 64; i++) { ipad[i] = k[i] ^ 0x36; opad[i] = k[i] ^ 0x5c; }

  mbedtls_md_context_t ctx;
  mbedtls_md_init(&ctx);
  mbedtls_md_setup(&ctx, info, 0);
  mbedtls_md_starts(&ctx);
  mbedtls_md_update(&ctx, ipad, 64);
  mbedtls_md_update(&ctx, (const uint8_t*)msg.c_str(), msg.length());
  mbedtls_md_finish(&ctx, inner);
  mbedtls_md_starts(&ctx);
  mbedtls_md_update(&ctx, opad, 64);
  mbedtls_md_update(&ctx, inner, 32);
  mbedtls_md_finish(&ctx, out);
  mbedtls_md_free(&ctx);

  String s;
  for (int i = 0; i < 32; i++) {
    char b[3];
    sprintf(b, "%02x", out[i]);
    s += b;
  }
  return s;
}

// ---------- tien ich ----------
void relay(bool on) { digitalWrite(RELAY_PIN, (on != RELAY_ACTIVE_LOW) ? HIGH : LOW); }

void beep(int ms) {
  if (!BUZZER_ENABLED) { delay(ms); return; }
  digitalWrite(BUZZER_PIN, HIGH);
  delay(ms);
  digitalWrite(BUZZER_PIN, LOW);
}

void blinkLed(int times) {
  for (int i = 0; i < times; i++) {
    digitalWrite(LED_SEND_PIN, HIGH); delay(150);
    digitalWrite(LED_SEND_PIN, LOW);  delay(150);
  }
}

// holdMs > 0: giu thong bao nay it nhat holdMs truoc khi hien trang thai cho
void show(const String& l1, const String& l2 = "", unsigned long holdMs = 0) {
  holdUntil = millis() + holdMs;
  if (l1 == lastL1 && l2 == lastL2) return;
  lastL1 = l1; lastL2 = l2;
  Serial.println("LCD: " + l1 + (l2.length() ? " | " + l2 : ""));
  if (!lcdOk) return;
  lcd.clear();
  lcd.setCursor(0, 0); lcd.print(l1.substring(0, 16));
  lcd.setCursor(0, 1); lcd.print(l2.substring(0, 16));
}

String baseUrl() { return String("http://") + HOST_IP + ":" + HOST_PORT; }

// ================= DUONG TRUYEN: hoi-dap voi hub =================
// rpc(kind, fields, rid, out, timeout) -> ma tra loi (200, 401, 409...) hoac <= 0 neu mat lien lac
#if USE_MQTT
WiFiClient net;
MqttClient mqtt(net);
String T_REQ, T_RES, T_KICK, T_STATUS;
bool kickNow = false;
String resRid, resBody;
int resCode = 0;
bool resReady = false;
unsigned long mqttTry = 0;

void onMqtt(int size) {
  String topic = mqtt.messageTopic();
  String body;
  body.reserve(size + 1);
  while (mqtt.available()) body += (char)mqtt.read();
  if (topic == T_KICK) { kickNow = true; return; }
  if (topic != T_RES) return;
  int nl = body.indexOf('\n');
  String head = nl >= 0 ? body.substring(0, nl) : body;
  int sp = head.indexOf(' ');
  if (sp < 0) return;
  resRid = head.substring(0, sp);
  resCode = head.substring(sp + 1).toInt();
  resBody = nl >= 0 ? body.substring(nl + 1) : "";
  resReady = true;
}

// Noi (lai) broker: mat khau rieng, LWT "offline" giu lai, dang ky res (QoS 1) + kick
bool mqttEnsure() {
  if (mqtt.connected()) return true;
  if (WiFi.status() != WL_CONNECTED || millis() - mqttTry < 3000) return false;
  mqttTry = millis();
#ifdef WOKWI
  mqtt.setId(String(DEVICE_ID) + "-wokwi");     // khong da board that ra khoi broker (cung ten dang nhap)
#else
  mqtt.setId(DEVICE_ID);
#endif
  mqtt.setUsernamePassword(DEVICE_ID, MQTT_PASS);
  mqtt.setKeepAliveInterval(15 * 1000L);
  mqtt.setConnectionTimeout(4000);
  mqtt.setTxPayloadSize(640);
  mqtt.beginWill(T_STATUS, true, 1);
  mqtt.print("offline");
  mqtt.endWill();
  if (!mqtt.connect(HOST_IP, MQTT_PORT_NUM)) {
    Serial.printf("MQTT: khong noi duoc broker (loi %d)\n", mqtt.connectError());
    return false;
  }
  mqtt.onMessage(onMqtt);
  mqtt.subscribe(T_RES, 1);
  mqtt.subscribe(T_KICK, 0);
  mqtt.beginMessage(T_STATUS, true, 1);
  mqtt.print(String("online ") + FW_VERSION);
  mqtt.endMessage();
  Serial.println("MQTT: da noi broker");
  kickNow = true;
  return true;
}

int rpc(const char* kind, const String& fields, const String& rid, String& out, unsigned long timeoutMs) {
  if (!mqttEnsure()) return -1;
  resReady = false;
  if (!mqtt.beginMessage(T_REQ + kind, false, 1)) return -1;
  mqtt.print("rid=" + rid + "&" + fields);
  if (!mqtt.endMessage()) return -1;
  unsigned long t0 = millis();
  while (millis() - t0 < timeoutMs) {
    mqtt.poll();
    if (!mqtt.connected()) return -1;
    if (resReady && resRid == rid) { resReady = false; out = resBody; return resCode; }
    delay(2);
  }
  return -2;   // het gio
}
#else
int rpc(const char* kind, const String& fields, const String& rid, String& out, unsigned long timeoutMs) {
  HTTPClient http;
  http.setConnectTimeout(2500);
  http.setTimeout(timeoutMs);
  int code;
  if (String(kind) == "poll") {
    http.begin(baseUrl() + "/poll?" + fields);
    code = http.GET();
  } else {
    http.begin(baseUrl() + "/" + kind);
    http.addHeader("Content-Type", "application/x-www-form-urlencoded");
    code = http.POST(fields);
  }
  out = http.getString();
  http.end();
  return code;
}
#endif

// ================= VAI A: DOC VAN TAY =================
// tra ve "queued", "denied", hoac "error:<ly do>"
String sendScan(bool ok, int id, int conf, bool canRetry = true) {
  if (WiFi.status() != WL_CONNECTED) return "error:wifi";
  uint32_t ctr = prefs.getUInt("ctr", 0) + 1;
  prefs.putUInt("ctr", ctr);

  String msg = "scan|" + String(ok ? "1" : "0") + "|" + String(id) + "|" + String(conf) + "|" + String(ctr);
  String body = "ok=" + String(ok ? "1" : "0") + "&id=" + String(id) + "&conf=" + String(conf) +
                "&ctr=" + String(ctr) + "&sig=" + hmacHex(READER_KEY, msg);

  String resp;
  int code = rpc("scan", body, "s" + String(ctr), resp, 3000);
  if (code <= 0) return "error:host";
  // Host bao bo dem cua no (409 "replay <so>"): nhay len theo roi gui lai 1 lan, khong bat nguoi dung quet lai
  if (code == 409 && canRetry && resp.startsWith("replay ")) {
    long n = resp.substring(7).toInt();
    if (n >= 0 && n < (long)ctr + 100000L) {
      prefs.putUInt("ctr", (uint32_t)n);
      return sendScan(ok, id, conf, false);
    }
  }
  if (code != 200) return "error:" + String(code);
  resp.trim();
  return resp;
}

// Bao tien do viec cho hub: POST /job  sig = HMAC(reader_key, "job|jid|step|ctr")
void reportJob(long jid, const String& step, bool canRetry = true) {
  if (jid <= 0 || WiFi.status() != WL_CONNECTED) return;
  uint32_t ctr = prefs.getUInt("ctr", 0) + 1;
  prefs.putUInt("ctr", ctr);
  String body = "job=" + String(jid) + "&step=" + step + "&ctr=" + String(ctr) +
                "&sig=" + hmacHex(READER_KEY, "job|" + String(jid) + "|" + step + "|" + String(ctr));
  String resp;
  int code = rpc("job", body, "j" + String(ctr), resp, 3000);
  if (code == 409 && canRetry && resp.startsWith("replay ")) {
    long n = resp.substring(7).toInt();
    if (n >= 0 && n < (long)ctr + 100000L) { prefs.putUInt("ctr", (uint32_t)n); reportJob(jid, step, false); }
  }
  Serial.println("job " + String(jid) + " " + step + " -> " + String(code));
}

void onMatch(int id, int conf) {
#ifdef WOKWI_OFFLINE
  failCount = 0;
  const char* who = id == SIM_SLOT_A ? "Chu nha" : (id == SIM_SLOT_B ? "Thanh vien" : "Nguoi nha");
  Serial.printf("Hub gia lap: van tay o %d (%s) hop le -> MO KHOA\n", id, who);
  if (alarmCode) setAlarm(0);                 // quet dung o cua -> coi im
  relay(true);
  if (LIGHT_PIN != LED_PIN) digitalWrite(LED_PIN, HIGH);
  doorOpen = true;
  doorCloseAt = millis() + OPEN_TIME_MS;
  show("MO KHOA", String("Chao ") + who, OPEN_TIME_MS);
  beep(300);
  return;
#endif
  show("Dang gui host...", "ID " + String(id));
  digitalWrite(LED_SEND_PIN, HIGH);
  String r = sendScan(true, id, conf);
  digitalWrite(LED_SEND_PIN, LOW);
  Serial.println("host: " + r);
  if (r == "queued") {
    failCount = 0;
    show("Da gui lenh mo", "ID " + String(id) + " (" + String(conf) + ")", 1500);
    blinkLed(1);
    beep(300);
  } else if (r == "denied") {
    show("Host tu choi", "ID " + String(id), 2000);
    blinkLed(3);
    beep(500);
  } else {
    show("Khong lien lac", "duoc host", 2000);
    beep(800);
  }
}

// id > 0: cam bien thay gan khop nhung do tin cay < CONFIDENCE_MIN -> bao ro cho hub
void onNoMatch(int id = 0, int conf = 0) {
  failCount++;
  if (id > 0) show("Gan khop ID " + String(id), "Tin cay thap " + String(conf), 1500);
  else show("Khong hop le", "Lan " + String(failCount) + "/" + String(MAX_FAILS), 1500);
#ifndef WOKWI_OFFLINE
  sendScan(false, id, conf);
#endif
  blinkLed(3);
  beep(500);
  if (failCount >= MAX_FAILS) {
    show("BAO DONG!", "Sai qua nhieu", 2000);
    for (int i = 0; i < 6; i++) { beep(150); delay(150); }
    failCount = 0;
#ifdef WOKWI_OFFLINE
    Serial.println("Hub gia lap: sai 3 lan -> CANH BAO DOT NHAP (10 s)");
    simAlarm(2, 10000);
#endif
  }
}

void checkFinger() {
  if (finger.getImage() != FINGERPRINT_OK) return;
  if (finger.image2Tz() != FINGERPRINT_OK) return;
  uint8_t p = finger.fingerSearch();
  if (p == FINGERPRINT_OK && finger.confidence >= CONFIDENCE_MIN) {
    onMatch(finger.fingerID, finger.confidence);
  } else if (p == FINGERPRINT_OK) {
    onNoMatch(finger.fingerID, finger.confidence);
  } else if (p == FINGERPRINT_NOTFOUND) {
    onNoMatch();
  }
}

// ================= VAI B: KHOA =================
void ack(long id, const String& nonce) {
  String body = "cmd=" + String(id) + "&nonce=" + nonce + "&sig=" + hmacHex(LOCK_KEY, "ack|" + nonce + "|" + String(id));
  String resp;
  rpc("ack", body, "a" + nonce, resp, 2000);
}

void openDoor(long id, const String& nonce) {
  relay(true);
  if (LIGHT_PIN != LED_PIN) digitalWrite(LED_PIN, HIGH);
  doorOpen = true;
  doorCloseAt = millis() + OPEN_TIME_MS;
  Serial.printf("MO KHOA (lenh #%ld)\n", id);
  show("MO KHOA", "Lenh #" + String(id), OPEN_TIME_MS);
  beep(300);
  ack(id, nonce);
}

void setAlarm(int code) {
  if (code != alarmCode) Serial.printf("Coi bao dong: %d -> %d\n", alarmCode, code);
  alarmCode = code;
}

#ifdef WOKWI_OFFLINE
// ---- Hub gia lap tai cho: CHI ban web wokwi.com (khong vao duoc hub/broker trong nha) ----
// Thay hub quyet dinh: van tay da biet -> mo khoa, sai 3 lan -> coi dot nhap, nut "nuoc ban" -> coi bao dong chung,
// cong tac den -> 0% / 40% / 100%. Board that KHONG co phan nay: moi quyet dinh nam o hub, lenh ky HMAC.
const int SIM_BTN_LIGHT = 14, SIM_BTN_WATER = 13;
unsigned long simAlarmUntil = 0;
void simAlarm(int code, unsigned long ms) { setAlarm(code); simAlarmUntil = millis() + ms; alarmSeen = millis(); }
void simHubSetup() {
  pinMode(SIM_BTN_LIGHT, INPUT_PULLUP);
  pinMode(SIM_BTN_WATER, INPUT_PULLUP);
  Serial.println("Mo phong web: hub gia lap tai cho (khong co broker)");
}
void simHubTick() {
  lastHostOk = millis();
  static bool lPrev = true, wPrev = true;
  bool l = digitalRead(SIM_BTN_LIGHT), w = digitalRead(SIM_BTN_WATER);
  if (!l && lPrev) {
    int nv = lightLevel == 0 ? 40 : (lightLevel < 100 ? 100 : 0);
    Serial.printf("Den trong nha: %d%% -> %d%% (cong tac)\n", lightLevel, nv);
    lightLevel = nv;
    show("Den trong nha", nv ? String(nv) + "%" : String("TAT"), 1200);
  }
  if (!w && wPrev) {
    Serial.println("Hub gia lap: nuoc bat thuong -> coi bao dong chung (8 s)");
    simAlarm(1, 8000);
  }
  lPrev = l; wPrev = w;
  if (alarmCode > 0 && (long)(millis() - simAlarmUntil) < 0) alarmSeen = millis();
}
#endif

// Den phong: PWM, chinh do sang theo cam nhan mat (gamma ~2); khi coi hu va hub cho phep -> nhay
void lightTick() {
  int lv = lightLevel;
  if (lightFlash && alarmCode > 0) lv = ((millis() / 300) % 2) ? 100 : 0;
  int duty = (lv * lv * 255) / 10000;
  if (lv > 0 && duty < 2) duty = 2;
  if (duty != lightDuty) { ledcWrite(LIGHT_PIN, duty); lightDuty = duty; }
}

// Coi khong chan: dao trang thai theo nhip, LED GUI nhay cung nhip
void sirenTick() {
  if (alarmCode > 0 && millis() - alarmSeen > ALARM_STALE_MS) setAlarm(0);
  if (alarmCode == 0) {
    if (sirenOn) { digitalWrite(BUZZER_PIN, LOW); digitalWrite(LED_SEND_PIN, LOW); sirenOn = false; }
    return;
  }
  unsigned long period = alarmCode == 1 ? 250 : (alarmCode == 2 ? 500 : 150);
  if (millis() - sirenFlip < period) return;
  sirenFlip = millis();
  sirenOn = !sirenOn;
  if (ALARM_BUZZER) digitalWrite(BUZZER_PIN, (sirenOn && !quietMode) ? HIGH : LOW);
  digitalWrite(LED_SEND_PIN, sirenOn ? HIGH : LOW);
}

void pollHost() {
  if (WiFi.status() != WL_CONNECTED) return;
  String nonce = String(esp_random(), HEX) + String(esp_random(), HEX);
  // v=2: xin them dong "alarm" (hub cu khong gui dong nay -> van chay binh thuong)
  // lt = do sang den dang bat that, ky rieng de hub tin duoc
  String q = String("v=2&fw=") + FW_VERSION + "&nonce=" + nonce + "&sig=" + hmacHex(LOCK_KEY, "poll|" + nonce) +
               "&lt=" + String(lightLevel) + "&ls=" + hmacHex(LOCK_KEY, "lt|" + nonce + "|" + String(lightLevel));

  String resp;
  int code = rpc("poll", q, nonce, resp, 1500);
  if (code != 200) return;
  lastHostOk = millis();
  resp.trim();

  // dong 1 = none/open; cac dong sau: "alarm ...", "job ...", "light ..." (moi dong ky rieng theo nonce)
  String line1 = resp;
  int nl = resp.indexOf('\n');
  String rest = "";
  if (nl >= 0) { line1 = resp.substring(0, nl); rest = resp.substring(nl + 1); }
  line1.trim();
  while (rest.length()) {
    int e = rest.indexOf('\n');
    String ln = e >= 0 ? rest.substring(0, e) : rest;
    rest = e >= 0 ? rest.substring(e + 1) : "";
    ln.trim();
    int b1 = ln.indexOf(' '), b2 = ln.indexOf(' ', b1 + 1), b3 = ln.indexOf(' ', b2 + 1), b4 = ln.indexOf(' ', b3 + 1);

    // "alarm <code> <sig>", sig = HMAC(lock_key, "alarm|nonce|code")
    if (ln.startsWith("alarm ") && b2 > 0) {
      int ac = ln.substring(b1 + 1, b2).toInt();
      if (ln.substring(b2 + 1) == hmacHex(LOCK_KEY, "alarm|" + nonce + "|" + String(ac)) && ac >= 0 && ac <= 3) {
        setAlarm(ac);
        alarmSeen = millis();
      } else Serial.println("CANH BAO: lenh coi sai chu ky -> bo qua");

    // "quiet <0|1> <sig>", sig = HMAC(lock_key, "quiet|nonce|q")
    } else if (ln.startsWith("quiet ") && b2 > 0) {
      int q = ln.substring(b1 + 1, b2).toInt();
      if (ln.substring(b2 + 1) == hmacHex(LOCK_KEY, "quiet|" + nonce + "|" + String(q))) {
        if ((q == 1) != quietMode) Serial.println(q ? "Che do im lang: BAT" : "Che do im lang: TAT");
        quietMode = q == 1;
        if (quietMode) digitalWrite(BUZZER_PIN, LOW);
      } else Serial.println("CANH BAO: lenh im lang sai chu ky -> bo qua");

    // "light <level> <flash> <sig>", sig = HMAC(lock_key, "light|nonce|level|flash")
    } else if (ln.startsWith("light ") && b3 > 0) {
      int lv = ln.substring(b1 + 1, b2).toInt();
      int fl = ln.substring(b2 + 1, b3).toInt();
      if (ln.substring(b3 + 1) == hmacHex(LOCK_KEY, "light|" + nonce + "|" + String(lv) + "|" + String(fl)) && lv >= 0 && lv <= 100) {
        if (lv != lightLevel) Serial.printf("Den phong: %d%% -> %d%%\n", lightLevel, lv);
        lightLevel = lv;
        lightFlash = fl == 1;
      } else Serial.println("CANH BAO: lenh den sai chu ky -> bo qua");

    // "job <type> <jid> <fid> <sig>", sig = HMAC(lock_key, "job|nonce|type|jid|fid")
    } else if (ln.startsWith("job ") && b4 > 0) {
      String type = ln.substring(b1 + 1, b2);
      long jid = ln.substring(b2 + 1, b3).toInt();
      int fid = ln.substring(b3 + 1, b4).toInt();
      if (ln.substring(b4 + 1) != hmacHex(LOCK_KEY, "job|" + nonce + "|" + type + "|" + String(jid) + "|" + String(fid))) {
        Serial.println("CANH BAO: viec tu host sai chu ky -> bo qua");
      } else if (jid > lastJobId && pendJob == 0) {
        pendJob = jid; pendType = type; pendFid = fid;
      }
    }
  }

  if (!line1.startsWith("open ")) return;
  int s1 = line1.indexOf(' ');
  int s2 = line1.indexOf(' ', s1 + 1);
  if (s2 < 0) return;
  long id = line1.substring(s1 + 1, s2).toInt();
  String sig = line1.substring(s2 + 1);
  if (sig != hmacHex(LOCK_KEY, "open|" + nonce + "|" + String(id))) {
    Serial.println("CANH BAO: lenh mo cua sai chu ky -> bo qua");
    return;
  }
  if (id <= lastCmdId) return;
  lastCmdId = id;
  if (!doorOpen) openDoor(id, nonce);
}

bool waitImage(const char* l1, const char* l2 = "") {
  show(l1, l2);
  unsigned long t0 = millis();
  while (millis() - t0 < 20000) {
    if (finger.getImage() == FINGERPRINT_OK) return true;
    delay(50);
  }
  show("Het thoi gian", "", 1500);
  return false;
}

// Dang ky van tay vao o 'id'. jid > 0: viec tu app -> bao tung buoc cho hub. Tra ve buoc cuoi.
// Cho nhac tay ra HAN (khong thay ngon lien tuc 300 ms) -> lan chup sau la mot lan dat moi that su
void waitLift() {
  unsigned long t0 = millis(), clear = 0;
  while (millis() - t0 < 10000) {
    if (finger.getImage() == FINGERPRINT_NOFINGER) { if (!clear) clear = millis(); if (millis() - clear > 300) return; }
    else clear = 0;
    delay(40);
  }
}

// Chup 1 anh vao bo dem 'slot' (1/2). Anh mo/thieu dac diem -> cho dat lai, toi da 3 lan.
String capture(int slot, long jid, const char* step, const String& l1, const String& l2) {
  for (int attempt = 1; attempt <= 3; attempt++) {
    reportJob(jid, step);                                   // bao lai tien do -> hub khong coi la treo
    if (!waitImage(l1.c_str(), l2.c_str())) return "fail_timeout";
    uint8_t r = finger.image2Tz(slot);
    if (r == FINGERPRINT_OK) return "";
    show("Anh chua ro", attempt < 3 ? "Nhac ra, dat lai" : "", 1300);
    waitLift();
  }
  return slot == 1 ? "fail_image1" : "fail_image2";
}

// Dang ky van tay vao o 'id'. jid > 0: viec tu app -> bao tung buoc cho hub. round 1..3: mau thu may (0 = le).
String enrollFinger(int id, long jid = 0, int round = 0) {
  if (id < 1 || id > 127) { Serial.println("ID phai tu 1 den 127"); return "fail_id"; }
  if (!sensorOk) { show("Khong thay", "cam bien AS608", 1500); return "fail_sensor"; }
  if (jid > 0 && finger.loadModel(id) == FINGERPRINT_OK) {      // o da co van tay cu -> khong ghi de
    show("O ID " + String(id) + " da co", "chon o khac...", 1500);
    return "fail_used";
  }
  String head = round ? "Mau " + String(round) + "/3 ID " + String(id) : "Them van tay";
  String hint = round == 2 ? "Lech TRAI chut" : round == 3 ? "Lech PHAI chut" : "Dat giua, phu kin";
  String r = capture(1, jid, "place1", head, hint);
  if (r.length()) return r;
  show("Tot! Nhac ngon", "tay ra");
  reportJob(jid, "lift");
  waitLift();
  for (int attempt = 1; attempt <= 2; attempt++) {
    r = capture(2, jid, "place2", "Dat lai CUNG", "ngon tay do");
    if (r.length()) return r;
    if (finger.createModel() == FINGERPRINT_OK) break;
    if (attempt == 2) { show("2 lan khong khop", "Thu lai", 2000); return "fail_mismatch"; }
    show("Chua khop lan 1", "Nhac ra, dat lai", 1500);
    waitLift();
  }
  if (finger.storeModel(id) != FINGERPRINT_OK) { show("Luu that bai", "", 1500); return "fail_store"; }
  show(round && round < 3 ? "Xong mau " + String(round) + "/3" : "Da luu van tay", round && round < 3 ? "Nhac tay, cho..." : "ID " + String(id), 1800);
  blinkLed(2);
  return "done";
}

// Chay viec hub giao (ngoai pollHost de khong long trong ket noi HTTP)
void runPendingJob() {
  if (pendJob <= 0) return;
  long jid = pendJob; String type = pendType; int fid = pendFid;
  pendJob = 0;
  lastJobId = jid;
  reportJob(jid, "start");
  String r;
  if (type.startsWith("enroll")) r = enrollFinger(fid, jid, type.length() > 6 ? type.substring(6).toInt() : 0);
  else if (type == "delete") {
    r = (finger.deleteModel(fid) == FINGERPRINT_OK) ? "deleted" : "fail_delete";
    show(r == "deleted" ? "Da xoa van tay" : "Xoa that bai", "ID " + String(fid), 1500);
  } else r = "fail_id";
  reportJob(jid, r);
}

void handleSerial() {
  if (!Serial.available()) return;
  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  if (cmd.length() == 0) return;
  char c = cmd[0];
  int id = cmd.substring(1).toInt();
  if (c == 'e') {
    Serial.println("Ket qua: " + enrollFinger(id));
  } else if (c == 'd') {
    if (id >= 1 && id <= 127) Serial.println(finger.deleteModel(id) == FINGERPRINT_OK ? "Da xoa" : "Xoa that bai");
    else Serial.println("ID phai tu 1 den 127");
  } else if (c == 'c') {
    finger.getTemplateCount();
    Serial.printf("Da luu %d van tay\n", finger.templateCount);
  } else if (cmd == "x") {
    confirmWipe = true;
    Serial.println("Go 'xx' de xac nhan xoa TOAN BO van tay");
  } else if (cmd == "xx" && confirmWipe) {
    Serial.println(finger.emptyDatabase() == FINGERPRINT_OK ? "Da xoa toan bo" : "Xoa that bai");
    confirmWipe = false;
  } else {
    Serial.println("Lenh: e<id> | d<id> | c | x");
  }
}

// ---------- setup / loop ----------
void setup() {
  Serial.begin(115200);
  digitalWrite(RELAY_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);   // dat muc "tat" truoc khi OUTPUT
  pinMode(RELAY_PIN, OUTPUT);
  pinMode(LED_PIN, OUTPUT);
  pinMode(LED_SEND_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  relay(false);
  digitalWrite(LED_PIN, LOW);
  digitalWrite(LED_SEND_PIN, LOW);
  digitalWrite(BUZZER_PIN, LOW);
  prefs.begin("combo", false);

  Serial.println("\n=== ESP32 COMBO: doc van tay + khoa ===");
  Wire.begin(21, 22);
  Wire.beginTransmission(0x27);
  lcdOk = (Wire.endTransmission() == 0);
  Serial.println(lcdOk ? "LCD: thay o 0x27" : "LCD: KHONG thay o 0x27");
  if (lcdOk) { lcd.init(); lcd.backlight(); }
  show("Combo 1 board", "Khoi dong...");
  // thu 2 LED: LED GUI nhay 2 lan, roi LED NHAN nhay 2 lan
  Serial.println("Thu LED GUI (GPIO18) roi LED NHAN (GPIO23)");
  blinkLed(2);
  for (int i = 0; i < 2; i++) { digitalWrite(LED_PIN, HIGH); delay(150); digitalWrite(LED_PIN, LOW); delay(150); }
  ledcAttach(LIGHT_PIN, 5000, 8);   // den phong: PWM 5 kHz, 8 bit
  ledcWrite(LIGHT_PIN, 0);

#ifndef WOKWI
  Serial2.begin(57600, SERIAL_8N1, FP_RX_PIN, FP_TX_PIN);
#endif
  finger.begin(57600);
  delay(500);
  if (finger.verifyPassword()) {
    sensorOk = true;
    finger.getTemplateCount();
    Serial.printf("Cam bien OK, da luu %d van tay\n", finger.templateCount);
  } else {
    show("Khong thay", "cam bien AS608", 2000);
    Serial.println("Kiem tra day TX/RX va nguon 3V3");
  }

#if USE_MQTT
  T_REQ = String("nat/door/") + DEVICE_ID + "/req/";
  T_RES = String("nat/door/") + DEVICE_ID + "/res";
  T_KICK = String("nat/door/") + DEVICE_ID + "/kick";
  T_STATUS = String("nat/door/") + DEVICE_ID + "/status";
#endif
#ifdef WOKWI_OFFLINE
  simHubSetup();
#endif
  show("Dang ket noi", "WiFi...");
  WiFi.mode(WIFI_STA);
  WiFi.setHostname("khoa-combo");
#ifdef WOKWI
  WiFi.begin(WIFI_SSID, WIFI_PASS, 6);          // Wokwi-GUEST o kenh 6 -> noi nhanh
#else
  WiFi.begin(WIFI_SSID, WIFI_PASS);
#endif
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) delay(300);
  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("WiFi OK, IP: " + WiFi.localIP().toString() + ", host: " + HOST_IP);
    show("WiFi OK", WiFi.localIP().toString(), 1500);
  } else {
    show("Chua co WiFi", "Dang thu lai", 1500);
  }
}

void loop() {
  handleSerial();

  if (doorOpen && (long)(millis() - doorCloseAt) >= 0) {
    relay(false);
    if (LIGHT_PIN != LED_PIN) digitalWrite(LED_PIN, LOW);
    doorOpen = false;
    Serial.println("Khoa da dong lai");
  }

  static unsigned long lastWifi = 0;
  if (WiFi.status() != WL_CONNECTED && millis() - lastWifi > 20000) {
    lastWifi = millis();
    WiFi.reconnect();
  }
#ifdef WOKWI_OFFLINE
  simHubTick();
#elif USE_MQTT
  mqttEnsure();
  mqtt.poll();
#endif

  // dong trang thai cho (khong de len thong bao dang giu)
  sirenTick();
  lightTick();

  if (!doorOpen && (long)(millis() - holdUntil) >= 0) {
    if (alarmCode == 1) show("BAO DONG NUOC!", "Xem app/khoa van");
    else if (alarmCode == 2) show("CANH BAO", "DOT NHAP!");
    else if (alarmCode == 3) show("Thu coi bao dong", "");
    else if (WiFi.status() != WL_CONNECTED) show("Mat WiFi", "Dang ket noi...");
#if USE_MQTT && !defined(WOKWI_OFFLINE)
    else if (!mqtt.connected()) show("Mat ket noi", "broker MQTT");
#endif
    else if (millis() - lastHostOk > 5000) show("Mat ket noi host", HOST_IP);
    else if (!sensorOk) show("Khong thay van tay", "Cho lenh tu web");
    else show("San sang", "Dat ngon tay...");
  }

  if (!sensorOk) {
    static unsigned long last = 0;
    if (millis() - last > 3000) {
      last = millis();
      if (finger.verifyPassword()) sensorOk = true;
    }
  } else if (!doorOpen) {
    checkFinger();
  }

#if USE_MQTT
  bool due = kickNow || millis() - lastPoll >= POLL_MS;
#else
  bool due = millis() - lastPoll >= POLL_MS;
#endif
#ifdef WOKWI_OFFLINE
  due = false;
#endif
  if (!doorOpen && due) {
#if USE_MQTT
    kickNow = false;
#endif
    lastPoll = millis();
    pollHost();
  }
#ifndef WOKWI_OFFLINE
  if (!doorOpen) runPendingJob();
#endif
  delay(10);
}
