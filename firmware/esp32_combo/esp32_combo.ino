// ESP32 COMBO: MOT board lam CA HAI vai - nut quet van tay (A) va nut khoa (B).
// Van di qua host that su: quet van tay -> gui /scan (ky khoa A) -> host ra lenh -> chinh board nay
// hoi /poll (ky khoa B) -> nhan lenh -> dong relay. Dung de thu ca chuoi khi chi co 1 board.
//
// Day (nhu ban 1 board): AS608 TX->16, RX->17, VCC->3V3 | LCD SDA 21, SCL 22 | Relay IN->26 | LED->330ohm->23 | Coi->19
// Lenh Serial (115200): e<id> dang ky | d<id> xoa | c dem | x roi xx xoa toan bo

#include <WiFi.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <Adafruit_Fingerprint.h>
#include "mbedtls/md.h"
#include "secrets.h"

const int FP_RX_PIN = 16;
const int FP_TX_PIN = 17;
const int RELAY_PIN = 26;
const int LED_PIN = 23;        // LED NHAN: sang khi relay dong (vai khoa)
const int LED_SEND_PIN = 18;   // LED GUI : sang khi quet/gui len host, nhay khi van tay sai (vai doc van tay)
const int BUZZER_PIN = 19;
const bool BUZZER_ENABLED = false;   // false = tam tat coi (chi dung den LED)

const bool RELAY_ACTIVE_LOW = true;
const unsigned long OPEN_TIME_MS = 3000;
const unsigned long POLL_MS = 400;
const int CONFIDENCE_MIN = 60;
const int MAX_FAILS = 3;

LiquidCrystal_I2C lcd(0x27, 16, 2);
Adafruit_Fingerprint finger(&Serial2);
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

// ================= VAI A: DOC VAN TAY =================
// tra ve "queued", "denied", hoac "error:<ly do>"
String sendScan(bool ok, int id, int conf, bool canRetry = true) {
  if (WiFi.status() != WL_CONNECTED) return "error:wifi";
  uint32_t ctr = prefs.getUInt("ctr", 0) + 1;
  prefs.putUInt("ctr", ctr);

  String msg = "scan|" + String(ok ? "1" : "0") + "|" + String(id) + "|" + String(conf) + "|" + String(ctr);
  String body = "ok=" + String(ok ? "1" : "0") + "&id=" + String(id) + "&conf=" + String(conf) +
                "&ctr=" + String(ctr) + "&sig=" + hmacHex(READER_KEY, msg);

  HTTPClient http;
  http.setConnectTimeout(2500);
  http.setTimeout(3000);
  http.begin(baseUrl() + "/scan");
  http.addHeader("Content-Type", "application/x-www-form-urlencoded");
  int code = http.POST(body);
  String resp = http.getString();
  http.end();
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

void onMatch(int id, int conf) {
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

void onNoMatch() {
  failCount++;
  show("Khong hop le", "Lan " + String(failCount) + "/" + String(MAX_FAILS), 1500);
  sendScan(false, 0, 0);
  blinkLed(3);
  beep(500);
  if (failCount >= MAX_FAILS) {
    show("BAO DONG!", "Sai qua nhieu", 2000);
    for (int i = 0; i < 6; i++) { beep(150); delay(150); }
    failCount = 0;
  }
}

void checkFinger() {
  if (finger.getImage() != FINGERPRINT_OK) return;
  if (finger.image2Tz() != FINGERPRINT_OK) return;
  uint8_t p = finger.fingerSearch();
  if (p == FINGERPRINT_OK && finger.confidence >= CONFIDENCE_MIN) {
    onMatch(finger.fingerID, finger.confidence);
  } else if (p == FINGERPRINT_NOTFOUND || p == FINGERPRINT_OK) {
    onNoMatch();
  }
}

// ================= VAI B: KHOA =================
void ack(long id, const String& nonce) {
  HTTPClient http;
  http.setConnectTimeout(2000);
  http.setTimeout(2000);
  http.begin(baseUrl() + "/ack");
  http.addHeader("Content-Type", "application/x-www-form-urlencoded");
  String body = "cmd=" + String(id) + "&nonce=" + nonce + "&sig=" + hmacHex(LOCK_KEY, "ack|" + nonce + "|" + String(id));
  http.POST(body);
  http.end();
}

void openDoor(long id, const String& nonce) {
  relay(true);
  digitalWrite(LED_PIN, HIGH);
  doorOpen = true;
  doorCloseAt = millis() + OPEN_TIME_MS;
  Serial.printf("MO KHOA (lenh #%ld)\n", id);
  show("MO KHOA", "Lenh #" + String(id), OPEN_TIME_MS);
  beep(300);
  ack(id, nonce);
}

void pollHost() {
  if (WiFi.status() != WL_CONNECTED) return;
  String nonce = String(esp_random(), HEX) + String(esp_random(), HEX);
  String url = baseUrl() + "/poll?nonce=" + nonce + "&sig=" + hmacHex(LOCK_KEY, "poll|" + nonce);

  HTTPClient http;
  http.setConnectTimeout(1500);
  http.setTimeout(1500);
  http.begin(url);
  int code = http.GET();
  String resp = http.getString();
  http.end();
  if (code != 200) return;
  lastHostOk = millis();
  resp.trim();
  if (!resp.startsWith("open ")) return;

  int s1 = resp.indexOf(' ');
  int s2 = resp.indexOf(' ', s1 + 1);
  if (s2 < 0) return;
  long id = resp.substring(s1 + 1, s2).toInt();
  String sig = resp.substring(s2 + 1);
  if (sig != hmacHex(LOCK_KEY, "open|" + nonce + "|" + String(id))) {
    Serial.println("CANH BAO: lenh mo cua sai chu ky -> bo qua");
    return;
  }
  if (id <= lastCmdId) return;
  lastCmdId = id;
  if (!doorOpen) openDoor(id, nonce);
}

// ---------- dang ky van tay ----------
bool waitImage(const char* msg) {
  show("Dang ky van tay", msg);
  unsigned long t0 = millis();
  while (millis() - t0 < 15000) {
    if (finger.getImage() == FINGERPRINT_OK) return true;
    delay(50);
  }
  show("Het thoi gian", "", 1500);
  return false;
}

void enrollFinger(int id) {
  if (id < 1 || id > 127) { Serial.println("ID phai tu 1 den 127"); return; }
  if (!waitImage("Dat ngon tay")) return;
  if (finger.image2Tz(1) != FINGERPRINT_OK) { show("Loi anh lan 1", "", 1500); return; }
  show("Nhac ngon tay", "ra");
  delay(1500);
  while (finger.getImage() != FINGERPRINT_NOFINGER) delay(50);
  if (!waitImage("Dat lai ngon tay")) return;
  if (finger.image2Tz(2) != FINGERPRINT_OK) { show("Loi anh lan 2", "", 1500); return; }
  if (finger.createModel() != FINGERPRINT_OK) { show("2 lan khong khop", "", 1500); return; }
  if (finger.storeModel(id) == FINGERPRINT_OK) {
    show("Da luu ID " + String(id), "", 1500);
    beep(100); delay(100); beep(100);
  } else {
    show("Luu that bai", "", 1500);
  }
}

void handleSerial() {
  if (!Serial.available()) return;
  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  if (cmd.length() == 0) return;
  char c = cmd[0];
  int id = cmd.substring(1).toInt();
  if (c == 'e') {
    enrollFinger(id);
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

  Serial2.begin(57600, SERIAL_8N1, FP_RX_PIN, FP_TX_PIN);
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

  show("Dang ket noi", "WiFi...");
  WiFi.mode(WIFI_STA);
  WiFi.setHostname("khoa-combo");
  WiFi.begin(WIFI_SSID, WIFI_PASS);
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
    digitalWrite(LED_PIN, LOW);
    doorOpen = false;
    Serial.println("Khoa da dong lai");
  }

  static unsigned long lastWifi = 0;
  if (WiFi.status() != WL_CONNECTED && millis() - lastWifi > 20000) {
    lastWifi = millis();
    WiFi.reconnect();
  }

  // dong trang thai cho (khong de len thong bao dang giu)
  if (!doorOpen && (long)(millis() - holdUntil) >= 0) {
    if (WiFi.status() != WL_CONNECTED) show("Mat WiFi", "Dang ket noi...");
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

  if (!doorOpen && millis() - lastPoll >= POLL_MS) {
    lastPoll = millis();
    pollHost();
  }
  delay(10);
}
