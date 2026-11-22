// ESP32-A: NUT QUET VAN TAY. Quet xong gui ket qua (ky HMAC) len host qua WiFi.
// Khong dieu khien relay - viec mo khoa do ESP32-B lam theo lenh cua host.
//
// Day: AS608 TX->GPIO16, RX->GPIO17, VCC->3V3 | LCD SDA->21, SCL->22 | Buzzer->19 | LED->(330ohm)->23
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
const int BUZZER_PIN = 19;
const bool BUZZER_ENABLED = false;   // false = tam tat coi (chi dung den LED); doi thanh true de bat lai
const int LED_PIN = 23;

const int CONFIDENCE_MIN = 60;
const int MAX_FAILS = 3;

LiquidCrystal_I2C lcd(0x27, 16, 2);
Adafruit_Fingerprint finger(&Serial2);
Preferences prefs;

bool sensorOk = false;
int failCount = 0;
bool confirmWipe = false;

// ---------- HMAC ----------
String hmacHex(const String& msg) {
  // HMAC-SHA256 theo RFC 2104, dung ham SHA256 cua mbedtls
  const mbedtls_md_info_t* info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  const uint8_t* key = (const uint8_t*)DEVICE_KEY;
  size_t keyLen = strlen(DEVICE_KEY);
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
void beep(int ms) {
  if (!BUZZER_ENABLED) { delay(ms); return; }   // giu nguyen nhip thoi gian khi tat coi
  digitalWrite(BUZZER_PIN, HIGH);
  delay(ms);
  digitalWrite(BUZZER_PIN, LOW);
}

void blinkLed(int times) {
  for (int i = 0; i < times; i++) {
    digitalWrite(LED_PIN, HIGH); delay(150);
    digitalWrite(LED_PIN, LOW);  delay(150);
  }
}

void show(const String& l1, const String& l2 = "") {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print(l1.substring(0, 16));
  lcd.setCursor(0, 1);
  lcd.print(l2.substring(0, 16));
  Serial.println(l1 + (l2.length() ? " | " + l2 : ""));
}

void showReady() { show("San sang", "Dat ngon tay..."); }

// ---------- gui ket qua len host ----------
// tra ve: "queued" (host da ra lenh mo), "denied", hoac "error:<ly do>"
String sendScan(bool ok, int id, int conf, bool canRetry = true) {
  if (WiFi.status() != WL_CONNECTED) return "error:wifi";
  uint32_t ctr = prefs.getUInt("ctr", 0) + 1;
  prefs.putUInt("ctr", ctr);

  String msg = "scan|" + String(ok ? "1" : "0") + "|" + String(id) + "|" + String(conf) + "|" + String(ctr);
  String body = "ok=" + String(ok ? "1" : "0") + "&id=" + String(id) + "&conf=" + String(conf) +
                "&ctr=" + String(ctr) + "&sig=" + hmacHex(msg);

  HTTPClient http;
  http.setConnectTimeout(2500);
  http.setTimeout(3000);
  http.begin(String("http://") + HOST_IP + ":" + HOST_PORT + "/scan");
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
  String r = sendScan(true, id, conf);
  Serial.println("host: " + r);
  if (r == "queued") {
    failCount = 0;
    show("Da gui lenh mo", "ID " + String(id) + " (" + String(conf) + ")");
    digitalWrite(LED_PIN, HIGH);
    beep(300);
    delay(1500);
    digitalWrite(LED_PIN, LOW);
  } else if (r == "denied") {
    show("Host tu choi", "ID " + String(id));
    blinkLed(3);
    beep(500);
    delay(1000);
  } else {
    show("Khong lien lac", "duoc host");
    beep(800);
    delay(1500);
  }
  showReady();
}

void onNoMatch() {
  failCount++;
  show("Khong hop le", "Lan " + String(failCount) + "/" + String(MAX_FAILS));
  sendScan(false, 0, 0);    // bao host de ghi lich su (khong can ket qua)
  blinkLed(3);
  beep(500);
  if (failCount >= MAX_FAILS) {
    show("BAO DONG!", "Sai qua nhieu");
    for (int i = 0; i < 6; i++) { beep(150); delay(150); }
    failCount = 0;
  }
  delay(800);
  showReady();
}

// ---------- quet van tay ----------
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

// ---------- dang ky van tay ----------
bool waitImage(const char* msg) {
  show("Dang ky van tay", msg);
  unsigned long t0 = millis();
  while (millis() - t0 < 15000) {
    if (finger.getImage() == FINGERPRINT_OK) return true;
    delay(50);
  }
  show("Het thoi gian", "");
  return false;
}

void enrollFinger(int id) {
  if (id < 1 || id > 127) { Serial.println("ID phai tu 1 den 127"); return; }
  if (!waitImage("Dat ngon tay")) { showReady(); return; }
  if (finger.image2Tz(1) != FINGERPRINT_OK) { show("Loi anh lan 1", ""); delay(1500); showReady(); return; }
  show("Nhac ngon tay", "ra");
  delay(1500);
  while (finger.getImage() != FINGERPRINT_NOFINGER) delay(50);
  if (!waitImage("Dat lai ngon tay")) { showReady(); return; }
  if (finger.image2Tz(2) != FINGERPRINT_OK) { show("Loi anh lan 2", ""); delay(1500); showReady(); return; }
  if (finger.createModel() != FINGERPRINT_OK) { show("2 lan khong khop", ""); delay(1500); showReady(); return; }
  if (finger.storeModel(id) == FINGERPRINT_OK) {
    show("Da luu ID " + String(id), "");
    beep(100); delay(100); beep(100);
  } else {
    show("Luu that bai", "");
  }
  delay(1500);
  showReady();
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
void connectWifi() {
  show("Dang ket noi", "WiFi...");
  WiFi.mode(WIFI_STA);
  WiFi.setHostname("khoa-doc");
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) delay(300);
  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("WiFi OK, IP: " + WiFi.localIP().toString() + ", host: " + HOST_IP);
    show("WiFi OK", WiFi.localIP().toString());
  } else {
    show("Khong co WiFi", "Se thu lai");
  }
  delay(1500);
}

void setup() {
  Serial.begin(115200);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, LOW);
  digitalWrite(LED_PIN, LOW);
  prefs.begin("reader", false);

  Wire.begin(21, 22);
  lcd.init();
  lcd.backlight();
  show("Nut quet van tay", "Khoi dong...");

  Serial2.begin(57600, SERIAL_8N1, FP_RX_PIN, FP_TX_PIN);
  finger.begin(57600);
  delay(500);
  if (finger.verifyPassword()) {
    sensorOk = true;
    finger.getTemplateCount();
    Serial.printf("Cam bien OK, da luu %d van tay\n", finger.templateCount);
  } else {
    show("Khong thay", "cam bien AS608");
    Serial.println("Kiem tra day TX/RX va nguon 3V3");
    delay(1500);
  }
  connectWifi();
  showReady();
}

void loop() {
  handleSerial();

  static unsigned long lastWifi = 0;
  if (WiFi.status() != WL_CONNECTED && millis() - lastWifi > 20000) {
    lastWifi = millis();
    WiFi.reconnect();
  }

  if (!sensorOk) {
    static unsigned long last = 0;
    if (millis() - last > 3000) {
      last = millis();
      if (finger.verifyPassword()) { sensorOk = true; showReady(); }
    }
    return;
  }
  checkFinger();
  delay(30);
}
